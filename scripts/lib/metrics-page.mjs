// What the tests of a service's metrics page share (ADR 0073): one container, one request at a time, and the page read
// as Prometheus reads it. Used by portal/nginx/metrics.test.mjs and deploy/n8n/metrics.test.mjs.
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import http from 'node:http'

export const METRICS_PORT = 9464
export const madeUpKey = () => randomBytes(32).toString('hex')
export const bearer = (key) => ({ Authorization: `Bearer ${key}` })
export const pause = (milliseconds) => new Promise((resolve) => setTimeout(resolve, milliseconds))

export const docker = (...args) =>
  execFileSync('docker', args, { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'], maxBuffer: 2 ** 26 }).trim()

/** Starts one container with its public port and the metrics port on free ports of this machine's loopback. */
export async function start({ image, memory, env, args = [], publicPort, health, seconds }) {
  const id = docker(
    'run', '--detach', '--memory', memory,
    '--publish', `127.0.0.1::${publicPort}`, '--publish', `127.0.0.1::${METRICS_PORT}`,
    ...Object.entries(env).flatMap(([name, value]) => ['--env', `${name}=${value}`]),
    ...args, image,
  )
  const remove = () => docker('rm', '--force', '--volumes', id)
  try {
    const port = (inside) => Number(docker('port', id, `${inside}/tcp`).split(':').pop())
    const started = { id, port: port(publicPort), metrics: port(METRICS_PORT), remove }
    const deadline = Date.now() + seconds * 1000
    while ((await ask(started.port, health).catch(() => null))?.status !== 200) {
      assert.ok(Date.now() < deadline, `${image} did not start in ${seconds} seconds`)
      await pause(200)
    }
    return started
  } catch (error) {
    execFileSync('docker', ['logs', '--tail', '40', id], { stdio: ['ignore', 'inherit', 'inherit'] })
    remove()
    throw error
  }
}

/**
 * Sends one request on a connection of its own. A server may refuse a body from the headers alone and close, which breaks
 * a body still on its way. So the headers go first, and the body follows only when no answer has come.
 */
export function ask(port, path, { method = 'GET', headers = {}, body } = {}) {
  return new Promise((resolve, reject) => {
    let rest
    const sent = body ? { 'Content-Length': body.length, ...headers } : headers
    const request = http.request({ host: '127.0.0.1', port, path, method, headers: sent, agent: false }, (response) => {
      clearTimeout(rest)
      let text = ''
      response.on('data', (chunk) => (text += chunk))
      response.on('end', () => {
        resolve({ status: response.statusCode, headers: response.headers, text })
        request.destroy()
      })
      response.on('error', reject)
    })
    request.on('error', reject)
    if (!body) return request.end()
    request.flushHeaders()
    rest = setTimeout(() => request.end(body), 200)
  })
}

/** Requests to the metrics port that must all get Not Found. */
export const refused = (key) => [
  ['no key', '/metrics', {}],
  ["another service's key", '/metrics', { headers: bearer(madeUpKey()) }],
  ['the start of the key', '/metrics', { headers: bearer(key.slice(0, -1)) }],
  ['more than the key', '/metrics', { headers: bearer(`${key}0`) }],
  ['the key alone', '/metrics', { headers: { Authorization: key } }],
  ['the key in the address', `/metrics?key=${key}`, {}],
  ['another path', '/', { headers: bearer(key) }],
  ['another method', '/metrics', { method: 'POST', headers: bearer(key) }],
  ['TRACE', '/metrics', { method: 'TRACE' }],
  ['a large body', '/metrics', { method: 'POST', body: Buffer.alloc(2_000_000) }],
]

/** Each number on the page, with its name and labels. */
export function samples(page) {
  return page
    .split('\n')
    .filter((line) => line && !line.startsWith('#'))
    .map((line) => {
      const [, name, labels = '', value] = line.match(/^(\w+)(?:\{(.*)\})? (\S+)$/) ?? assert.fail(`Not a number: ${line}`)
      return {
        name,
        labels: Object.fromEntries([...labels.matchAll(/(\w+)="([^"]*)"/g)].map(([, label, text]) => [label, text])),
        value: Number(value),
      }
    })
}

/** Fails on a label, or a value of one, that the list doesn't have. */
export function onlyListed(page, listed) {
  for (const { name, labels } of samples(page)) {
    for (const [label, value] of Object.entries(labels)) {
      const allowed = listed[label]
      assert.ok(
        Array.isArray(allowed) ? allowed.includes(value) : allowed?.test(value),
        `${name} has ${label}="${value}", which is not on the list`,
      )
    }
  }
}
