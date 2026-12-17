// The Portal's numbers for Prometheus (ADR 0073). metrics.conf loads this only when WAB_METRICS_KEY is set.
import crypto from 'crypto'

const METHODS = ['GET', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS']
// The Slow alert reads the 1 second line (ADR 0073, section 4).
const SECONDS = [0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10]
const NAME = 'wab_http_request_duration_seconds'
// More than the 1,920 that 8 methods, 3 routes, 4 statuses, 2 causes and 10 numbers for each can make. keys() stops at
// 1024 unless told.
const EVERY_KEY = 5000

const zone = () => ngx.shared.portal_requests

function route(uri) {
  if (uri.startsWith('/api/')) return 'api'
  return uri.startsWith('/assets/') ? 'asset' : 'page'
}

// nginx notes an address once it calls platform-api. When it can't find platform-api by name it notes none, and its own
// answer is a 502. Any other answer it makes under /api/, such as a 500 for a full disk, is the Portal's own.
function cause(to, variables) {
  if (variables.upstream_addr) return 'outside'
  return to === 'api' && variables.status === '502' ? 'outside' : 'ours'
}

// nginx writes one time for each address it tried, as in "0.003, 0.120", and "-" for one that never answered.
function waited(times) {
  return (times || '').split(/[,:]/).reduce((sum, time) => sum + (Number(time) || 0), 0)
}

// nginx asks for this variable as it logs a request, so the request has ended. A live stream's time is then all
// platform-api's. It answers nothing, so the log line that asks for it is never written.
function count(r) {
  const status = r.variables.status[0]
  // nginx writes 000 for a request it dropped without an answer, so there is none to count.
  if (status < '2') return ''
  const method = METHODS.includes(r.method) ? r.method : 'other'
  const to = route(r.uri)
  const labels = `method="${method}",route="${to}",status="${status}xx",cause="${cause(to, r.variables)}"`
  const own = Math.max(0, Number(r.variables.request_time) - waited(r.variables.upstream_response_time))
  const line = SECONDS.find((seconds) => own <= seconds)
  zone().incr(`${labels} ${line === undefined ? '+Inf' : line}`, 1)
  zone().incr(`${labels} sum`, own)
  return ''
}

function shown() {
  const lines = [
    `# HELP ${NAME} Own time of each request in seconds, less what it waited on platform-api.`,
    `# TYPE ${NAME} histogram`,
  ]
  zone().keys(EVERY_KEY).filter((name) => name.endsWith(' sum')).sort().forEach((name) => {
    const labels = name.slice(0, -' sum'.length)
    let requests = 0
    SECONDS.concat('+Inf').forEach((le) => {
      requests += zone().get(`${labels} ${le}`) || 0
      lines.push(`${NAME}_bucket{${labels},le="${le}"} ${requests}`)
    })
    lines.push(`${NAME}_sum{${labels}} ${zone().get(name)}`, `${NAME}_count{${labels}} ${requests}`)
  })
  return `${lines.join('\n')}\n`
}

// njs has no timingSafeEqual. Two digests always have one length, and the loop reads all of it, so the time says nothing
// about the key's length or how much of it was right. njs doesn't promise that a step of its own takes a fixed time.
function same(sent, expected) {
  const digest = (text) => crypto.createHash('sha256').update(text).digest('hex')
  const a = digest(sent)
  const b = digest(expected)
  let differ = 0
  for (let i = 0; i < a.length; i++) differ |= a.charCodeAt(i) ^ b.charCodeAt(i)
  return differ === 0
}

function page(r) {
  const allowed = same(r.headersIn.Authorization || '', `Bearer ${process.env.WAB_METRICS_KEY}`)
  if (!allowed || r.method !== 'GET' || r.uri !== '/metrics') {
    r.return(404)
    return
  }
  r.headersOut['Content-Type'] = 'text/plain; version=0.0.4; charset=utf-8'
  r.return(200, shown())
}

export default { count, page }
