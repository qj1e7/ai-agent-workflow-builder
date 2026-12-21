import { readFileSync } from 'node:fs'
import type { Page, Route } from '@playwright/test'
import { expect, test } from '../support/test'
import { homeOf, mockApi } from './support/mockApi'

const fixture = (name: string): unknown => JSON.parse(readFileSync(new URL(`../../../contracts/fixtures/${name}.json`, import.meta.url), 'utf8'))

const TASK = 'TEST - please ignore. Schedule my Jira report for KAN'
const ANSWER = 'Friday at 9 am'
const ASKED = 'Which day should it run, and at what time?'
const CLARIFY = { trace_id: null, answer: 'reply', form: 'clarify', text: ASKED, choices: [], offer: null, looked_at: [], about: [], software: null, offered: [], parts: [] }
const TOO_SLOW = fixture('planner/answer.offline.too_slow')
const CARD = fixture('planner/answer.setup_card')
const OUTCOME_UNKNOWN = 'No answer came back, so this may have gone through. Send it again to check. It won’t make a second draft.'

const box = (page: Page) => page.getByLabel('Ask, or describe a task')
const thread = (page: Page) => page.getByRole('list', { name: 'Conversation with the Planner' })

interface Sent {
  readonly body: { readonly text?: string; readonly chat?: string; readonly previous?: { readonly request: string; readonly answer: string | null; readonly kind: string | null } | null }
  readonly key: string | null
}

/** A scripted answer: a reply's JSON, or `lost`. */
type Step = { readonly lost: true } | { readonly json: unknown }
const LOST: Step = { lost: true }
const reply = (json: unknown): Step => ({ json })

/**
 * Answers the Planner's route from a script, one step for each request in order: a reply, or LOST, which drops the connection
 * the way a proxy or a network fault does, so no answer comes back. Records each request's body and Idempotency-Key.
 */
async function scriptPlanner(page: Page, steps: readonly Step[]): Promise<Sent[]> {
  const sent: Sent[] = []
  await page.route('**/api/v1/planner/answer', async (route: Route) => {
    const request = route.request()
    sent.push({ body: request.postDataJSON() as Sent['body'], key: await request.headerValue('Idempotency-Key') })
    const step = steps[sent.length - 1]
    if (step === undefined) throw new Error(`no answer scripted for request ${String(sent.length)}`)
    if ('lost' in step) await route.abort('connectionreset')
    else await route.fulfill({ json: step.json })
  })
  return sent
}

async function open(page: Page): Promise<void> {
  await page.addInitScript(() => window.localStorage.setItem('portal.dev-user', 'alice'))
  await mockApi(page, { '/me': { ...(fixture('settings/me.approval_off') as object), approval_off: null }, '/home': homeOf('alice') })
}

async function ask(page: Page, text: string): Promise<void> {
  await box(page).fill(text)
  await box(page).press('Enter')
}

test('C10: Try again after a timeout sends the answer with the task and question before it, in the same chat, once per press', async ({ page }) => {
  await open(page)
  const sent = await scriptPlanner(page, [reply(CLARIFY), reply(TOO_SLOW), reply(TOO_SLOW), reply(CARD), reply(CLARIFY)])
  await page.goto('/')

  await ask(page, TASK)
  await expect(thread(page)).toContainText(ASKED)
  await ask(page, ANSWER)
  await expect(thread(page)).toContainText('The Planner took too long to read your task.')
  await expect(thread(page).getByText('Software watchlist'), 'no unrelated starter after a Jira task times out').toHaveCount(0)

  await thread(page).getByRole('button', { name: 'Try again', exact: true }).last().click()
  await expect(thread(page)).toContainText('The Planner took too long again.')
  await thread(page).getByRole('button', { name: 'Try again', exact: true }).last().click()
  await expect(thread(page).getByRole('heading', { name: 'Weekly summary of closed tickets' })).toBeVisible()

  expect(sent, 'one request for each message and each press of Try again').toHaveLength(4)
  const [first, answer, retry, again] = sent.map((s) => s.body)
  expect(first?.text).toBe(TASK)
  expect(first?.previous ?? null).toBeNull()
  const follows = { text: ANSWER, chat: first?.chat, previous: expect.objectContaining({ request: TASK, answer: ASKED, kind: 'reply_clarify' }) }
  expect(answer).toMatchObject(follows)
  expect(retry, 'Try again keeps the task and the question it answers').toMatchObject(follows)
  expect(again, 'and so does a second Try again after a second timeout').toMatchObject(follows)

  await page.getByRole('button', { name: 'New chat' }).click()
  await ask(page, 'List open bugs in KAN')
  await expect.poll(() => sent.length).toBe(5)
  const fresh = sent[4]?.body
  expect(fresh?.previous ?? null, 'New chat starts with nothing before it').toBeNull()
  expect(fresh?.chat).not.toBe(first?.chat)
})

test('C11: after lost answers, sending the same words again says the outcome is unknown and names the same turn each time', async ({ page }) => {
  await open(page)
  const sent = await scriptPlanner(page, [LOST, LOST, reply(CARD), reply(CLARIFY)])
  await page.goto('/')

  await ask(page, TASK)
  await expect(page.getByText(OUTCOME_UNKNOWN)).toBeVisible()
  await expect(box(page), 'their words are back in the box').toHaveValue(TASK)
  await box(page).press('Enter')
  // The second loss shows the same words as the first, so wait for its request and for the words to come back before sending again.
  await expect.poll(() => sent.length).toBe(2)
  await expect(page.getByText(OUTCOME_UNKNOWN)).toBeVisible()
  await expect(box(page)).toHaveValue(TASK)
  await box(page).press('Enter')
  await expect(thread(page).getByRole('heading', { name: 'Weekly summary of closed tickets' })).toBeVisible()

  expect(sent).toHaveLength(3)
  const [key] = sent.map((s) => s.key)
  expect(key, 'every turn names an Idempotency-Key').toBeTruthy()
  expect(sent.map((s) => s.key), 'the platform can match each retry to the one turn').toEqual([key, key, key])
  expect(new Set(sent.map((s) => s.body.chat)).size).toBe(1)

  await ask(page, 'List open bugs in KAN')
  await expect.poll(() => sent.length).toBe(4)
  expect(sent[3]?.key, 'a new turn gets its own key').not.toBe(key)
})

test('C12: New chat holds the composer until unfinished cards are saved', async ({ page }) => {
  await open(page)
  const unfinished = { ...(CARD as object), similar: null }
  const sent = await scriptPlanner(page, [reply(unfinished), reply(CLARIFY)])
  let release = (): void => undefined
  const saving = new Promise<void>((resolve) => { release = resolve })
  await page.route('**/api/v1/drafts/*', async (route) => {
    await saving
    await route.fulfill({ json: {} })
  })
  await page.goto('/')
  await ask(page, TASK)
  await expect(thread(page).getByRole('heading', { name: 'Weekly summary of closed tickets' })).toBeVisible()
  await page.getByRole('button', { name: 'New chat', exact: true }).click()
  try {
    await expect(page.getByRole('button', { name: 'Saving drafts…' })).toBeDisabled()
    await expect(box(page)).not.toBeEditable()
    await box(page).press('Enter')
    expect(sent).toHaveLength(1)
  } finally {
    release()
  }

  await expect(box(page)).toBeEditable()
  await ask(page, 'List open bugs in KAN')
  await expect(thread(page)).toContainText(ASKED)
  expect(sent).toHaveLength(2)
  expect(sent[1]?.body.chat).not.toBe(sent[0]?.body.chat)
  expect(sent[1]?.body.previous ?? null).toBeNull()
})

test('C03: a second correction follows the whole request the Planner composed from the first, not the words typed', async ({ page }) => {
  const task = 'Every day at 8am, list the open bugs in KAN in one new ticket in KAN.'
  const fridays = 'Fridays at 9 am Singapore time, list the open bugs in KAN in one new ticket in KAN.'
  await open(page)
  const sent = await scriptPlanner(page, [reply(CARD), reply({ ...(CARD as object), request: fridays }), reply(CARD)])
  await page.goto('/')

  await ask(page, task)
  await expect(thread(page).getByRole('heading', { name: 'Weekly summary of closed tickets' })).toHaveCount(1)
  await ask(page, 'Actually, Fridays at 9 am Singapore time.')
  await expect(thread(page).getByRole('heading', { name: 'Weekly summary of closed tickets' })).toHaveCount(2)
  await ask(page, 'No, Mondays. Keep everything else.')
  await expect.poll(() => sent.length).toBe(3)

  expect(sent[1]?.body.previous?.request, 'the first correction follows the task').toBe(task)
  expect(sent[2]?.body.previous?.request, 'the second follows the request composed from both').toBe(fridays)
})
