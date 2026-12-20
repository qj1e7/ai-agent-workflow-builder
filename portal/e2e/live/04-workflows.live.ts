import { randomUUID } from 'node:crypto'
import type { APIRequestContext, Locator, Page } from '@playwright/test'
import path from 'node:path'
import { expectAccessible } from '../support/axe'
import { MOCK_MODEL, MOCK_MODEL_URL, SettingsApi } from './support/settings'
import type { Backend } from './support/stack'
import { expect, test } from './support/test'
import { devContext, expectReadOnly, openFold, openTab, OUT, shot } from './support/ui'

const heading = (page: Page) => page.getByRole('heading', { level: 1 })
const rowOf = (page: Page, useCaseId: string) => page.locator(`li[data-workflow-id="${useCaseId}"]`)
const ownLink = (row: Locator) => row.getByRole('link', { name: /^(?!Explain )/ })
/** The page's one line on where the workflow stands, under the title row (ADR 0066, point 4). */
/** The quiet line under a live workflow's title: when it runs next, or that it runs by hand. */
const nextRun = (page: Page) => page.getByRole('main').locator('p[data-next-run]')
const line = (page: Page) => page.getByRole('main').locator('div[data-tone]:not([data-change]) > p').first()
/** Versions and runs is a tab, so a test opens it to read it. */
async function open(page: Page, summary: 'History'): Promise<void> {
  await openFold(page, summary)
}
const changeLink = (page: Page) => page.getByRole('link', { name: 'Change schedule', exact: true })
const versionsList = (page: Page) => page.getByRole('list', { name: 'Versions, newest first' })

/** Versions sit beside Recent runs, in view, from the second version on. */
async function openVersions(page: Page): Promise<void> {
  await open(page, 'History')
  await expect(versionsList(page)).toBeVisible()
}
const moreActions = (page: Page) => page.getByRole('button', { name: 'More', exact: true })
const menuItem = (page: Page, name: string) => page.getByRole('menuitem', { name })

/** Opens More with the mouse and picks one item. */
async function pickFromMenu(page: Page, name: string): Promise<void> {
  await moreActions(page).click()
  await menuItem(page, name).click()
}
const VERSION_CHECKER = { card_id: 'crd_version_checker', values: { 'GitHub repository': 'langchain-ai/langgraph', 'Jira project': 'MOCK' } }

async function connectMockModel(baseURL: string): Promise<void> {
  const settings = await SettingsApi.connect(baseURL)
  try {
    if ((await settings.model()).active?.base_url === MOCK_MODEL_URL) return
    const saved = await settings.send<{ status: string }>('alice', 'PUT', '/api/v1/settings/model', { style: 'anthropic', base_url: MOCK_MODEL_URL, model: MOCK_MODEL, api_key: 'p9-live-key-not-real' })
    expect(saved.status, `alice saves the mock model: ${JSON.stringify(saved.body)}`).toBe(200)
    await settings.confirmAddress('bob')
    expect((await settings.model()).active?.base_url, 'the mock model is active').toBe(MOCK_MODEL_URL)
  } finally {
    await settings.dispose()
  }
}

const releaseCheck = (label: string) => ({ name: `p9 ${label} ${randomUUID().slice(0, 6)}`, instruction: 'Check LangGraph for a new release and raise a ticket in MOCK.', agents: [VERSION_CHECKER] })

/** A workflow of alice's that is on: she presses Deploy to live and Bob approves it (ADR 0061). */
async function liveWorkflow(backend: Backend, label: string): Promise<{ id: string; name: string }> {
  const body = releaseCheck(label)
  return { id: await backend.setUpLive('alice', body), name: body.name }
}

/** A workflow of alice's that is still a Draft, as every new one is until Deploy to live. */
async function draftWorkflow(request: APIRequestContext, label: string): Promise<{ id: string; name: string }> {
  const { name, ...rest } = releaseCheck(label)
  const response = await request.post('/api/v1/agent-use-cases', { headers: { 'X-Dev-User': 'alice' }, data: { name, ...rest } })
  expect(response.status(), 'alice makes an agent workflow').toBe(201)
  return { id: ((await response.json()) as { use_case_id: string }).use_case_id, name }
}

// Deploy to live runs the version once before it turns it on, and its agents need a model.
test.beforeAll(async ({ baseURL }) => {
  await connectMockModel(String(baseURL))
})

test('alice opens a workflow from Workflows, presses Run now, and lands on the new run’s page', async ({ browser, backend }, info) => {
  const workflow = await liveWorkflow(backend, 'run now')
  const context = await devContext(browser, 'alice')
  const page = await context.newPage()
  await page.goto('/workflows')
  await expect(heading(page)).toHaveText('Workflows')
  const row = rowOf(page, workflow.id)
  await expect(row).toContainText('Live')
  await expect(ownLink(row)).toContainText(workflow.name)
  await ownLink(row).click()
  await expect(page).toHaveURL(new RegExp(`/workflows/${workflow.id}$`))
  await expect(heading(page)).toHaveText(workflow.name)
  await shot(page, info, 'p9-04-workflow-page')

  await expect(page.getByRole('button', { name: 'Run now' }), 'Run now is the page’s one main button, beside Change').toBeVisible()
  await page.getByRole('button', { name: 'Run now', exact: true }).click()
  await expect(page).toHaveURL(/\/runs\/run_[A-Za-z0-9]+$/)
  const runId = new URL(page.url()).pathname.split('/').at(-1) ?? ''
  const run = await backend.run(runId)
  expect(run.use_case_name).toBe(workflow.name)
  expect(run.started_by).toBe('alice')
  // Going live ran it once as a test, after Bob's yes. One press of Run now adds one real run, the one this page opened.
  const real = (await backend.runs('alice')).filter((r) => r.use_case_name === workflow.name && !r.test)
  expect(real.map((r) => r.run_id)).toEqual([runId])
  await expect(heading(page)).toBeVisible()
  await shot(page, info, 'p9-04-run-now')
  await context.close()
})

test('alice presses Change on a workflow’s page, and its edit card opens in the Home chat and asks the day', async ({ browser, request }) => {
  const workflow = await draftWorkflow(request, 'change')
  const context = await devContext(browser, 'alice')
  const page = await context.newPage()
  await page.goto(`/workflows/${workflow.id}`)
  await expect(heading(page)).toHaveText(workflow.name)
  await pickFromMenu(page, 'Change schedule')
  await expect(page).toHaveURL(/\/\?change=/)
  await expect(page.getByRole('main')).toContainText(`Change ${workflow.name}`)
  await expect(page.getByRole('main')).toContainText('Which day should it run?')
  await context.close()
})

test('alice pauses a workflow from More, its line reads Paused with Resume as the one button, and resuming brings Run now and Pause back', async ({ browser, backend }) => {
  const workflow = await liveWorkflow(backend, 'pause')
  const context = await devContext(browser, 'alice')
  const page = await context.newPage()
  await page.goto(`/workflows/${workflow.id}`)
  await expect(heading(page)).toHaveText(workflow.name)
  await expect(nextRun(page)).toHaveText('Runs only when you press Run now.')
  await expect(page.getByRole('heading', { name: 'Next run', exact: true }), 'the line says the next run, with no section of its own').toHaveCount(0)

  await pickFromMenu(page, 'Pause')
  await expect(line(page)).toHaveText('Paused. It won’t run until you resume it.')
  await expect(page.getByRole('main').locator('span[data-life]').first()).toHaveText('Paused')
  await expect(page.getByRole('button', { name: 'Resume' })).toBeFocused()
  await moreActions(page).click()
  await expect(menuItem(page, 'Pause')).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Run now' }), 'no Run now while it is paused').toHaveCount(0)
  await expect(changeLink(page), 'Change stays beside Resume').toBeVisible()
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: 'Resume' }).click()
  await expect(nextRun(page)).toHaveText('Runs only when you press Run now.')
  await expect(moreActions(page), 'the press that took Resume away hands focus to More').toBeFocused()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('button', { name: 'Run now' }), 'Run now is back as the main button').toBeVisible()
  await expect(menuItem(page, 'Pause')).toBeVisible()
  await context.close()
})

test('every workflow row, every Needs you row on Home and Recent runs row is a target of at least 44 px, at 1440 and 390 px', async ({ browser, backend }) => {
  const workflow = await liveWorkflow(backend, 'targets')
  await backend.checkNow('alice', workflow.id)
  for (const phone of [false, true]) {
    const context = await devContext(browser, 'alice', { phone })
    const page = await context.newPage()
    await page.goto('/workflows')
    await expect(rowOf(page, workflow.id)).toBeVisible()
    const links = page.getByRole('main').locator('li[data-workflow-id] > a')
    const count = await links.count()
    expect(count, 'the page has rows to measure').toBeGreaterThan(0)
    for (let index = 0; index < count; index += 1) {
      const box = await links.nth(index).boundingBox()
      expect(box?.height ?? 0, `row ${String(index)} is at least 44 px tall at ${phone ? 390 : 1440} px`).toBeGreaterThanOrEqual(44)
    }
    await page.goto('/')
    await expect(page.locator('[data-hero]')).toBeVisible()
    const needs = page.getByRole('main').locator('li[data-home-item] > a')
    for (const box of await Promise.all((await needs.all()).map((link) => link.boundingBox()))) expect(box?.height ?? 0, 'a Needs you row on Home is at least 44 px tall').toBeGreaterThanOrEqual(44)
    await page.goto(`/workflows/${workflow.id}`)
    await open(page, 'History')
    const runs = page.getByRole('region', { name: 'Recent runs' }).getByRole('link')
    await expect(runs.first()).toBeVisible()
    for (const box of await Promise.all((await runs.all()).map((link) => link.boundingBox()))) expect(box?.height ?? 0, 'a Recent runs row is at least 44 px tall').toBeGreaterThanOrEqual(44)
    await context.close()
  }
})

test('alice deletes a workflow, it leaves the list, and Undo puts it back', async ({ browser, request }, info) => {
  const { id: useCaseId, name } = await draftWorkflow(request, 'delete')
  const context = await devContext(browser, 'alice')
  const page = await context.newPage()
  await page.goto(`/workflows/${useCaseId}`)
  await expect(heading(page)).toHaveText(name)
  await pickFromMenu(page, 'Delete')
  const dialog = page.getByRole('alertdialog', { name: `Delete ${name}?` })
  await expect(dialog).toBeVisible()
  await expect(dialog).toContainText('its schedule stops')
  await expect(dialog).toContainText('Undo stays in the message that follows.')
  await expect(dialog.getByRole('button', { name: 'Cancel' })).toBeFocused()
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  await expect(dialog).toHaveCount(0)
  await expect(moreActions(page), 'Cancel hands focus back to More').toBeFocused()
  await expect(heading(page)).toHaveText(name)
  await pickFromMenu(page, 'Delete')
  await dialog.getByRole('button', { name: 'Delete workflow' }).click()

  await expect(page).toHaveURL(/\/workflows$/)
  await expect(page.getByRole('button', { name: 'Undo' })).toBeFocused()
  await expect(rowOf(page, useCaseId)).toHaveCount(0)
  await shot(page, info, 'p9-04-deleted')
  await page.getByRole('button', { name: 'Undo' }).click()
  await expect(rowOf(page, useCaseId)).toBeVisible()
  await expect(ownLink(rowOf(page, useCaseId))).toBeFocused()
  await expect(page.getByText('Put back.', { exact: true }).last()).toBeVisible()
  const listed = await request.get('/api/v1/use-cases', { headers: { 'X-Dev-User': 'alice' } })
  expect(((await listed.json()) as { use_cases: { use_case_id: string }[] }).use_cases.map((item) => item.use_case_id)).toContain(useCaseId)
  await context.close()
})

test('bob sees who may approve and the recent runs, with no Run now, Pause or Delete', async ({ browser, backend }, info) => {
  const workflow = await liveWorkflow(backend, 'approver')
  await backend.checkNow('alice', workflow.id)
  const context = await devContext(browser, 'bob')
  const page = await context.newPage()
  await page.goto(`/workflows/${workflow.id}`)
  await expect(heading(page)).toHaveText(workflow.name)
  await openTab(page, 'Steps')
  await expect(page.getByRole('list', { name: 'Steps' }).getByRole('listitem').filter({ hasText: 'Ask an Approver' }), 'the step names who can approve, the reader first').toContainText(/You( or |, |$)/)
  await open(page, 'History')
  await expect(page.getByRole('region', { name: 'Recent runs' }).getByRole('link').first()).toBeVisible()
  for (const name of ['Run now', 'Pause', 'Resume', 'Delete', 'More', 'Change']) await expect(page.getByRole('button', { name })).toHaveCount(0)
  await expectReadOnly(page, 'this workflow')
  await shot(page, info, 'p9-04-approver')
  await page.goto('/workflows')
  await expect(rowOf(page, workflow.id)).toBeVisible()
  await expectReadOnly(page, 'workflows')
  for (const name of ['Run now', 'Pause', 'Resume', 'Delete', 'Discard']) await expect(page.getByRole('main').getByRole('button', { name, exact: true })).toHaveCount(0)
  await context.close()
})

test('the Software watchlist opens on its workflow page, from its row and from its old address', async ({ browser, backend }) => {
  const watchlist = await backend.freshWatchlist('alice')
  const context = await devContext(browser, 'alice')
  const page = await context.newPage()
  await page.goto('/workflows')
  const link = ownLink(rowOf(page, watchlist))
  await expect(link).toContainText('Software watchlist')
  await expect(link).toHaveAttribute('href', `/workflows/${watchlist}`)
  await link.click()
  await expect(page).toHaveURL(new RegExp(`/workflows/${watchlist}$`))
  await expect(heading(page)).toHaveText('Software watchlist')
  await page.goto('/software')
  await expect(page).toHaveURL(new RegExp(`/workflows/${watchlist}$`))
  await expect(heading(page)).toHaveText('Software watchlist')
  await context.close()
})

test('scenario H: alice opens Change, pauses and deletes through the page, every menu step by keyboard', async ({ browser, backend, request }, info) => {
  const workflow = await liveWorkflow(backend, 'scenario h')
  const context = await devContext(browser, 'alice')
  const page = await context.newPage()
  await page.goto(`/workflows/${workflow.id}`)
  await expect(heading(page)).toHaveText(workflow.name)

  const order = await page.evaluate(() => {
    const at = (needle: string) => document.body.innerText.indexOf(needle)
    return ['Change schedule', 'Runs only when you press Run now.', 'Overview', 'Steps', 'Versions and runs'].map(at)
  })
  expect(order.every((place) => place >= 0), 'every part is on the page').toBe(true)
  expect(order, 'the title with Change and Run now beside it, then the state and its schedule, then the tabs, as the prototype orders them').toEqual([...order].sort((a, b) => a - b))
  await expect(page.getByRole('main').getByText('Agents', { exact: true }), 'the agents are on the step line, with no section of their own').toHaveCount(0)
  for (const gone of ['Summary', 'In n8n']) await expect(page.getByRole('button', { name: gone, exact: true }), `no ${gone} tab`).toHaveCount(0)
  await expect(page.getByRole('main')).not.toContainText(/sandbox/i)

  await moreActions(page).focus()
  await expect(moreActions(page)).toHaveAttribute('aria-haspopup', 'menu')
  await expect(moreActions(page)).toHaveAttribute('aria-expanded', 'false')
  await page.keyboard.press('Enter')
  await expect(moreActions(page)).toHaveAttribute('aria-expanded', 'true')
  await expect(menuItem(page, 'Pause'), 'Pause leads the menu').toBeFocused()
  await expect(menuItem(page, 'Change schedule'), 'Change is on the page, so it is not in the menu too').toHaveCount(0)
  await expect(menuItem(page, 'Run now'), 'Run now is on the page, so it is not in the menu too').toHaveCount(0)
  await page.keyboard.press('ArrowDown')
  await expect(menuItem(page, 'Delete'), 'Delete is last').toBeFocused()
  await page.keyboard.press('ArrowDown')
  await expect(menuItem(page, 'Pause'), 'the arrow keys wrap').toBeFocused()
  await page.keyboard.press('End')
  await expect(menuItem(page, 'Delete')).toBeFocused()
  await page.keyboard.press('Home')
  await expect(menuItem(page, 'Pause')).toBeFocused()
  await expectAccessible(page, path.join(OUT, 'axe'), 'workflow-page-menu-open')
  await shot(page, info, 'n16-menu-open')
  await page.keyboard.press('Escape')
  await expect(moreActions(page)).toHaveAttribute('aria-expanded', 'false')
  await expect(moreActions(page), 'Escape returns focus to the button').toBeFocused()

  await changeLink(page).focus()
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(/\/\?change=/)
  await page.goBack()
  await expect(heading(page)).toHaveText(workflow.name)

  await moreActions(page).focus()
  await page.keyboard.press('Enter')
  await expect(menuItem(page, 'Pause')).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(line(page)).toHaveText('Paused. It won’t run until you resume it.')
  await expect(page.getByRole('button', { name: 'Resume' })).toBeFocused()
  await shot(page, info, 'n16-paused')

  await moreActions(page).focus()
  await page.keyboard.press('Enter')
  await page.keyboard.press('End')
  await expect(menuItem(page, 'Delete')).toBeFocused()
  await page.keyboard.press('Enter')
  const dialog = page.getByRole('alertdialog', { name: `Delete ${workflow.name}?` })
  await expect(dialog).toContainText('its schedule stops')
  await expect(dialog.getByRole('button', { name: 'Cancel' }), 'the safe choice has focus').toBeFocused()
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  await expect(moreActions(page)).toBeFocused()
  const kept = await request.get(`/api/v1/use-cases/${workflow.id}`, { headers: { 'X-Dev-User': 'alice' } })
  expect(kept.status(), 'cancelling deleted nothing').toBe(200)

  await page.keyboard.press('Enter')
  await page.keyboard.press('End')
  await page.keyboard.press('Enter')
  await dialog.getByRole('button', { name: 'Delete workflow' }).click()
  await expect(page).toHaveURL(/\/workflows$/)
  await expect(page.getByRole('button', { name: 'Undo' })).toBeFocused()
  await context.close()
})

/** A save from the version in use now, as a page that has just read it sends it. */
async function saveSchedule(request: APIRequestContext, user: string, useCaseId: string, data: Record<string, string>): Promise<void> {
  const headers = { 'X-Dev-User': user }
  const { version } = (await (await request.get(`/api/v1/use-cases/${useCaseId}`, { headers })).json()) as { version: number }
  const response = await request.put(`/api/v1/use-cases/${useCaseId}/schedule`, { headers, data: { ...data, expected_version: version } })
  expect(response.status(), `${user} saves the schedule: ${await response.text()}`).toBe(200)
}

async function undo(request: APIRequestContext, user: string, useCaseId: string, version: number) {
  return request.post(`/api/v1/use-cases/${useCaseId}/versions/${version}/undo`, { headers: { 'X-Dev-User': user }, data: { via: 'chat' } })
}

test('alice’s schedule changes publish versions the page lists read only, an Undo shows as a new version, a stale Undo is refused, and bob reads the same list', async ({ browser, backend, request }, info) => {
  const workflow = await liveWorkflow(backend, 'versions')
  const context = await devContext(browser, 'alice')
  const page = await context.newPage()
  await page.goto(`/workflows/${workflow.id}`)
  await expect(heading(page)).toHaveText(workflow.name)
  await expect(versionsList(page), 'one version shows no list').toHaveCount(0)

  await saveSchedule(request, 'alice', workflow.id, { day: 'weekdays', at: '08:00', via: 'page' })
  await page.reload()
  await openVersions(page)
  const newest = versionsList(page).getByRole('listitem').first()
  await expect(versionsList(page).getByRole('listitem')).toHaveCount(2)
  await expect(newest).toContainText(/Version 2, in use\s*Today, \d{1,2}:\d\d\. Alice set it to run every weekday at 8:00\./)
  await expect(versionsList(page).getByRole('listitem').last()).toContainText('Version 1The version it was set up with.')

  await saveSchedule(request, 'alice', workflow.id, { day: 'monday', at: '08:00', via: 'chat' })
  await page.reload()
  await openVersions(page)
  await expect(newest).toContainText('Version 3, in use')
  await expect(newest).toContainText('Alice changed when it runs from every weekday at 8:00 to every Monday at 8:00.')

  const undone = await undo(request, 'alice', workflow.id, 3)
  expect(undone.status(), `alice undoes version 3 from the chat: ${await undone.text()}`).toBe(200)
  await page.reload()
  await openVersions(page)
  await expect(newest).toContainText('Alice undid version 3, so it runs every weekday at 8:00 again.')
  await expect(nextRun(page)).toContainText('Next run')
  await expect(page.getByRole('button', { name: /^Undo/ }), 'the page only reads: Undo is on the chat’s edit card').toHaveCount(0)

  await saveSchedule(request, 'carol', workflow.id, { day: 'friday', at: '17:30' })
  const stale = await undo(request, 'alice', workflow.id, 4)
  expect(stale.status(), 'an Undo with a later version is refused').toBe(409)
  expect(await stale.json()).toEqual({ detail: 'The workflow changed again since this version, so Undo would throw that change away.' })
  await page.reload()
  await openVersions(page)
  await expect(versionsList(page).getByRole('listitem'), 'the stale Undo published nothing').toHaveCount(5)
  await expect(newest).toContainText('Carol changed when it runs from every weekday at 8:00 to every Friday at 17:30.')

  const bobContext = await devContext(browser, 'bob')
  const bob = await bobContext.newPage()
  await bob.goto(`/workflows/${workflow.id}`)
  await openVersions(bob)
  await expect(versionsList(bob).getByRole('listitem')).toHaveCount(5)
  await expect(bob.getByRole('button', { name: /^Undo/ })).toHaveCount(0)
  await expectReadOnly(bob, 'this workflow')

  for (const [who, reader] of [['alice', page], ['bob', bob]] as const) {
    for (const width of [1920, 1280, 900, 390]) {
      await reader.setViewportSize({ width, height: 900 })
      await versionsList(reader).scrollIntoViewIfNeeded()
      const widths = await reader.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.clientWidth])
      expect(widths[0], `${who}’s page does not scroll sideways at ${width} px`).toBeLessThanOrEqual(widths[1] ?? 0)
      await shot(reader, info, `r6-versions-${who}-${width}`)
    }
  }
  await expectAccessible(page, path.join(OUT, 'axe'), 'workflow-page-versions')
  await bobContext.close()
  await context.close()
})

// The page no longer has a schedule editor: Change opens the Planner's edit card. A save from an old read is still refused by the platform.
for (const draft of [false, true]) {
  test(`a schedule saved from an old read of ${draft ? 'a draft' : 'a live workflow'} is refused, says so, and keeps carol’s schedule`, async ({ backend, request }) => {
    const workflow = draft ? await draftWorkflow(request, 'changed since') : await liveWorkflow(backend, 'changed since')
    const headers = { 'X-Dev-User': 'alice' }
    const read = (await (await request.get(`/api/v1/use-cases/${workflow.id}`, { headers })).json()) as { version: number; schedule: unknown }
    await saveSchedule(request, 'carol', workflow.id, { day: 'friday', at: '17:30' })
    const stale = await request.put(`/api/v1/use-cases/${workflow.id}/schedule`, { headers, data: { day: 'monday', at: '09:00', expected_version: read.version, expected_schedule: read.schedule, via: 'page' } })
    expect(stale.status(), 'alice’s save from the old read is refused').toBe(409)
    expect(await stale.json()).toEqual({ detail: 'Changed since you opened it. Nothing was saved.' })
    const kept = await request.get(`/api/v1/use-cases/${workflow.id}`, { headers })
    const view = (await kept.json()) as { version: number; schedule: { day: string; owner_name: string } }
    expect([view.version, view.schedule.day, view.schedule.owner_name], 'alice’s stale save changed nothing').toEqual([draft ? 1 : 2, 'friday', 'Carol'])
  })
}

for (const phone of [false, true]) {
  test(`the workflow page passes WCAG 2.2 AA, keeps reduced motion calm and does not scroll sideways at ${phone ? '390' : '1440'} px`, async ({ browser, backend }, info) => {
    const workflow = await liveWorkflow(backend, phone ? 'phone' : 'desktop')
    const context = await devContext(browser, 'alice', { phone, reducedMotion: true })
    const page = await context.newPage()
    await page.goto(`/workflows/${workflow.id}`)
    await expect(heading(page)).toHaveText(workflow.name)
    await page.waitForFunction(() => document.getAnimations().length === 0)
    await expectAccessible(page, path.join(OUT, 'axe'), `workflow-page-${phone ? 'phone' : 'desktop'}`)
    await moreActions(page).click()
    await expect(menuItem(page, 'Delete')).toBeVisible()
    const animating = await page.evaluate(() => document.getAnimations().filter((a) => a.effect?.getTiming().iterations === Infinity).length)
    expect(animating, 'no infinite animation runs under reduced motion').toBe(0)
    await expectAccessible(page, path.join(OUT, 'axe'), `workflow-page-menu-${phone ? 'phone' : 'desktop'}`)
    for (const name of ['Pause', 'Delete']) {
      const box = await page.getByRole('menuitem', { name }).first().boundingBox()
      expect(box?.height ?? 0, `${name} is at least 44 px tall`).toBeGreaterThanOrEqual(44)
    }
    for (const control of [moreActions(page), changeLink(page), page.getByRole('button', { name: 'Run now', exact: true })]) {
      const box = await control.boundingBox()
      // Change and Run now are 39 px high in a wide window and 44 px on a phone; More is Direction B's 34 px dots button, 44 px on a phone (ADR 0081).
      const wide = control === undefined ? 39 : 34
      expect(box?.height ?? 0, `More, Change and Run now are at least ${phone ? '44' : '34'} px tall`).toBeGreaterThanOrEqual(phone ? 44 : wide)
    }
    const widths = await page.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.clientWidth])
    expect(widths[0], 'the page does not scroll sideways').toBeLessThanOrEqual(widths[1] ?? 0)
    await shot(page, info, `n16-workflow-${phone ? 'phone' : 'desktop'}`)
    await context.close()
  })
}

test('Escape on the delete dialog closes it at once, and the next Enter keeps focus in the menu it opens', async ({ browser, request }) => {
  test.setTimeout(120_000)
  const workflow = await draftWorkflow(request, 'escape')
  const context = await devContext(browser, 'alice')
  const page = await context.newPage()
  await page.goto(`/workflows/${workflow.id}`)
  await expect(heading(page)).toHaveText(workflow.name)
  const dialog = page.getByRole('alertdialog')
  for (const round of [1, 2, 3, 4, 5, 6, 7, 8]) {
    await moreActions(page).focus()
    await page.keyboard.press('Enter')
    await page.keyboard.press('End')
    await expect(menuItem(page, 'Delete'), `round ${round}: Delete has focus`).toBeFocused()
    await page.keyboard.press('Enter')
    await expect(dialog.getByRole('button', { name: 'Cancel' }), `round ${round}: Cancel has focus`).toBeFocused()
    await page.keyboard.press('Escape')
    await page.keyboard.press('Enter')
    // A draft's More lists Change first (ADR 0066), so a menu that opens puts focus on Change.
    await expect(menuItem(page, 'Change schedule'), `round ${round}: the menu opened and has focus`).toBeFocused()
    await page.waitForTimeout(250)
    await expect(dialog, `round ${round}: the dialog stayed closed`).toHaveCount(0)
    await expect(menuItem(page, 'Change schedule'), `round ${round}: nothing took focus out of the menu`).toBeFocused()
    await page.keyboard.press('Escape')
    await expect(moreActions(page)).toBeFocused()
  }
  const kept = await request.get(`/api/v1/use-cases/${workflow.id}`, { headers: { 'X-Dev-User': 'alice' } })
  expect(kept.status(), 'cancelling deleted nothing').toBe(200)
  await context.close()
})
