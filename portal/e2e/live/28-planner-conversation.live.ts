import { readFileSync } from 'node:fs'
import type { Page } from '@playwright/test'
import { expect, test } from '../support/test'
import { homeOf, mockApi } from './support/mockApi'

const fixture = (name: string): unknown => JSON.parse(readFileSync(new URL(`../../../contracts/fixtures/${name}.json`, import.meta.url), 'utf8'))

const TASK = 'TEST - please ignore. Every Friday summarise closed issues in a new ticket in MOCK.'
const PLAN = fixture('planner/answer.setup_card') as { rows: { kind: string; text: string }[]; name: string }
const DRAFT = fixture('builder/drafted.ready') as { drafted_id: string; revision: number; settings: { kind: string; value: string }[] }
const question = 'Who would approve this?'
const explanation = 'An Approver who didn’t make the workflow.'
const aside = { trace_id: null, answer: 'reply', form: 'answer', context: 'plan', text: explanation, choices: [], offer: null, looked_at: [], about: [], software: null, offered: [], parts: [] }

const box = (page: Page) => page.getByLabel('Ask, or describe a task')
const thread = (page: Page) => page.getByRole('list', { name: 'Conversation with the Planner' })

async function open(page: Page): Promise<void> {
  await page.addInitScript(() => window.localStorage.setItem('portal.dev-user', 'alice'))
  await mockApi(page, { '/me': { ...(fixture('settings/me.approval_off') as object), approval_off: null }, '/home': homeOf('alice') })
}

async function ask(page: Page, text: string): Promise<void> {
  await box(page).fill(text)
  await box(page).press('Enter')
}

test('a question keeps the card open and only the corrected plan is saved when the chat ends', async ({ page }) => {
  await open(page)
  const original = { ...PLAN, similar: null, constraints: [{ text: 'Never post to Teams', note: null }] }
  const request = TASK.replace('Friday', 'Monday')
  const monday = { ...original, request, rows: original.rows.map(row => row.kind === 'schedule' ? { ...row, text: 'Every Monday' } : row) }
  const answers = [original, aside, monday]
  let release = (): void => undefined
  const thinking = new Promise<void>(resolve => { release = resolve })
  await page.route('**/api/v1/planner/answer', async route => {
    const json = answers.shift()
    if (!json) throw new Error('Unexpected Planner request')
    if (json === aside) await thinking
    await route.fulfill({ json })
  })
  const saved: unknown[] = []
  await page.route('**/api/v1/drafts/*', async route => {
    saved.push(route.request().postDataJSON())
    await route.fulfill({ json: {} })
  })
  await page.goto('/')
  await ask(page, TASK)
  const cards = thread(page).getByRole('heading', { name: PLAN.name })
  await expect(cards).toHaveCount(1)
  await ask(page, question)
  try {
    await expect(thread(page).locator('li[inert]')).toContainText(PLAN.name)
    expect(saved).toHaveLength(0)
  } finally {
    release()
  }
  await expect(thread(page)).toContainText(explanation)
  await expect(thread(page).locator('li[inert]')).toHaveCount(0)
  await expect(thread(page).getByText('Never post to Teams')).toHaveCount(1)
  await ask(page, 'Actually, Mondays.')
  await expect(thread(page)).toContainText('The updated plan is below.')
  await expect(cards).toHaveCount(1)
  await expect(thread(page)).toContainText('Every Monday')
  await expect(thread(page).getByText('Never post to Teams')).toHaveCount(1)
  expect(saved).toHaveLength(0)
  await page.getByRole('button', { name: 'New chat', exact: true }).click()
  await expect(cards).toHaveCount(0)
  expect(saved).toHaveLength(1)
  expect(saved[0]).toMatchObject({ content: { form: { text: request, constraints: original.constraints } } })
})

test('a saved draft answers questions before a time change targets its precise revision', async ({ page }) => {
  await open(page)
  const id = DRAFT.drafted_id
  const draft_focus = { drafted_id: id, revision: DRAFT.revision }
  const sent: { chat: string; drafted_id?: string }[] = []
  const changes: unknown[] = []
  let current = DRAFT
  await page.route('**/api/v1/drafted-workflows/' + id, route => route.fulfill({ json: current }))
  await page.route('**/api/v1/planner/answer', async route => {
    sent.push(route.request().postDataJSON() as typeof sent[number])
    const json = sent.length === 1
      ? { trace_id: null, answer: 'draft_started', drafted_id: id, refused: null, parts: [], draft_focus }
      : { trace_id: null, answer: 'question', text: explanation, looked_at: ['workflows'], about_software: [], parts: [], draft_focus }
    await route.fulfill({ json })
  })
  await page.route('**/api/v1/drafted-workflows/' + id + '/changes', async route => {
    changes.push(route.request().postDataJSON())
    current = { ...DRAFT, revision: DRAFT.revision + 1, settings: DRAFT.settings.map(row => row.kind === 'run_time' ? { ...row, value: 'every Monday at 10:00' } : row) }
    await route.fulfill({ status: 202, json: current })
  })
  await page.goto('/')
  await ask(page, TASK)
  await expect(page).toHaveURL(new RegExp('[?&]drafted=' + id))
  await ask(page, question)
  await expect(thread(page)).toContainText(explanation)
  expect(sent[1]).toMatchObject({ drafted_id: id, chat: sent[0]?.chat })
  expect(changes).toHaveLength(0)
  const words = 'Make it 10 am instead.'
  await ask(page, words)
  await expect(thread(page)).toContainText('is now set for every Monday at 10:00 in the draft')
  expect(changes).toEqual([{ words, revision: DRAFT.revision, from_chat: sent[0]?.chat }])
  expect(sent).toHaveLength(2)
})

test('the message limit explains the wait and keeps the original words ready to send', async ({ page }) => {
  await open(page)
  const sent: string[] = []
  await page.route('**/api/v1/planner/answer', async route => {
    sent.push((route.request().postDataJSON() as { text: string }).text)
    if (sent.length === 1) await route.fulfill({ status: 429, json: { detail: 'Too many messages' } })
    else await route.fulfill({ json: aside })
  })
  await page.goto('/')
  await ask(page, question)
  await expect(page.getByText(/Wait a minute, then try again/)).toBeVisible()
  await expect(box(page)).toHaveValue(question)
  await box(page).press('Enter')
  await expect(thread(page)).toContainText(explanation)
  expect(sent).toEqual([question, question])
})
