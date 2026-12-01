// What a busy support team does on the real stack, shared by the load test (team.js) and the stress test (stress.js).
// Every request goes through the Portal's nginx, the way the browser sends it, as the dev user Alice.
import http from 'k6/http'
import { check, fail, sleep } from 'k6'

export const ids = JSON.parse(__ENV.SEED_IDS)
export const origin = __ENV.PORTAL_URL || 'http://portal:8080'
export const seedRuns = Number(__ENV.SEED_RUNS || 30)
const headers = { 'X-Dev-User': 'alice' }

// Requests per second. With 5 support staff, each Portal tab polling its run page about once every 2 seconds is about 3 a second;
// these rates are a team several times busier than that.
export const reads = { list_runs: 10, get_run: 10, run_events: 10, list_approvals: 5, portal_static: 10 }
// One new run every 5 seconds. A run costs n8n and the agent real work, and these tests measure the reads, not them.
export const startsPerSecond = 0.2

// The p95 limit of each path, in ms. Each is at least 9 times what the laptop measured on 22 Oct.
export const p95Limits = { list_runs: 250, get_run: 100, run_events: 100, list_approvals: 100, portal_static: 100, start_run: 500 }
// A path fails when 1 percent or more of its requests fail.
export const failedLimit = 0.01

function startRun(path, tags) {
  return http.post(`${origin}/api/v1/use-cases/${ids.use_case_id}/runs`, null, {
    headers: { ...headers, 'Idempotency-Key': `load-${Math.random().toString(36).slice(2)}-${Date.now()}` },
    tags: { path, ...tags },
  })
}

// A workflow on its own n8n workflow has one run waiting for a yes at most, so a run started while one waits ends skipped
// (ADR 0026). That is settled too.
function settled(run) {
  return run.state === 'awaiting_approval' || run.state === 'succeeded' || run.state === 'skipped'
}

function waitForSettled() {
  for (let i = 0; i < 120; i++) {
    const { runs } = http.get(`${origin}/api/v1/runs`, { headers }).json()
    if (runs.every(settled)) return runs.length
    sleep(1)
  }
  fail('the seeded runs never all settled: waiting at the approval gate, skipped while one waits, or ended with nothing to write')
}

// Finds the Portal's script and style files, then starts SEED_RUNS runs and waits until all of them settle,
// so the history is the same size in every test.
export function prepare() {
  const page = http.get(`${origin}/`).body
  const assets = [...String(page).matchAll(/(?:src|href)="(\/assets\/[^"]+)"/g)].map((match) => match[1])
  if (assets.length === 0) fail('the Portal page names no /assets/ file')
  for (let i = 0; i < seedRuns; i++) startRun('seed')
  console.log(`history before the test: ${waitForSettled()} runs, all settled`)
  return { assets }
}

// Each request takes extra tags, so the stress test can mark which step it belongs to.
export const requests = {
  list_runs(tags = {}) {
    const response = http.get(`${origin}/api/v1/runs`, { headers, tags: { path: 'list_runs', ...tags } })
    check(response, { 'list runs is 200': (r) => r.status === 200 }, tags)
  },

  get_run(tags = {}) {
    const response = http.get(`${origin}/api/v1/runs/${ids.run_id}`, { headers, tags: { path: 'get_run', ...tags } })
    check(response, { 'get run is 200': (r) => r.status === 200 }, tags)
  },

  run_events(tags = {}) {
    const response = http.get(`${origin}/api/v1/runs/${ids.run_id}/events?after=0`, {
      headers: { ...headers, Accept: 'application/json' },
      tags: { path: 'run_events', ...tags },
    })
    check(response, { 'events page is 200': (r) => r.status === 200 && r.json('events').length > 0 }, tags)
  },

  // The API has no list-approvals route. The Teams stub lists every approval request, which is what the Portal's Teams page reads.
  list_approvals(tags = {}) {
    const response = http.get(`${origin}/api/v1/teams-stub/messages`, { headers, tags: { path: 'list_approvals', ...tags } })
    check(response, { 'approvals list is 200': (r) => r.status === 200 }, tags)
  },

  portal_static(tags = {}, data) {
    const asset = data.assets[Math.floor(Math.random() * data.assets.length)]
    const params = { tags: { path: 'portal_static', ...tags } }
    const responses = http.batch([
      ['GET', `${origin}/`, null, params],
      ['GET', `${origin}${asset}`, null, params],
    ])
    check(responses[0], { 'portal page is 200': (r) => r.status === 200 }, tags)
    check(responses[1], { 'portal asset is 200': (r) => r.status === 200 }, tags)
  },

  start_run(tags = {}) {
    const response = startRun('start_run', tags)
    check(response, { 'start run is 201': (r) => r.status === 201 || r.status === 200 }, tags)
  },
}
