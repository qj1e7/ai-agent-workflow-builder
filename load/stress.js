// The stress test: the load test's reads, stepped up past what the stack can serve, then back down to see whether it recovers.
//
// The read rates step through STEPS (multiples of the load test's rates), each held for STEP_SECONDS after a RAMP_SECONDS ramp.
// Then the rate drops back to 1x. COOLDOWN_SECONDS let the queue drain, and RECOVERY_SECONDS are measured against the load test's
// own limits. Only the recovery step can fail the test: the steps above are there to find the knee, not to pass.
//
// Starting runs stays at the load test's rate (one every 5 seconds) in every step. Each run grows the history that list runs
// returns, and n8n and the agent do real work for it, so scaling it too would mix a second cause into the knee.
import exec from 'k6/execution'
import { failedLimit, p95Limits, prepare, reads, requests, startsPerSecond } from './lib.js'

const steps = (__ENV.STEPS || '1,2,4,6,8,12').split(',').map(Number)
const stepSeconds = Number(__ENV.STEP_SECONDS || 60)
const rampSeconds = Number(__ENV.RAMP_SECONDS || 5)
const cooldownSeconds = Number(__ENV.COOLDOWN_SECONDS || 15)
const recoverySeconds = Number(__ENV.RECOVERY_SECONDS || 60)
const maxVUs = Number(__ENV.MAX_VUS || 300)
const paths = Object.keys(p95Limits)

// The timeline, in seconds from the start of the measured part. A request takes the name of the window it starts in.
const windows = []
let clock = 0
function addWindow(name, seconds, scale) {
  windows.push({ name, from: clock, to: clock + seconds, seconds, scale })
  clock += seconds
}
steps.forEach((scale, i) => {
  if (i > 0) addWindow('ramp', rampSeconds, scale)
  addWindow(`x${scale}`, stepSeconds, scale)
})
addWindow('ramp', rampSeconds, 1)
addWindow('cooldown', cooldownSeconds, 1)
addWindow('recovery', recoverySeconds, 1)
const measured = windows.filter((w) => w.name !== 'ramp')
const totalSeconds = clock

function stepNow() {
  const elapsed = (Date.now() - exec.scenario.startTime) / 1000
  const found = windows.find((w) => elapsed >= w.from && elapsed < w.to)
  return found ? found.name : 'recovery'
}

function stepping(name, rate) {
  return {
    executor: 'ramping-arrival-rate',
    exec: name,
    startRate: Math.round(rate * steps[0]),
    timeUnit: '1s',
    preAllocatedVUs: 20,
    maxVUs,
    stages: windows.map((w) => ({ target: Math.round(rate * w.scale), duration: `${w.seconds}s` })),
    tags: { path: name },
  }
}

// The recovery step must meet the load test's limits. Every other step gets a threshold that always holds,
// only so that k6 keeps its numbers apart in the summary.
const thresholds = {}
for (const path of paths) {
  for (const w of measured) {
    const tag = `{path:${path},step:${w.name}}`
    const recovery = w.name === 'recovery'
    thresholds[`http_req_duration${tag}`] = [recovery ? `p(95)<${p95Limits[path]}` : 'p(95)>=0']
    thresholds[`http_req_failed${tag}`] = [recovery ? `rate<${failedLimit}` : 'rate>=0']
    thresholds[`http_reqs${tag}`] = ['count>=0']
  }
}

export const options = {
  scenarios: {
    ...Object.fromEntries(Object.entries(reads).map(([name, rate]) => [name, stepping(name, rate)])),
    start_run: {
      executor: 'constant-arrival-rate',
      exec: 'start_run',
      rate: 1,
      timeUnit: `${Math.round(1 / startsPerSecond)}s`,
      duration: `${totalSeconds}s`,
      preAllocatedVUs: 5,
      maxVUs: 50,
      tags: { path: 'start_run' },
    },
  },
  thresholds,
  summaryTrendStats: ['avg', 'med', 'p(90)', 'p(95)', 'p(99)', 'max'],
}

export const setup = prepare
export const list_runs = () => requests.list_runs({ step: stepNow() })
export const get_run = () => requests.get_run({ step: stepNow() })
export const run_events = () => requests.run_events({ step: stepNow() })
export const list_approvals = () => requests.list_approvals({ step: stepNow() })
export const portal_static = (data) => requests.portal_static({ step: stepNow() }, data)
export const start_run = () => requests.start_run({ step: stepNow() })

// Requests per second each path should send in a window. The Portal's static path sends two requests an iteration.
function target(path, w) {
  if (path === 'start_run') return startsPerSecond
  return Math.round(reads[path] * w.scale) * (path === 'portal_static' ? 2 : 1)
}

const round = (n, places = 1) => (n === undefined || n === null || Number.isNaN(n) ? null : Number(n.toFixed(places)))

function rowsFrom(data) {
  return measured.map((w) => {
    const row = { step: w.name, scale: w.scale, seconds: w.seconds, paths: {} }
    let sent = 0
    let wanted = 0
    let failed = 0
    for (const path of paths) {
      const tag = `{path:${path},step:${w.name}}`
      const duration = data.metrics[`http_req_duration${tag}`]
      const failures = data.metrics[`http_req_failed${tag}`]
      const count = data.metrics[`http_reqs${tag}`]?.values.count ?? 0
      const failedShare = failures?.values.rate ?? 0
      sent += count
      wanted += target(path, w) * w.seconds
      failed += failedShare * count
      row.paths[path] = {
        requests: count,
        target_per_s: target(path, w),
        achieved_per_s: round(count / w.seconds, 2),
        failed_share: round(failedShare, 4),
        med_ms: round(duration?.values.med),
        p95_ms: round(duration?.values['p(95)']),
        p99_ms: round(duration?.values['p(99)']),
        max_ms: round(duration?.values.max),
        p95_limit_ms: p95Limits[path],
      }
    }
    row.requests = sent
    row.target_per_s = round(wanted / w.seconds)
    row.achieved_per_s = round(sent / w.seconds)
    row.failed_share = sent ? round(failed / sent, 4) : 0
    row.broken = brokenLimits(row)
    return row
  })
}

// Why a step is past the knee: a p95 over its limit, 1 percent or more failed, or a read path sending under 90 percent of its rate
// because k6 ran out of time or VUs to start requests (dropped iterations).
function brokenLimits(row) {
  const broken = []
  for (const [path, p] of Object.entries(row.paths)) {
    if (p.p95_ms !== null && p.p95_ms >= p.p95_limit_ms) broken.push(`${path} p95 ${p.p95_ms} ms over ${p.p95_limit_ms} ms`)
    if (p.failed_share >= failedLimit) broken.push(`${path} ${round(p.failed_share * 100, 2)}% failed`)
    if (path !== 'start_run' && p.achieved_per_s < 0.9 * p.target_per_s) {
      broken.push(`${path} sent ${p.achieved_per_s} of ${p.target_per_s} a second`)
    }
  }
  return broken
}

function markdown(result) {
  const head = ['Step', 'Target req/s', 'Sent req/s', 'Failed', ...paths.map((p) => `${p} p95 (limit)`), 'Within limits']
  const lines = [`| ${head.join(' | ')} |`, `|${head.map(() => '---').join('|')}|`]
  for (const row of result.steps) {
    const cells = [
      row.step,
      row.target_per_s,
      row.achieved_per_s,
      `${round(row.failed_share * 100, 2)}%`,
      ...paths.map((p) => `${row.paths[p].p95_ms ?? '-'} ms (${row.paths[p].p95_limit_ms})`),
      row.broken.length ? `no: ${row.broken.join('; ')}` : 'yes',
    ]
    lines.push(`| ${cells.join(' | ')} |`)
  }
  return [
    `Stress test: steps ${steps.map((s) => `${s}x`).join(', ')}, ${stepSeconds} s each, then ${cooldownSeconds} s cooldown and ${recoverySeconds} s recovery at 1x.`,
    '',
    ...lines,
    '',
    `Last step within limits: ${result.last_within_limits ?? 'none'}. First step past them: ${result.first_past_limits ?? 'none, the knee is above the top step'}.`,
    `Recovery at 1x: ${result.recovered ? 'PASS, every path back within its p95 and failed limits' : 'FAIL, see the recovery row'}.`,
    `Dropped iterations over the whole test: ${result.dropped_iterations}.`,
    '',
  ].join('\n')
}

export function handleSummary(data) {
  const rows = rowsFrom(data)
  const stepped = rows.filter((r) => r.step.startsWith('x'))
  const firstPast = stepped.find((r) => r.broken.length)
  const lastWithin = [...stepped].reverse().find((r) => !r.broken.length && (!firstPast || r.scale < firstPast.scale))
  // Recovery passes when k6's own thresholds for it held, so this line and the exit code always agree.
  const recovered = paths.every((path) =>
    ['http_req_duration', 'http_req_failed'].every((metric) => {
      const checks = data.metrics[`${metric}{path:${path},step:recovery}`]?.thresholds ?? {}
      return Object.values(checks).every((c) => c.ok)
    }),
  )
  const result = {
    steps: rows,
    last_within_limits: lastWithin ? lastWithin.step : null,
    first_past_limits: firstPast ? firstPast.step : null,
    recovered,
    dropped_iterations: data.metrics.dropped_iterations?.values.count ?? 0,
    total_requests: data.metrics.http_reqs?.values.count ?? 0,
  }
  const text = markdown(result)
  return {
    stdout: text,
    '/out/stress-summary.md': text,
    '/out/stress-summary.json': JSON.stringify(result, null, 2),
    '/out/summary.json': JSON.stringify(data, null, 2),
  }
}
