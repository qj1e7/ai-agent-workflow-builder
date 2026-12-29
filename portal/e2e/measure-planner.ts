/**
 * Run only against a disposable practice stack. Each sample, including warmup,
 * creates one draft in the test operator's account. Allow four Planner turns per
 * sample in the test stack. The browser blocks all other writes and other hosts.
 *
 * node portal/e2e/measure-planner.ts --practice http://127.0.0.1:29586 [30] [--answers-per-minute 20]
 * Only on the reference build, append --reference-57771d63 after the count.
 * That version answered a different question about Outlook. Record the error
 * explicitly so the old response time cannot be read as time to a useful reply.
 */
import assert from 'node:assert/strict'
import { setTimeout as delay } from 'node:timers/promises'
import { parseArgs } from 'node:util'
import { chromium } from '@playwright/test'
import type { components } from '../src/api/schema'

type Reply = components['schemas']['PlannerReply']
type TimingWindow = Window & { resultTime?: Promise<number | null> }
type MeasuredTurn = { ms: number, body: Reply }
type Sample = { direct: number, question: number, recurring: number, system: number, systemAnswer: Reply['answer'] }
const { values, positionals } = parseArgs({
  options: {
    practice: { type: 'string' },
    'answers-per-minute': { type: 'string', default: '20' },
    'reference-57771d63': { type: 'boolean' },
  },
  allowPositionals: true,
})
const address = values.practice
const reference = values['reference-57771d63']
const answersPerMinute = Number(values['answers-per-minute'])
assert.ok(address && positionals.length <= 1, 'Supply --practice, the local URL of a disposable stack and an optional sample count.')
assert.ok(Number.isSafeInteger(answersPerMinute) && answersPerMinute > 0, 'Supply a positive number of answers per minute.')
const base = new URL(address)
assert.ok(base.protocol === 'http:' && ['127.0.0.1', 'localhost'].includes(base.hostname) && base.href === base.origin + '/')
const n = Number(positionals[0] ?? '30')
// This exercise varies the party size from 15 to 99. Larger groups take a different route.
assert.ok(Number.isSafeInteger(n) && n > 0 && n <= 84, 'Use 1 to 84 samples.')
const endpoint = '/api/v1/planner/answer'
const browser = await chromium.launch({ channel: 'chrome', headless: true })

try {
  const page = await browser.newPage({
    viewport: { width: 1440, height: 900 }, timezoneId: 'Asia/Singapore', locale: 'en-SG', serviceWorkers: 'block',
  })
  await page.addInitScript(() => localStorage.setItem('portal.dev-user', 'alice'))
  let posts = 0
  let errors = 0
  let earliest = 0
  await page.route('**/*', route => {
    const request = route.request()
    const url = new URL(request.url())
    if (url.origin === base.origin) {
      if (['GET', 'HEAD', 'OPTIONS'].includes(request.method())) return route.continue()
      if (request.method() === 'POST' && url.pathname === endpoint) {
        posts++
        return route.continue()
      }
    }
    errors++
    return route.abort()
  })
  page.on('pageerror', () => errors++)
  page.on('response', response => { if (response.status() >= 400) errors++ })
  page.on('console', message => { if (message.type() === 'error') errors++ })
  const box = page.locator('#planner-box')
  const thread = page.getByRole('list', { name: 'Conversation with the Planner' })
  const rows = thread.locator(':scope > li')

  async function turn(words: string, expected: string[], kind: Reply['answer']): Promise<MeasuredTurn> {
    // Respect this stack's per-person budget without counting the pause as answer time.
    const remaining = earliest - performance.now()
    if (remaining > 0) await delay(remaining)
    await page.waitForFunction(() => document.querySelector<HTMLTextAreaElement>('#planner-box')?.readOnly === false)
    await box.fill(words)
    await page.evaluate(({ before, expected }) => {
      const field = document.querySelector('#planner-box')
      if (!field) throw new Error('The Planner input disappeared.')
      const timing = window as TimingWindow
      timing.resultTime = new Promise(resolve => {
        field.addEventListener('keydown', () => {
          const start = performance.now()
          const observer = new MutationObserver(() => {
            const list = document.querySelectorAll<HTMLElement>('ol[aria-labelledby="thread-h"] > li')
            const last = list[list.length - 1]
            if (list.length <= before || !last?.offsetWidth || !expected.every(s => last.innerText.includes(s))) return
            observer.disconnect()
            clearTimeout(timer)
            requestAnimationFrame(() => requestAnimationFrame(() => resolve(Math.round(performance.now() - start))))
          })
          const timer = setTimeout(() => { observer.disconnect(); resolve(null) }, 45000)
          observer.observe(document.body, { childList: true, subtree: true, characterData: true })
        }, { once: true })
      })
    }, { before: await rows.count(), expected })
    const response = page.waitForResponse(r => new URL(r.url()).pathname === endpoint && r.request().method() === 'POST', { timeout: 45000 })
    earliest = performance.now() + 60_000 / answersPerMinute + 100
    await box.press('Enter')
    const received = await response
    if (received.status() === 429) throw new Error('Planner rate limit reached. Let the request window clear and check --answers-per-minute before rerunning.')
    assert.equal(received.status(), 200)
    const body = await received.json() as Reply
    assert.equal(body.answer, kind)
    const ms = await page.evaluate(() => (window as TimingWindow).resultTime)
    assert.ok(typeof ms === 'number' && ms > 0, 'The expected answer did not appear before the timeout.')
    return { ms, body }
  }

  await page.goto(base.origin)
  await box.waitFor()
  const samples: Sample[] = []
  const seen = new Set<string>()
  for (let run = 0; run <= n; run++) {
    if (run) {
      await page.getByRole('button', { name: 'New chat', exact: true }).click()
      await thread.waitFor({ state: 'hidden' })
    }
    const people = String(15 + run) + ' people'
    const direct = await turn('Book a meeting room for ' + people + ' on Friday at 9am', ['For Friday, check'], 'reply')
    const question = await turn('Can you do that every week?', reference
      ? ['booking system', 'recurring reservation'] : ['booking system', people, 'every week', 'Friday', '9am'], 'reply')
    const recurring = await turn('Actually, every Monday', reference
      ? ['Which booking system'] : ['Which booking system', people, 'Monday', '9am'], 'draft_started')
    assert.ok(recurring.body.answer === 'draft_started')
    const id = recurring.body.drafted_id
    assert.ok(id && !seen.has(id))
    seen.add(id)
    const system: MeasuredTurn = reference
      ? await turn('Outlook', ['read Outlook'], 'cant')
      : await turn('Outlook', ['Outlook', 'Nothing was booked', people, 'Monday', '9am'], 'question')
    if (!reference) {
      assert.ok(system.body.answer === 'question')
      assert.deepEqual(system.body.draft_focus, { drafted_id: id, revision: 1 })
    }
    assert.equal(posts, 4 * (run + 1))
    assert.equal(errors, 0)
    if (run) samples.push({
      direct: direct.ms, question: question.ms, recurring: recurring.ms,
      system: system.ms, systemAnswer: system.body.answer,
    })
  }

  const stats: Record<string, { medianMs: number, p95Ms: number, maxMs: number }> = {}
  for (const name of ['direct', 'question', 'recurring', 'system'] as const) {
    const sorted = samples.map(sample => sample[name]).sort((a, b) => a - b)
    function at(index: number) {
      const value = sorted[index]
      assert.ok(value !== undefined)
      return value
    }
    stats[name] = {
      medianMs: (at(Math.floor((n - 1) / 2)) + at(Math.floor(n / 2))) / 2,
      p95Ms: at(Math.ceil(n * 0.95) - 1), maxMs: at(n - 1),
    }
  }
  console.log(JSON.stringify({
    method: 'Enter to the second animation frame after the expected answer appears. Chrome 1440 × 900, Singapore time. One warmup excluded.',
    build: reference ? 'reference-57771d63' : 'current', answersPerMinute,
    correctSystemReplies: samples.filter(s => s.systemAnswer === 'question').length,
    count: n, errors, posts, stats, samples,
  }, null, 2))
} finally {
  await browser.close()
}
