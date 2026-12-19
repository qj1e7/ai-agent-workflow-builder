import type { Locator, Page } from '@playwright/test'
import { connectMockModel } from './support/settings'
import { SettingsApi } from './support/settings'
import type { Backend } from './support/stack'
import { expect, test } from './support/test'
import { devContext, needsHeadingCount, needsOnHome } from './support/ui'
import { askAndWait, editCard, scheduledWorkflow, tag } from './support/edit'

/**
 * The checkable parts of docs/design/ai-native-principles.md, run on each state of a screen. A failure names the principle it broke.
 * Every later screen change adds its states here.
 */

interface Capability {
  id: string
  plain: string
  state: 'ready' | 'needs_setup' | 'down' | 'planned' | 'unsupported'
}

const main = (page: Page) => page.getByRole('main')
const box = (page: Page) => page.getByLabel('Ask, or describe a task')

async function ask(page: Page, text: string): Promise<void> {
  await box(page).fill(text)
  await box(page).press('Enter')
}

/** Principle 3: one primary action per state. */
async function onePrimary(page: Page, state: string): Promise<void> {
  const primaries = await main(page).locator('[class*="_primary_"]:visible').count()
  expect(primaries, `Principle 3 (one primary action): ${state} shows ${String(primaries)} primary buttons`).toBeLessThanOrEqual(1)
}

/**
 * Principle 5: no claim the system can't back. The one "Sent to" allowed is the line under a waiting gate, which shows only after
 * the platform's own event says the request is in Teams.
 */
async function noOverclaim(page: Page, state: string): Promise<void> {
  const backed = await main(page).locator('[data-sent]').allInnerTexts()
  const words = backed.reduce((left, sent) => left.replace(sent, ''), await main(page).innerText())
  expect(words, `Principle 5 (never claim more than the platform can do): ${state} says "Sent"`).not.toMatch(/\bSent to\b|\bWe sent\b/)
  expect(words, `Principle 5: ${state} says "all tickets"`).not.toMatch(/\ball (the )?tickets\b/i)
  expect(words, `Principle 7 (honest states): ${state} says a retired phrase`).not.toMatch(/follow it on Home|Check what I understood/)
}

/** Principle 9: a button that can't work is replaced by its reason. The Send button is the one control that waits for words. */
async function noDeadButtons(page: Page, state: string): Promise<void> {
  // A button busy with its spinner, such as Save while the card reads the workflow again, is working, not dead. One still busy when
  // the wait ends is counted as dead (12 Dec).
  await expect(main(page).locator('button[aria-busy="true"]'), `${state}: a busy button finishes`).toHaveCount(0)
  const dead = await main(page).locator('button[aria-disabled="true"]:not([aria-label="Send"]), button:disabled:not(textarea)').count()
  expect(dead, `Principle 9 (the person stays in control): ${state} shows ${String(dead)} dead buttons`).toBe(0)
}

/**
 * Principle 4: a part the Planner can't do or didn't follow is still named above the card once the rest is drafted (ADR 0057), in one
 * line that says to check it, since the drafter may have built it. The answer never says nothing is unclear while it does.
 */
async function noPartDropped(answer: Locator, part: string, state: string): Promise<void> {
  await expect(answer.locator('[data-draft-pill]'), `${state}: the rest of the request is drafted`).toHaveText('Draft', { timeout: 90_000 })
  await expect(answer, `Principle 4 (no part dropped): ${state} doesn’t name the part`).toContainText(`The Planner wasn’t sure about “${part}”. Check that the steps cover it.`)
  await expect(answer.getByRole('list', { name: 'Each part of your request' }), `Principle 5: ${state} still says the Planner can’t do a part the draft may hold`).toHaveCount(0)
  await expect(answer, `Principle 4: ${state} says nothing is unclear while a part is left to check`).not.toContainText('Nothing is unclear')
}

/** Principle 5: the "I can" lists name only what the platform's registry says is ready. */
async function listsMatchTheRegistry(page: Page, registry: readonly Capability[], state: string): Promise<void> {
  const ready = new Set(registry.filter((entry) => entry.state === 'ready').map((entry) => entry.plain))
  const notReady = new Set(registry.filter((entry) => entry.state !== 'ready').map((entry) => entry.plain))
  const canColumn = main(page).locator('div:has(> h3:text-is("I can")) > ul > li')
  for (const item of await canColumn.allInnerTexts()) {
    expect(ready.has(item.trim()), `Principle 5 (one registry): ${state} lists "${item.trim()}" under I can, but the registry does not say Ready`).toBe(true)
    expect(notReady.has(item.trim()), `Principle 5: ${state} lists a capability that is not Ready`).toBe(false)
  }
}

let jiraIsOff = false

/** With `on` false, Jira stops answering, so one item sits in Alice's Needs you. */
async function jiraAnswers(backend: Backend, on: boolean): Promise<void> {
  jiraIsOff = !on
  await backend.post('alice', '/api/v1/dev/practice-jira/answering', { answering: on })
  await backend.post('alice', '/api/v1/settings/connections/jira/check')
}

// A test that fails puts Jira right as well. With Jira off, the checks before Deploy to live refuse every workflow after it.
test.afterEach(async ({ backend }) => {
  if (jiraIsOff) await jiraAnswers(backend, true)
})

async function allRules(page: Page, registry: readonly Capability[], state: string): Promise<void> {
  await onePrimary(page, state)
  await noOverclaim(page, state)
  await noDeadButtons(page, state)
  if (registry.length > 0) await listsMatchTheRegistry(page, registry, state)
}

test.beforeAll(async ({ baseURL }) => {
  await connectMockModel(String(baseURL))
})

test('Home keeps the design rules in each of its states', async ({ browser, backend }) => {
  test.slow()
  const { capabilities } = await backend.get<{ capabilities: Capability[] }>('alice', '/api/v1/capabilities')
  await backend.waitingRun('alice')
  await jiraAnswers(backend, false)
  const context = await devContext(browser, 'alice')
  const page = await context.newPage()
  await page.goto('/')
  await expect(box(page)).toBeVisible()
  await allRules(page, capabilities, 'Alice’s Home')

  await ask(page, 'What can you do?')
  await expect(main(page).getByRole('heading', { name: 'What I can do' })).toBeVisible()
  await allRules(page, capabilities, 'the abilities answer')

  await ask(page, 'Check my workflows')
  await expect(main(page).getByRole('region', { name: 'Conversation' }).getByRole('list', { name: 'Your workflows' })).toBeVisible()
  await allRules(page, capabilities, 'the Check my workflows answer')

  await ask(page, 'What needs me?')
  await expect(main(page)).toContainText(/things? needs? you\./)
  await allRules(page, capabilities, 'the What needs me answer')

  // ADR 0057: only a question gets the can't answer. A task with a part the Planner can't do is drafted, under that part's cross.
  const cant = await askAndWait(page, 'What can you do with email?')
  await expect(cant.getByRole('heading', { name: 'What I can’t do yet' })).toBeVisible()
  await expect(cant).toContainText('I can’t send email yet.')
  await allRules(page, capabilities, 'the can’t answer')

  // An email is no longer a can't once drafted, since the draft sends it (#457), so the part the draft can't do is a Confluence update.
  const confluence = await askAndWait(page, 'Every Friday, update the Confluence page with the list of tickets we closed this week')
  await noPartDropped(
    confluence,
    'update the Confluence page with the list of tickets we closed this week',
    'a drafted card with a can’t',
  )
  await allRules(page, capabilities, 'a drafted card with a can’t')

  const colours = await askAndWait(page, 'Every Friday at 5pm, find bug tickets in MOCK with no update for 10 days and create one ticket that lists them. Colour them by team.')
  await noPartDropped(colours, 'Colour them by team', 'a drafted card with a clause it didn’t follow')
  await allRules(page, capabilities, 'a drafted card with a cross')
  await context.close()
})

/** Principle 4 on the edit card: a part it can't do keeps its cross, and the card never says the whole change is ready while one does. */
async function editKeepsEveryPart(answer: Locator, state: string): Promise<void> {
  await expect(answer.locator('[data-mark="no"]'), `Principle 4 (no part dropped): ${state} shows no cross`).not.toHaveCount(0)
  await expect(answer, `Principle 4: ${state} says the whole change is ready while a part has a cross`).not.toContainText('Nothing changes until you save it.')
}

test('the edit card keeps the design rules in each of its states', async ({ browser, backend }) => {
  const morning = await scheduledWorkflow(backend, `Morning check ${tag()}`, { day: 'weekdays', at: '08:00' })
  const context = await devContext(browser, 'alice')
  const page = await context.newPage()
  await page.goto('/')
  const rules = async (state: string) => {
    await onePrimary(page, state)
    await noOverclaim(page, state)
    await noDeadButtons(page, state)
  }

  const hour = await askAndWait(page, `make the ${morning.name} run at 9`)
  await expect(editCard(hour)).toContainText('At 9:00 or 21:00?')
  await rules('the edit card asking for the time')

  const days = await askAndWait(page, `make the ${morning.name} run on Mondays and Thursdays`)
  await expect(editCard(days)).toContainText('I can only set one day.')
  await editKeepsEveryPart(days, 'the edit card with two days')
  await rules('the edit card holding Save for two days')

  const unread = await askAndWait(page, `make the ${morning.name} run on Mondays in the afternoon`)
  await expect(editCard(unread)).toBeVisible()
  await editKeepsEveryPart(unread, 'the edit card with words it didn’t follow')
  await rules('the edit card with a cross')

  const rename = await askAndWait(page, `rename the ${morning.name} to Daily tickets`)
  await expect(rename).toContainText('From the chat I can only change when')
  await rules('the answer to a change the chat can’t make')

  const ready = await askAndWait(page, `make the ${morning.name} run on Mondays only`)
  await expect(editCard(ready)).toContainText('Mon 8:00')
  await rules('the edit card ready to save')
  await editCard(ready).getByRole('button', { name: 'Save change' }).click()
  await expect(editCard(ready)).toContainText('Saved as version 3.')
  await rules('the edit card once saved')
  await editCard(ready).getByRole('button', { name: /^Undo/ }).click()
  await expect(editCard(ready)).toContainText('Back to ')
  await rules('the edit card once undone')
  await context.close()
})

const rail = (page: Page) => page.getByRole('navigation', { name: 'Browse' }).filter({ visible: true })

/** The count a rail item's accessible name carries, such as "Home, 2 things need you". No count is 0. */
async function railCount(page: Page, label: string): Promise<number> {
  const name = (await rail(page).getByRole('link', { name: new RegExp(`^${label}`) }).getAttribute('aria-label')) ?? ''
  return Number(/, (\d+) (?:thing needs|things need) you$/.exec(name)?.[1] ?? 0)
}

test('Needs you counts the same on Home’s rail item, Home’s heading, its rows, the strip and the Planner’s answer, and Workflows shows no Needs you', async ({ browser, backend }) => {
  await backend.waitingRun('alice')
  await jiraAnswers(backend, false)
  const context = await devContext(browser, 'alice')
  const page = await context.newPage()
  await page.goto('/')
  const total = await needsOnHome(page)
  expect(await needsHeadingCount(page), 'Principle 7 (one source per fact): the number in the Needs you heading is its rows').toBe(total)
  expect(await railCount(page, 'Home'), 'Principle 7: Home’s count on the rail is the Needs you count').toBe(total)

  await ask(page, 'What needs me?')
  await expect(main(page), 'Principle 7: the Planner’s answer').toContainText(`${String(total)} ${total === 1 ? 'thing needs' : 'things need'} you`)
  const strip = main(page).getByRole('region', { name: 'Needs you', exact: true })
  await expect(strip, 'Principle 7: the strip is there while something needs her').toBeVisible()
  const more = (await strip.getByRole('button', { name: /more that need you/ }).count()) === 0 ? 0 : Number((await strip.getByRole('button', { name: /more that need you/ }).innerText()).replace(/\D/g, ''))
  expect(more + 1, 'Principle 7: the strip’s N more plus the one it names is the count everywhere').toBe(total)

  await rail(page).getByRole('link', { name: /^Workflows/ }).click()
  await expect(page.getByRole('main').getByRole('heading', { level: 1, name: 'Workflows' })).toBeVisible()
  await expect(main(page).getByRole('list', { name: 'Workflows' }), 'the list of workflows is drawn').toBeVisible()
  await expect(main(page).getByRole('heading', { name: /^Needs you/ }), 'ADR 0066: Workflows has no Needs you section').toHaveCount(0)
  await expect(main(page).locator('li[data-home-item]'), 'ADR 0066: no Needs you row on Workflows').toHaveCount(0)
  expect(await railCount(page, 'Workflows'), 'ADR 0081: only Home’s and Approvals’ rail items have a count').toBe(0)
  expect(await railCount(page, 'Home'), 'Principle 7: Home’s count stays on the rail while she is on Workflows').toBe(total)

  await page.goto('/software')
  await expect(page.getByRole('heading', { level: 1, name: 'Software watchlist' })).toBeVisible()
  await expect(main(page).getByRole('status').filter({ hasText: /^Loading/ })).toHaveCount(0)
  const watched = await main(page).locator('li[data-status]').count()
  expect(watched, 'Principle 7: the page lists the rows').toBeGreaterThan(0)
  const line = await main(page).locator('[data-count-line]').innerText()
  const said = (part: RegExp) => Number(part.exec(line)?.[1] ?? 0)
  const withPill = (...words: readonly string[]) => main(page).locator('li[data-status]').filter({ has: page.locator('span[class*="pill"]').filter({ hasText: new RegExp(`^(${words.join('|')})$`) }) }).count()
  expect(said(/(\d+) ha(?:s|ve) a newer version/), `Principle 7: the count line "${line}" counts every row whose pill says Newer out`).toBe(await withPill('Newer out'))
  expect(said(/(\d+) can’t be found/), `Principle 7: the count line "${line}" counts every row whose pill says Can’t find`).toBe(await withPill('Can’t find'))
  expect(said(/(\d+) can’t be checked/), `Principle 7: the count line "${line}" counts every row whose pill says Can’t check`).toBe(await withPill('Can’t check'))
  expect(said(/(\d+) (?:is|are) up to date/), `Principle 7: the count line "${line}" counts every row whose pill says Up to date`).toBe(await withPill('Up to date'))
  expect(said(/(\d+) watching/), `Principle 7: the count line "${line}" counts every row whose pill says Watching`).toBe(await withPill('Watching'))
  await context.close()
})

test('an Approver who is not an Operator has his Needs you count in his heading and on Home in the rail, and Workflows has none', async ({ browser, backend }) => {
  await backend.waitingRun('alice')
  const context = await devContext(browser, 'bob')
  const page = await context.newPage()
  await page.goto('/')
  const onHome = Number((await main(page).getByRole('heading', { level: 1 }).innerText()).replace(/\D/g, ''))
  expect(onHome, 'his heading counts what needs him').toBeGreaterThan(0)
  expect(await railCount(page, 'Home'), 'Principle 7: Home’s count on the rail is the number in his heading').toBe(onHome)
  expect(await needsOnHome(page), 'Principle 7: his heading and the Needs you rows on Home, with the rest its note counts, agree').toBe(onHome)
  await rail(page).getByRole('link', { name: /^Workflows/ }).click()
  await expect(page).toHaveURL(/\/workflows$/)
  await expect(main(page).getByRole('heading', { name: /^Needs you/ }), 'ADR 0066: Workflows has no Needs you section').toHaveCount(0)
  await expect(main(page).locator('li[data-home-item]'), 'ADR 0066: no Needs you row on Workflows').toHaveCount(0)
  expect(await railCount(page, 'Workflows'), 'ADR 0081: only Home’s and Approvals’ rail items have a count').toBe(0)
  await context.close()
})

test('Approvals counts the same on its rail item and its Waiting for you list, and Home’s count does not change on it', async ({ browser, backend }) => {
  await backend.waitingRun('alice')
  const context = await devContext(browser, 'bob')
  const page = await context.newPage()
  await page.goto('/')
  // Alice's run waits for Bob, so the rail's Approvals count shows once Home's list has loaded. Read the counts only then.
  await expect(rail(page).getByRole('link', { name: /^Approvals/ })).toHaveAttribute('aria-label', /(?:thing waits|things wait) for you$/)
  const onHome = await railCount(page, 'Home')
  const waiting = async () => Number(/, (\d+) (?:thing waits|things wait) for you$/.exec((await rail(page).getByRole('link', { name: /^Approvals/ }).getAttribute('aria-label')) ?? '')?.[1] ?? 0)
  const asked = await waiting()
  await rail(page).getByRole('link', { name: /^Approvals/ }).click()
  await expect(page).toHaveURL(/\/approvals$/)
  await expect(main(page).getByRole('heading', { name: 'Waiting for you' })).toBeVisible()
  await expect(main(page).getByRole('heading', { name: 'You asked' })).toBeVisible()
  await expect(main(page).getByRole('status').filter({ hasText: /^Loading/ })).toHaveCount(0)
  expect(await main(page).locator('li[data-home-item]').count(), 'Principle 7: the rail’s Approvals count is the rows of Waiting for you').toBe(asked)
  expect(await railCount(page, 'Home'), 'Principle 7: Home’s count is the same on Approvals').toBe(onHome)
  await context.close()
})

test('with the AI model off, Home shows no dead button and still follows the rules', async ({ browser, baseURL }) => {
  const settings = await SettingsApi.connect(String(baseURL))
  try {
    if ((await settings.model()).active !== null) await settings.send('alice', 'DELETE', '/api/v1/settings/model')
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    await page.goto('/')
    await expect(main(page).getByRole('link', { name: 'Connect a model' })).toBeVisible()
    await allRules(page, [], 'the offline Home')
    await context.close()
  } finally {
    await settings.dispose()
    await connectMockModel(String(baseURL))
  }
})

/** Principles 5 and 7: a declined run never claims a write. No "created", no "Sent" and no ticket link. */
async function noWriteClaimed(scope: Locator, state: string): Promise<void> {
  await expect(scope.first(), `Principles 5 and 7 (a declined run never claims a write): ${state} is not there`).toBeVisible()
  const words = (await scope.allInnerTexts()).join('\n')
  expect(words, `Principles 5 and 7 (a declined run never claims a write): ${state} says "created"`).not.toMatch(/\bcreated\b/i)
  expect(words, `Principle 5 (never claim more than the platform can do): ${state} says "Sent"`).not.toMatch(/\bSent\b/)
  expect(await scope.locator('a[href*="/jira/"]').count(), `Principles 5 and 7: ${state} links a ticket`).toBe(0)
}

test('a declined run never claims a write, on its page, in its chat, on Workflows or on the watchlist', async ({ browser, backend }) => {
  const { runId, approvalId } = await backend.waitingRun('alice')
  const { digest } = await backend.get<{ digest: string }>('bob', `/api/v1/approvals/${approvalId}`)
  await backend.post('bob', `/api/v1/approvals/${approvalId}/decisions`, { step: 0, verdict: 'decline', digest, reason: 'Wrong version' }, undefined, [201])
  await backend.waitForState(runId, ['rejected'])
  for (const user of ['alice', 'bob']) {
    const context = await devContext(browser, user)
    const page = await context.newPage()
    await page.goto(`/runs/${runId}`)
    await expect(page.getByRole('heading', { level: 1 }), 'the page is named for the workflow').toHaveText('Software watchlist')
    await expect(page.locator('[data-run-pill]')).toHaveText('Declined')
    await expect(main(page), 'its decision says who declined and that nothing was written').toContainText(/Declined by Bob (at|on \w{3} \d{1,2} \w{3} at) \d{1,2}:\d{2}: Wrong version\. Nothing was written\./)
    await expect(page.locator('summary', { hasText: /^(?:Run history|Details and history) \(\d+ updates?\)$/ })).toBeVisible()
    await noWriteClaimed(main(page), `the declined run’s page and chat, as ${user}`)
    await page.goto('/workflows')
    await noWriteClaimed(main(page).locator('li[data-workflow-id]').filter({ hasText: 'Declined by Bob' }), `the declined run’s Workflows row, as ${user}`)
    await page.goto('/software')
    await page.locator('li[data-status="behind"] a').first().click()
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('LangGraph')
    await noWriteClaimed(main(page).filter({ hasText: 'Declined by Bob.' }), `the software page of the declined check, as ${user}`)
    await context.close()
  }
})

/**
 * ADR 0066, point 4, last paragraph: a run's page leads with what happened and has no more than one primary button. A run waiting
 * for an Approver has Approve for the Approver who may decide and none for its author, and a run that is over has none. No state has
 * an In n8n tab. A stopped run's one button is covered by its unit tests and the run page spec, which stop a run on purpose.
 */
test('a run’s page has at most one primary button in each of its states, and no In n8n tab', async ({ browser, backend }) => {
  const { runId, approvalId } = await backend.waitingRun('alice')
  const view = async (user: string, state: string, primaries: number | null) => {
    const context = await devContext(browser, user)
    const page = await context.newPage()
    await page.goto(`/runs/${runId}`)
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
    await expect(page.locator('[data-run-pill]')).toBeVisible()
    await onePrimary(page, state)
    if (primaries !== null) expect(await main(page).locator('[class*="_primary_"]:visible').count(), `${state}: its primary buttons`).toBe(primaries)
    await noDeadButtons(page, state)
    await noOverclaim(page, state)
    await expect(main(page).getByRole('group', { name: 'View' }), `${state}: no tabs`).toHaveCount(0)
    await expect(main(page).getByRole('button', { name: 'In n8n', exact: true }), `${state}: no In n8n tab`).toHaveCount(0)
    await expect(main(page), `${state}: no retired words`).not.toContainText(/test run|practice run|sandbox/i)
    await context.close()
  }
  await view('alice', 'a run waiting for approval, as its author', 0)
  await view('bob', 'a run waiting for approval, as an Approver who may decide', 1)
  const { digest } = await backend.get<{ digest: string }>('bob', `/api/v1/approvals/${approvalId}`)
  await backend.post('bob', `/api/v1/approvals/${approvalId}/decisions`, { step: 0, verdict: 'decline', digest, reason: 'Wrong version' }, undefined, [201])
  await backend.waitForState(runId, ['rejected'])
  // A declined check offers Check again as its one button, so only the at-most-one rule applies.
  await view('alice', 'a declined run', null)
})

/**
 * ADR 0066, point 4: a workflow's page has one button for each state, and the rest is in More. Each state runs the rules, so a second
 * primary button, a dead button or a claim the platform can't back fails here by the principle it breaks.
 */
test('a workflow’s page has at most one primary button in each of its states, and the one the state asks for', async ({ browser, backend }) => {
  test.slow()
  const useCaseId = await backend.setUpLive('alice', {
    name: `Page states ${tag()}`,
    instruction: 'Check LangGraph for a new release and raise a ticket in MOCK.',
    agents: [{ card_id: 'crd_version_checker', values: { 'GitHub repository': 'langchain-ai/langgraph', 'Jira project': 'MOCK' } }],
  })
  const { runId } = await backend.waitingRun('alice')
  const alice = await devContext(browser, 'alice')
  const page = await alice.newPage()
  const primaryOf = async () => (await main(page).locator('[class*="_primary_"]:visible').allInnerTexts()).map((label) => label.trim())
  const more = main(page).getByRole('button', { name: 'More', exact: true })

  await page.goto(`/workflows/${useCaseId}`)
  await expect(more).toBeVisible()
  await allRules(page, [], 'a live workflow, last run fine, as Alice')
  expect(await primaryOf(), 'Live, last run fine: Run now, with Change beside it').toEqual(['Run now'])
  await more.click()
  await allRules(page, [], 'a live workflow with More open')
  await page.keyboard.press('Escape')

  await backend.post('alice', `/api/v1/use-cases/${useCaseId}/pause`, {})
  await page.reload()
  await expect(main(page).getByRole('button', { name: 'Resume' })).toBeVisible()
  await allRules(page, [], 'a workflow paused by an Operator')
  expect(await primaryOf(), 'Paused by an Operator: Resume').toEqual(['Resume'])
  await backend.post('alice', `/api/v1/use-cases/${useCaseId}/resume`, {})

  const bob = await devContext(browser, 'bob')
  const bobPage = await bob.newPage()
  await bobPage.goto(`/workflows/${useCaseId}`)
  await expect(bobPage.getByRole('heading', { level: 1 })).toBeVisible()
  await allRules(bobPage, [], 'a live workflow as an Approver who is not an Operator')
  await expect(main(bobPage).locator('[class*="_primary_"]:visible'), 'an Approver has no button on a calm page').toHaveCount(0)

  // The watchlist's check waits at its Ask an Approver step: Alice may open the run, and Bob may decide it.
  const check = (await backend.run(runId)).use_case_id
  await page.goto(`/workflows/${check}`)
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
  await allRules(page, [], 'the watchlist with a run waiting, as Alice')
  await bobPage.goto(`/workflows/${check}`)
  await expect(bobPage.getByRole('heading', { level: 1 })).toBeVisible()
  await allRules(bobPage, [], 'the watchlist with a run waiting, as Bob')
  expect(await main(bobPage).locator('[class*="_primary_"]:visible').allInnerTexts(), 'a run waits for him: Review and decide').toEqual(['Review and decide'])
  await backend.declineWaitingChecks(check)
  await bob.close()
  await alice.close()
})

/**
 * ADR 0066, point 2: a draft has one button, Send for approval, and no Test run. Each state a draft's page can be in runs the rules, so a
 * second primary button, a dead button or a claim the platform can't back fails here by the principle it breaks. A draft that practice
 * stopped (a failed case, or no answer) needs practice copies this stack lacks, so unit tests hold those states.
 */
test('a draft’s page has one primary button in each of its states, and no Test run', async ({ browser, backend }) => {
  test.slow()
  const made = await backend.post<{ use_case_id: string }>(
    'alice',
    '/api/v1/agent-use-cases',
    { name: `Draft states ${tag()}`, instruction: 'Check LangGraph for a new release and raise a ticket in MOCK.', agents: [{ card_id: 'crd_version_checker', values: { 'GitHub repository': 'langchain-ai/langgraph', 'Jira project': 'MOCK' } }], schedule: { day: 'monday', at: '09:00' } },
    undefined,
    [201],
  )
  const alice = await devContext(browser, 'alice')
  const page = await alice.newPage()
  const primaryOf = async () => (await main(page).locator('[class*="_primary_"]:visible').allInnerTexts()).map((label) => label.trim())

  await page.goto(`/workflows/${made.use_case_id}`)
  await expect(main(page).getByRole('button', { name: 'Send for approval', exact: true })).toBeVisible()
  await allRules(page, [], 'a draft, as Alice')
  expect(await primaryOf(), 'Draft: Send for approval').toEqual(['Send for approval'])
  await expect(main(page).getByRole('button', { name: 'Test run' }), 'a draft has no Test run').toHaveCount(0)

  const bob = await devContext(browser, 'bob')
  const bobPage = await bob.newPage()
  await bobPage.goto(`/workflows/${made.use_case_id}`)
  await expect(bobPage.getByRole('heading', { level: 1 })).toBeVisible()
  await allRules(bobPage, [], 'a draft, as an Approver who is not an Operator')
  await expect(main(bobPage).locator('[class*="_primary_"]:visible'), 'an Approver has no button on a draft').toHaveCount(0)

  await main(page).getByRole('button', { name: 'Send for approval', exact: true }).click()
  await expect(main(page), 'with approval on, it waits for an Approver').toContainText('Waiting for an Approver. You can’t approve your own draft.', { timeout: 30_000 })
  await onePrimary(page, 'a draft waiting for approval, as Alice')
  await noDeadButtons(page, 'a draft waiting for approval, as Alice')
  expect(await primaryOf(), 'Waiting for approval: its author has none').toEqual([])
  await bob.close()
  await alice.close()
})

/** The words a state had before the sketch. They are gone from every page, so a state reads one way everywhere. */
const RETIRED_STATE_WORDS = /\bNew version\b|\bNot checked yet\b|\bTicket waiting for a yes\b|\bNothing newer yet\b|\bSoftware we watch\b|\bWaiting on others\b|\bRecent activity\b/

test('Workflows, a workflow, the Watchlist and a software page keep the design rules, and a state reads the same on the list and on the page', async ({ browser, backend }) => {
  await backend.waitingRun('alice')
  const context = await devContext(browser, 'alice')
  const page = await context.newPage()
  const rules = async (state: string) => {
    await onePrimary(page, state)
    await noOverclaim(page, state)
    await noDeadButtons(page, state)
    expect(await main(page).innerText(), `Principle 7 (one source per fact): ${state} uses a retired state word`).not.toMatch(RETIRED_STATE_WORDS)
  }

  await page.goto('/workflows')
  const row = main(page).locator('li[data-workflow-id]').filter({ hasText: 'Software watchlist' })
  await expect(row).toContainText(/Last run\s*Today \d+:\d\d\s*·\s*Waiting for approval/)
  await rules('Workflows')
  const onList = (await row.locator('span[data-life]').innerText()).trim()
  await row.getByRole('link', { name: /^(?!Explain )/ }).click()
  await expect(page).toHaveURL(/\/workflows\/[^/?]+$/)
  await expect(main(page).locator('li[data-status]').first()).toBeVisible()
  await rules('the Watchlist')

  const pillOf = async (scope: Locator) => (await scope.locator('span[class*="pill"]').first().innerText()).trim()
  const listed = main(page).locator('li[data-status]').first()
  const onWatchlist = await pillOf(listed)
  // The workflow page has a level-1 heading and a Live pill too, so wait until the heading is the software's,
  // or the rules and the pill would be read from the page being left.
  const workflowHeading = (await page.getByRole('heading', { level: 1 }).innerText()).trim()
  await listed.getByRole('link').click()
  await expect(page.getByRole('heading', { level: 1 })).not.toHaveText(workflowHeading)
  await rules('a software page')
  await expect(main(page).locator('div[class*="head"]').locator('span[class*="pill"]').first(), 'Principle 7: a software reads the same on the Watchlist and on its page').toHaveText(onWatchlist)

  const listedWorkflows = await backend.get<{ use_cases: { use_case_id: string; template: string }[] }>('alice', '/api/v1/use-cases')
  const agent = listedWorkflows.use_cases.find((useCase) => useCase.template !== 'software_watchlist')
  if (agent) {
    await page.goto('/workflows')
    const agentRow = main(page).locator(`li[data-workflow-id="${agent.use_case_id}"]`)
    const rowPill = (await agentRow.locator('span[data-life]').innerText()).trim()
    await agentRow.getByRole('link', { name: /^(?!Explain )/ }).click()
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
    await rules('a workflow page')
    expect((await main(page).locator('div[class*="stateLine"] span[data-life]').innerText()).trim(), 'Principle 7: a workflow reads the same on Workflows and on its page').toBe(rowPill)
  }
  expect(onList, 'the waiting check reads Live, and its last-run line says it waits').toBe('Live')
  await context.close()
})

test('Principle 11: Home’s box shows where focus is, with an ink edge and a halo', async ({ browser }) => {
  const context = await devContext(browser, 'alice')
  const page = await context.newPage()
  await page.goto('/')
  const composer = box(page).locator('xpath=ancestor::*[contains(@class, "composer")][1]')
  const look = () => composer.evaluate((element) => ({ border: getComputedStyle(element).borderTopColor, shadow: getComputedStyle(element).boxShadow }))
  const rest = await look()
  await box(page).focus()
  await expect(composer).toHaveCSS('box-shadow', /rgba?\(20, 35, 59, 0\.14\)/)
  // The halo shows at once, and the edge eases to ink over --dur-small, as the sketch's box does.
  await expect(composer, 'the edge turns ink').toHaveCSS('border-top-color', 'rgb(20, 35, 59)')
  const focused = await look()
  expect(focused.border).not.toBe(rest.border)
  expect(focused.shadow).not.toBe(rest.shadow)
  await context.close()
})

/**
 * ADR 0081, point 6: Settings has four tabs, Connections, People, Approval and Advanced, and each one keeps the rules for each person who may
 * open it. An Approver who is not an Operator sees the same tabs with no button to change anything.
 */
test('Settings has four tabs, and each keeps the design rules for an Operator and for an Approver who is not an Operator', async ({ browser }) => {
  for (const [user, role] of [['alice', 'an Operator'], ['bob', 'an Approver']] as const) {
    const context = await devContext(browser, user)
    const page = await context.newPage()
    for (const [tab, label] of [['connections', 'Connections'], ['people', 'People'], ['approval', 'Approval'], ['advanced', 'Advanced']] as const) {
      const state = `Settings, ${label}, as ${role}`
      await page.goto(`/settings?tab=${tab}`)
      await expect(page.getByRole('heading', { level: 1 })).toHaveText('Settings')
      const tabs = page.getByRole('group', { name: 'Settings sections' }).getByRole('button')
      await expect(tabs, `${state}: four tabs`).toHaveText([/^Connections/, /^People/, /^Approval/, /^Advanced/])
      await expect(page.getByRole('group', { name: 'Settings sections' }).getByRole('button', { name: new RegExp(`^${label}`) })).toHaveAttribute('aria-pressed', 'true')
      await expect(main(page).getByRole('heading', { level: 2 }).first()).toBeVisible()
      await allRules(page, [], state)
    }
    await context.close()
  }
})
