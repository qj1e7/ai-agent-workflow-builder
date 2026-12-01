// The load test: a busy support team on the real stack, at a constant rate, for DURATION. It fails when a path's p95
// or failed share passes its limit. scripts/load.sh runs this in the k6 image, on the project's network, and passes the seeded ids.
import { failedLimit, p95Limits, prepare, reads, requests, startsPerSecond } from './lib.js'

const scale = Number(__ENV.RATE_SCALE || 1)
const duration = __ENV.DURATION || '60s'

function reading(name, rate) {
  return {
    executor: 'constant-arrival-rate',
    exec: name,
    rate: Math.round(rate * scale),
    timeUnit: '1s',
    duration,
    preAllocatedVUs: 10,
    maxVUs: 200,
    tags: { path: name },
  }
}

const thresholds = { checks: ['rate>0.99'] }
for (const [path, limit] of Object.entries(p95Limits)) {
  thresholds[`http_req_failed{path:${path}}`] = [`rate<${failedLimit}`]
  thresholds[`http_req_duration{path:${path}}`] = [`p(95)<${limit}`]
}

export const options = {
  scenarios: {
    ...Object.fromEntries(Object.entries(reads).map(([name, rate]) => [name, reading(name, rate)])),
    start_run: {
      executor: 'constant-arrival-rate',
      exec: 'start_run',
      rate: Math.max(1, Math.round(startsPerSecond * scale * 5)),
      timeUnit: '5s',
      duration,
      preAllocatedVUs: 5,
      maxVUs: 50,
      tags: { path: 'start_run' },
    },
  },
  thresholds,
  summaryTrendStats: ['avg', 'med', 'p(90)', 'p(95)', 'p(99)', 'max'],
}

export const setup = prepare
export const list_runs = () => requests.list_runs()
export const get_run = () => requests.get_run()
export const run_events = () => requests.run_events()
export const list_approvals = () => requests.list_approvals()
export const portal_static = (data) => requests.portal_static({}, data)
export const start_run = () => requests.start_run()
