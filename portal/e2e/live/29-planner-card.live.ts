import { readFileSync } from 'node:fs'
import type { Page } from '@playwright/test'
import { expect, test } from '../support/test'
import { homeOf, jiraReportPlan, mockApi } from './support/mockApi'

const fixture = (name: string): object => JSON.parse(readFileSync(new URL('../../../contracts/fixtures/' + name + '.json', import.meta.url), 'utf8')) as object
const report = (schedule = '') => ({
  ...fixture('planner/answer.setup_card'),
  name: 'TEST - please ignore',
  similar: null,
  request: ('Summarise open bugs in MOCK. ' + schedule).trim(),
  rows: [
    { kind: 'schedule', text: schedule, state: schedule ? 'understood' : 'missing', note: null },
    { kind: 'look_for', text: 'Open bug tickets in MOCK', state: 'understood', note: null },
    { kind: 'do', text: 'Sum them up', state: 'understood', note: null },
    { kind: 'where', text: '', state: 'missing', note: null },
  ],
})
const monday = report('Every Monday at 9 am Singapore time')
const replied = (text: string) => ({ answer: 'reply', context: 'plan', text, form: 'answer', trace_id: null, choices: [], offer: null, looked_at: [], about: [], software: null, offered: [], parts: [] })
type Turn = { chat: string; text: string; release_plan?: boolean }
const box = (page: Page) => page.getByLabel('Ask, or describe a task')
const chat = (page: Page) => page.getByRole('list', { name: 'Conversation with the Planner' })
const destination = (page: Page) => chat(page).getByRole('button', { name: /^where it goes/ })
const setup = (page: Page) => chat(page).getByRole('button', { name: 'Set it up' })

async function ask(page: Page, text: string) {
  await box(page).fill(text)
  await box(page).press('Enter')
}

async function open(page: Page, first: object, next?: (turn: Turn) => Promise<object>, tools = fixture('cards/tools'), firstWords = 'TEST - please ignore. Summarise open bugs in MOCK.') {
  await page.addInitScript(() => window.localStorage.setItem('portal.dev-user', 'alice'))
  const api = await mockApi(page, {
    '/me': { ...fixture('settings/me.approval_off'), approval_off: null },
    '/home': homeOf('alice'),
    '/tools': { ...tools, jira_projects: ['MOCK'] },
  })
  const sent: Turn[] = []
  await page.route('**/api/v1/planner/answer', async route => {
    const turn = route.request().postDataJSON() as Turn
    sent.push(turn)
    const json = sent.length === 1 ? first : await next?.(turn)
    if (!json) throw new Error('Unexpected Planner turn')
    await route.fulfill({ json })
  })
  await page.route('**/api/v1/drafts/*', route => route.fulfill({ json: {} }))
  await page.goto('/')
  await ask(page, firstWords)
  await expect(chat(page).getByRole('heading', { name: 'TEST - please ignore' })).toBeVisible()
  return { sent, api }
}

test('the schedule buttons submit one checked correction and keep the report for the next chat question', async ({ page }) => {
  let finish = () => {}
  const pending = new Promise<void>(resolve => { finish = resolve })
  const { sent, api } = await open(page, report(), async turn => {
    if (turn.text === 'When will it run?') return replied('The report on MOCK would run every weekday at 9 am.')
    await pending
    return report('Every weekday at 09:00')
  })
  await box(page).fill('Unfinished message')
  const when = chat(page).locator('[data-part="When"]').last()
  await when.getByRole('button', { name: 'Every weekday', exact: true }).press('Enter')
  const time = when.getByRole('button', { name: '9:00', exact: true })
  await expect(time).toBeVisible()
  expect(sent).toHaveLength(1)
  await time.press('Enter')
  await expect.poll(() => sent.length).toBe(2)
  expect(sent[1]?.text).toBe('Every weekday at 09:00.')
  await expect(when).not.toHaveAttribute('data-mark', 'ok')
  await expect(setup(page)).toHaveCount(0)
  finish()
  await expect(when).toContainText('Every weekday at 9:00, Singapore time')
  await expect(box(page)).toHaveValue('Unfinished message')
  await ask(page, 'When will it run?')
  await expect(chat(page)).toContainText('The report on MOCK would run every weekday at 9 am.')
  expect(sent).toHaveLength(3)
  expect(new Set(sent.map(turn => turn.chat)).size).toBe(1)
  expect(sent.some(turn => turn.release_plan)).toBe(false)
  expect(api.writes).toEqual([])
})

type SavedWhen = { often: string; day: string; at: string }

test('a reopened schedule answers from the visible card without reattaching an earlier chat', async ({ page }) => {
  const save = page.waitForRequest(request => request.method() === 'PUT' && request.url().includes('/api/v1/drafts/'))
  const { sent, api } = await open(page, report('Every Friday at 09:30 Singapore time'), () => Promise.resolve(replied('Ready for a new task.')))
  await page.getByRole('button', { name: 'New chat', exact: true }).click()
  const put = await save
  const draft = {
    draft_id: put.url().split('/').at(-1),
    step: 1,
    content: (put.postDataJSON() as { content: object }).content,
    created_at: '2026-12-23T10:00:00Z',
    saved_at: '2026-12-23T10:00:00Z',
  }
  await page.route('**/api/v1/drafts', route => route.fulfill({ json: { drafts: [draft] } }))
  await expect(chat(page)).toHaveCount(0)
  await page.reload()
  await page.locator('[data-saved-draft] a').click()
  await expect(chat(page)).toContainText('Every Friday at 9:30, Singapore time')
  for (const words of ['When will it run?', 'How often does it run?']) {
    await ask(page, words)
    await expect(chat(page)).toContainText(words)
    await expect(chat(page).getByRole('listitem').last()).toContainText('This draft would run every Friday at 9:30, Singapore time.')
  }
  expect(sent).toHaveLength(1)
  await expect(chat(page).getByRole('button', { name: /when it runs/i })).toBeEnabled()
  await ask(page, 'Show my workflows.')
  await expect(chat(page)).toContainText('Ready for a new task.')
  expect(sent[1]?.chat).not.toBe(sent[0]?.chat)
  expect(sent[1]).toEqual({ text: 'Show my workflows.', chat: sent[1]?.chat, release_plan: true })
  expect(api.writes).toEqual([])
})

function trackSchedules(page: Page) {
  const saves: { url: string; when: SavedWhen }[] = []
  page.on('request', request => {
    if (request.method() !== 'PUT' || !request.url().includes('/api/v1/drafts/')) return
    const { content } = request.postDataJSON() as { content: { form: { when: SavedWhen } } }
    saves.push({ url: request.url(), when: content.form.when })
  })
  return saves
}

test('an unfinished week survives leaving Home and the checked schedule updates the same draft', async ({ page }) => {
  const { sent } = await open(page, report(), () => Promise.resolve(monday))
  const saves = trackSchedules(page)
  const when = chat(page).locator('[data-part="When"]').last()
  await when.getByRole('button', { name: 'Every week', exact: true }).press('Enter')
  await expect(when.getByRole('button', { name: 'Monday' })).toBeFocused()
  await expect(page).toHaveURL(/\?draft=/)
  const id = new URL(page.url()).searchParams.get('draft')
  expect(saves.at(-1)?.when).toMatchObject({ often: 'week', day: '', at: '' })
  expect(sent).toHaveLength(1)
  const rail = page.getByRole('navigation', { name: 'Browse' }).filter({ visible: true })
  await rail.getByRole('link', { name: /^Workflows/ }).click()
  await rail.getByRole('link', { name: /^Home/ }).click()
  await expect(when).toContainText('Which day?')
  await when.getByRole('button', { name: 'Monday' }).press('Enter')
  await expect.poll(() => saves.at(-1)?.when.day).toBe('monday')
  expect(sent).toHaveLength(1)
  await when.getByRole('button', { name: '9:00', exact: true }).press('Enter')
  await expect(when).toHaveAttribute('data-mark', 'ok')
  expect(sent).toHaveLength(2)
  expect(sent[1]?.text).toBe('Every Monday at 09:00.')
  expect(sent[1]?.release_plan).toBeFalsy()
  await expect.poll(() => saves.at(-1)?.when.at).toBe('09:00')
  await page.getByRole('button', { name: 'New chat', exact: true }).click()
  await expect(chat(page)).toHaveCount(0)
  expect(saves.at(-1)?.when).toMatchObject({ often: 'week', day: 'monday', at: '09:00' })
  expect(new Set(saves.map(save => new URL(save.url).pathname))).toEqual(new Set(['/api/v1/drafts/' + id]))
})

test('retry restores the draft link and Cancel saves the original schedule over the partial choice', async ({ page }) => {
  const { sent } = await open(page, report())
  const saves = trackSchedules(page)
  await page.route('**/api/v1/drafts/*', route => route.fulfill({ status: 503, json: {} }), { times: 1 })
  const when = chat(page).locator('[data-part="When"]').last()
  await when.getByRole('button', { name: 'Every week', exact: true }).click()
  await chat(page).getByRole('button', { name: 'Try saving again' }).click()
  await expect(chat(page)).toContainText('Your draft is saved.')
  await expect(page).toHaveURL(/\?draft=/)
  expect(saves.at(-1)?.when.often).toBe('week')
  await when.getByRole('button', { name: 'Cancel', exact: true }).click()
  await expect(when.getByRole('button', { name: 'Every week', exact: true })).toBeVisible()
  await expect.poll(() => saves.at(-1)?.when.often).toBe('')
  expect(new Set(saves.map(save => save.url)).size).toBe(1)
  expect(sent).toHaveLength(1)
})

for (const leave of ['Workflows', 'New chat']) {
  test('a slow schedule save finishes once and stays out of the way of ' + leave, async ({ page }) => {
    await open(page, report())
    const saves = trackSchedules(page)
    let finish = () => {}
    const delayed = new Promise<void>(resolve => { finish = resolve })
    await page.route('**/api/v1/drafts/*', async route => {
      await delayed
      await route.fulfill({ json: {} })
    }, { times: 1 })
    const saved = page.waitForResponse(response => response.request().method() === 'PUT' && response.url().includes('/drafts/'))
    await chat(page).getByRole('button', { name: 'Every week', exact: true }).click()
    try {
      if (leave === 'Workflows') {
        await expect.poll(() => saves.length).toBe(1)
        await page.getByRole('navigation', { name: 'Browse' }).getByRole('link', { name: /^Workflows/ }).click()
        await expect(page).toHaveURL(/\/workflows$/)
      } else {
        await page.getByRole('button', { name: 'New chat', exact: true }).click()
        await expect(page.getByRole('button', { name: 'Saving drafts…' })).toBeDisabled()
        // Hold the flush past the card's 800 ms autosave.
        await page.waitForTimeout(1000)
      }
    } finally {
      finish()
    }
    await saved
    await expect(chat(page)).toHaveCount(0)
    // Give an accidental second write or a late address change time to arrive.
    await page.waitForTimeout(1000)
    expect(saves).toHaveLength(1)
    await expect(page).toHaveURL(leave === 'Workflows' ? /\/workflows$/ : /\/$/)
  })
}

test('a saved chat plan without a composed request accepts a custom time only on Done', async ({ page }) => {
  const card = { ...report(), request: null, chat_editable: true }
  const { sent } = await open(page, card, () => Promise.resolve(report('Every weekday at 09:35')))
  const when = chat(page).locator('[data-part="When"]').last()
  await when.getByRole('button', { name: 'Every weekday', exact: true }).press('Enter')
  const another = when.getByRole('button', { name: 'Another time' })
  await another.press('Enter')
  const clock = when.getByLabel('Time, Singapore')
  await clock.fill('09:35')
  await clock.press('Escape')
  await expect(another).toBeFocused()
  await another.press('Enter')
  await clock.fill('09:31')
  const done = when.getByRole('button', { name: 'Done', exact: true })
  await expect(done).toBeDisabled()
  await expect(when).toContainText('Pick a time on a 5-minute step')
  await clock.fill('09:35')
  await expect(done).toBeEnabled()
  expect(sent).toHaveLength(1)
  await done.press('Enter')
  await expect(when).toContainText('Every weekday at 9:35, Singapore time')
  expect(sent).toHaveLength(2)
  expect(sent[1]?.text).toBe('Every weekday at 09:35.')
})

test('a declined chat save keeps the schedule local and releases the stale plan before the next question', async ({ page }) => {
  const { sent } = await open(page, { ...report(), chat_editable: false }, () => Promise.resolve(replied('Which report?')))
  const when = chat(page).locator('[data-part="When"]').last()
  await when.getByRole('button', { name: 'Every weekday', exact: true }).press('Enter')
  await when.getByRole('button', { name: '9:00', exact: true }).press('Enter')
  await expect(when).toContainText('Every weekday at 9:00, Singapore time')
  expect(sent).toHaveLength(1)
  await ask(page, 'When will it run?')
  await expect(chat(page)).toContainText('Which report?')
  expect(sent[1]).toMatchObject({ text: 'When will it run?', release_plan: true })
})

test('an unavailable schedule correction leaves the card unconfirmed until the operator retries', async ({ page }) => {
  const { sent } = await open(page, report(), () => Promise.resolve(report('Only run it manually')))
  const manual = chat(page).getByRole('button', { name: 'Only when I run it' })
  await page.route('**/api/v1/planner/answer', route => route.fulfill({ status: 503, json: {} }), { times: 1 })
  await manual.click()
  await expect(page.getByText(/No answer came back/)).toBeVisible()
  await expect(manual).toBeVisible()
  await expect(setup(page)).toHaveCount(0)
  await manual.click()
  await expect(chat(page).locator('[data-part="When"]').last()).toHaveAttribute('data-mark', 'ok')
  expect(sent[1]?.text).toBe('Only run it manually.')
  expect(sent[1]?.release_plan).toBeFalsy()
})

test('expanded chips point to a named editor and Escape restores keyboard focus', async ({ page }) => {
  await open(page, monday)
  for (const [kind, label] of [['look_for', 'Watch'], ['do', 'Then'], ['where', 'Destination']] as const) {
    const chip = chat(page).locator('button[data-kind="' + kind + '"]')
    await chip.press('Enter')
    const editor = chat(page).getByRole('group', { name: 'Change ' + label, exact: true })
    await expect(editor).toBeVisible()
    const editorId = await editor.getAttribute('id')
    expect(editorId).toBeTruthy()
    await expect(chip).toHaveAttribute('aria-controls', editorId ?? '')
    const input = editor.getByRole('textbox', { name: label, exact: true })
    await expect(input).toBeFocused()
    await input.press('Escape')
    await expect(chip).toBeFocused()
    await expect(chip).not.toHaveAttribute('aria-controls')
    await chip.press('Enter')
    await editor.getByRole('button', { name: 'Cancel', exact: true }).press('Escape')
    await expect(chip).toBeFocused()
  }
})

test('the editor keeps an unchanged request and exposes its actions on a laptop display', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 })
  const { sent } = await open(page, monday, () => Promise.resolve(replied('The report is still here.')))
  await destination(page).press('Enter')
  const editor = chat(page).getByRole('group', { name: 'Change Destination' })
  const save = editor.getByRole('button', { name: 'Save', exact: true })
  await expect(save).toBeInViewport({ ratio: 1 })
  const field = editor.getByRole('textbox')
  await field.fill('   ')
  await field.press('Enter')
  await expect(destination(page)).toBeFocused()
  await destination(page).press('Enter')
  await editor.getByRole('button', { name: 'Explain the plan here' }).press('Enter')
  await expect(chat(page)).toContainText('The report is still here.')
  expect(sent[1]?.release_plan).toBeFalsy()
})

test('a tool unavailable in cards is never offered as a supported Jira destination', async ({ page }) => {
  const tools = { tools: [{ id: 'jira.create_ticket', kind: 'write', in_cards: false }] }
  await open(page, monday, undefined, tools)
  await destination(page).press('Enter')
  const editor = chat(page).getByRole('group', { name: 'Change Destination' })
  await expect(editor.getByRole('button', { name: 'Explain the plan here' })).toBeVisible()
  await expect(editor).not.toContainText('new Jira ticket', { ignoreCase: true })
})

test('the destination editor names the supported Jira project and preserves the plan', async ({ page }) => {
  const { sent } = await open(page, monday, () => Promise.resolve(replied('I still have the Monday report.')))
  await destination(page).press('Enter')
  const editor = chat(page).getByRole('group', { name: 'Change Destination' })
  await expect(editor).toContainText('Scheduled delivery')
  await editor.getByRole('button', { name: 'New Jira ticket in MOCK' }).press('Enter')
  await expect(chat(page)).toContainText('I still have the Monday report.')
  expect(sent[1]).toMatchObject({ chat: sent[0]?.chat, text: 'Put the summary in a new Jira ticket in MOCK.' })
  expect(sent[1]?.release_plan).toBeFalsy()
})

test('a mismatched preview keeps Monday’s report and retries the same Jira task before setup', async ({ page }) => {
  const text = 'Put the summary in a new Jira ticket in MOCK.'
  const ready = {
    ...monday,
    request: monday.request + ' ' + text,
    rows: monday.rows.map(row => {
      if (row.kind === 'do') return { ...row, text: 'Create one ticket that sums them up' }
      if (row.kind === 'where') return { ...row, text: 'Jira project MOCK', state: 'understood' }
      return row
    }),
  }
  const { api } = await open(page, monday, () => Promise.resolve(ready))
  const plans: unknown[] = []
  await page.route('**/api/v1/builder/plan', route => {
    plans.push(route.request().postDataJSON())
    const json = plans.length === 1 ? fixture('cards/plan.use-one') : jiraReportPlan('MOCK')
    return route.fulfill({ json })
  })
  await destination(page).press('Enter')
  await chat(page).getByRole('button', { name: 'New Jira ticket in MOCK' }).press('Enter')
  await expect(chat(page)).toContainText('The proposed steps don’t match your Jira report')
  await expect(setup(page)).toHaveCount(0)
  await chat(page).getByRole('button', { name: 'Try again', exact: true }).press('Enter')
  await expect(setup(page)).toBeEnabled()
  await expect(chat(page)).toContainText('Every Monday at 9:00, Singapore time')
  await expect(chat(page)).not.toContainText('Version checker')
  const task = 'Find open bug tickets in MOCK. Create one ticket that sums them up. Where it goes: Jira project MOCK.'
  expect(plans).toEqual([{ task }, { task }])
  expect(api.writes).toEqual([])
})

test('an explicit no-send report offers a read-only explanation and keeps the delivery restriction visible', async ({ page }) => {
  const note = 'I can explain this plan here. Scheduled delivery to this chat isn’t available. Nothing has been sent.'
  const card = {
    ...monday,
    rows: monday.rows.map(row => row.kind === 'where' ? { ...row, note } : row),
    constraints: [{ text: 'Don’t create tickets or send any messages.', note: null, blocks_delivery: true }],
    draft_words: monday.request,
  }
  const { sent, api } = await open(page, card, () => Promise.resolve(replied('I would only read the Jira issues.')))
  await expect(chat(page)).toContainText(note)
  await expect(destination(page)).toHaveCount(0)
  await expect(chat(page).getByRole('button', { name: /New Jira ticket|Build it with any n8n block/ })).toHaveCount(0)
  await expect(setup(page)).toHaveCount(0)
  await chat(page).getByRole('button', { name: 'Explain the plan here' }).click()
  await expect(chat(page)).toContainText('I would only read the Jira issues.')
  expect(sent[1]).toMatchObject({ chat: sent[0]?.chat, text: 'Show me what would happen. Don’t run it.' })
  expect(api.writes).toEqual([])
})

test('an unsupported destination offers a correction without a dead setup button', async ({ page }) => {
  const { api } = await open(page, monday)
  await page.route('**/api/v1/planner/check-part', route => route.fulfill({ json: { state: 'cant_do', note: 'I can’t post in Teams channels yet.' } }))
  await destination(page).press('Enter')
  const field = chat(page).getByRole('textbox')
  await field.fill('Send the summary to Teams.')
  await field.press('Enter')
  await expect(chat(page)).toContainText('I can’t post in Teams channels yet.')
  await expect(setup(page)).toHaveCount(0)
  await expect(chat(page).getByRole('button', { name: 'Retry check' })).toHaveCount(0)
  await chat(page).getByRole('button', { name: 'Change destination', exact: true }).press('Enter')
  await expect(field).toBeFocused()
  await expect(field).toHaveValue('Send the summary to Teams.')
  expect(api.writes).toEqual([])
})

test('a failed field check retries the same text once and blocks planning or setup until it passes', async ({ page }) => {
  const checks: unknown[] = []
  const plans: unknown[] = []
  let finish = () => {}
  const pending = new Promise<void>(resolve => { finish = resolve })
  await open(page, monday)
  await page.route('**/api/v1/planner/check-part', async route => {
    checks.push(route.request().postDataJSON())
    if (checks.length === 1) return route.fulfill({ status: 503, json: {} })
    await pending
    await route.fulfill({ json: { state: 'fits', note: null } })
  })
  await page.route('**/api/v1/builder/plan', route => {
    plans.push(route.request().postDataJSON())
    return route.fulfill({ json: jiraReportPlan('MOCK') })
  })
  await destination(page).press('Enter')
  const field = chat(page).getByRole('textbox')
  const words = 'Create a Jira ticket in MOCK'
  await field.fill(words)
  await field.press('Enter')
  const retry = chat(page).getByRole('button', { name: 'Retry check', exact: true })
  await expect(retry).toBeVisible()
  await expect(setup(page)).toHaveCount(0)
  await expect(chat(page)).not.toContainText('can’t do this yet')
  await retry.press('Enter')
  await expect.poll(() => checks.length).toBe(2)
  await expect(retry).toHaveCount(0)
  await expect(setup(page)).toHaveCount(0)
  expect(plans).toHaveLength(0)
  finish()
  await expect(setup(page)).toBeEnabled()
  expect(plans).toHaveLength(1)
  expect(checks).toEqual([{ kind: 'where', text: words }, { kind: 'where', text: words }])
})

const reminderWords = 'Every Friday at 09:00 Singapore time, create one reminder ticket in Jira project MOCK. Call it TEST - please ignore. No need to ask anyone.'
const weeklyTicket = (reminder: boolean, timed = true) => ({
  ...fixture('planner/answer.setup_card'),
  name: 'TEST - please ignore',
  similar: null,
  chat_editable: true,
  ask_before_writes: false,
  request: reminder && timed ? reminderWords : null,
  draft_words: reminder && timed ? reminderWords : null,
  ticket: { project: 'MOCK', title: 'TEST - please ignore', reminder, has_time: timed, details: null },
  rows: [
    { kind: 'schedule', text: timed ? 'Every Friday at 9 am Singapore time' : 'Every Friday', state: 'understood', note: null },
    { kind: 'look_for', text: reminder ? 'No ticket search' : '', state: reminder ? 'understood' : 'missing', note: null },
    { kind: 'do', text: reminder ? 'Create one reminder ticket' : 'Create 1 Jira ticket', state: 'understood', note: null },
    { kind: 'where', text: 'Jira project MOCK', state: 'understood', note: null },
  ],
})

test('one reminder keeps the confirmed fields, has no search and hands off only on the final press', async ({ page }) => {
  const requests: { words: string; key: string | undefined }[] = []
  const { sent } = await open(page, weeklyTicket(false), () => Promise.resolve(weeklyTicket(true)), undefined, 'Every Friday at 9 am create a ticket in MOCK called TEST - please ignore.')
  await page.route('**/api/v1/drafted-workflows', async route => {
    if (route.request().method() !== 'POST') return route.fallback()
    const body = route.request().postDataJSON() as { words: string }
    requests.push({ words: body.words, key: route.request().headers()['idempotency-key'] })
    await route.fulfill({ status: 503, json: {} })
  })
  await expect(chat(page)).not.toContainText('Which tickets should it find?')
  await expect(chat(page)).toContainText('without asking an Approver')
  await expect(chat(page)).toContainText('going live')
  await chat(page).getByRole('button', { name: 'One reminder ticket' }).click()
  const build = chat(page).getByRole('button', { name: 'Prepare reminder draft' })
  await expect(build).toBeEnabled()
  expect(sent[1]?.text).toBe('One reminder ticket')
  await expect(chat(page)).toContainText('Earlier plan · TEST - please ignore')
  expect(sent[1]?.release_plan).toBeUndefined()
  expect(requests).toEqual([])
  await expect(chat(page)).not.toContainText('look for “No ticket search”')
  await expect(chat(page)).toContainText('Every Friday at 9 am Singapore time')
  await expect(chat(page)).toContainText('MOCK')
  await expect(chat(page).getByRole('button', { name: 'One reminder ticket' })).toHaveCount(0)
  await build.click()
  await expect(chat(page).getByRole('alert')).toBeVisible()
  await build.click()
  await expect.poll(() => requests.length).toBe(2)
  expect(requests[0]?.words).toBe(reminderWords)
  expect(requests[0]?.key).toBeTruthy()
  expect(requests[0]).toEqual(requests[1])
})

test('a reminder missing its time can take one checked time without a search', async ({ page }) => {
  const { sent } = await open(page, weeklyTicket(true, false), () => Promise.resolve(weeklyTicket(true)), undefined, 'Every Friday create a reminder ticket in MOCK called TEST - please ignore.')
  await expect(chat(page).getByRole('button', { name: 'Prepare reminder draft' })).toHaveCount(0)
  await chat(page).getByRole('button', { name: '9 am' }).press('Enter')
  await expect(chat(page).getByRole('button', { name: 'Prepare reminder draft' })).toBeVisible()
  expect(sent[1]?.text).toBe('At 9 am Singapore time.')
  expect(sent[1]?.release_plan).toBeUndefined()
})

test('a reminder without a Jira project asks for one and cannot hand off', async ({ page }) => {
  const partial = weeklyTicket(true)
  await open(page, { ...partial, ticket: { ...partial.ticket, project: null }, draft_words: null }, () => Promise.resolve(weeklyTicket(true)), undefined, 'Every Friday create a reminder ticket called Weekly housekeeping.')
  await expect(chat(page)).toContainText('Which Jira project')
  await expect(chat(page)).not.toContainText('Jira project null')
  await expect(chat(page).getByRole('button', { name: 'Prepare reminder draft' })).toHaveCount(0)
})

test('a recurring ticket can still use a real search or stay inactive after a stale save', async ({ page }) => {
  const { sent } = await open(page, weeklyTicket(false), () => Promise.resolve({ ...weeklyTicket(false), chat_editable: false }), undefined, 'Create one ticket in MOCK every Friday at 9 am.')
  await chat(page).getByText('Use existing tickets', { exact: true }).click()
  await chat(page).getByRole('button', { name: 'Open bugs' }).click()
  await expect(chat(page)).toContainText('couldn’t confirm this card')
  expect(sent[1]?.text).toBe('Open bugs')
  await expect(chat(page).getByRole('button', { name: 'One reminder ticket' })).toHaveCount(0)
})
