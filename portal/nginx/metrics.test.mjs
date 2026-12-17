// The Portal's metrics page (ADR 0073), asked as Prometheus asks it. Runs the Portal's own nginx files on the nginx
// image its Dockerfile builds on, so it needs Docker and that image. PORTAL_IMAGE names a built Portal to test instead.
//   node --test nginx/metrics.test.mjs
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import http from 'node:http'
import { after, before, describe, test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { isDeepStrictEqual } from 'node:util'
import {
  ask, bearer, docker, madeUpKey, onlyListed, pause, refused, samples, start,
} from '../../scripts/lib/metrics-page.mjs'

const here = fileURLToPath(new URL('.', import.meta.url))
const key = madeUpKey()
const NAME = 'wab_http_request_duration_seconds'
const LABELS = {
  method: ['GET', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS', 'other'],
  route: ['page', 'asset', 'api'],
  status: ['2xx', '3xx', '4xx', '5xx'],
  cause: ['ours', 'outside'],
  le: ['0.05', '0.1', '0.25', '0.5', '1', '2', '5', '10', '+Inf'],
}

// Each request names the platform-api it meets, so one container meets a working, a closed and a missing one.
const WORKING = { 'X-Upstream': 'http://127.0.0.1:8000' }
const CLOSED = { 'X-Upstream': 'http://127.0.0.1:1' }
const MISSING = { 'X-Upstream': 'http://platform-api.invalid:8000' }

const PORTAL_FILES = [
  'nginx.conf:/etc/nginx/nginx.conf',
  'default.conf.template:/etc/nginx/templates/default.conf.template',
  'metrics.conf:/etc/nginx/portal/metrics.conf',
  'metrics.js:/etc/nginx/portal/metrics.js',
  '16-portal-auth.envsh:/docker-entrypoint.d/16-portal-auth.envsh',
]
const STAND_IN = [
  'testdata/platform-api.conf:/etc/nginx/conf.d/platform-api.conf',
  'testdata/platform-api.js:/etc/nginx/testdata/platform-api.js',
]

function portal(metricsKey) {
  const built = process.env.PORTAL_IMAGE
  const [, base] = readFileSync(`${here}../Dockerfile`, 'utf8').match(/^FROM (nginx:\S+) AS serve$/m)
  return start({
    image: built || base,
    memory: '128m',
    env: {
      PORTAL_MODE: 'live',
      NGINX_ENTRYPOINT_LOCAL_RESOLVERS: '1',
      API_UPSTREAM: '$http_x_upstream',
      WAB_METRICS_KEY: metricsKey,
    },
    args: [...(built ? [] : PORTAL_FILES), ...STAND_IN].flatMap((file) => ['--volume', `${here}${file}:ro`]),
    publicPort: 8080,
    health: '/healthz',
    seconds: 10,
  })
}

// Watches a live stream for a while after its first event, then leaves, as a browser tab that closes does.
function watch(port, path, headers, milliseconds) {
  return new Promise((resolve, reject) => {
    const request = http.get({ host: '127.0.0.1', port, path, headers, agent: false }, (response) => {
      response.on('error', () => {})
      response.once('data', async (event) => {
        await pause(milliseconds)
        request.destroy()
        resolve(event.toString())
      })
    })
    request.on('error', reject)
  })
}

const counted = (page) =>
  Object.fromEntries(
    samples(page)
      .filter(({ name }) => name === `${NAME}_count`)
      .map(({ labels, value }) => [`${labels.method} ${labels.route} ${labels.status} ${labels.cause}`, value]),
  )

describe('with a key', () => {
  let nginx
  before(async () => {
    nginx = await portal(key)
  })
  after(() => nginx?.remove())

  const read = async () => {
    const answer = await ask(nginx.metrics, '/metrics', { headers: bearer(key) })
    assert.equal(answer.status, 200)
    return answer.text
  }
  const since = (earlier, page) =>
    Object.fromEntries(
      Object.entries(counted(page))
        .map(([labels, count]) => [labels, count - (earlier[labels] ?? 0)])
        .filter(([, more]) => more > 0),
    )
  // nginx counts a request as it logs it, after its answer has gone out, so another worker can show the page before the
  // count is in. So this waits for the count it expects, then long enough to see one too many.
  const adds = async (expected, requests) => {
    const earlier = counted(await read())
    await requests()
    const deadline = Date.now() + 10_000
    while (!isDeepStrictEqual(since(earlier, await read()), expected) && Date.now() < deadline) await pause(50)
    await pause(200)
    assert.deepEqual(since(earlier, await read()), expected)
  }
  const apiSeconds = async () =>
    samples(await read())
      .filter(({ name, labels }) => name === `${NAME}_sum` && labels.route === 'api')
      .reduce((sum, { value }) => sum + value, 0)

  test('the page answers as Prometheus reads it', async () => {
    const answer = await ask(nginx.metrics, '/metrics', { headers: bearer(key) })
    assert.equal(answer.status, 200)
    assert.equal(answer.headers['content-type'], 'text/plain; version=0.0.4; charset=utf-8')
    assert.match(answer.text, new RegExp(`^# TYPE ${NAME} histogram$`, 'm'))
  })

  for (const [what, path, options] of refused(key)) {
    test(`port 9464 answers Not Found to ${what}`, async () => {
      const answer = await ask(nginx.metrics, path, options)
      assert.equal(answer.status, 404)
      assert.doesNotMatch(answer.text, /wab_/)
    })
  }

  test('the public port shows no metric, even with the key', async () => {
    await adds({ 'GET page 2xx ours': 1, 'GET api 2xx outside': 1, 'GET asset 4xx ours': 1 }, async () => {
      for (const path of ['/metrics', '/api/metrics', '/assets/metrics']) {
        const answer = await ask(nginx.port, path, { headers: { ...bearer(key), ...WORKING } })
        assert.doesNotMatch(answer.text, /wab_/)
      }
    })
  })

  test('each request counts once, by method, route, status and cause, whichever worker answers', async () => {
    await adds({
      'GET page 2xx ours': 41,
      'GET asset 4xx ours': 1,
      'POST api 2xx outside': 1,
      'GET api 4xx outside': 1,
    }, async () => {
      for (let i = 0; i < 40; i++) await ask(nginx.port, '/workflows/some-workflow')
      await ask(nginx.port, '/config.json')
      await ask(nginx.port, '/assets/gone.js')
      await ask(nginx.port, '/api/v1/runs?status=201', { method: 'POST', headers: WORKING })
      await ask(nginx.port, '/api/v1/runs?status=404', { headers: WORKING })
    })
  })

  test('health checks and readings of the page count nowhere', async () => {
    await adds({}, async () => {
      await ask(nginx.port, '/healthz')
      await ask(nginx.metrics, '/metrics')
    })
  })

  test('a 5xx it passes on, and a platform-api that does not answer, are outside', async () => {
    await adds({ 'GET api 5xx outside': 5 }, async () => {
      for (const status of [500, 502, 503]) {
        assert.equal((await ask(nginx.port, `/api/v1/me?status=${status}`, { headers: WORKING })).status, status)
      }
      assert.equal((await ask(nginx.port, '/api/v1/me', { headers: CLOSED })).status, 502)
      assert.equal((await ask(nginx.port, '/api/v1/me', { headers: MISSING })).status, 502)
    })
  })

  test("nginx's own failure under /api/ is ours", async () => {
    docker('exec', '--user', '0', nginx.id, 'chmod', '0', '/tmp/client_temp')
    await adds({ 'POST api 5xx ours': 1 }, async () => {
      const large = { method: 'POST', headers: WORKING, body: Buffer.alloc(100_000) }
      assert.equal((await ask(nginx.port, '/api/v1/use-cases', large)).status, 500)
    })
  })

  test("platform-api's time, a live stream's included, is not the Portal's own", async () => {
    const earlier = await apiSeconds()
    await adds({ 'GET api 2xx outside': 2 }, async () => {
      await ask(nginx.port, '/api/v1/slow?wait=700', { headers: WORKING })
      assert.equal(await watch(nginx.port, '/api/v1/activity?stream=60000', WORKING, 700), 'data: started\n\n')
      await pause(200)
    })
    assert.ok((await apiSeconds()) - earlier < 0.2)
  })

  test('nothing anyone typed shows, only the labels on the list', async () => {
    const typed = 'alice%40example.com%22%7D%20fake_metric%201'
    await adds({ 'GET page 2xx ours': 1, 'GET api 2xx outside': 1, 'other asset 4xx ours': 1 }, async () => {
      await ask(nginx.port, `/workflows/${typed}`)
      await ask(nginx.port, `/api/v1/people/${typed}`, { headers: WORKING })
      await ask(nginx.port, `/assets/${typed}`, { method: 'PROPFIND' })
    })

    const page = await read()
    assert.doesNotMatch(page, /alice|fake_metric|workflows|people/)
    const names = new Set(samples(page).map(({ name }) => name))
    assert.deepEqual(names, new Set([`${NAME}_bucket`, `${NAME}_sum`, `${NAME}_count`]))
    onlyListed(page, LABELS)
  })

  test('each bucket holds the ones below it, and the last holds every request', async () => {
    const numbers = samples(await read())
    for (const { labels: of, value: count } of numbers.filter(({ name }) => name === `${NAME}_count`)) {
      const buckets = numbers.filter(
        ({ name, labels }) =>
          name === `${NAME}_bucket` && Object.entries(of).every(([label, value]) => labels[label] === value),
      )
      const values = buckets.map(({ value }) => value)
      assert.deepEqual(buckets.map(({ labels }) => labels.le), LABELS.le)
      assert.deepEqual(values, values.toSorted((a, b) => a - b))
      assert.equal(values.at(-1), count)
    }
  })
})

test('with no key the port stays shut, and the Portal serves as before', async () => {
  const nginx = await portal('')
  try {
    assert.equal((await ask(nginx.port, '/workflows')).status, 200)
    const curl = docker('exec', nginx.id, 'sh', '-c', 'curl -s http://127.0.0.1:9464/metrics; echo "exit $?"')
    assert.equal(curl, 'exit 7', 'curl should find nothing listening')
  } finally {
    nginx.remove()
  }
})
