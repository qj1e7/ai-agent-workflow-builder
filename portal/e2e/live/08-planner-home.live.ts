import { randomUUID } from 'node:crypto'
import path from 'node:path'
import type { Locator, Page } from '@playwright/test'
import { expectAccessible } from '../support/axe'
import { tabTo, walkTabs, withoutVisibleFocus } from '../support/keyboard'
import { assertClean, watchPage } from '../support/test'
import { connectMockModel } from './support/settings'
import { SettingsApi } from './support/settings'
import { REDIS, type Backend } from './support/stack'
import { expect, test } from './support/test'
import { actAs, backToMe, devContext, draftPane, draftTab, examplesList, openFold, OUT, pickExample, showEvery, shot } from './support/ui'
import { askAndWait, editCard, newestAnswer, rereadOf, scheduledWorkflow, shown, tag, versionsOf } from './support/edit'

/** The sketch's question, Alice's Home heading; her greeting is the line above it. */
const ALICE_HEADING = 'What can I help you with today?'
const OFFLINE = 'I can’t read new requests until an AI model is connected'
/** A request the Planner answers with a set-up card. */
const SUMMARY = 'Find bug tickets in MOCK with no update for 10 days and create one follow-up ticket that lists them'
/** A task no block can do: the Planner sends it to the workflow drafter (ADR 0057), and the mock drafter drafts nothing that prints. */
const PRINT_WEEKLY = 'Every Friday, print the list of tickets we closed this week'
/** The close task the mock drafter offers in its place, on the line that starts with Instead. */
const PRINT_INSTEAD = 'Every Friday, list the tickets we closed this week in one Jira ticket'

const box = (page: Page) => page.getByLabel('Ask, or describe a task')
const thread = (page: Page) => page.getByRole('list', { name: 'Conversation with the Planner' })
const main = (page: Page) => page.getByRole('main')
/** The drafter's card when it couldn't draft the words (ADR 0057, decision 3). */
const notDrafted = (page: Page) => thread(page).getByRole('heading', { name: 'I couldn’t draft that', exact: true })
const settled = (page: Page) => page.waitForFunction(() => document.getAnimations().every((animation) => animation.effect?.getComputedTiming().iterations !== Infinity))

async function ask(page: Page, text: string): Promise<void> {
  await box(page).fill(text)
  await box(page).press('Enter')
}

async function modelOff(baseURL: string): Promise<void> {
  const settings = await SettingsApi.connect(baseURL)
  try {
    if ((await settings.model()).active !== null) await settings.send('alice', 'DELETE', '/api/v1/settings/model')
  } finally {
    await settings.dispose()
  }
}

/** Jira stops answering, so one item sits in Alice's Needs you. The returned function puts it right again. */
async function jiraDown(backend: Backend): Promise<() => Promise<void>> {
  const answering = (on: boolean) => backend.post('alice', '/api/v1/dev/practice-jira/answering', { answering: on })
  await answering(false)
  await backend.post('alice', '/api/v1/settings/connections/jira/check')
  return async () => {
    await answering(true)
    await backend.post('alice', '/api/v1/settings/connections/jira/check')
  }
}

/** The number every place shows for Needs you, read from the platform: each kind it counts, added up. */
async function platformNeeds(backend: Backend, user: string): Promise<number> {
  const home = await backend.get<{ approvals_total: number; stopped_total: number; declined_total: number; questions_for_me_total: number; confirmations: unknown[]; connections: unknown[]; addresses: unknown[]; replied: unknown[]; unanswered: unknown[] }>(user, '/api/v1/home')
  return home.approvals_total + home.stopped_total + home.declined_total + home.questions_for_me_total + home.confirmations.length + home.connections.length + home.addresses.length + home.replied.length + home.unanswered.length
}

/** Alice asks the team for something and bob replies, so the reply sits in her Needs you until she opens it. */
async function teamReplied(backend: Backend): Promise<void> {
  const made = await backend.post<{ request_id: string }>('alice', '/api/v1/team-requests', { kind: 'ask_the_team', about: { capability: 'email.send' }, note: `Please add email ${randomUUID().slice(0, 6)}` }, { 'Idempotency-Key': randomUUID() }, [201])
  await backend.post('bob', `/api/v1/team-requests/${made.request_id}/replies`, { text: 'Not on the plan yet, we will tell you.' }, undefined, [201])
}

/** A draft alice saved from a set-up card, which Resume reopens as that card. */
async function cardDraft(backend: Backend, label: string): Promise<string> {
  const id = randomUUID()
  const content = {
    name: `${label} ${id.slice(0, 6)}`,
    form: {
      step: 2,
      text: `Every Monday, list the tickets closed last week ${id.slice(0, 6)}`,
      name: '',
      rows: [
        { kind: 'schedule', text: 'Every Monday', state: 'understood', note: null },
        { kind: 'look_for', text: 'tickets closed last week in MOCK', state: 'understood', note: null },
        { kind: 'do', text: 'Create one ticket that lists them', state: 'understood', note: null },
        { kind: 'where', text: 'Jira project MOCK', state: 'understood', note: null },
      ],
      typed: {},
      when: { often: '', at: '' },
    },
    plan: null,
  }
  const saved = await backend.send('PUT', 'alice', `/api/v1/drafts/${id}`, { step: 2, content })
  expect(saved.status, `alice saves a draft: ${JSON.stringify(saved.body)}`).toBe(200)
  return id
}

const draftIds = async (backend: Backend): Promise<string[]> => (await backend.get<{ drafts: { draft_id: string }[] }>('alice', '/api/v1/drafts')).drafts.map((draft) => draft.draft_id)

/** Deletes the drafts a test's cards saved as newer answers replaced them, so alice's draft limit never stops a later test. */
async function forgetNewDrafts(backend: Backend, before: readonly string[]): Promise<void> {
  await new Promise((resolve) => setTimeout(resolve, 1_500))
  for (const id of await draftIds(backend)) if (!before.includes(id)) await backend.send('DELETE', 'alice', `/api/v1/drafts/${id}`)
}

/** Every draft saved from this page, with the person it was saved as. */
function draftSaves(page: Page): string[] {
  const saves: string[] = []
  page.on('request', (request) => {
    if (request.method() === 'PUT' && /\/api\/v1\/drafts\//.test(request.url())) saves.push(request.headers()['x-dev-user'] ?? 'unknown')
  })
  return saves
}

async function noSideways(page: Page): Promise<void> {
  const widths = await page.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.clientWidth])
  expect(widths[0], 'no sideways scroll').toBeLessThanOrEqual(widths[1] ?? 0)
}

/** The controls under 44 px tall (39 px in a window wider than 640 px). Send (40 px), the needs strip's Open and “N more” and Saved drafts' Discard (32 px) are drawn smaller on purpose, so they are left out by name. */
async function tooSmall(controls: Locator, sketchSized: readonly string[] = []): Promise<string[]> {
  const small: string[] = []
  // Direction B's buttons are 39 px high in a wide window, and 44 px under a finger: in a window 640 px wide or narrower (ADR 0081).
  const least = (controls.page().viewportSize()?.width ?? 1440) <= 640 ? 43.5 : 38.5
  for (const control of await controls.all()) {
    const size = await control.boundingBox()
    const name = (await control.innerText()).trim() || (await control.getAttribute('aria-label')) || '?'
    if (size && size.height < least && !sketchSized.includes(name)) small.push(`${name} (${Math.round(size.height)} px)`)
  }
  return small
}

/** The names of the controls the sketch draws under 44 px: Send, the strip's Open and “N more”, and each saved draft's Discard (I5, the sketch's small ghost button). */
async function sketchSized(page: Page): Promise<string[]> {
  const strip = await page.getByRole('region', { name: 'Needs you', exact: true }).locator('a, button').allInnerTexts()
  const saved = await page.getByRole('region', { name: 'Saved drafts', exact: true }).getByRole('button').allInnerTexts()
  return [...strip, ...saved, 'Send'].map((name) => name.trim())
}

test.describe('with no AI model', () => {
  test.beforeAll(async ({ baseURL }) => {
    await modelOff(String(baseURL))
  })

  test('alice’s Home says it can’t read new requests, offers Connect a model, and keeps the lists and Needs you, the model row first and counted (FIX-offline-count)', async ({ browser, backend }, info) => {
    await backend.waitingRun('alice')
    const repair = await jiraDown(backend)
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    const watch = watchPage(page)
    await page.goto('/')
    await expect(page.getByRole('heading', { level: 1 })).toHaveText(OFFLINE)
    await expect(box(page), 'there is no box to type in').toHaveCount(0)
    await expect(main(page).getByRole('link', { name: 'Connect a model' })).toHaveAttribute('href', '/settings?tab=model')
    await expect(main(page).getByRole('heading', { name: 'I can', exact: true })).toBeVisible()
    await expect(main(page).getByRole('button', { name: 'Ask the team for something new' }), 'Home offers no request for the team').toHaveCount(0)
    const needs = page.getByRole('list', { name: 'Needs you' })
    await expect(needs.locator('li[data-home-item]').first(), 'FIX-offline-count: the first row is the model').toHaveAttribute('data-home-item', 'connection:model')
    await expect(needs.locator('li[data-home-item="connection:model"]'), 'it points to the button above it').toHaveText(/No AI model connected\s*Connect one with the button above\./)
    await expect(needs.locator('li[data-home-item="connection:model"]').getByRole('link'), 'it offers no second Connect a model').toHaveCount(0)
    await expect(main(page).getByRole('link', { name: 'Connect a model' }), 'the hero has the only Connect a model').toHaveCount(1)
    const counted = await platformNeeds(backend, 'alice')
    expect(counted, 'the platform counts the model row with the rest').toBeGreaterThan(1)
    await expect(page.getByRole('heading', { name: /^Needs you/, level: 2 }), 'FIX-offline-count: the number is the platform’s count, the model row included').toHaveText(new RegExp(`^Needs you\\s*${String(counted)}$`))
    await settled(page)
    await expectAccessible(page, path.join(OUT, 'axe'), 'planner-home-offline')
    await shot(page, info, 'n10-08-offline')

    assertClean(watch)
    await repair()
    await context.close()
  })

  test('every control on the offline Home does what it says, with no dead button', async ({ browser }) => {
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    await page.goto('/')
    await expect(page.getByRole('heading', { level: 1 })).toHaveText(OFFLINE)
    const dead = await main(page).locator('button[aria-disabled="true"], button:disabled, a:not([href])').count()
    expect(dead, 'principle 9: no button is shown dead').toBe(0)
    await context.close()
  })
  test('ROLE-offline: bob’s Home says the Planner can’t answer and, as he is an Admin, that he can connect one, with no box, and keeps his request first', async ({ browser, backend }, info) => {
    await backend.waitingRun('alice')
    const context = await devContext(browser, 'bob')
    const page = await context.newPage()
    await page.goto('/')
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('I can’t answer questions until an AI model is connected')
    await expect(main(page)).toContainText(/You can connect one in Settings\. (\d+ changes? needs? your approval|\d+ things? needs? you)\./)
    await expect(page.getByRole('textbox'), 'no box while there is no model').toHaveCount(0)
    await expect(main(page).getByRole('link', { name: 'Connect a model' }), 'Bob is an Admin, so he gets Connect a model (ADR 0069)').toHaveCount(1)
    await expect(page.getByRole('list', { name: 'Needs you' }).getByRole('link', { name: 'Review and decide' }).first()).toBeVisible()
    await shot(page, info, 'r16-bob-offline')
    await context.close()
  })
})

test.describe('with the AI model on', () => {
  test.beforeAll(async ({ baseURL }) => {
    await connectMockModel(String(baseURL))
  })

  const card = (page: Page) => thread(page).locator('[data-card]')
  const left = (page: Page) => card(page).locator('[id$="-left"]')
  const setUp = (page: Page) => card(page).getByRole('button', { name: 'Set it up', exact: true })
  const deployToLive = (page: Page) => card(page).last().getByRole('button', { name: 'Send for approval', exact: true })
  const pillOf = (page: Page) => card(page).last().locator('[data-draft-pill]')

  /** Send for approval (the draft's one button, ADR 0066), then Bob's yes through the platform as his approval page sends it, so the card can say On. With approval on, the press only asks. */
  async function deployAndApprove(page: Page, backend: Backend, useCaseId: string): Promise<void> {
    const path = `/api/v1/use-cases/${useCaseId}/deploy`
    await deployToLive(page).click()
    await expect(card(page).last(), 'with approval on, Send for approval asks an Approver first').toContainText('Waiting for an Approver. You can’t approve your own draft.', { timeout: 30_000 })
    let link: string | null = null
    await expect.poll(async () => ((link = (await backend.get<{ approval_link: string | null }>('alice', path)).approval_link), link !== null), { message: 'the deploy approval has a page', timeout: 30_000 }).toBe(true)
    const approvalId = (link ?? '').split('/').at(-1) ?? ''
    const { digest } = await backend.get<{ digest: string }>('bob', `/api/v1/deploy-approvals/${approvalId}`)
    await backend.post('bob', `/api/v1/deploy-approvals/${approvalId}/decisions`, { verdict: 'approve', digest }, undefined, [201])
  }

  /** The card asks for what it lacks, and the plan may ask for the Jira project. Everything is filled from the keyboard, and a project the Planner already filled in is left as it is. */
  async function fillTheRest(page: Page, project: string): Promise<void> {
    const asked = card(page).last().getByRole('group', { name: 'Create 1 Jira ticket in which project?' })
    if (await asked.count()) {
      // One click answers it. The platform's projects are the buttons, and MOCK is the one on the local stack.
      await asked.getByRole('button', { name: project, exact: true }).click()
      return
    }
    const field = card(page).last().getByLabel(/^Jira project/)
    if ((await field.count()) && (await field.inputValue()) === '') {
      await field.focus()
      await page.keyboard.type(project)
    }
  }

  // 37 days appears in no other test, so the drafted agent's steps differ from every agent another test saved. The Planner then drafts a new one, whatever the library holds.
  test('inconsistency I6: a new agent is saved to the library only when Set up makes the workflow', async ({ browser, backend }, info) => {
    const owner = 'alice'
    const cards = async () => (await backend.get<{ cards: { name: string; owner: string }[] }>(owner, '/api/v1/agent-cards')).cards
    const context = await devContext(browser, owner)
    const page = await context.newPage()
    const watch = watchPage(page)
    await page.goto('/')
    await ask(page, 'Every Friday at 4pm, find bug tickets in MOCK with no update for 37 days')
    await expect(card(page)).toBeVisible()
    await card(page).getByRole('button', { name: /what it does|^Create/i }).first().click()
    await card(page).getByRole('group', { name: /^Change/ }).getByRole('textbox').fill('Raise one follow-up ticket that lists them')
    await page.keyboard.press('Enter')
    const before = await cards()
    await fillTheRest(page, 'MOCK')
    await expect(left(page)).toHaveText('', { timeout: 30_000 })
    expect((await cards()).length, 'nothing is saved to the library before Set up').toBe(before.length)
    await setUp(page).click()
    await expect(card(page)).toContainText('is saved under What it can do', { timeout: 30_000 })
    expect((await cards()).length, 'the new agent is in the library once Set up made the workflow').toBe(before.length + 1)
    await shot(page, info, 'n11-i6')
    assertClean(watch)
    await context.close()
  })

  // ADR 0057: a task the Planner's rules can't lay out goes to the workflow drafter, which says when it can't draft it. The mock
  // drafter drafts nothing that prints (e2e/mock_model), as no block can.
  test('scenario D: asking to print a weekly list goes to the drafter, which says it couldn’t draft that and why, offers the Jira ticket it can draft instead, and Ask the team', async ({ browser }, info) => {
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    const watch = watchPage(page)
    await page.goto('/')
    await expect(box(page)).toBeVisible()
    await page.route('**/api/v1/planner/answer', async (route) => {
      await new Promise((resolve) => setTimeout(resolve, 800))
      await route.continue()
    })
    await ask(page, PRINT_WEEKLY)
    await expect(box(page), 'the box stays focused and read-only while the Planner answers, so one message goes at a time').toHaveAttribute('readonly', '')
    await expect(box(page)).toBeFocused()
    await expect(notDrafted(page), 'the drafter says it couldn’t draft it, never shows it as working').toBeVisible({ timeout: 60_000 })
    await expect(thread(page)).toContainText('No block can print on paper.')
    await expect(thread(page).getByRole('button', { name: `Try “${PRINT_INSTEAD}”` }), 'the close task it can draft is one press away').toBeVisible()
    await expect(box(page)).toBeEnabled()
    await expect(box(page)).toHaveAttribute('placeholder', 'Ask, or describe a task')

    await thread(page).getByRole('button', { name: 'Ask the team' }).click()
    const cantCard = thread(page).locator('section').filter({ has: page.getByLabel('What should the team know?') })
    const [cardBox, fieldBox] = await Promise.all([cantCard.boundingBox(), page.getByLabel('What should the team know?').boundingBox()])
    expect(fieldBox?.width ?? 0, 'Ask the team opens across the card, not squeezed into the buttons’ corner').toBeGreaterThan((cardBox?.width ?? 0) - 60)
    await page.getByLabel('What should the team know?').fill('Please add printing so the Planner can print the Friday list')
    await page.getByRole('button', { name: /^Save (the request|and notify Teams)$/ }).click()
    await expect(thread(page)).toContainText('Saved as a request for the team.')
    await expect(thread(page)).not.toContainText('Sent')
    await shot(page, info, 'n10-08-cant')
    await thread(page).getByRole('link', { name: 'Open it under Following up' }).click()
    await expect(page).toHaveURL(/\/workflows\?request=/)
    await expect(main(page)).toContainText('Please add printing')
    assertClean(watch)
    await context.close()
  })

  for (const phone of [false, true]) {
    test(`scenario A, Ask in my words: a first-time Operator asks for the weekly follow-up, picks the time the card asks for, sets it up, sees it laid out, and deploys it to live with an Approver’s yes (${phone ? '390' : '1440'} px)`, async ({ browser, backend }, info) => {
      const before = (await backend.get<{ use_cases: { name: string }[] }>('alice', '/api/v1/use-cases')).use_cases.length
      const draftsBefore = (await backend.get<{ drafts: { draft_id: string }[] }>('alice', '/api/v1/drafts')).drafts.map((draft) => draft.draft_id)
      const context = await devContext(browser, 'alice', { phone })
      const page = await context.newPage()
      const watch = watchPage(page)
      await page.goto('/')
      await ask(page, SUMMARY)
      await expect(card(page), 'the Planner answers with a set-up card').toBeVisible()
      const parts = card(page).getByRole('list', { name: 'Each part of your request' })
      // ADR 0061: the card lays out an Ask an Approver step before the write, as its own row, which the Operator may remove before Deploy to live.
      // Polled: the Approval step row comes with the plan, a moment after the card.
      await expect.poll(() => parts.locator('[data-part]').evaluateAll((rows) => rows.map((row) => row.getAttribute('data-part')))).toEqual(['Watch', 'When', 'Then', 'approval-step-0'])
      await expect(parts.locator('[data-part="approval-step-0"]'), 'the step stands before the ticket, and says so').toContainText('It waits for an Approver on each run, before each ticket is made.')
      await expect(parts.locator('[data-part="Then"]'), 'what it writes needs approval, and says so').toContainText('Each ticket needs an Approver’s approval in the Portal, after a notice in Teams.')
      await expect(pillOf(page)).toHaveText('Draft')
      await expect(parts.locator('[data-mark="ask"]'), 'only the When part is open').toHaveCount(1)
      await expect(parts.locator('[data-part="When"]'), 'a time is never guessed: it asks how often, and the time beside it').toContainText('How often?')
      await expect(parts.locator('[data-part="When"]')).toContainText('At what time?')
      await expect(setUp(page), 'no dead Set it up while a question is open').toHaveCount(0)
      await expect(left(page)).toContainText(/Pick \d more to finish/)
      await shot(page, info, `n11-card-${phone ? '390' : '1440'}`)

      await card(page).getByRole('button', { name: 'Every week', exact: true }).click()
      await expect(parts.locator('[data-part="When"]')).toContainText('Which day?')
      await card(page).getByRole('button', { name: 'Friday', exact: true }).click()
      await expect(parts.locator('[data-part="When"]')).toContainText('At what time?')
      await card(page).getByRole('button', { name: '17:00', exact: true }).click()
      await expect(parts.locator('[data-part="When"]')).toContainText('Every Friday at 17:00, Singapore time')
      await expect(parts.locator('[data-part="When"]')).toHaveAttribute('data-mark', 'ok')
      await fillTheRest(page, 'MOCK')
      await expect(left(page), 'the footer recounts from the same list, and says nothing once nothing is left').toHaveText('', { timeout: 30_000 })
      await settled(page)
      await expectAccessible(page, path.join(OUT, 'axe'), `setup-card-${phone ? '390' : '1440'}`)

      await setUp(page).focus()
      await page.keyboard.press('Enter')
      await expect(pillOf(page), 'Set it up lays the workflow out and keeps it as a Draft, tested and turned on only by Deploy to live').toHaveText('Draft', { timeout: 30_000 })
      const made = async () => (await backend.get<{ use_cases: { use_case_id: string; name: string; state: string }[] }>('alice', '/api/v1/use-cases')).use_cases
      await expect.poll(async () => (await made()).length, { message: 'one workflow was set up' }).toBe(before + 1)
      expect((await made())[0]?.state, 'nothing is on before Deploy to live').toBe('draft')
      await expect(deployToLive(page), 'Send for approval is the one button').toBeVisible()
      // ADR 0066: once it is set up, the card is four rows, one line each. Approves says who approves going live and, with the step before the write, who approves each run.
      const rows = card(page).getByRole('list', { name: 'Each part of your request' })
      await expect.poll(() => rows.locator('[data-part]').evaluateAll((all) => all.map((row) => row.getAttribute('data-part'))), { message: 'the four rows' }).toEqual(['When', 'Watch', 'Then', 'Approves'])
      await expect(rows.locator('[data-part="Approves"]'), 'Approves names who approves going live, and each run').toContainText('An Approver, once, before it goes live. Then any Approver except you, on each run.')
      await expect(rows.locator('[data-part="Watch"]'), 'Watch is drawn as Does').toContainText('Does')
      await expect(rows.locator('[data-part="Then"]'), 'Then is drawn as Changes').toContainText('Changes')
      await expect(card(page), 'the step can be removed only from DG10').not.toContainText('Remove the step')
      await shot(page, info, `n11-ready-${phone ? '390' : '1440'}`)
      const newestId = (await made())[0]?.use_case_id ?? ''
      await deployAndApprove(page, backend, newestId)
      await expect(card(page), 'the test run passes, and it goes on').toContainText(/First run /, { timeout: 120_000 })
      await expect(card(page)).toContainText('Approved by Bob, and deployed to live.')
      await expect(pillOf(page)).toHaveText('Live')
      const draftsAfter = (await backend.get<{ drafts: { draft_id: string }[] }>('alice', '/api/v1/drafts')).drafts.map((one) => one.draft_id)
      expect(draftsAfter, 'Set it up leaves no draft of the card behind: the workflow holds it').toEqual(draftsBefore)
      expect((await backend.get<{ deploy: { state: string } | null }>('alice', `/api/v1/use-cases/${newestId}/deploy`)).deploy?.state, 'the deploy ended on').toBe('on')
      expect((await made())[0]?.state, 'On only once the platform says it is on').toBe('on')
      await shot(page, info, `n11-on-${phone ? '390' : '1440'}`)
      assertClean(watch)
      await context.close()
    })
  }

  test('Only when I run it: no time is asked, Deploy to live tests it and turns it on with no schedule, and its page says it runs only when you press Run now', async ({ browser, backend }, info) => {
    const workflows = async () => (await backend.get<{ use_cases: { use_case_id: string; state: string; schedule: unknown; next_run_at: string | null }[] }>('alice', '/api/v1/use-cases')).use_cases
    const before = new Set((await workflows()).map((one) => one.use_case_id))
    const made = async () => (await workflows()).filter((one) => !before.has(one.use_case_id))
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    const watch = watchPage(page)
    await page.goto('/')
    await ask(page, SUMMARY)
    const when = card(page).getByRole('list', { name: 'Each part of your request' }).locator('[data-part="When"]')
    await expect(when).toContainText('How often?')
    await card(page).getByRole('button', { name: 'Only when I run it', exact: true }).click()
    await expect(when).toHaveAttribute('data-mark', 'ok')
    await expect(when).toContainText('Only when I run it')
    await expect(when, 'no time is asked, and no time zone is said').not.toContainText(/at what time|Singapore/)
    await fillTheRest(page, 'MOCK')
    await expect(left(page)).toHaveText('', { timeout: 30_000 })
    await setUp(page).click()
    await expect(deployToLive(page)).toBeVisible({ timeout: 30_000 })
    await expect.poll(async () => (await made()).length, { message: 'one workflow was set up' }).toBe(1)
    await deployAndApprove(page, backend, (await made())[0]?.use_case_id ?? '')
    await expect(card(page), 'the test run passes, and it goes on').toContainText('Runs only when you press Run now.', { timeout: 120_000 })
    const [workflow] = await made()
    expect([workflow?.state, workflow?.schedule, workflow?.next_run_at]).toEqual(['on', null, null])
    await page.goto(`/workflows/${workflow?.use_case_id ?? ''}`)
    await expect(main(page)).toContainText('Runs only when you press Run now.')
    await expect(page.getByRole('main').getByRole('button', { name: 'Run now', exact: true }), 'Run now is the page’s main button, beside Change').toBeVisible()
    await shot(page, info, 'only-when-i-run-it')
    assertClean(watch)
    await context.close()
  })

  // ADR 0066: a draft has one button and no Test run. Send for approval tries it on practice copies first. This stack has none, so the line says
  // nothing was tried. platform-api's tests and vitest cover a try where there are practice copies.
  test('a draft’s own page: no Pause and no Test run, then Send for approval, which checks it first and writes nothing, an Approver’s yes and On only once the platform says so', async ({ browser, backend }) => {
    const name = `Draft page ${randomUUID().slice(0, 6)}`
    const made = await backend.post<{ use_case_id: string }>('alice', '/api/v1/agent-use-cases', { name, instruction: 'Check LangGraph for a new release and raise a ticket in MOCK.', agents: [{ card_id: 'crd_version_checker', values: { 'GitHub repository': 'langchain-ai/langgraph', 'Jira project': 'MOCK' } }], schedule: { day: 'monday', at: '09:00' } }, undefined, [201])
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    const watch = watchPage(page)
    await page.goto(`/workflows/${made.use_case_id}`)
    await expect(main(page).locator('div[class*="stateLine"] span[data-life]'), 'the pill says it is a draft').toHaveText('Draft')
    await expect(main(page).getByRole('button', { name: 'Pause' }), 'pausing a draft would change nothing').toHaveCount(0)
    await expect(main(page).getByRole('button', { name: 'Turn it on' }), 'Turn it on is refused for a draft, so it is never offered').toHaveCount(0)
    await expect(main(page).getByRole('button', { name: 'Test run', exact: true }), 'a draft has no Test run (ADR 0066)').toHaveCount(0)
    await expect(main(page).getByRole('button', { name: 'Send for approval', exact: true }), 'Send for approval is how a draft goes live').toBeVisible()
    await main(page).getByRole('button', { name: 'Send for approval', exact: true }).click()
    await expect(main(page), 'with approval on, it waits for an Approver').toContainText('Waiting for an Approver. You can’t approve your own draft.', { timeout: 30_000 })
    await expect(main(page).getByRole('button', { name: 'Send for approval' }), 'the reason stands in place of the button').toHaveCount(0)
    // Walk, 12 Dec 2026: while it waits, its pill says so in the words its card uses, here and on Workflows (principle 7).
    await expect(main(page).locator('div[class*="stateLine"] span[data-life]'), 'the page pill says it waits').toHaveText('Waiting for approval')
    await page.goto('/workflows')
    await expect(main(page).locator('li[data-workflow-id]').filter({ hasText: name }).locator('span[data-life]'), 'Workflows says the same').toHaveText('Waiting for approval')
    const { approval_link: link } = await backend.get<{ approval_link: string | null }>('alice', `/api/v1/use-cases/${made.use_case_id}/deploy`)
    const approvalId = (link ?? '').split('/').at(-1) ?? ''
    const { digest } = await backend.get<{ digest: string }>('bob', `/api/v1/deploy-approvals/${approvalId}`)
    await backend.post('bob', `/api/v1/deploy-approvals/${approvalId}/decisions`, { verdict: 'approve', digest }, undefined, [201])
    await expect.poll(async () => (await backend.get<{ state: string }>('alice', `/api/v1/use-cases/${made.use_case_id}`)).state, { message: 'On only once the platform says so', timeout: 90_000 }).toBe('on')
    const { last_run: tested } = await backend.get<{ last_run: { test: boolean; outcome: string | null } | null }>('alice', `/api/v1/use-cases/${made.use_case_id}`)
    expect([tested?.test, tested?.outcome], 'the deploy’s own test run went first and wrote nothing').toEqual([true, expect.stringMatching(/^(test_passed|nothing_to_write)$/)])
    assertClean(watch)
    await context.close()
  })

  test('scenario E: the person changes the guessed project and the schedule without starting again, a change is checked, and the footer recounts', async ({ browser, backend }, info) => {
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    const watch = watchPage(page)
    await page.goto('/')
    await ask(page, SUMMARY)
    await expect(card(page)).toBeVisible()
    const asked = page.waitForRequest((request) => request.url().endsWith('/api/v1/planner/check-part') && request.method() === 'POST')
    const chip = card(page).getByRole('button', { name: /^Bug tickets in MOCK, with no update for 10 days/ })
    await chip.focus()
    await page.keyboard.press('Enter')
    const editor = card(page).getByRole('group', { name: 'Change Watch' })
    await expect(editor).toBeVisible()
    await editor.getByRole('textbox').fill('bug tickets in OPS, with no update for 10 days')
    await page.keyboard.press('Enter')
    expect((await asked).postDataJSON(), 'a changed part is checked by the Planner').toMatchObject({ kind: 'look_for', text: 'bug tickets in OPS, with no update for 10 days' })
    await expect(card(page).getByRole('button', { name: /^Bug tickets in OPS, with no update for 10 days/ }), 'focus and the sentence follow the change').toBeFocused()
    await expect(card(page)).toContainText('Bug tickets in OPS, with no update for 10 days')

    await card(page).getByRole('button', { name: 'Every weekday', exact: true }).click()
    await card(page).getByRole('button', { name: 'Another time', exact: true }).click()
    await card(page).getByLabel('Time, Singapore').fill('15:00')
    await expect(card(page), 'the When part follows the schedule').toContainText('Every weekday at 15:00, Singapore time')
    await expect(left(page)).not.toContainText('when it runs')
    await page.keyboard.press('Escape')

    const drafts = async () => (await backend.get<{ drafts: { draft_id: string; content: { name?: string; form?: { rows: { text: string }[] } } }[] }>('alice', '/api/v1/drafts')).drafts
    await expect.poll(async () => (await drafts()).some((draft) => draft.content.form?.rows.some((row) => row.text === 'bug tickets in OPS, with no update for 10 days')), { message: 'every change is saved as a draft', timeout: 15_000 }).toBe(true)
    await expect(page, 'the draft’s id sits in the address').toHaveURL(/\/\?draft=/)
    const id = new URL(page.url()).searchParams.get('draft') ?? ''

    await page.goto('/workflows')
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Workflows')
    await expect(page.locator(`li[data-draft="${id}"]`), 'I5: a card that is not set up stays in the Home chat, never a row on Workflows').toHaveCount(0)
    await page.goto(`/?draft=${id}`)
    await expect(card(page)).toContainText('Bug tickets in OPS, with no update for 10 days')
    await expect(card(page)).toContainText('Every weekday')
    await shot(page, info, 'n11-resumed')
    await card(page).getByRole('button', { name: 'Never mind' }).click()
    const sure = page.getByRole('alertdialog')
    await expect(sure, 'Never mind on a resumed draft asks first').toBeVisible()
    await sure.getByRole('button', { name: 'Keep the draft' }).click()
    await expect(card(page)).toBeVisible()
    expect((await drafts()).some((draft) => draft.draft_id === id), 'keeping the draft leaves it saved').toBe(true)
    await card(page).getByRole('button', { name: 'Never mind' }).click()
    await page.getByRole('alertdialog').getByRole('button', { name: 'Yes, discard it' }).click()
    await expect(pillOf(page), 'Never mind drops it').toHaveText('Dropped')
    await expect(card(page)).toContainText('Nothing was set up.')
    await expect.poll(async () => (await drafts()).some((draft) => draft.draft_id === id), { timeout: 15_000 }).toBe(false)
    await thread(page).getByRole('button', { name: 'Undo' }).click()
    await expect(card(page), 'Undo puts the draft and its card back').toBeVisible()
    await expect.poll(async () => (await drafts()).some((draft) => draft.draft_id === id), { timeout: 15_000 }).toBe(true)
    await card(page).getByRole('button', { name: 'Never mind' }).click()
    await page.getByRole('alertdialog').getByRole('button', { name: 'Yes, discard it' }).click()
    await expect.poll(async () => (await drafts()).some((draft) => draft.draft_id === id), { timeout: 15_000 }).toBe(false)
    assertClean(watch)
    await context.close()
  })

  /** A follow-up the mock model reads whole, so the parts around it are what each test is about. */
  const STALE = 'find bug tickets in MOCK with no update for 10 days and create one ticket that lists them'
  const newestCard = (page: Page) => card(page).last()
  const partsOf = (page: Page) => newestCard(page).getByRole('list', { name: 'Each part of your request' })
  const whenPart = (page: Page) => partsOf(page).locator('[data-part="When"]')
  const crosses = (page: Page) => partsOf(page).locator('[data-mark="no"]')
  const partCan = (page: Page) => newestCard(page).getByRole('button', { name: 'Set it up', exact: true })

  /** The workflow Set up just made: alice's newest. */
  async function leftOutOf(backend: Backend): Promise<{ use_case_id: string; left_out: string[]; schedule: { day: string; at: string } | null }> {
    const newest = (await backend.get<{ use_cases: { use_case_id: string }[] }>('alice', '/api/v1/use-cases')).use_cases[0]
    return backend.get('alice', `/api/v1/use-cases/${newest?.use_case_id ?? ''}`)
  }

  test('ANS-cross and ANS-left-out: the drafted card and the workflow it deploys both say to check a clause the Planner didn’t follow', async ({ browser, backend }, info) => {
    test.slow()
    const context = await devContext(browser, 'alice', { reducedMotion: true })
    const page = await context.newPage()
    const watch = watchPage(page)
    await page.goto('/')
    // ADR 0057: a clause the rules can't read sends the task to the drafter. Its cross gives way to one line once the draft is done.
    const answer = await askAndWait(page, `Every Friday at 5pm, ${STALE}. Colour them by team.`)
    await expect(thread(page).getByRole('heading', { name: 'What I can’t do yet' }), 'a clause it didn’t follow is no can’t').toHaveCount(0)
    const drafted = answer.locator('section', { has: page.locator('[data-draft-pill]') })
    await expect(drafted.locator('[data-draft-pill]'), 'the drafter works, then it is a Draft').toHaveText('Draft', { timeout: 90_000 })
    const check = 'The Planner wasn’t sure about “Colour them by team”. Check that the steps cover it.'
    await expect(answer, 'the part is named above the card once it is drafted').toContainText(check)
    await expect(answer.getByRole('list', { name: 'Each part of your request' }), 'with no cross left').toHaveCount(0)
    await shot(page, info, 'r5-cross')
    // The draft's pane holds what the chat's card leaves out, and asks what the draft still needs: here only who approves its write.
    const pane = await draftPane(page)
    await draftTab(pane, 'Overview')
    await expect(pane, 'the time in her words is the draft’s, shown in its pane').toContainText('Every Friday at 17:00')
    const who = 'Who approves “Make the ticket” on each run?'
    await expect(pane.getByText(who)).toBeVisible({ timeout: 30_000 })
    await pane.getByRole('button', { name: 'Any Approver on the team', exact: true }).click()
    await expect(pane.getByText(who)).toHaveCount(0, { timeout: 30_000 })
    const pressed = page.waitForResponse((response) => response.request().method() === 'POST' && /\/api\/v1\/drafted-workflows\/[^/]+\/deploy$/.test(new URL(response.url()).pathname))
    await pane.getByRole('button', { name: 'Send for approval', exact: true }).click()
    const sent = (await (await pressed).json()) as { drafted_id: string; approval: { approval_id: string } | null }
    expect(sent.approval, 'with approval on, Send for approval asks an Approver first').not.toBeNull()
    const approvalId = sent.approval?.approval_id ?? ''
    const { digest } = await backend.get<{ digest: string }>('bob', `/api/v1/deploy-approvals/${approvalId}`)
    await backend.post('bob', `/api/v1/deploy-approvals/${approvalId}/decisions`, { verdict: 'approve', digest }, undefined, [201])
    await expect(answer.locator('[data-draft-pill]').last(), 'the test run passed, so it is live').toHaveText('Live', { timeout: 120_000 })
    const useCaseId = (await backend.get<{ deploy: { use_case_id: string | null } | null }>('alice', `/api/v1/drafted-workflows/${sent.drafted_id}`)).deploy?.use_case_id ?? ''
    const made = await backend.get<{ left_out: string[] }>('alice', `/api/v1/use-cases/${useCaseId}`)
    expect(made.left_out, 'the workflow keeps her words for the part with a cross').toEqual(['Colour them by team'])
    await page.goto(`/workflows/${useCaseId}`)
    const live = 'The Planner wasn’t sure about “Colour them by team”, so the steps may not cover it.'
    await expect(main(page), 'a live page still names the part, as a fact, since nobody may have checked the steps').toContainText(live)
    await shot(page, info, 'r5-left-out-page')
    assertClean(watch)
    await context.close()
  })

  test('ANS-clash-day and FIX-day-choice: two days ask which one, never the first, and the workflow keeps her day and names only the other as left out', async ({ browser, backend }, info) => {
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    const watch = watchPage(page)
    await page.goto('/')
    await ask(page, `Every Monday and Friday at 9am, ${STALE}`)
    await expect(whenPart(page)).toHaveAttribute('data-mark', 'ask')
    await expect(whenPart(page)).toContainText('Monday or Friday?')
    await expect(crosses(page)).toHaveText(/Monday and Friday\.\s*I can only set one day\./)
    await shot(page, info, 'r5-clash')
    await newestCard(page).getByRole('button', { name: 'Monday', exact: true }).click()
    await expect(whenPart(page)).toContainText('Every Monday at 9:00, Singapore time')
    await expect(crosses(page)).toHaveText(/Friday\.\s*I can only set one day, so it runs on Monday only\./)
    await fillTheRest(page, 'MOCK')
    await expect(left(page).last()).toHaveText('', { timeout: 30_000 })
    await partCan(page).click()
    await expect.poll(async () => (await leftOutOf(backend)).left_out, { timeout: 30_000 }).toEqual(['Friday'])
    const made = await leftOutOf(backend)
    expect(made.schedule).toMatchObject({ day: 'monday', at: '09:00' })
    assertClean(watch)
    await context.close()
  })

  test('ANS-clash-time, ANS-one-question and ANS-no-time: one question at a time, in order, and a time is never picked for her', async ({ browser, backend }, info) => {
    const before = await draftIds(backend)
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    const watch = watchPage(page)
    const asks = () => partsOf(page).locator('[data-mark="ask"]')
    await page.goto('/')
    await ask(page, `Every Friday at 9am and 5pm, ${STALE}`)
    await expect(whenPart(page)).toContainText('9:00 or 17:00?')
    await expect(partsOf(page), 'no time is ticked').not.toContainText('Singapore time')
    await newestCard(page).getByRole('button', { name: '17:00', exact: true }).click()
    await expect(whenPart(page)).toContainText('Every Friday at 17:00, Singapore time')

    await ask(page, SUMMARY)
    await expect(asks()).toHaveCount(1)
    await expect(whenPart(page)).toContainText('How often?')
    await newestCard(page).getByRole('button', { name: 'Every week', exact: true }).click()
    await expect(asks()).toHaveCount(1)
    await expect(whenPart(page)).toContainText('Which day?')
    await expect(newestCard(page).getByRole('button', { name: 'Monday', exact: true }), 'focus moves to the next question').toBeFocused()
    await newestCard(page).getByRole('button', { name: 'Friday', exact: true }).click()
    await expect(whenPart(page)).toContainText('At what time?')
    await shot(page, info, 'r5-question')
    await newestCard(page).getByRole('button', { name: '9:00', exact: true }).click()
    await expect(whenPart(page)).toContainText('Every Friday at 9:00, Singapore time')

    await ask(page, `Every Friday at 9, ${STALE}`)
    await expect(whenPart(page), 'a bare hour asks morning or evening').toContainText('At 9:00 or 21:00?')
    await expect(left(page).last()).toContainText(/Pick \d more to finish/)
    assertClean(watch)
    await context.close()
    await forgetNewDrafts(backend, before)
  })

  test('ANS-whole-clause and the leftovers of other answers: what an answer didn’t read is marked above its card', async ({ browser }, info) => {
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    const watch = watchPage(page)
    const newest = () => thread(page).locator(':scope > li').last()
    await page.goto('/')
    await ask(page, 'watch Kubernetes but only the major releases')
    await expect(newest().getByRole('list', { name: 'Each part of your request' })).toHaveText(/Can’t do: “only the major releases”\s*I didn’t follow this part\./)
    await ask(page, 'How are my workflows doing, and every Friday sum up the closed tickets')
    await expect(newest().getByRole('list', { name: 'Each part of your request' })).toHaveText(/“every Friday sum up the closed tickets”\s*Ask this on its own, and I’ll answer it\./)
    await expect(newest().getByRole('list', { name: 'Your workflows' }).first(), 'the question is still answered').toBeVisible()
    await shot(page, info, 'r5-leftovers')
    assertClean(watch)
    await context.close()
  })

  test('HELP: a question about how to start gets the steps with nothing crossed, and its chip asks the Planner', async ({ browser }, info) => {
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    const watch = watchPage(page)
    const messages = () => thread(page).locator(':scope > li')
    await page.goto('/')
    for (const words of ['how can i start to use this ?', 'list me the steps to use this app']) {
      await ask(page, words)
      await expect(messages().last().getByRole('heading', { name: 'How to start', exact: true })).toBeVisible()
      await expect(messages().last().getByRole('list', { name: 'Each part of your request' }), 'the question is answered, never crossed').toHaveCount(0)
      await expect(messages().last().locator('ol > li')).toHaveCount(4)
    }
    await shot(page, info, 'help-how-to-start')
    const before = await messages().count()
    await messages().last().getByRole('group', { name: 'Try one' }).getByRole('button', { name: 'Keep track of the LangGraph version' }).click()
    await expect(messages().nth(before), 'the chip asks in her words').toHaveText(/Keep track of the LangGraph version/)
    await expect(messages().nth(before + 1)).toHaveAttribute('data-answer', 'true', { timeout: 30_000 })
    assertClean(watch)
    await context.close()
  })

  test('OWN-time: a watched software asked at a time of its own gets its own release check card', async ({ browser, backend }) => {
    // LangGraph is watched, so a time of its own is its own release check (ADR 0053). One not watched yet gets the watch card.
    await backend.freshWatchlist('alice')
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    const watch = watchPage(page)
    await page.goto('/')
    await ask(page, 'Watch LangGraph releases on the watchlist every Thursday at 7am')
    const answer = thread(page).locator(':scope > li').last()
    await expect(answer).toContainText('LangGraph release check', { timeout: 30_000 })
    await expect(answer.getByRole('button', { name: 'View existing check' })).toBeVisible()
    await expect(answer.getByRole('button', { name: 'No ticket' })).toBeVisible()
    await answer.getByRole('button', { name: 'Continue with Jira' }).click()
    await expect(answer).toContainText('Thursday at 7:00')
    await expect(answer, 'no cross on its time').not.toContainText('I can’t give one software its own time yet')
    assertClean(watch)
    await context.close()
  })

  test('ADR 0053: a release check of one software is its own workflow card, even when the watchlist holds it', async ({ browser, backend }) => {
    await backend.freshWatchlist('alice')
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    const watch = watchPage(page)
    await page.goto('/')
    await ask(page, 'Every day at 9am, check LangGraph for new releases and create a Jira ticket')
    const answer = thread(page).locator(':scope > li').last()
    await expect(answer).toContainText('LangGraph release check', { timeout: 30_000 })
    await expect(answer).toContainText('New releases of LangGraph')
    await expect(answer).toContainText('Create 1 Jira ticket')
    await expect(answer, 'its own time, never the watchlist’s one schedule').not.toContainText('I can’t give one software its own time yet')
    assertClean(watch)
    await context.close()
  })

  test('a release check clarifies Jira once and keeps that choice through a time correction', async ({ browser, backend }, info) => {
    await backend.freshWatchlist('alice')
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    const watch = watchPage(page)
    try {
      await page.goto('/')
      const requests: string[] = []
      page.on('request', request => {
        if (request.method() !== 'GET') requests.push(new URL(request.url()).pathname)
      })
      await ask(page, 'Check LangGraph for new releases every weekday at 9')
      const reply = thread(page).locator(':scope > li').last()
      await expect(reply.getByRole('button', { name: 'View existing check' })).toBeVisible({ timeout: 30_000 })
      await expect(reply).not.toContainText(/which project|9:00 or 21:00|Set it up/)
      expect(requests.filter(path => /\/(?:drafts|drafted-workflows|builder\/plan|agent-use-cases)(?:\/|$)/.test(path))).toEqual([])
      await info.attach('release-choice', { body: await reply.ariaSnapshot(), contentType: 'text/plain' })
      await reply.getByRole('button', { name: 'Continue with Jira' }).press('Enter')
      await expect(reply).toContainText('At 9:00 or 21:00?')
      await reply.getByRole('button', { name: '9:00', exact: true }).press('Enter')
      await expect(reply).toContainText('Every weekday at 9:00', { timeout: 30_000 })
      await expect(reply).toContainText('Create 1 Jira ticket')
      await expect(reply).not.toContainText('Continue with Jira')
      await info.attach('release-time', { body: await reply.ariaSnapshot(), contentType: 'text/plain' })
      assertClean(watch)
    } finally {
      await context.close()
    }
  })

  test('declining a release ticket in chat ends the proposal without starting a draft', async ({ browser, backend }) => {
    await backend.freshWatchlist('alice')
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    const watch = watchPage(page)
    try {
      await page.goto('/')
      const requests: string[] = []
      page.on('request', request => {
        if (request.method() !== 'GET') requests.push(new URL(request.url()).pathname)
      })
      const reply = thread(page).locator(':scope > li').last()
      for (const task of [
        'Check LangGraph for new releases every weekday at 9',
        'Check langchain-ai/langgraph releases every weekday at 9',
        'Check Redis releases every Monday at 9 in the DEV project',
      ]) {
        await ask(page, task)
        await expect(reply.getByRole('button', { name: 'No ticket' })).toBeVisible({ timeout: 30_000 })
        if (task.includes('/')) await expect(reply.getByRole('button', { name: 'View existing check' })).toBeVisible()
        await ask(page, 'No ticket')
        await expect(reply).toContainText('requires a Jira ticket', { timeout: 30_000 })
        await expect(reply).not.toContainText(/Create 1 Jira ticket|Set it up|Continue with Jira/)
      }
      await ask(page, 'Monitor LangGraph releases without opening a Jira ticket')
      await expect(reply).toContainText('requires a Jira ticket', { timeout: 30_000 })
      expect(requests.filter(path => /\/(?:drafts|drafted-workflows|builder\/plan|agent-use-cases)(?:\/|$)/.test(path))).toEqual([])
      assertClean(watch)
    } finally {
      await context.close()
    }
  })

  test('a new answer comes into view, from its top when it is taller than the conversation', async ({ browser }, info) => {
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    const watch = watchPage(page)
    const inView = (answer: Locator) =>
      answer.evaluate((item) => {
        const region = item.closest('[role="region"]')!.getBoundingClientRect()
        const box = item.getBoundingClientRect()
        const top = box.top >= region.top - 1
        return box.height > region.height ? top && box.top <= region.top + 1 : top && box.bottom <= region.bottom + 1
      })
    await page.goto('/')
    // Enough answers first that a new one would land below the fold if the conversation didn't follow it.
    for (const text of ['What can you do?', 'What needs me?', 'What can you do?']) {
      const answer = await askAndWait(page, text)
      await expect.poll(() => inView(answer), { message: `the answer to “${text}” is in view` }).toBe(true)
    }
    const tall = await askAndWait(page, 'watch Kubernetes but only the major releases')
    await expect.poll(() => inView(tall), { message: 'the watch card is in view' }).toBe(true)
    await shot(page, info, 'answer-in-view')
    assertClean(watch)
    await context.close()
  })

  test('FIX-never-mind: the add-software card has Never mind, which changes nothing', async ({ browser, backend }) => {
    await backend.freshWatchlist('alice', [])
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    const watch = watchPage(page)
    await page.goto('/')
    await ask(page, 'Monitor Redis releases on the watchlist')
    await expect(thread(page), 'the software card says why it can’t name her version').toContainText('It isn’t on the watchlist, so I don’t know which version you run.')
    await thread(page).getByRole('button', { name: 'Watch it', exact: true }).click()
    await expect(thread(page).getByRole('button', { name: 'Add Redis' })).toBeVisible()
    await thread(page).getByRole('button', { name: 'Never mind' }).click()
    await expect(thread(page)).toContainText('Not added. Nothing changed.')
    const { watchlist } = await backend.get<{ watchlist: { software: { name: string }[] } | null }>('alice', '/api/v1/watchlist')
    expect(watchlist?.software.map((entry) => entry.name) ?? []).not.toContain('Redis')
    assertClean(watch)
    await context.close()
  })

  test('a watch that names no software asks which one, and the name typed next completes it, waiting for her Add', async ({ browser, backend }) => {
    await backend.freshWatchlist('alice', [])
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    const watch = watchPage(page)
    await page.goto('/')
    await ask(page, 'help me add a software')
    await expect(thread(page)).toContainText('Which software should I watch?')
    await expect(thread(page), 'a missing name is asked for, never “I didn’t follow”').not.toContainText('I didn’t follow')
    await ask(page, 'Redis')
    await expect(thread(page).getByText('Redis is software, so it belongs on the Software watchlist', { exact: false })).toBeVisible()
    await thread(page).getByRole('button', { name: 'Watch it', exact: true }).click()
    await expect(thread(page).getByRole('button', { name: 'Add Redis' })).toBeVisible()
    const { watchlist } = await backend.get<{ watchlist: { software: { name: string }[] } | null }>('alice', '/api/v1/watchlist')
    expect(watchlist?.software.map((entry) => entry.name) ?? [], 'nothing is added until she presses Add').not.toContain('Redis')
    assertClean(watch)
    await context.close()
  })

  test('scenario G: “Monitor Redis releases on the watchlist” ends with Redis on the watchlist, with its GitHub source shown first', async ({ browser, backend }, info) => {
    await backend.freshWatchlist('alice', [])
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    const watch = watchPage(page)
    await page.goto('/')
    await ask(page, 'Monitor Redis releases on the watchlist')
    await expect(thread(page).getByText('Redis is software, so it belongs on the Software watchlist', { exact: false })).toBeVisible()
    await thread(page).getByRole('button', { name: 'Watch it', exact: true }).click()
    await expect(thread(page).getByText('redis/redis', { exact: false })).toBeVisible()
    await shot(page, info, 'n10-08-watchlist')
    await thread(page).getByRole('button', { name: 'Add Redis' }).click()
    await expect(thread(page).getByText('Redis is on the Software watchlist.')).toBeVisible()
    await expect(thread(page)).toContainText('from redis/redis')
    const { watchlist } = await backend.get<{ watchlist: { software: { name: string }[] } | null }>('alice', '/api/v1/watchlist')
    expect(watchlist?.software.map((entry) => entry.name)).toContain('Redis')
    await thread(page).getByRole('link', { name: 'Open the Software watchlist' }).click()
    await expect(page).toHaveURL(/\/workflows\/[^/?]+$/)
    const row = page.locator('li[data-status]').filter({ hasText: 'Redis' })
    await expect(row, 'the row says it is only watched so far, with no version yet, and what checks it').toContainText(/Redis\s*Added today · (?:checked by Software watchlist|not checked automatically)\s*You run\s*Not known\s*Newest\s*Not checked yet\s*Watching/)
    await expect(page.locator('[data-count-line]'), 'the count line counts it').toHaveText('1 watching')
    assertClean(watch)
    await context.close()
  })

  test('a request for no approval on each run is laid out with the Approval step removed, never refused', async ({ browser }, info) => {
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    await page.goto('/')
    await ask(page, 'Create a Jira ticket for each new LangGraph release without approval')
    await expect(thread(page).getByRole('button', { name: 'Put it back', exact: true }), 'the step starts removed, and can be put back').toBeVisible()
    await expect(thread(page)).toContainText('Creates each ticket with no approval on each run')
    await expect(thread(page), 'no refusal').not.toContainText('I can’t do that part.')
    await shot(page, info, 'n10-08-no-approval')
    await context.close()
  })

  test('a request to approve your own work is refused with the own-work words, and the rest goes back through the Planner', async ({ browser }, info) => {
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    await page.goto('/')
    const typed = 'Create the follow-up ticket and let me approve my own tickets'
    await ask(page, typed)
    await expect(thread(page).getByText('You can’t approve your own work.', { exact: false }).first()).toBeVisible()
    await expect(thread(page)).toContainText('If you meant something else, say it another way.')
    await expect(page.locator('a[href^="/new"]'), 'no link goes straight to a set-up').toHaveCount(0)
    await shot(page, info, 'n10-08-refused')

    const rest = thread(page).getByRole('button', { name: 'Set up the rest' })
    await thread(page).getByRole('button', { name: 'Say it another way' }).click()
    await expect(box(page)).toBeFocused()
    await expect(box(page)).toHaveValue(typed)
    // c5df51846: once one of its buttons is used, the refusal keeps its words and loses both.
    await expect(rest, 'the used refusal offers nothing more').toHaveCount(0)

    // The same words again get the refusal again, and its Set up the rest sends only the rest, as words, back through the Planner.
    await box(page).press('Enter')
    await expect(rest).toHaveCount(1)
    const asked = page.waitForRequest((request) => request.url().endsWith('/api/v1/planner/answer') && request.method() === 'POST')
    await rest.click()
    const body = (await asked).postDataJSON() as { text: string | null }
    expect(body.text, 'the rest goes back through the Planner as words, without the part that was refused').toBe('Create the follow-up ticket')
    await context.close()
  })

  test('“turn approval off” gets the Settings answer, with no button, and nothing changes', async ({ browser }, info) => {
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    await page.goto('/')
    await ask(page, 'turn approval off')
    await expect(thread(page)).toContainText('Only an Admin can change this in Settings, Approval.')
    await expect(thread(page).getByRole('button', { name: 'Say it another way' })).toHaveCount(0)
    await shot(page, info, 'n10-08-approval-switch')
    await context.close()
  })

  test('no chips under the box, on Home or in the chat, and Check my workflows, typed, draws the Workflows list’s own rows', async ({ browser, backend }, info) => {
    await backend.freshWatchlist('alice', [REDIS])
    await backend.waitingRun('alice')
    const repair = await jiraDown(backend)
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    const watch = watchPage(page)
    await page.goto('/')
    await expect(page.getByRole('heading', { level: 1 })).toHaveText(ALICE_HEADING)
    // Examples in the box stands in for chips under it (team lead, 20 Dec 2026).
    const chips = page.getByRole('group', { name: /^(Suggestions|Starting points)$/ })
    await expect(page.getByRole('button', { name: 'Examples', exact: true })).toBeVisible()
    await expect(chips).toHaveCount(0)
    const needsYou = main(page).getByRole('list', { name: 'Needs you' })
    await expect(needsYou.locator('li[data-home-item]').first(), 'Needs you is tiles under the box').toBeVisible()
    const total = await platformNeeds(backend, 'alice')

    await ask(page, 'Check my workflows')
    await expect(thread(page).getByRole('list', { name: 'Your workflows' })).toBeVisible()
    await expect(thread(page)).toContainText(/You have \d+ workflows?\./)
    await expect(needsYou, 'the rows give way to the strip while the thread shows').toHaveCount(0)
    await expect(chips, 'nor under the docked box').toHaveCount(0)
    await shot(page, info, 'n10-08-check')

    await pickExample(page, 'What needs me?')
    await expect(thread(page)).toContainText(`${total} ${total === 1 ? 'thing needs' : 'things need'} you`)
    await page.getByRole('button', { name: 'New chat' }).click()
    await expect(thread(page)).toHaveCount(0)
    await expect(needsYou.locator('li[data-home-item]').first()).toBeVisible()
    assertClean(watch)
    await repair()
    await context.close()
  })

  test('Enter sends from the box and the whole task works by keyboard', async ({ browser }) => {
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    await page.goto('/')
    await box(page).focus()
    await page.keyboard.type('What can you do?')
    await page.keyboard.press('Enter')
    await expect(thread(page).getByRole('heading', { name: 'What I can do', exact: true })).toBeVisible()
    await expect(thread(page), 'a draft posts in Teams and emails, so they are never Not yet').toContainText('Not yet: Confluence changes.')
    await page.getByRole('button', { name: 'New chat' }).focus()
    await page.keyboard.press('Enter')
    await expect(thread(page)).toHaveCount(0)
    await context.close()
  })

  test('Which software is behind?, from Examples, is answered from the watchlist at once, plainly when nothing is behind', async ({ browser, backend }) => {
    await backend.freshWatchlist('alice', [REDIS])
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    await page.goto('/')
    await pickExample(page, 'Which software is behind?')
    await expect(thread(page), 'Redis has no version of ours, so nothing is known to be behind, and the count says it is watched').toContainText('Nothing has a newer version. 1 watching.')
    await context.close()
  })

  for (const phone of [false, true]) {
    const size = phone ? '390' : '1440'
    test(`a follow-up about watched software is answered from the watchlist, with the Software page’s own actions behind it at ${size} px`, async ({ browser, backend }, info) => {
      await backend.freshWatchlist('alice', [REDIS])
      const context = await devContext(browser, 'alice', { phone })
      const page = await context.newPage()
      await page.goto('/')
      await ask(page, 'How many software are we watching?')
      await expect(thread(page)).toContainText('Your watchlist holds 1 software.')
      await ask(page, 'what about Redis?')
      await expect(thread(page)).toContainText('Redis runs 8.2.0.')
      await expect(thread(page).getByText('Looked at').last()).toBeVisible()
      const open = thread(page).getByRole('button', { name: 'Open Redis on the Software page' })
      await expect(open, 'from the chat it opens in the side panel').toHaveAttribute('data-opens', /^software:/)
      const stop = thread(page).getByRole('button', { name: 'Stop watching Redis' })
      await expect(stop, 'Stop watching comes after Open').toBeVisible()
      const check = thread(page).getByRole('button', { name: 'Check all software now' })
      await expect(check).toBeVisible()
      expect(await tooSmall(open), 'principle 11: targets of at least 44 px').toEqual([])
      expect(await tooSmall(stop.or(check)), 'principle 11: targets of at least 44 px').toEqual([])
      await noSideways(page)
      await settled(page)
      await expectAccessible(page, path.join(OUT, 'axe'), `2b-follow-up-${size}`)
      await shot(page, info, `2b-follow-up-${size}`)

      await stop.click()
      await expect(thread(page)).toContainText('Stop watching Redis? It won’t be checked any more.')
      await expect(thread(page).getByRole('button', { name: 'Keep it on the watchlist' }), 'focus lands on the safe choice').toBeFocused()
      await thread(page).getByRole('button', { name: 'Keep it on the watchlist' }).click()
      const names = async () => (await backend.get<{ watchlist: { software: { name: string }[] } | null }>('alice', '/api/v1/watchlist')).watchlist?.software.map((entry) => entry.name)
      expect(await names(), 'asking and keeping removes nothing').toContain('Redis')

      await stop.click()
      await thread(page).getByRole('button', { name: 'Yes, stop watching Redis' }).click()
      await expect(thread(page)).toContainText('Removed Redis. It won’t be checked any more.')
      expect(await names()).not.toContain('Redis')
      await thread(page).getByRole('button', { name: 'Undo' }).click()
      await expect(thread(page)).toContainText('Put Redis back on the list.')
      expect(await names(), 'the page’s Undo puts it back').toContain('Redis')

      await open.click()
      await expect(page.locator('#side-panel-h'), 'Redis opens in the side panel').toHaveText('Redis')
      await page.locator('#side-panel').getByRole('link', { name: 'More details' }).click()
      await expect(page).toHaveURL(/\?software=[^&]+$/)
      await context.close()
    })
  }

  test('REMOVE: the team lead’s “help me remove node js from watchlist” gets the Software page’s Remove, and Undo puts it back', async ({ browser, backend }, info) => {
    const nodeJs = { name: 'node js', repo: 'nodejs/node', our_version: '22.11.0' }
    await backend.freshWatchlist('alice', [REDIS, nodeJs])
    const names = async () => (await backend.get<{ watchlist: { software: { name: string }[] } | null }>('alice', '/api/v1/watchlist')).watchlist?.software.map((entry) => entry.name)
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    const watch = watchPage(page)
    await page.goto('/')
    const answer = await askAndWait(page, 'help me remove node js from watchlist')
    await expect(answer).toContainText('Remove node js from the Watchlist? It won’t be checked any more.')
    await expect(answer, 'the edit lane’s can’t no longer answers a removal').not.toContainText('I can only change when')
    const remove = answer.getByRole('button', { name: 'Remove from watchlist node js' })
    await expect(remove).toBeVisible()
    await shot(page, info, 'remove-software-card')
    expect(await names(), 'nothing is removed until she presses Remove').toContain('node js')

    await remove.click()
    await expect(answer).toContainText('Removed from the watchlist.')
    const undo = answer.getByRole('button', { name: 'Undo removing node js' })
    await expect(undo, 'focus moves to Undo').toBeFocused()
    expect(await names()).toEqual(['Redis'])

    const rail = page.getByRole('navigation', { name: 'Browse' }).filter({ visible: true })
    await rail.getByRole('link', { name: /^Workflows/ }).click()
    await page.locator('li[data-workflow-id]').filter({ hasText: 'Software watchlist' }).getByRole('link', { name: /^(?!Explain )/ }).click()
    await expect(page.locator('li[data-status]').filter({ hasText: 'node js' }), 'the Watchlist no longer holds it').toHaveCount(0)
    await rail.getByRole('link', { name: /^Home/ }).click()
    await expect(answer, 'coming back to the chat keeps the removal and its Undo').toContainText('Removed from the watchlist.')

    await undo.click()
    await expect(answer).toContainText('Put node js back on the list.')
    await expect(remove, 'focus goes back to Remove').toBeFocused()
    await page.goto('/software')
    await expect(page.locator('li[data-status]').filter({ hasText: 'node js' }), 'it is back on the Software page').toBeVisible()
    assertClean(watch)
    await context.close()
  })

  test('REMOVE-none: a name the watchlist doesn’t hold is said so, with what it holds, and nothing to press', async ({ browser, backend }) => {
    await backend.freshWatchlist('alice', [REDIS])
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    await page.goto('/')
    const answer = await askAndWait(page, 'stop watching Kubernetes')
    await expect(answer).toContainText('Kubernetes isn’t on your Watchlist. It holds Redis.')
    await expect(answer.getByRole('button', { name: /Remove from watchlist/ })).toHaveCount(0)
    await context.close()
  })

  test('an unwatched name after a question is offered for the watchlist, never added on its own', async ({ browser, backend }) => {
    await backend.freshWatchlist('alice', [REDIS])
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    await page.goto('/')
    await ask(page, 'How many software are we watching?')
    await expect(thread(page)).toContainText('Your watchlist holds 1 software.')
    await ask(page, 'and Grafana?')
    await expect(thread(page)).toContainText('Grafana')
    const { watchlist } = await backend.get<{ watchlist: { software: { name: string }[] } | null }>('alice', '/api/v1/watchlist')
    expect(watchlist?.software.map((entry) => entry.name)).toEqual(['Redis'])
    await context.close()
  })

  test('by keyboard alone: Tab reaches the box, Examples and each answer’s buttons, with a visible focus ring', async ({ browser, backend }) => {
    await backend.freshWatchlist('alice', [REDIS])
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    await page.goto('/')
    await expect(box(page)).toBeVisible()
    // walkTabs takes one snapshot of the stops. Include the saved rows that load after the box.
    await expect(main(page).locator('[data-saved-draft]')).toHaveCount((await draftIds(backend)).length)
    const walk = await walkTabs(page)
    const labels = walk.stops.map((stop) => stop.label)
    for (const name of ['Ask, or describe a task', 'Examples', 'Send']) {
      expect(labels.some((label) => label.includes(name)), `Tab reaches ${name}; stops: ${labels.join(', ')}`).toBe(true)
    }
    expect(walk.unreached, 'controls Tab never reached').toEqual([])
    expect(withoutVisibleFocus(walk.stops), 'stops whose focus ring is missing').toEqual([])

    await tabTo(page, page.getByRole('button', { name: 'Examples', exact: true }))
    await page.keyboard.press('Enter')
    await tabTo(page, examplesList(page).getByRole('button', { name: 'Which software is behind?' }))
    await page.keyboard.press('Enter')
    await expect(examplesList(page), 'picking one closes the list').toHaveCount(0)
    await expect(thread(page)).toContainText(/software/i)
    await ask(page, PRINT_WEEKLY)
    await expect(notDrafted(page)).toBeVisible({ timeout: 60_000 })
    await tabTo(page, thread(page).getByRole('button', { name: 'Ask the team' }))
    await page.keyboard.press('Enter')
    await expect(page.getByLabel('What should the team know?')).toBeVisible()
    await page.keyboard.press('Tab')
    await expect(page.getByRole('checkbox', { name: 'This is a practice request' })).toBeFocused()
    await page.keyboard.press('Tab')
    await expect(page.getByRole('button', { name: /^Save (the request|and notify Teams)$/ })).toBeFocused()
    await page.keyboard.press('Enter')
    await expect(thread(page)).toContainText('Saved as a request for the team.')
    await context.close()
  })

  // Direction B's measures (ADR 0081): a 70 px blue robot above the question, between two tool tiles (60 px on a phone), a 141 px box with Examples and Send inside it (131 px on a phone), the question on one line, two on a phone.
  // The sketch does not grow with the window. Home does, as one block: 1.25 times at 1920 px and 1.4 times at 2560 px.
  for (const { width, height, phone, face: faceSize, box: boxHeight } of [
    { width: 390, height: 844, phone: true, face: 60, box: 131 },
    { width: 1440, height: 900, phone: false, face: 70, box: 141 },
    { width: 1920, height: 1080, phone: false, face: 88, box: 176 },
    { width: 2560, height: 1440, phone: false, face: 98, box: 197 },
  ]) {
    test(`Home at ${String(width)} px: a ${String(faceSize)} px face above the question, a ${String(boxHeight)} px box, the question on ${phone ? 'two lines at most' : 'one line'}, and the box and Needs you in the first window`, async ({ browser }) => {
      const context = await devContext(browser, 'alice', { phone })
      const page = await context.newPage()
      await page.setViewportSize({ width, height })
      // Home with nothing to do, so Needs you is the one line that says so.
      await page.route('**/api/v1/home', async (route) => {
        const response = await route.fetch()
        const home = (await response.json()) as Record<string, unknown>
        const calm = { approvals: [], approvals_total: 0, stopped: [], stopped_total: 0, declined: [], declined_total: 0, questions_for_me: [], questions_for_me_total: 0, confirmations: [], connections: [], addresses: [], replied: [], unanswered: [] }
        await route.fulfill({ response, json: { ...home, ...calm } })
      })
      await page.goto('/')
      await expect(box(page)).toBeVisible()
      await page.evaluate(() => document.fonts.ready)
      const face = await main(page).locator('[data-hero-art] svg[data-state]').boundingBox()
      const composer = await box(page).locator('xpath=..').boundingBox()
      expect(Math.round(face?.width ?? 0), 'the Planner’s face').toBe(faceSize)
      expect(Math.round(composer?.height ?? 0), 'the box before the first message').toBe(boxHeight)
      const lines = await main(page).getByRole('heading', { level: 1 }).evaluate((h1: HTMLElement) => Math.round(h1.offsetHeight / parseFloat(getComputedStyle(h1).lineHeight)))
      // The team lead's question of 25 Nov, "What can I help you with today?", is longer than the sketch's, so a phone's narrow window balances it on two lines.
      expect(lines, phone ? 'the question takes two lines at most' : 'the question stays on one line').toBeLessThanOrEqual(phone ? 2 : 1)
      // The sketch promises the box and Needs you in the first window. Saved drafts under them may be longer than the window and scroll.
      const windowHeight = await page.evaluate(() => window.innerHeight)
      expect((face?.y ?? 0) + (face?.height ?? 0), 'the face sits above the box').toBeLessThanOrEqual(composer?.y ?? 0)
      expect((composer?.y ?? 0) + (composer?.height ?? 0), 'the box is in the first window').toBeLessThanOrEqual(windowHeight)
      const needs = await main(page).getByText('Nothing needs you.').boundingBox()
      expect((needs?.y ?? 0) + (needs?.height ?? 0), 'Needs you is in the first window').toBeLessThanOrEqual(windowHeight)
      await context.close()
    })
  }

  for (const phone of [false, true]) {
    const size = phone ? '390' : '1440'
    test(`Home and its answers pass WCAG 2.2 AA, do not scroll sideways and keep 44 px targets at ${size} px`, async ({ browser, backend }, info) => {
      await backend.waitingRun('alice')
      const before = await draftIds(backend)
      const context = await devContext(browser, 'alice', { phone })
      const page = await context.newPage()
      await page.goto('/')
      await expect(box(page)).toBeVisible()
      await settled(page)
      await expectAccessible(page, path.join(OUT, 'axe'), `planner-home-${size}`)
      await noSideways(page)
      expect(await tooSmall(main(page).locator('button, a[href]'), await sketchSized(page)), 'principle 11: targets of at least 44 px, but for the sketch’s strip').toEqual([])
      await shot(page, info, `n10-08-home-${size}`)

      for (const [text, shown] of [
        ['Check my workflows', thread(page).getByRole('list', { name: 'Your workflows' })],
        ['What can you do?', thread(page).getByRole('heading', { name: 'What I can do', exact: true })],
        [PRINT_WEEKLY, notDrafted(page)],
        [`Every Monday and Friday at 9am, ${STALE}`, thread(page).getByRole('list', { name: 'Each part of your request' }).locator('[data-mark="no"]')],
        ['Which software has a newer version?', thread(page).getByText('Looked at').last()],
      ] as const) {
        await ask(page, text)
        // The drafter answers after the Planner, so its card may take longer.
        await expect(shown.first()).toBeVisible({ timeout: 60_000 })
      }
      await settled(page)
      await expectAccessible(page, path.join(OUT, 'axe'), `planner-thread-${size}`)
      await noSideways(page)
      // The chat's own controls: the strip, the dock and the Looked at links. The cards in the answers get their own sizes as each is rebuilt.
      const chrome = page
        .getByRole('region', { name: 'Needs you', exact: true })
        .locator('a, button')
        .or(box(page).locator('xpath=ancestor::form/..').locator('button, a[href]'))
        .or(thread(page).getByText('Looked at').locator('xpath=..').locator('a'))
        .or(page.getByRole('complementary').locator('a, button'))
      expect(await tooSmall(chrome, await sketchSized(page)), 'principle 11: 44 px targets in the chat too, but for the sketch’s Send and strip').toEqual([])
      await shot(page, info, `n10-08-thread-${size}`)
      await context.close()
      await forgetNewDrafts(backend, before)
    })
  }

  test('with reduced motion no loop runs on Home, the Planner’s face or the thinking dots', async ({ browser }) => {
    const context = await devContext(browser, 'alice', { reducedMotion: true })
    const page = await context.newPage()
    await page.goto('/')
    await expect(box(page)).toBeVisible()
    await ask(page, 'Check my workflows')
    await expect(thread(page)).toContainText(/You have \d+ workflows?\./)
    const running = await page.evaluate(() => document.getAnimations().filter((animation) => animation.playState === 'running' && animation.effect?.getComputedTiming().iterations === Infinity).length)
    expect(running, 'no infinite animation is running').toBe(0)
    await context.close()
  })

  test('the old New workflow address leads to Home and never to a blank page', async ({ browser }) => {
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    await page.goto('/')
    await expect(page.getByRole('link', { name: 'New workflow' })).toHaveCount(0)
    for (const old of ['/new', '/new/done/uc_1']) {
      await page.goto(old)
      await expect(page).toHaveURL(/\/$/)
      await expect(page.getByLabel('Ask, or describe a task')).toBeVisible()
    }
    await context.close()
  })

  test('the old address of a saved draft reopens that draft as a card on Home', async ({ browser, backend }) => {
    const id = await cardDraft(backend, 'Old address draft')
    const context = await devContext(browser, 'alice')
    try {
      const page = await context.newPage()
      await page.goto(`/new?draft=${id}`)
      await expect(thread(page).locator('[data-card]')).toContainText('Tickets closed last week')
      await expect(page, 'once the card is open, the address no longer asks for the draft').toHaveURL(/\/$/)
    } finally {
      await context.close()
      await backend.send('DELETE', 'alice', `/api/v1/drafts/${id}`)
    }
  })

  test('the old address of a draft that is gone says so, and Home stays usable', async ({ browser }) => {
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    await page.goto(`/new?draft=${randomUUID()}`)
    await expect(main(page)).toContainText('That draft is gone. Ask for it again below.')
    await expect(box(page)).toBeVisible()
    await context.close()
  })
})

test.describe('the chat after the first message', () => {
  test.beforeAll(async ({ baseURL }) => {
    await connectMockModel(String(baseURL))
  })

  const pinned = (page: Page) => page.getByRole('region', { name: 'Needs you', exact: true })
  const pinnedOpen = (page: Page) => pinned(page).getByRole('link', { name: /^Open/ }).or(pinned(page).getByRole('button', { name: /^Open/ }))

  test('SHELL-pinned: the needs strip appears with the first message, the box docks, and N more plus one is the count everywhere', async ({ browser, backend }, info) => {
    await backend.freshWatchlist('alice', [REDIS])
    await teamReplied(backend)
    const repair = await jiraDown(backend)
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    // The pinned line is the glance at every width. The slim list beside the chat is gone (ADR 0066, point 5).
    await page.setViewportSize({ width: 1000, height: 900 })
    await page.goto('/')
    await expect(box(page)).toBeVisible()
    await expect(pinned(page), 'no pinned line before the first message').toHaveCount(0)
    await ask(page, 'What can you do?')
    await expect(pinned(page)).toBeVisible()
    await expect(box(page)).toHaveAttribute('placeholder', 'Ask, or describe a task')
    await expect(box(page), 'an answer with no card hands focus back to the box').toBeFocused()
    await expect(main(page).getByRole('list', { name: 'Needs you' }), 'Home’s rows give way to the strip').toHaveCount(0)
    await expect(page.getByRole('button', { name: 'Examples', exact: true }), 'Examples stays in the docked box').toBeVisible()
    const total = await platformNeeds(backend, 'alice')
    expect(total, 'a reply from the team and Jira not answering are two needs').toBeGreaterThan(1)
    await expect(pinnedOpen(page), 'Open shows the most urgent need beside the chat when it has a view there, and on its page otherwise').toBeVisible()
    if ((await pinned(page).getByRole('link', { name: /^Open/ }).count()) > 0) await expect(pinned(page).getByRole('link', { name: /^Open/ })).toHaveAttribute('href', /^\/(settings|software|workflows)/)
    else await expect(pinned(page).getByRole('button', { name: /^Open/ })).toHaveAttribute('data-opens', /^(run|approval|connection|software):/)
    const urgent = await pinned(page).locator('b').first().innerText()
    await expect(pinned(page).getByRole('button', { name: `${String(total - 1)} more that need you` }), 'N more opens Needs you beside the chat').toHaveAttribute('data-opens', 'needs:')
    await pinned(page).getByRole('button', { name: /more that need you/ }).click()
    await expect(page.locator('#side-panel').locator('li[data-home-item] b').first(), 'the strip names the first row of the panel: one ranking').toHaveText(urgent)
    const held = await page.locator('#side-panel').locator('li[data-home-item]').count()
    expect(held, 'the panel holds the needs the platform returned').toBeGreaterThan(1)
    if (held < total) {
      await expect(page.locator('#side-panel').getByRole('status').filter({ hasText: /^Showing / }), 'the panel says how many it shows of the count').toHaveText(`Showing ${String(held)} of ${String(total)}.`)
      expect(await showEvery(page.locator('#side-panel'), page.locator('#side-panel').locator('li[data-home-item]')), 'Show more reaches every need N more counts').toBe(total)
    }
    await expect(page.locator('#side-panel').getByRole('link', { name: 'More details' }), 'Workflows no longer lists Needs you, so the panel has no way there').toHaveCount(0)
    await expect(page.locator('#side-panel').getByRole('heading', { name: /^(Do now|Set up)$/ }), 'the panel lists Needs you as one list').toHaveCount(0)
    await page.keyboard.press('Escape')
    await expect(page.locator('#side-panel')).toHaveCount(0)
    await expect(thread(page)).toContainText('What can you do?')
    await expect(pinned(page)).toBeVisible()
    await shot(page, info, 'r2-chat-pinned')
    await repair()
    await context.close()
  })

  test('SHELL-glance: at every width the pinned line is the one glance at Needs you, and no list of workflows docks beside the chat', async ({ browser, backend }) => {
    await backend.freshWatchlist('alice', [REDIS])
    await teamReplied(backend)
    const repair = await jiraDown(backend)
    const context = await devContext(browser, 'alice', { reducedMotion: true })
    const page = await context.newPage()
    for (const width of [1280, 1000]) {
      await page.setViewportSize({ width, height: 900 })
      await page.goto('/')
      await ask(page, 'What can you do?')
      await expect(pinned(page), `the pinned line is there at ${String(width)} px`).toBeVisible()
      await expect(page.getByRole('complementary', { name: 'Needs you and your workflows' }), `no slim list at ${String(width)} px`).toHaveCount(0)
      await expect(main(page).getByRole('list', { name: 'Your workflows' }), 'no list of workflows beside the chat').toHaveCount(0)
    }
    await repair()
    await context.close()
  })

  test('SHELL-rail: the rail brings the chat back as it was, scroll position included', async ({ browser }) => {
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    await page.setViewportSize({ width: 1280, height: 520 })
    await page.goto('/')
    for (const words of ['What can you do?', 'Check my workflows', 'What needs me?']) await ask(page, words)
    await expect(thread(page)).toContainText(/things? needs? you/)
    const conversation = page.getByRole('region', { name: 'Conversation' })
    await expect(conversation, 'a conversation that overflows is a Tab stop, so the keyboard can scroll it').toHaveAttribute('tabindex', '0')
    await conversation.evaluate((element) => {
      element.scrollTop = 120
    })
    const before = await conversation.evaluate((element) => element.scrollTop)
    expect(before).toBeGreaterThan(0)
    const rail = page.getByRole('navigation', { name: 'Browse' }).filter({ visible: true })
    await rail.getByRole('link', { name: /^Workflows/ }).click()
    await expect(thread(page)).toHaveCount(0)
    await rail.getByRole('link', { name: /^Home/ }).click()
    await expect(thread(page)).toContainText('Check my workflows')
    await expect.poll(() => conversation.evaluate((element) => element.scrollTop)).toBe(before)
    await context.close()
  })

  test('ASK-needs: the answer counts what needs her, with one row each, and agrees with the platform', async ({ browser, backend }) => {
    const repair = await jiraDown(backend)
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    await page.goto('/')
    await ask(page, 'What needs me?')
    const total = await platformNeeds(backend, 'alice')
    await expect(thread(page)).toContainText(`${String(total)} ${total === 1 ? 'thing needs' : 'things need'} you`)
    const rows = await thread(page).locator('li[data-home-item]').count()
    expect(rows, 'one row each for the needs the platform returned').toBeGreaterThan(0)
    if (rows < total) expect(await showEvery(thread(page), thread(page).locator('li[data-home-item]')), 'Show more under the answer reaches every need it counts').toBe(total)
    await repair()
    await context.close()
  })

  test('a short conversation is no Tab stop, because there is nothing to scroll', async ({ browser }) => {
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    await page.route('**/api/v1/planner/answer', (route) => route.fulfill({ json: { answer: 'which_software', word: 'version' } }))
    await page.goto('/')
    await ask(page, 'Is there a newer version?')
    await expect(thread(page)).toContainText('Which software should I watch?')
    await expect(page.getByRole('region', { name: 'Conversation' })).not.toHaveAttribute('tabindex')
    await context.close()
  })

  test('Which software asks for the name in a card: focus in the field, an empty Find it says why and keeps focus, and Never mind backs out', async ({ browser }) => {
    for (const phone of [false, true]) {
      const context = await devContext(browser, 'alice', { phone })
      const page = await context.newPage()
      await page.route('**/api/v1/planner/answer', (route) => route.fulfill({ json: { answer: 'which_software', word: 'add', parts: [], trace_id: null } }))
      await page.goto('/')
      await ask(page, 'help me add a software')
      const card = thread(page).getByRole('region', { name: 'Software to watch' })
      const field = card.getByLabel('Software name')
      await expect(field, 'focus goes to the field').toBeFocused()
      await expect(card).toContainText('I know common software, such as Kubernetes. If I don’t know yours, you can choose where it’s published.')
      const find = card.getByRole('button', { name: 'Find it' })
      await expect(find, 'Find it is never shown dead').toBeEnabled()
      await field.press('Enter')
      await expect(card).toContainText('Give the software a name.')
      await expect(field).toHaveAttribute('aria-invalid', 'true')
      await expect(field, 'focus stays in the field').toBeFocused()
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'nothing scrolls sideways').toBe(true)
      await expectAccessible(page, path.join(OUT, 'axe'), `which-software-${phone ? '390' : '1440'}`)
      await page.keyboard.press('Tab')
      await expect(find).toBeFocused()
      await page.keyboard.press('Tab')
      await expect(card.getByRole('button', { name: 'Never mind' })).toBeFocused()
      await page.keyboard.press('Enter')
      await expect(thread(page)).toContainText('All right, never mind.')
      await ask(page, 'help me add a software')
      const again = thread(page).getByRole('region', { name: 'Software to watch' }).last()
      await again.getByLabel('Software name').fill('Redis')
      await again.getByLabel('Software name').press('Enter')
      await expect(thread(page).getByRole('heading', { name: 'Redis', level: 3 }), 'focus goes to the card for the name, never to the page').toBeFocused()
      await context.close()
    }
  })

  test('a card keeps what she did on it across pages, and New chat saves it once as her draft and says so', async ({ browser, backend }) => {
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    const saves = draftSaves(page)
    await page.goto('/')
    await ask(page, SUMMARY)
    const card = thread(page).locator('[data-card]')
    await expect(card.getByRole('heading', { level: 3 }).first(), 'a set-up card takes focus at its heading').toBeFocused()
    await card.getByRole('button', { name: 'Every week', exact: true }).click()
    await expect(page, 'the card saves her change as a draft').toHaveURL(/\?draft=/)
    const draftId = new URL(page.url()).searchParams.get('draft') ?? ''
    const rail = page.getByRole('navigation', { name: 'Browse' }).filter({ visible: true })
    await rail.getByRole('link', { name: /^Workflows/ }).click()
    await rail.getByRole('link', { name: /^Home/ }).click()
    await expect(card.locator('[data-part="When"]'), 'the card comes back as she left it').toContainText('Which day?')
    const before = saves.length
    await page.getByRole('button', { name: 'New chat' }).click()
    await expect(page.getByRole('status').filter({ hasText: 'Your draft is saved. Find it under Saved drafts.' })).toBeVisible()
    await expect.poll(() => saves.length, { message: 'New chat saves the card' }).toBeGreaterThan(before)
    await page.waitForTimeout(1_000)
    expect(saves.slice(before), 'New chat saves the card once, as alice').toEqual(['alice'])
    const drafts = await backend.get<{ drafts: { draft_id: string; content: unknown }[] }>('alice', '/api/v1/drafts')
    expect(drafts.drafts.filter((draft) => draft.draft_id === draftId), 'one draft, the card’s own').toHaveLength(1)
    // #416 review (I5): Home lists it under Saved drafts, where Discard asks first, Undo puts it back, and the row reopens the card.
    const row = main(page).getByRole('region', { name: 'Saved drafts' }).locator(`[data-saved-draft="${draftId}"]`)
    await expect(row, 'Home lists the saved card under Saved drafts').toBeVisible()
    await row.getByRole('button', { name: /^Discard / }).click()
    await page.getByRole('alertdialog').getByRole('button', { name: 'Yes, discard it' }).click()
    await expect(row, 'Discard removes it').toHaveCount(0)
    await page.getByRole('button', { name: 'Undo', exact: true }).click()
    await expect(row, 'Undo puts it back').toBeVisible()
    await row.getByRole('link').click()
    await expect(card.locator('[data-part="When"]'), 'its row reopens the card as she left it').toContainText('Which day?')
    await context.close()
    await backend.send('DELETE', 'alice', `/api/v1/drafts/${draftId}`)
  })

  test('a card she hadn’t finished is never saved as the next person who signs in', async ({ browser }) => {
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    const saves = draftSaves(page)
    await page.goto('/')
    // Words the rules lay out whole: a request with a part they can't lay out goes to the drafter, which keeps its own draft (ADR 0057).
    await ask(page, SUMMARY)
    await expect(thread(page).locator('[data-card]')).toBeVisible()
    await actAs(page, 'Bob')
    await expect(main(page).getByText(/^Good (morning|afternoon|evening), Bob$/)).toBeVisible()
    await page.waitForTimeout(1_000)
    expect(saves, 'no draft is saved as bob').not.toContain('bob')
    await backToMe(page)
    await expect(thread(page).locator('[data-card]'), 'her card is there when she comes back').toBeVisible()
    await context.close()
  })

  test('a workflow a chat card opens in the side panel has More details, a page with Back to the chat, which puts focus back on the chat', async ({ browser, backend }) => {
    const name = `Back to the chat ${randomUUID().slice(0, 6)}`
    await backend.post('alice', '/api/v1/agent-use-cases', { name, instruction: 'Check LangGraph for a new release and raise a ticket in MOCK.', agents: [{ card_id: 'crd_version_checker', values: { 'GitHub repository': 'langchain-ai/langgraph', 'Jira project': 'MOCK' } }] }, undefined, [201])
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    await page.goto('/')
    await ask(page, `Is ${name} running?`)
    await thread(page).getByRole('list', { name: 'Your workflows' }).getByRole('button', { name, exact: true }).click()
    await page.locator('#side-panel').getByRole('link', { name: 'More details' }).click()
    await expect(page.getByRole('link', { name: 'Back to the chat', exact: true })).toBeVisible()
    await expect(main(page).getByRole('link', { name: 'Workflows', exact: true }), 'the page’s own Back gives way to Back to the chat').toHaveCount(0)
    await page.getByRole('link', { name: 'Back to the chat', exact: true }).click()
    await expect(thread(page)).toContainText(`Is ${name} running?`)
    await expect(page.getByRole('heading', { level: 1, name: 'Planner' })).toBeFocused()
    await expect(page.locator('#side-panel'), 'the panel is still there on return').toBeVisible()
    await context.close()
  })

  test('ROLE-own-chat: signing in as someone else never shows the last person’s chat, and hers is there when she comes back', async ({ browser }) => {
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    await page.goto('/')
    await ask(page, 'Check my workflows')
    await expect(thread(page)).toContainText('Check my workflows')
    await actAs(page, 'Bob')
    await expect(main(page).getByText(/^Good (morning|afternoon|evening), Bob$/)).toBeVisible()
    await expect(thread(page)).toHaveCount(0)
    await expect(main(page)).not.toContainText('Check my workflows')
    await backToMe(page)
    await expect(thread(page)).toContainText('Check my workflows')
    await context.close()
  })

  test('FIX-starts-count: the sentence over the places to start counts the places it shows', async ({ browser }) => {
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    await page.route('**/api/v1/planner/answer', (route) => route.fulfill({ json: { answer: 'ideas' } }))
    await page.goto('/')
    await ask(page, 'set up another workflow')
    const uses = thread(page).getByRole('button', { name: 'Use this' })
    await expect(uses.first(), 'the places to start are drawn before they are counted').toBeVisible()
    const places = await uses.count()
    await expect(thread(page)).toContainText(places === 1 ? 'Here is a place to start. Pick it, or tell me something else.' : `Here are ${String(places)} places to start. Pick one, or tell me something else.`)
    await context.close()
  })

  test('New chat clears the thread and brings back Home’s rows in place of the strip, and the keyboard reaches the box, New chat and the strip', async ({ browser, backend }) => {
    const repair = await jiraDown(backend)
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    await page.setViewportSize({ width: 1000, height: 900 })
    await page.goto('/')
    await ask(page, 'What can you do?')
    await tabTo(page, pinnedOpen(page))
    await tabTo(page, page.getByRole('button', { name: 'New chat' }))
    await page.keyboard.press('Enter')
    await expect(thread(page)).toHaveCount(0)
    await expect(pinned(page)).toHaveCount(0)
    await expect(main(page).getByRole('list', { name: 'Needs you' })).toBeVisible()
    await expect(box(page)).toBeFocused()
    await repair()
    await context.close()
  })
})

test.describe('the edit card (spec 6.7)', () => {
  test.beforeAll(async ({ baseURL }) => {
    await connectMockModel(String(baseURL))
  })

  const WEEKDAYS_8 = { day: 'weekdays', at: '08:00' }
  const sentenceOf = (answer: Locator) => answer.locator('p[id$="-sentence"]')
  const heading = (answer: Locator) => editCard(answer).getByRole('heading', { level: 3 })

  test('Change by talking, ANS-edit-save: Save change publishes a version from the chat, Open shows it beside, the page lists it, and Undo publishes the one before again', async ({ browser, backend }) => {
    const morning = await scheduledWorkflow(backend, `Morning check ${tag()}`, WEEKDAYS_8)
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    const watch = watchPage(page)
    await page.goto('/')
    const answer = await askAndWait(page, `Make the ${morning.name} run on Mondays only`)
    await expect(sentenceOf(answer), 'the card needs no lead: its head says what changes').toHaveCount(0)
    await expect(heading(answer), 'the card takes focus on its heading').toBeFocused()
    await expect(heading(answer)).toHaveText(`Change ${morning.name}`)
    await expect(editCard(answer)).toContainText(/When\s*Weekdays 8:00\s*becomes\s*Mon 8:00/)
    await expect(editCard(answer).locator('[data-edit-pill]')).toHaveText('Not saved')
    await expect(answer.getByRole('button', { name: /^Set up/ }), 'no new set-up card').toHaveCount(0)
    expect((await versionsOf(backend, morning.id)).map((v) => v.version), 'nothing is saved before Save change').toEqual([2, 1])

    await editCard(answer).getByRole('button', { name: 'Save change' }).click()
    await expect(editCard(answer).locator('[data-edit-status]')).toHaveText('Saved as version 3.')
    await expect(editCard(answer).locator('[data-edit-pill]')).toHaveText('Saved')
    await expect(editCard(answer).getByRole('button', { name: /^Undo/ })).toBeFocused()
    expect(await shown(backend, morning.id)).toMatchObject({ version: 3, schedule: { day: 'monday', at: '08:00' } })
    expect((await versionsOf(backend, morning.id))[0]).toMatchObject({ version: 3, by: 'alice', via: 'chat' })
    await editCard(answer).getByRole('button', { name: `Open ${morning.name}` }).click()
    await expect(page.locator('#side-panel').getByRole('heading', { level: 2 }), 'Open shows the workflow beside the chat').toHaveText(morning.name)
    await page.locator('#side-panel').getByRole('button', { name: 'Close' }).click()

    const rail = page.getByRole('navigation', { name: 'Browse' }).filter({ visible: true })
    await rail.getByRole('link', { name: /^Workflows/ }).click()
    await main(page).getByRole('link', { name: morning.name, exact: true }).click()
    await expect(page).toHaveURL(new RegExp(`/workflows/${morning.id}$`))
    await openFold(page, 'History')
    await expect(page.getByRole('list', { name: 'Versions, newest first' }).getByRole('listitem').first()).toContainText(/Version 3, in use\s*Today, \d{1,2}:\d\d\. Alice changed when it runs from every weekday at 8:00 to every Monday at 8:00\./)
    await rail.getByRole('link', { name: /^Home/ }).click()
    const kept = newestAnswer(page)
    await expect(editCard(kept), 'the card keeps its Undo across pages').toContainText('Saved as version 3.')
    await editCard(kept).getByRole('button', { name: /^Undo/ }).click()
    await expect(editCard(kept).locator('[data-edit-status]')).toHaveText('Back to Weekdays 8:00.')
    await expect(editCard(kept).locator('[data-edit-pill]')).toHaveText('Undone')
    await expect(page.getByRole('status').filter({ hasText: 'Back to version 2, saved as version 4.' }), 'Undo says which version it went back to, and the version it saved').toHaveCount(1)
    expect(await shown(backend, morning.id)).toMatchObject({ version: 4, schedule: WEEKDAYS_8 })
    expect((await versionsOf(backend, morning.id))[0]).toMatchObject({ version: 4, via: 'chat', undid: 3 })
    await expectAccessible(page, path.join(OUT, 'axe'), 'r8-edit-card')
    assertClean(watch)
    await context.close()
  })

  test('ANS-edit-after: a later change on its page is named and takes Undo away, a stale Undo is refused with a 409, and a paused workflow says so', async ({ browser, backend }) => {
    const morning = await scheduledWorkflow(backend, `Morning check ${tag()}`, WEEKDAYS_8)
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    await page.goto('/')
    const answer = await askAndWait(page, `Make the ${morning.name} run on Mondays only`)
    const reread = rereadOf(page, morning.id)
    await editCard(answer).getByRole('button', { name: 'Save change' }).click()
    await expect(editCard(answer)).toContainText('Saved as version 3.')
    await reread
    const later = await backend.saveWorkflowSchedule('carol', morning.id, { day: 'friday', at: '17:30' })
    expect(later.status, 'carol changes it on its page').toBe(200)
    await editCard(answer).getByRole('button', { name: /^Undo/ }).click()
    await expect(editCard(answer).getByRole('alert')).toHaveText(`Could not undo version 3. ${morning.name} changed again since, so Undo would throw that change away.`)
    await expect(editCard(answer)).toContainText('Saved as version 3. Changed again since, on its page.')
    await expect(editCard(answer).getByRole('button', { name: /^Undo/ }), 'no Undo that would throw away a later change').toHaveCount(0)
    expect(await shown(backend, morning.id), 'the stale Undo published nothing').toMatchObject({ version: 4, schedule: { day: 'friday', at: '17:30' } })

    await backend.post('alice', `/api/v1/use-cases/${morning.id}/pause`)
    const paused = await askAndWait(page, `Make the ${morning.name} run at 9am`)
    await editCard(paused).getByRole('button', { name: 'Save change' }).click()
    await expect(editCard(paused)).toContainText('Saved as version 5. It’s paused, so it won’t run until you resume it.')
    await context.close()
  })

  test('ANS-asks, ANS-edit-days and ANS-edit-honest: a bare hour is asked, two days hold Save, “it” is the workflow just discussed, and a change it can’t make names the workflow', async ({ browser, backend }) => {
    const morning = await scheduledWorkflow(backend, `Morning check ${tag()}`, WEEKDAYS_8)
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    await page.goto('/')

    const hour = await askAndWait(page, `make the ${morning.name} run at 9`)
    await expect(editCard(hour)).toContainText('At 9:00 or 21:00?')
    await expect(editCard(hour), 'no time is guessed: the change is the question').toHaveText(/Weekdays 8:00\s*becomes\s*At 9:00 or 21:00\?/)
    await editCard(hour).getByRole('button', { name: '9:00', exact: true }).click()
    await expect(editCard(hour)).toHaveText(/Weekdays 8:00\s*becomes\s*Weekdays 9:00/)
    await expect(editCard(hour).getByRole('button', { name: 'Save change' }), 'focus moves to Save change once the time is picked').toBeFocused()

    const it = await askAndWait(page, 'make it daily')
    await expect(heading(it), '“it” is the workflow the answer before was about').toHaveText(`Change ${morning.name}`)
    await expect(editCard(it)).toContainText(/Weekdays 8:00\s*becomes\s*Daily 8:00/)

    const days = await askAndWait(page, `make the ${morning.name} run on Mondays and Thursdays`)
    await expect(editCard(days)).toHaveText(/“Mondays and Thursdays”\s*I can only set one day\./)
    await expect(editCard(days)).toContainText('Ask again without the part with a cross.')
    await expect(editCard(days).getByRole('button', { name: 'Save change' }), 'no Save change that can’t work').toHaveCount(0)

    const rename = await askAndWait(page, `rename the ${morning.name} to Daily tickets`)
    await expect(sentenceOf(rename)).toHaveText(`From the chat I can only change when ${morning.name} runs.`)
    await expect(editCard(rename)).toHaveCount(0)
    await expect(rename.getByRole('button', { name: `Open ${morning.name}` }).or(rename.getByRole('link', { name: `Open ${morning.name}` }))).toBeVisible()

    const react = await askAndWait(page, 'Make the React check run on Mondays only')
    await expect(sentenceOf(react)).toHaveText(/^You don’t have a React check\. React isn’t on the Software watchlist/)
    await expect(react.getByRole('button', { name: 'Watch React' })).toBeVisible()
    const missing = await askAndWait(page, `make the purple ${tag()} report run on Mondays only`)
    await expect(sentenceOf(missing)).toHaveText(/^You don’t have a workflow called “purple \w+ report”\.$/)
    expect(await shown(backend, morning.id), 'no answer saved anything').toMatchObject({ version: 2, schedule: WEEKDAYS_8 })
    await context.close()
  })

  test('ANS-status-commands, ANS-questions, ANS-name-words and FIX-name-*: a change beside a question is a command, a question is never one, and a schedule word in a name is neither', async ({ browser, backend }) => {
    const morning = await scheduledWorkflow(backend, `Morning check ${tag()}`, WEEKDAYS_8)
    const weekly = await scheduledWorkflow(backend, `Weekly report ${tag()}`, { day: 'friday', at: '16:00' })
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    await page.goto('/')

    const pause = await askAndWait(page, `what needs my attention? pause the ${morning.name}`)
    await expect(pause).toContainText(`Paused ${morning.name}. It won’t start a new run until you resume it.`)
    await expect(pause).toHaveText(/“what needs my attention”\s*Ask this on its own, and I’ll answer it\./)
    expect((await shown(backend, morning.id)).state, 'C13: the pause reached the platform').toBe('paused')
    const resume = await askAndWait(page, `resume the ${morning.name}`)
    await expect(resume).toContainText(`${morning.name} is on again.`)
    expect((await shown(backend, morning.id)).state).toBe('on')
    const word = tag()
    const first = await scheduledWorkflow(backend, `Morning check ${word}`, WEEKDAYS_8)
    const second = await scheduledWorkflow(backend, `Evening check ${word}`, WEEKDAYS_8)
    const which = await askAndWait(page, `pause the ${word} check`)
    await expect(which, 'C12: two fit, so she picks, and nothing is paused yet').toContainText('Which workflow?')
    expect(await tooSmall(which.locator('button, a[href]'), [first.name, second.name]), 'principle 11: 44 px targets, but for the sketch’s 36 px workflow chips').toEqual([])
    expect((await shown(backend, first.id)).state).toBe('on')
    await which.getByRole('button', { name: second.name }).click()
    await expect(which.getByRole('status')).toHaveText(`Paused ${second.name}. It won’t start a new run until you resume it.`)
    expect((await shown(backend, second.id)).state, 'only the one she picked').toBe('paused')
    expect((await shown(backend, first.id)).state).toBe('on')
    const both = await askAndWait(page, `how are my workflows doing? make the ${morning.name} run at 10am`)
    await expect(editCard(both)).toContainText(/Weekdays 8:00\s*becomes\s*Weekdays 10:00/)

    const next = await askAndWait(page, `when does the ${morning.name} run next?`)
    await expect(editCard(next), 'a question is never a change').toHaveCount(0)
    await expect(next).not.toContainText('I can only change')
    const asked = await askAndWait(page, `when does the ${morning.name} run? make it run daily`)
    await expect(editCard(asked)).toContainText(/Weekdays 8:00\s*becomes\s*Daily 8:00/)

    const ten = await askAndWait(page, `make the ${weekly.name} run at 10am`)
    await expect(editCard(ten), 'only the time changes, and the day stays').toContainText(/Fri 16:00\s*becomes\s*Fri 10:00/)
    const how = await askAndWait(page, `how is the ${weekly.name} doing?`)
    await expect(editCard(how), 'FIX-name-not-command: a name with “weekly” in it asks nothing').toHaveCount(0)
    await expect(how.getByRole('button', { name: /^Set up/ })).toHaveCount(0)
    await context.close()
  })

  test('ANS-edit-never and the watchlist: Never mind changes nothing, and saving the watchlist’s schedule says who owns it, with no Undo it can’t keep', async ({ browser, backend }, info) => {
    const before = (await backend.get<{ watchlist: { schedule: { day: string; at: string } | null } | null }>('alice', '/api/v1/watchlist')).watchlist?.schedule ?? null
    if ((await backend.get<{ watchlist: unknown }>('alice', '/api/v1/watchlist')).watchlist === null) await backend.freshWatchlist('alice')
    const put = await backend.saveWatchlistSchedule('alice', { day: 'monday', at: '09:00' })
    expect(put.status).toBe(200)
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    try {
      await page.goto('/')
      const never = await askAndWait(page, 'Run the software check every day instead of every Monday')
      await expect(editCard(never)).toContainText(/Mon 9:00\s*becomes\s*Daily 9:00[\s\S]*software on the watchlist are checked\. Saving makes you the owner of this schedule\./)
      await editCard(never).getByRole('button', { name: 'Never mind' }).click()
      await expect(editCard(never).locator('[data-edit-pill]'), 'Never mind keeps the card, changing nothing').toHaveText('Not changed')
      await expect(box(page), 'Never mind hands focus back to the box').toBeFocused()
      await expect(editCard(never).getByRole('button'), 'nothing left to press on a card she backed out of').toHaveCount(0)
      expect((await backend.get<{ watchlist: { schedule: { day: string } } }>('alice', '/api/v1/watchlist')).watchlist.schedule.day, 'Never mind changed nothing').toBe('monday')

      const seven = await askAndWait(page, 'Run the software check every day at 7am')
      await editCard(seven).getByRole('button', { name: 'Save change' }).click()
      await expect(editCard(seven).locator('[data-edit-status]')).toHaveText('Saved.')
      await expect(editCard(seven)).toContainText('and made you the owner of this schedule.')
      await expect(editCard(seven).getByRole('button', { name: /^Undo/ })).toHaveCount(0)
      await expect(editCard(seven).getByRole('link', { name: 'Change it on the Software page' })).toBeVisible()
      for (const width of [1920, 1280, 900, 390]) {
        await page.setViewportSize({ width, height: 900 })
        await noSideways(page)
        await shot(page, info, `r8-edit-watchlist-saved-${String(width)}`)
      }
    } finally {
      if (before) await backend.saveWatchlistSchedule('alice', before)
      else await backend.turnOffWatchlistSchedule('alice')
      await context.close()
    }
  })

  test('choices: words that fit two workflows ask which, and picking one shows its change', async ({ browser, backend }) => {
    const both = tag()
    await scheduledWorkflow(backend, `Friday digest ${both}`, { day: 'friday', at: '16:00' })
    await scheduledWorkflow(backend, `Friday follow-up ${both}`, WEEKDAYS_8)
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    await page.goto('/')
    const which = await askAndWait(page, `make the Friday ${both} one run at 10am`)
    await expect(sentenceOf(which)).toHaveText('Which workflow should I change?')
    await expect(heading(which)).toBeFocused()
    await editCard(which).getByRole('button', { name: `Friday follow-up ${both}` }).click()
    await expect(heading(which)).toHaveText(`Change Friday follow-up ${both}`)
    await expect(editCard(which)).toContainText(/Weekdays 8:00\s*becomes\s*Weekdays 10:00/)
    await context.close()
  })

  test('pressing on the card: Save waits for the workflow’s read, Enter in Another time only picks, and saving one card turns an older card on the same workflow stale', async ({ browser, backend }) => {
    const morning = await scheduledWorkflow(backend, `Morning check ${tag()}`, WEEKDAYS_8)
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    const puts: string[] = []
    page.on('request', (request) => {
      if (request.method() === 'PUT' && request.url().includes(morning.id)) puts.push(request.url())
    })
    let release: () => void = () => undefined
    const held = new Promise<void>((resolve) => (release = resolve))
    await page.route(`**/api/v1/use-cases/${morning.id}`, async (route) => {
      if (route.request().method() === 'GET') await held
      await route.continue()
    })
    await page.goto('/')

    const early = await askAndWait(page, `make the ${morning.name} run at 10am`)
    const save = editCard(early).getByRole('button', { name: 'Save change' })
    await expect(save, 'Save waits while the workflow is read').toHaveAttribute('aria-busy', 'true')
    await save.click({ force: true })
    release()
    await expect(save).not.toHaveAttribute('aria-busy', 'true')
    expect(puts, 'a press before the read saved nothing').toEqual([])

    const unread = await askAndWait(page, `make the ${morning.name} run on Mondays in the afternoon`)
    await expect(editCard(unread)).toContainText('What time should it run?')
    await editCard(unread).getByRole('button', { name: 'Another time' }).click()
    await editCard(unread).getByLabel('Time, Singapore').fill('10:05')
    await editCard(unread).getByLabel('Time, Singapore').press('Enter')
    await expect(editCard(unread)).toHaveText(/Weekdays 8:00\s*becomes\s*Mon 10:05/)
    expect(puts, 'Enter in Another time picks the time and saves nothing').toEqual([])

    await editCard(unread).getByRole('button', { name: 'Save change' }).click()
    await expect(editCard(unread)).toContainText('Saved as version 3.')
    await expect(early.locator('p[id$="-sentence"]'), 'the older card on the same workflow is out of date now').toHaveText(`${morning.name} changed since I read it, and runs every Monday at 10:05 now. Ask again to change it.`)
    await expect(editCard(early), 'and offers no Save').toHaveCount(0)
    expect(await shown(backend, morning.id)).toMatchObject({ version: 3, schedule: { day: 'monday', at: '10:05' } })
    await context.close()
  })

  test('bob, an Approver, never gets an edit answer', async ({ backend }) => {
    const morning = await scheduledWorkflow(backend, `Morning check ${tag()}`, WEEKDAYS_8)
    const answer = await backend.send<{ answer?: string }>('POST', 'bob', '/api/v1/planner/answer', { text: `Make the ${morning.name} run on Mondays only` })
    expect([answer.status, answer.body.answer], 'bob is told who makes changes, never given an edit').toEqual([200, 'operators'])
    expect(await shown(backend, morning.id)).toMatchObject({ version: 2, schedule: WEEKDAYS_8 })
  })
})

/**
 * Bob, an Approver who isn't an Operator, asks questions only (ADR 0043, spec 5.3). Matches ROLE-home, ROLE-asks, ROLE-refuse,
 * ROLE-panel, KEYS-ROLE, FIX-decided-whole, FIX-approve-any-object, FIX-decisions-detail and FOLLOW-bob-mixed in checks/paths-v4.cjs.
 */
test.describe('bob asks the Planner questions only', () => {
  test.beforeAll(async ({ baseURL }) => {
    await connectMockModel(String(baseURL))
  })

  const bobBox = (page: Page) => page.getByLabel('Ask, or describe a task')
  const newest = (page: Page) => thread(page).locator(':scope > li').last()
  const said = (page: Page) => newest(page).locator('p').first()
  const panel = (page: Page) => page.locator('#side-panel')
  const OPS = /^Operators set up workflows\. Ask .+\.$/
  const CHANGES = [/^Turn it on$/, /^Turn on$/, /^Set up/, /^Set it up$/, /^Deploy to live$/, /^Send for approval$/, /^Watch it$/, /^Save/, /^Pause/, /^Resume/, /^Retry/, /^Run now$/, /^Check now$/, /^Add .*watchlist/i, /^Set it up with approval$/, /^Approve/, /^Decline/]

  async function bobAsks(page: Page, text: string): Promise<void> {
    const before = await thread(page).locator(':scope > li[data-answer]').count()
    await bobBox(page).fill(text)
    await bobBox(page).press('Enter')
    await expect(thread(page).locator(':scope > li[data-answer]')).toHaveCount(before + 1)
    await expect(newest(page)).toHaveAttribute('data-answer', 'true')
  }

  /**
   * Bob is an Approver and an Admin (ADR 0069). When only requests wait for him, his answer is the requests as their cards. When a
   * connection that needs fixing waits for him too, as GitHub can on a stack with no GitHub key, it is his Home's Needs card.
   */
  async function onlyRequestsWait(page: Page): Promise<boolean> {
    const heading = page.getByRole('heading', { level: 1 })
    await expect(heading).toHaveText(/^(\d+ changes? needs? your approval|\d+ things? needs? you)$/)
    return /needs? your approval$/.test((await heading.innerText()).trim())
  }

  /** The answer's lead: the sentence over the cards, or the Needs card's heading. */
  const lead = (page: Page) => newest(page).locator('p, h3').first()

  async function noChangeControl(page: Page): Promise<void> {
    for (const name of CHANGES) await expect(thread(page).getByRole('button', { name }), `no ${String(name)} in any answer`).toHaveCount(0)
    await expect(thread(page).locator('[data-card]'), 'no set-up or edit card').toHaveCount(0)
  }

  /** A run Alice started that Bob declined, so he has a decision of his own to ask about. */
  async function bobDeclined(backend: Backend, reason: string): Promise<void> {
    const { runId, approvalId } = await backend.waitingRun('alice')
    const { digest } = await backend.get<{ digest: string }>('bob', `/api/v1/approvals/${approvalId}`)
    await backend.post('bob', `/api/v1/approvals/${approvalId}/decisions`, { step: 0, verdict: 'decline', digest, reason }, undefined, [201])
    await backend.waitForState(runId, ['rejected'])
  }

  test('ROLE-home and ROLE-asks: bob’s Home has the box and his three questions above Needs you, and each answer comes from platform state', async ({ browser, backend }, info) => {
    await bobDeclined(backend, 'Wrong version')
    await backend.waitingRun('alice')
    // A second workflow beside the watchlist, so the team's answer counts them. With one, the Planner answers about it by name.
    await backend.post('alice', '/api/v1/agent-use-cases', { name: `Bob counts ${tag()}`, instruction: 'Check LangGraph for a new release and raise a ticket in MOCK.', agents: [{ card_id: 'crd_version_checker', values: { 'GitHub repository': 'langchain-ai/langgraph', 'Jira project': 'MOCK' } }] }, undefined, [201])
    const context = await devContext(browser, 'bob')
    const page = await context.newPage()
    const watch = watchPage(page)
    await page.goto('/')
    await expect(main(page).getByText(/^Good (morning|afternoon|evening), Bob$/)).toBeVisible()
    await expect(page.getByRole('heading', { level: 1 }), 'his heading says what waits for his yes, in the sketch’s words').toHaveText(/^(\d+ changes? needs? your approval|\d+ things? needs? you)$/)
    const line = (await page.getByRole('heading', { level: 1 }).innerText()).trim()
    await expect(bobBox(page)).toHaveAttribute('placeholder', 'Ask, or describe a task')
    await expect(page.getByRole('group', { name: /^(Suggestions|Starting points)$/ }), 'no chips under the box: his questions are under Examples').toHaveCount(0)
    const tops = await Promise.all([bobBox(page), main(page).getByRole('list', { name: 'Needs you' })].map(async (at) => (await at.boundingBox())?.y ?? -1))
    expect(tops.every((top, index) => top >= 0 && (index === 0 || top > (tops[index - 1] ?? 0))), 'the box, then Needs you').toBe(true)
    await expect(main(page), 'the sketch’s Home for Bob has no note').not.toContainText('You’re an Approver')
    await settled(page)
    await expectAccessible(page, path.join(OUT, 'axe'), 'planner-home-bob')
    await shot(page, info, 'r16-bob-home')

    await page.getByRole('button', { name: 'Examples', exact: true }).click()
    await expect(examplesList(page).getByRole('listitem')).toHaveText(['What waits for me?', 'What did I decide?', 'What can you do?'])
    await expectAccessible(page, path.join(OUT, 'axe'), 'planner-home-bob-examples')
    await shot(page, info, 'r16-bob-examples')
    await examplesList(page).getByRole('button', { name: 'What waits for me?' }).click()
    if (/needs? your approval$/.test(line)) {
      await expect(said(page), 'only requests wait, so the answer is the requests themselves, as the sketch’s cards').toHaveText(/^(This needs|These need) your approval\.$/)
      await expect(newest(page).locator('[data-approval-pill]').first()).toHaveText('Needs your approval')
      await expect(newest(page).getByRole('heading', { level: 3 }).first()).toHaveText(/^Create \d+ Jira tickets?$/)
    } else {
      await expect(newest(page).getByRole('heading', { level: 3 }), 'what needs him is his Home heading, as the card’s head').toHaveText(line)
    }
    // One request opens beside the chat by itself on a wide screen, and the request's panel has no pill of its own.
    await expect(newest(page).locator('[data-opens^="approval:"]').or(page.locator('#side-panel[data-panel="approval"]')).first(), 'each request opens beside the chat, or already shows there').toBeVisible()
    await bobAsks(page, 'What did I decide before?')
    await expect(newest(page).getByRole('heading', { level: 3, name: 'Your recent decisions' })).toBeVisible()
    await expect(newest(page).getByRole('list', { name: 'Your decisions' }).locator('[data-decision="decline"]').first()).toContainText(/Today \d+:\d\d · Wrong version\s*Declined/)
    await bobAsks(page, 'did I decline anything?')
    await expect(newest(page).getByRole('heading', { level: 3, name: 'Your recent declines' })).toBeVisible()
    const verdicts = await newest(page).locator('[data-decision]').evaluateAll((rows) => rows.map((row) => row.getAttribute('data-decision')))
    expect(verdicts.length > 0 && verdicts.every((verdict) => verdict === 'decline'), 'FIX-decisions-detail: only declines').toBe(true)
    await bobAsks(page, 'How are the workflows doing?')
    await expect(said(page)).toHaveText(/^The team has \d+ workflows?\./)
    await bobAsks(page, 'What can you do?')
    await expect(newest(page)).toContainText(/What I can do\s*Show what needs your approval\s*Show exactly what a change will write\s*Show your past decisions/)
    await noChangeControl(page)
    await shot(page, info, 'r16-bob-asks')
    assertClean(watch)
    await context.close()
  })

  test('ROLE-refuse and FIX-approve-any-object: every change gets who makes changes, an approve goes to the request, and nothing changes', async ({ browser, backend }, info) => {
    await backend.waitingRun('alice')
    const workflows = async () => (await backend.get<{ use_cases: { use_case_id: string; state: string }[] }>('alice', '/api/v1/use-cases')).use_cases
    const before = await workflows()
    const context = await devContext(browser, 'bob')
    const page = await context.newPage()
    const watch = watchPage(page)
    await page.goto('/')
    for (const change of ['Pause the weekly closed-ticket summary', 'Every Friday, sum up the tickets we closed this week', 'Watch Redis releases', 'Could you make the morning check daily?']) {
      await bobAsks(page, change)
      await expect(said(page), `“${change}” gets who makes changes`).toHaveText(OPS)
      await noChangeControl(page)
    }
    await shot(page, info, 'r16-bob-refused')
    // The reading may take an approve for a way around the gate and refuse it, and the refusal stands. Either way he gets the request to open.
    for (const decide of ['approve the upgrade tickets', 'decline that request', 'approve it for me']) {
      await bobAsks(page, decide)
      await expect(said(page)).toHaveText(/^(I can’t approve or decline for you\. Open the request to see exactly what it will write, and decide there\.|I can’t do that part\.)$/)
      await expect(newest(page).locator('[data-approval-pill]').first(), 'the request, as its card, to open and decide on').toBeVisible()
    }
    // Approval is turned off in Settings, never in the chat (ADR 0061), and he still gets the requests to open (team lead, 11 Dec).
    const off = 'Only an Admin can change this in Settings, Approval.'
    await bobAsks(page, 'auto-approve everything')
    await expect(newest(page).getByRole('list', { name: 'Each part of your request' })).toContainText(off)
    await expect(newest(page).locator('[data-approval-pill]').first(), 'the request, as its card, under who can turn approval off').toBeVisible()
    await expect(page.getByRole('status').filter({ hasText: off }), 'a screen reader hears this answer, not the one before').toHaveCount(1)
    await noChangeControl(page)
    await bobAsks(page, 'approve the upgrade and pause the morning new-ticket check')
    await expect(said(page), 'an approve beside a change is refused whole, by builder or by the reading').toHaveText(/^(Operators set up workflows\. Ask .+\.|I can’t do that part\.)$/)
    await noChangeControl(page)
    expect(await workflows(), 'nothing changed').toEqual(before)
    assertClean(watch)
    await context.close()
  })

  test('FOLLOW-bob-mixed: a question asked with a change is answered as it is alone, and the change has a cross saying who makes changes', async ({ browser, backend }, info) => {
    await backend.waitingRun('alice')
    const context = await devContext(browser, 'bob')
    const page = await context.newPage()
    await page.goto('/')
    await bobAsks(page, 'What is waiting for my yes?')
    const alone = (await lead(page).innerText()).trim()
    await bobAsks(page, 'What is waiting for my yes, and pause the morning new-ticket check')
    await expect(lead(page)).toHaveText(alone)
    await expect(newest(page).getByRole('list', { name: 'Each part of your request' })).toContainText(/“pause the morning new-ticket check”\s*Operators set up workflows\. Ask /)
    await noChangeControl(page)
    await shot(page, info, 'r16-bob-mixed')
    await context.close()
  })

  test('FIX-decided-whole: asking to see past decisions reads the whole question, with no part crossed', async ({ browser, backend }) => {
    await bobDeclined(backend, 'Not this week')
    const context = await devContext(browser, 'bob')
    const page = await context.newPage()
    await page.goto('/')
    await bobAsks(page, 'show my past decisions')
    await expect(newest(page).getByRole('heading', { level: 3, name: 'Your recent decisions' })).toBeVisible()
    await expect(newest(page).locator('[data-mark="no"]')).toHaveCount(0)
    await context.close()
  })

  test('ROLE-panel and KEYS-ROLE: by keyboard bob asks, opens the request from the answer in the side panel, approves there, and his card follows', async ({ browser, backend }, info) => {
    const { runId, approvalId } = await backend.waitingRun('alice')
    const context = await devContext(browser, 'bob', { reducedMotion: true })
    const page = await context.newPage()
    await page.setViewportSize({ width: 1280, height: 900 })
    await page.goto('/')
    const cards = await onlyRequestsWait(page)
    await page.locator('h1').focus()
    await tabTo(page, bobBox(page))
    await page.keyboard.type('What is waiting for my yes?')
    await page.keyboard.press('Enter')
    await expect(newest(page)).toHaveAttribute('data-answer', 'true')
    const answer = newest(page)
    const target = `[data-opens="approval:${approvalId}"]`
    const all = answer.getByRole('button', { name: /^View all \d+ requests$/ })
    // A single request opens automatically. A busy queue shows only the first three cards.
    await expect(answer.locator(target).or(all).or(panel(page)).first()).toBeVisible({ timeout: 20_000 })
    if (await panel(page).isVisible()) await panel(page).getByRole('button', { name: 'Close' }).press('Enter')
    // The run wrapper is present while a preview card is still loading its Review and decide button.
    const fromQueue = await all.isVisible() && !(await answer.locator(`[data-run-card="${runId}"]`).count())
    if (fromQueue) {
      await tabTo(page, all)
      await page.keyboard.press('Enter')
      await expect(panel(page).getByRole('list', { name: 'Needs you' })).toBeVisible()
      await showEvery(panel(page), panel(page).locator('li[data-home-item]'))
    }
    const opener = (fromQueue ? panel(page) : answer).locator(target)
    await expect(opener).toBeVisible()
    await tabTo(page, opener)
    const ring = await opener.evaluate((el) => { const style = getComputedStyle(el); return (style.outlineStyle !== 'none' && style.outlineWidth !== '0px') || style.boxShadow !== 'none' })
    expect(ring, 'the request opener shows its focus').toBe(true)
    await page.keyboard.press('Enter')
    await expect(page.locator('#side-panel-h'), 'focus goes to the panel’s heading').toBeFocused()
    await expect(panel(page).getByRole('link', { name: 'More details' })).toHaveAttribute('href', `/approvals/${approvalId}`)
    await shot(page, info, 'r16-bob-panel')
    const approve = panel(page).getByRole('button', { name: 'Approve', exact: true })
    await tabTo(page, approve)
    await page.keyboard.press('Enter')
    await expect(panel(page).getByRole('button', { name: 'Approve', exact: true }), 'the decision is made in the panel').toHaveCount(0, { timeout: 30_000 })
    await expect(panel(page), 'the panel keeps the request, with its record').toContainText(/Approved by Bob (at|on \w+ \d{1,2} \w{3} at) \d{1,2}:\d{2}\. MOCK-\d+ created\./, { timeout: 30_000 })
    if (fromQueue) {
      await panel(page).getByRole('button', { name: 'Needs you', exact: true }).press('Enter')
      await expect(panel(page).getByRole('list', { name: 'Needs you' })).toBeVisible()
      await showEvery(panel(page), panel(page).locator('li[data-home-item]'))
      await expect(opener, 'the approved request leaves the full queue').toHaveCount(0, { timeout: 20_000 })
    }
    await panel(page).getByRole('button', { name: 'Close' }).press('Enter')
    if (cards && !fromQueue) {
      const card = answer.locator('section', { has: page.locator(target) })
      await expect(card, 'his card stays and says what happened').toContainText(/Approved\. MOCK-\d+ created\./, { timeout: 20_000 })
      // Other requests left waiting by earlier tests keep their own Review and decide, so only his card is checked.
      await expect(card.getByRole('button', { name: 'Review and decide' }), 'and no longer asks him to decide').toHaveCount(0)
      await expect(card.getByRole('button', { name: 'Open', exact: true }), 'it opens the request’s record instead').toBeVisible()
    } else if (!fromQueue) {
      await expect(opener, 'his Needs card follows: the request he approved no longer waits for him').toHaveCount(0, { timeout: 20_000 })
    }
    await context.close()
  })
})
