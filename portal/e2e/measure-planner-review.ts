/**
 * Run from portal with the local E2E practice stack and its mock model connected.
 * node e2e/measure-planner-review.ts --practice http://localhost:39180 --samples 5
 * Keep Redis unused in the practice stack. An existing match would show the duplicate prompt.
 * A fresh browser context per request prevents an old card or plan carrying over.
 * Allow answers and the old card’s read-only plan and source lookups. Block all other
 * POST requests and all off-site traffic. Keep results free of words and identifiers.
 */
import assert from 'node:assert/strict'
import { parseArgs } from 'node:util'
import { chromium, type Page } from '@playwright/test'
import type { components } from '../src/api/schema'

type Reply = components['schemas']['PlannerReply']
const { values } = parseArgs({
  options: { practice: { type: 'string' }, samples: { type: 'string', default: '5' } },
})
assert.ok(values.practice, 'Use --practice with the loopback address of a disposable E2E stack.')
const url = new URL(values.practice)
assert.ok(url.protocol === 'http:' && ['127.0.0.1', 'localhost'].includes(url.hostname) && url.href === url.origin + '/')
const count = Number(values.samples)
assert.ok(Number.isInteger(count) && count > 0 && count <= 30)
const endpoint = '/api/v1/planner/answer'
const browser = await chromium.launch({ channel: 'chrome', headless: true })
const goal = 'Check Redis releases.'
const details = 'Create a Jira ticket in MOCK after approval every weekday at 9 am.'
let blocked = 0
let posts = 0
let legacyLookups = 0
const lookups = new Set(['/api/v1/builder/plan', '/api/v1/watchlist/find'])

async function turn(page: Page, text: string, target: 'card' | 'question' | 'review') {
  const box = page.locator('#planner-box')
  await box.fill(text)
  const response = page.waitForResponse(r => new URL(r.url()).pathname === endpoint && r.request().method() === 'POST', { timeout: 45000 })
  const start = performance.now()
  await box.press('Enter')
  const received = await response
  assert.equal(received.status(), 200)
  const body = await received.json() as Reply
  if (target === 'card') {
    assert.equal(body.answer, 'setup_card')
    assert.ok(!body.similar, 'Use a clean practice stack without an existing Redis release check.')
    await page.locator('[data-part="When"]').first().waitFor()
    await page.getByText('redis/redis', { exact: true }).first().waitFor()
  } else {
    assert.ok(body.answer === 'discovery')
    assert.ok(body.facts.some(f => f.value === 'redis/redis'))
    if (target === 'question') {
      assert.ok(body.field === 'outcome' && !body.review_id && body.question)
      assert.ok(!body.facts.some(f => f.field === 'outcome'))
      await page.getByText(body.question, { exact: true }).first().waitFor()
    } else {
      assert.ok(body.review_id && !body.question && !body.blocked)
      assert.ok(body.day === 'weekdays' && body.at === '09:00')
      assert.ok(body.facts.some(f => f.field === 'project' && f.value.includes('MOCK')))
      assert.ok(body.facts.some(f => f.field === 'approval' && f.value.includes('Teams')))
      await page.getByRole('button', { name: 'Create draft', exact: true, disabled: false }).waitFor()
    }
  }
  await page.evaluate(() => new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))))
  return Math.round(performance.now() - start)
}

async function sample(path: 'legacy' | 'guided' | 'complete') {
  const user = path === 'legacy' ? 'alice' : 'carol'
  const context = await browser.newContext({
    viewport: { width: 1440, height: 900 }, timezoneId: 'Asia/Singapore', locale: 'en-SG', serviceWorkers: 'block',
  })
  try {
    await context.addInitScript(id => localStorage.setItem('portal.dev-user', id), user)
    await context.route('**/*', route => {
      const req = route.request()
      const to = new URL(req.url())
      if (to.origin === url.origin) {
        if (['GET', 'HEAD', 'OPTIONS'].includes(req.method())) return route.continue()
        if (path === 'legacy' && req.method() === 'POST' && lookups.has(to.pathname)) {
          legacyLookups++
          return route.continue()
        }
        if (req.method() === 'POST' && to.pathname === endpoint) {
          posts++
          return route.continue()
        }
      }
      blocked++
      return route.abort()
    })
    const page = await context.newPage()
    const me = page.waitForResponse(r => new URL(r.url()).pathname === '/api/v1/me')
    await page.goto(url.origin)
    const identity = await (await me).json() as { planner_discovery?: boolean }
    assert.equal(!!identity.planner_discovery, path !== 'legacy', 'Use the E2E enrollment list with Carol only.')
    if (path === 'legacy') return { legacyCard: await turn(page, goal, 'card') }
    if (path === 'complete') return { completeReview: await turn(page, goal + ' ' + details, 'review') }
    const firstQuestion = await turn(page, goal, 'question')
    return { firstQuestion, guidedReview: await turn(page, details, 'review') }
  } finally {
    await context.close()
  }
}

try {
  const samples: Record<string, number[]> = {}
  const paths = ['legacy', 'guided', 'complete'] as const
  for (let run = 0; run <= count; run++) {
    for (const path of run % 2 === 0 ? paths : [...paths].reverse()) {
      const row = await sample(path)
      if (run > 0) for (const [step, ms] of Object.entries(row)) {
        if (typeof ms === 'number') (samples[step] ??= []).push(ms)
      }
    }
  }
  assert.equal(blocked, 0)
  assert.equal(posts, 4 * (count + 1))
  const timing = Object.fromEntries(Object.entries(samples).map(([step, ms]) => {
    const sorted = [...ms].sort((a, b) => a - b)
    return [step, { p50Ms: sorted[Math.ceil(count / 2) - 1], p95Ms: sorted[Math.ceil(count * 0.95) - 1], ms }]
  }))
  console.log(JSON.stringify({
    method: 'Enter to two frames after the checked UI appears. Each step timed separately. First round excluded.',
    count, posts, legacyLookups, blocked, timing,
  }, null, 2))
} finally {
  await browser.close()
}
