import { randomUUID } from 'node:crypto'
import path from 'node:path'
import type { Locator, Page } from '@playwright/test'
import { expectAccessible } from '../support/axe'
import { CONTROL_KINDS, coverProblems, describeProblems, fitProblems, measure, seedControl } from './support/fit'
import { holdRunAtWork, runLinks } from './support/runLine'
import { connectMockModel } from './support/settings'
import { setMockGithubMode, type Backend } from './support/stack'
import { expect, test } from './support/test'
import { devContext, OUT, shot, showRun } from './support/ui'
import { askAndWait, editCard, rereadOf, scheduledWorkflow, tag } from './support/edit'

/**
 * The team lead's fit rule: no text spills out of or is cut off inside its card, box, button or pill, nothing overlaps,
 * buttons side by side line up, and no page scrolls sideways, from a narrow window to 1920 px.
 * Ported from the prototype's checks/fit.cjs (see support/fit.ts).
 */

test.beforeAll(async ({ baseURL }) => {
  await connectMockModel(String(baseURL))
})

/** One run waiting for a yes, started by the first test and visited by all. */
let runId: string | undefined

const WIDTHS = [1920, 1440, 1280, 1050, 1024, 901, 900, 768, 390] as const

/** A workflow that never ran, so a search for it leaves the Workflows list with one row. Its page, and a software's page, are measured too. */
let quiet: { readonly name: string; readonly id: string } | undefined
let softwarePages: readonly string[] = []

interface Screen {
  readonly name: string
  readonly path: string
  readonly heading: string | RegExp
  /** The line under the title that comes from the page's data, measured once it is there. */
  readonly lead?: RegExp
  /** What it can do is for Operators only. */
  readonly operatorOnly?: true
  /** A section that must be on the screen before it is measured. */
  readonly shows?: string
}

const ANY_HEADING = /\S/
const SCREENS: readonly Screen[] = [
  { name: 'Home', path: '/', heading: ANY_HEADING },
  { name: 'Workflows', path: '/workflows', heading: 'Workflows' },
  { name: 'Activity', path: '/activity', heading: 'Activity' },
  { name: 'Approvals', path: '/approvals', heading: 'Approvals' },
  { name: 'Watchlist', path: '/software', heading: 'Software watchlist', lead: /^(?:(?:\d+ (?:has|have) a newer version|\d+ can’t be found|\d+ can’t be checked|\d+ (?:is|are) up to date|\d+ watching)(?: · (?:\d+ (?:has|have) a newer version|\d+ can’t be found|\d+ can’t be checked|\d+ (?:is|are) up to date|\d+ watching))*)$/ },
  { name: 'Settings, Connections', path: '/settings', heading: 'Settings' },
  { name: 'Settings, People', path: '/settings?tab=people', heading: 'Settings' },
  { name: 'Settings, Approval', path: '/settings?tab=approval', heading: 'Settings' },
  { name: 'Settings, Advanced', path: '/settings?tab=advanced', heading: 'Settings' },
  { name: 'What it can do', path: '/what-it-can-do', heading: 'What it can do', operatorOnly: true },
  { name: 'What it can do, Agents', path: '/what-it-can-do?show=agents', heading: 'Agents', operatorOnly: true },
  { name: 'What it can do, Tools', path: '/what-it-can-do?show=tools', heading: 'Tools', operatorOnly: true },
  { name: 'What it can do, an agent open', path: '/what-it-can-do?show=agents&agent=planner', heading: 'Agents', operatorOnly: true },
]

const USERS = [
  { id: 'alice', role: 'an Operator' },
  { id: 'bob', role: 'an Approver' },
] as const

async function settled(page: Page, screen: Screen): Promise<void> {
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
  if (typeof screen.heading === 'string') await expect(page.getByRole('heading', { level: 1 })).toHaveText(screen.heading)
  await expect(page.getByRole('main').getByRole('status').filter({ hasText: /^Loading/ })).toHaveCount(0)
  // An empty watchlist has no count line, so there is none to read.
  if (screen.lead && (await page.locator('[data-count-line]').count()) > 0) await expect(page.locator('[data-count-line]'), `${screen.name}'s count line`).toHaveText(screen.lead)
  if (screen.path === '/') {
    const main = page.getByRole('main')
    await expect(main.locator('[data-home-item]').or(main.getByText('All quiet', { exact: true })).or(main.locator('#planner-box')).first()).toBeVisible()
  }
  await page.waitForLoadState('networkidle', { timeout: 5_000 }).catch(() => undefined)
}

for (const user of USERS) {
  for (const width of WIDTHS) {
    test(`nothing spills, is cut off or overlaps, and the page does not scroll sideways, as ${user.role} at ${String(width)} px`, async ({ browser, backend }) => {
      runId ??= (await backend.waitingRunWithUnread('alice')).runId
      if (quiet === undefined) {
        const name = `Fit lane ${randomUUID().slice(0, 6)}`
        const made = await backend.post<{ use_case_id: string }>('alice', '/api/v1/agent-use-cases', { name, instruction: 'Check LangGraph for a new release and raise a ticket in MOCK.', agents: [{ card_id: 'crd_version_checker', values: { 'GitHub repository': 'langchain-ai/langgraph', 'Jira project': 'MOCK' } }] }, undefined, [201])
        quiet = { name, id: made.use_case_id }
        const { watchlist } = await backend.get<{ watchlist: { software: { id: string }[] } }>('alice', '/api/v1/watchlist')
        softwarePages = watchlist.software.map((item) => `/software/${item.id}`)
      }
      for (let have = (await backend.get<{ use_cases: unknown[] }>('alice', '/api/v1/use-cases')).use_cases.length; have <= 10; have += 1) {
        await backend.post('alice', '/api/v1/agent-use-cases', { name: `Fit filler ${randomUUID().slice(0, 6)}`, instruction: 'Check LangGraph for a new release and raise a ticket in MOCK.', agents: [{ card_id: 'crd_version_checker', values: { 'GitHub repository': 'langchain-ai/langgraph', 'Jira project': 'MOCK' } }] }, undefined, [201])
      }
      const context = await devContext(browser, user.id, { reducedMotion: true })
      const page = await context.newPage()
      await page.setViewportSize({ width, height: width > 900 ? 1000 : 844 })
      const found: string[] = []
      const runPage: Screen = { name: 'A run waiting for approval', path: `/runs/${runId}`, heading: ANY_HEADING, shows: 'Show full text' }
      const pages: Screen[] = [
        { name: 'A workflow', path: `/workflows/${quiet.id}`, heading: quiet.name },
        ...softwarePages.map((softwarePath, index): Screen => ({ name: `Software ${String(index + 1)}`, path: softwarePath, heading: ANY_HEADING })),
      ]
      for (const screen of [...SCREENS, ...pages, runPage].filter((s) => user.id === 'alice' || s.operatorOnly !== true)) {
        await page.goto(screen.path)
        await settled(page, screen)
        if (screen.shows) await expect(page.getByRole('main').getByText(screen.shows, { exact: true })).toBeVisible()
        const problems = await fitProblems(page)
        if (problems.length) found.push(`${screen.name} (${screen.path}) at ${String(width)} px as ${user.role}:\n${describeProblems(problems).replace(/^/gm, '    ')}`)
      }
      await page.goto('/workflows')
      await settled(page, { name: 'Workflows', path: '/workflows', heading: 'Workflows' })
      await expect(page.getByRole('group', { name: 'Show' }), 'more than ten workflows give the list its search and filters').toBeVisible()
      const withSearch = await fitProblems(page)
      if (withSearch.length) found.push(`Workflows with its search and filters at ${String(width)} px as ${user.role}:\n${describeProblems(withSearch).replace(/^/gm, '    ')}`)
      await page.getByRole('searchbox', { name: 'Find a workflow' }).fill(quiet.name)
      await expect(page.getByRole('list', { name: 'Workflows' }).locator('li[data-workflow-id]')).toHaveCount(1)
      const narrowed = await fitProblems(page)
      if (narrowed.length) found.push(`Workflows narrowed to one row at ${String(width)} px as ${user.role}:\n${describeProblems(narrowed).replace(/^/gm, '    ')}`)
      await context.close()
      expect(found, found.join('\n')).toEqual([])
    })
  }
}

for (const width of WIDTHS) {
  test(`the chat with the docked box and its glance (the pinned line) fits, and the box stays on screen, as an Operator at ${String(width)} px`, async ({ browser, backend }) => {
    const answering = (on: boolean) => backend.post('alice', '/api/v1/dev/practice-jira/answering', { answering: on })
    await answering(false)
    await backend.post('alice', '/api/v1/settings/connections/jira/check')
    const context = await devContext(browser, 'alice', { reducedMotion: true })
    const page = await context.newPage()
    const height = width > 900 ? 1000 : 844
    await page.setViewportSize({ width, height })
    try {
      await page.goto('/')
      const box = page.getByLabel('Ask, or describe a task')
      await box.fill('Check my workflows')
      await box.press('Enter')
      // The pinned line is the glance at every width (ADR 0066, point 5: the slim list is gone).
      await expect(page.getByRole('region', { name: 'Needs you', exact: true })).toBeVisible()
      await expect(page.getByRole('list', { name: 'Your workflows' }).first()).toBeVisible()
      await page.waitForLoadState('networkidle', { timeout: 5_000 }).catch(() => undefined)
      const problems = await fitProblems(page)
      expect(problems.length ? describeProblems(problems) : '', `the chat at ${String(width)} px`).toBe('')
      const docked = await box.boundingBox()
      expect(docked && docked.y + docked.height <= height, 'the box is docked inside the window').toBe(true)
    } finally {
      await answering(true)
      await backend.post('alice', '/api/v1/settings/connections/jira/check')
      await context.close()
    }
  })
}

/** What the side panel's views need: a workflow that never ran, a run that stopped, and a run Carol started that Alice may decide. */
interface PanelFacts {
  readonly workflow: string
  readonly stopped: { readonly name: string; readonly runId: string }
  readonly request: string
  readonly approval: string
}

let panelFacts: PanelFacts | undefined

const AGENTS = [{ card_id: 'crd_version_checker', values: { 'GitHub repository': 'langchain-ai/langgraph', 'Jira project': 'MOCK' } }]

async function agentWorkflow(backend: Backend, user: string, name: string): Promise<string> {
  return backend.setUpLive(user, { name, instruction: 'Check LangGraph for a new release and raise a ticket in MOCK.', agents: AGENTS })
}

async function panelSetup(backend: Backend): Promise<PanelFacts> {
  const tag = randomUUID().slice(0, 6)
  const workflow = `Fit panel ${tag}`
  const stoppedName = `Fit stops ${tag}`
  await agentWorkflow(backend, 'alice', workflow)
  const stoppedId = await agentWorkflow(backend, 'alice', stoppedName)
  let stopped = ''
  try {
    await setMockGithubMode('unavailable')
    stopped = await backend.checkNow('alice', stoppedId)
    await backend.waitForState(stopped, ['failed'], 150_000)
  } finally {
    await setMockGithubMode('ok')
  }
  const request = await backend.checkNow('carol', await agentWorkflow(backend, 'carol', `Fit request ${tag}`))
  await backend.waitForState(request, ['awaiting_approval'])
  await backend.freshWatchlist('alice')
  return { workflow, stopped: { name: stoppedName, runId: stopped }, request, approval: await backend.approvalIdOf(request) }
}

const SHOT_WIDTHS: ReadonlySet<number> = new Set([1920, 1280, 1050, 900, 390])

/**
 * The side panel beside the chat at 1920 to 901 px and over the whole window at 900 px and narrower, with each of its views:
 * a workflow, a request to decide, a stopped run and a software. Bob's chat and his request in the panel are drawn below.
 */
for (const width of [1920, 1440, 1280, 1050, 901, 900, 390] as const) {
  test(`the side panel and each of its views fit beside the chat, or over the window at 900 px and narrower, as an Operator at ${String(width)} px`, async ({ browser, backend }, info) => {
    test.slow()
    panelFacts ??= await panelSetup(backend)
    const facts = panelFacts
    const context = await devContext(browser, 'alice', { reducedMotion: true })
    const page = await context.newPage()
    await page.setViewportSize({ width, height: width > 900 ? 1000 : 844 })
    const box = page.getByLabel('Ask, or describe a task')
    const newest = page.getByRole('list', { name: 'Conversation with the Planner' }).locator(':scope > li').last()
    const panel = page.locator('#side-panel')
    const views: readonly (readonly [string, string, () => Locator, () => readonly Locator[]])[] = [
      ['workflow', `Is ${facts.workflow} running?`, () => newest.getByRole('button', { name: facts.workflow, exact: true }), () => [panel.getByText('Last run', { exact: true })]],
      [
        'approval',
        'What needs me?',
        () => newest.locator(`[data-opens="approval:${facts.approval}"]`),
        () => [panel.getByRole('button', { name: 'Decline' }), panel.getByText('Who decides', { exact: true })],
      ],
      ['run', `Why did ${facts.stopped.name} stop?`, () => newest.locator(`[data-opens="run:${facts.stopped.runId}"]`), () => [panel.getByText(/retry/i).first()]],
      ['software', 'Monitor LangGraph releases on the watchlist', () => newest.getByRole('button', { name: 'Open it' }), () => [panel.getByText('Checked by')]],
    ]
    const found: string[] = []
    try {
      await page.goto('/')
      for (const [view, words, opener, ready] of views) {
        await box.fill(words)
        await box.press('Enter')
        await expect(newest).toHaveAttribute('data-answer', 'true')
        if (view === 'run') await showRun(page, opener())
        else await opener().click()
        for (const shown of ready()) await expect(shown).toBeVisible({ timeout: 20_000 })
        await expect(panel).toHaveAttribute('role', width > 900 ? 'complementary' : 'dialog')
        await page.waitForLoadState('networkidle', { timeout: 5_000 }).catch(() => undefined)
        // The shot comes first, because the cover check scrolls each control into view.
        if (SHOT_WIDTHS.has(width)) await shot(page, info, `r3-panel-${view}-alice-${String(width)}`)
        const problems = await fitProblems(page)
        if (problems.length) found.push(`The side panel's ${view} view at ${String(width)} px:\n${describeProblems(problems).replace(/^/gm, '    ')}`)
        if (width === 1280 || width === 900) await expectAccessible(page, path.join(OUT, 'axe'), `side-panel-${view}-${String(width)}`)
        await panel.getByRole('button', { name: 'Close' }).click()
        await expect(panel).toHaveCount(0)
      }
    } finally {
      await context.close()
    }
    expect(found, found.join('\n')).toEqual([])
  })
}

/** A run Bob approved, so his decisions answer has a row. */
let bobsDecision: string | undefined

/** Bob's chat (R16): his Home with the box, what waits for his yes, his decisions, a refusal, a question beside a change, and his request in the side panel. */
for (const width of [1920, 1440, 1280, 1050, 901, 900, 390] as const) {
  test(`bob’s chat, his answers and his request in the side panel fit, as an Approver at ${String(width)} px`, async ({ browser, backend }, info) => {
    if (bobsDecision === undefined) {
      bobsDecision = (await backend.waitingRun('alice')).runId
      await approve(backend, bobsDecision)
    }
    // Carol's request waits for him too, so his answers hold two requests and each card offers its opener. A lone request
    // opens beside the chat by itself on a wide screen, and its card then has none.
    panelFacts ??= await panelSetup(backend)
    // Home returns the latest page. Chat shows the three requests on it that expire soonest,
    // so a new request can be under “more” when previous tests left others waiting.
    const { approvalId } = await backend.waitingRun('alice')
    const { approvals } = await backend.get<{ approvals: { approval_id: string; expires_at: string }[] }>('bob', '/api/v1/home')
    expect(approvals.map((item) => item.approval_id), 'Bob receives the new request').toContain(approvalId)
    const [first] = approvals.sort((a, b) => a.expires_at.localeCompare(b.expires_at))
    if (!first) throw new Error('Bob has no pending approval to open')
    const context = await devContext(browser, 'bob', { reducedMotion: true })
    const page = await context.newPage()
    await page.setViewportSize({ width, height: width > 900 ? 1000 : 844 })
    const box = page.getByLabel('Ask, or describe a task')
    const newest = page.getByRole('list', { name: 'Conversation with the Planner' }).locator(':scope > li').last()
    const panel = page.locator('#side-panel')
    const found: string[] = []
    const check = async (state: string) => {
      await page.waitForLoadState('networkidle', { timeout: 5_000 }).catch(() => undefined)
      if (SHOT_WIDTHS.has(width)) await shot(page, info, `r16-bob-${state}-${String(width)}`)
      const problems = await fitProblems(page)
      if (problems.length) found.push(`Bob's ${state} at ${String(width)} px:\n${describeProblems(problems).replace(/^/gm, '    ')}`)
    }
    try {
      await page.goto('/')
      await expect(box).toBeVisible()
      await check('home')
      const asks = [
        ['needs', 'What is waiting for my yes?'],
        ['decided', 'What did I decide before?'],
        ['refused', 'Pause the weekly closed-ticket summary'],
        ['mixed', 'What is waiting for my yes, and pause the morning new-ticket check'],
        ['decide', 'approve the upgrade tickets'],
      ] as const
      for (const [state, words] of asks) {
        await box.fill(words)
        await box.press('Enter')
        await expect(newest).toHaveAttribute('data-answer', 'true')
        await check(state)
      }
      const opener = newest.locator('[data-opens^="approval:"]').first()
      await expect(opener, 'his first card opens the request expiring soonest').toHaveAttribute('data-opens', `approval:${first.approval_id}`)
      await expect(opener).toBeVisible()
      await opener.click({ timeout: 5_000 })
      await expect(panel.getByRole('button', { name: 'Decline' })).toBeVisible({ timeout: 20_000 })
      await expect(panel).toHaveAttribute('role', width > 900 ? 'complementary' : 'dialog')
      await check('panel')
      if (width === 1280 || width === 900) await expectAccessible(page, path.join(OUT, 'axe'), `side-panel-bob-${String(width)}`)
    } finally {
      await context.close()
    }
    expect(found, found.join('\n')).toEqual([])
  })
}

/** Runs for each state the run line shows: one waiting for a yes, which is also held back to show it at work, one done and one stopped. */
interface LineRuns {
  readonly waiting: string
  readonly done: string
  readonly stopped: string
}

let lineRuns: LineRuns | undefined

async function approve(backend: Backend, runId: string): Promise<void> {
  const approvalId = await backend.approvalIdOf(runId)
  const { digest } = await backend.get<{ digest: string }>('bob', `/api/v1/approvals/${approvalId}`)
  await backend.post('bob', `/api/v1/approvals/${approvalId}/decisions`, { step: 0, verdict: 'approve', digest })
}

async function lineSetup(backend: Backend): Promise<LineRuns> {
  const facts = (panelFacts ??= await panelSetup(backend))
  const tag = randomUUID().slice(0, 6)
  const waiting = await backend.checkNow('alice', await agentWorkflow(backend, 'alice', `Fit waits ${tag}`))
  const done = await backend.checkNow('alice', await agentWorkflow(backend, 'alice', `Fit done ${tag}`))
  await backend.waitForState(waiting, ['awaiting_approval'])
  await backend.waitForState(done, ['awaiting_approval'])
  await approve(backend, done)
  await backend.waitForState(done, ['succeeded'])
  return { waiting, done, stopped: facts.stopped.runId }
}

const LINE_STATES = {
  'at-work': /^(solid )*flow( todo)+$/,
  waiting: /^(solid )*wait( todo)+$/,
  stopped: /^(solid )*stop( todo)*$/,
  done: /^solid( solid)*$/,
} as const

const LINE_SHOT_WIDTHS: ReadonlySet<number> = new Set([1920, 1280, 900, 390])

for (const width of WIDTHS) {
  test(`the run line fits at work, waiting for a yes, stopped and done, with each link in its state, as an Operator at ${String(width)} px`, async ({ browser, backend }, info) => {
    test.slow()
    lineRuns ??= await lineSetup(backend)
    const runs = lineRuns
    const context = await devContext(browser, 'alice', { reducedMotion: true })
    const page = await context.newPage()
    await page.setViewportSize({ width, height: width > 900 ? 1000 : 844 })
    const found: string[] = []
    try {
      for (const [state, runId] of [['at-work', runs.waiting], ['waiting', runs.waiting], ['stopped', runs.stopped], ['done', runs.done]] as const) {
        if (state === 'at-work') await holdRunAtWork(page, runId)
        await page.goto(`/runs/${runId}`)
        await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
        await expect.poll(async () => (await runLinks(page)).join(' '), { message: `the run line ${state} at ${String(width)} px` }).toMatch(LINE_STATES[state])
        await page.waitForLoadState('networkidle', { timeout: 5_000 }).catch(() => undefined)
        if (LINE_SHOT_WIDTHS.has(width)) await shot(page, info, `r11-run-${state}-alice-${String(width)}`)
        const problems = await fitProblems(page)
        if (problems.length) found.push(`The run page ${state} at ${String(width)} px:\n${describeProblems(problems).replace(/^/gm, '    ')}`)
        if (state === 'at-work') await page.unrouteAll({ behavior: 'ignoreErrors' })
      }
    } finally {
      await context.close()
    }
    expect(found, found.join('\n')).toEqual([])
  })
}

/**
 * The side panel's run line is the run page's line, small and without faces (RUN-line-panel). It follows one run from its stop,
 * through a retry pressed in the panel, to its yes, shows it held back to when its agent was at work after the retry, then to
 * done, and matches the run page's links at each state. With GitHub down, a workflow's own n8n run stops at its Read block,
 * before any agent works, so the agent is first at work in the retry.
 */
test('the side panel draws the same run line, small and without faces, at work, stopped, waiting for a yes and done, as an Operator at 1280 px', async ({ browser, backend }, info) => {
  test.slow()
  const name = `Fit line ${randomUUID().slice(0, 6)}`
  const useCaseId = await agentWorkflow(backend, 'alice', name)
  let runId = ''
  try {
    await setMockGithubMode('unavailable')
    runId = await backend.checkNow('alice', useCaseId)
    await backend.waitForState(runId, ['failed'], 150_000)
  } finally {
    await setMockGithubMode('ok')
  }
  const context = await devContext(browser, 'alice', { reducedMotion: true })
  const page = await context.newPage()
  await page.setViewportSize({ width: 1280, height: 1000 })
  const runPage = await context.newPage()
  const panel = page.locator('#side-panel')
  const panelLine = panel.getByRole('list', { name: 'Steps of this run' })
  const found: string[] = []
  const reach = async (state: keyof typeof LINE_STATES) => {
    await expect.poll(async () => (await runLinks(panel)).join(' '), { message: `the panel's run line ${state}`, intervals: [100], timeout: 90_000 }).toMatch(LINE_STATES[state])
    await page.screenshot({ path: path.join(OUT, 'shots', `r11-panel-${state}-alice-1280.png`), caret: 'hide' })
    info.annotations.push({ type: 'shot', description: `r11-panel-${state}-alice-1280` })
    const problems = await fitProblems(page)
    if (problems.length) found.push(`The side panel's run line ${state}:\n${describeProblems(problems).replace(/^/gm, '    ')}`)
  }
  const samePage = async (state: string) => {
    await runPage.goto(`/runs/${runId}`)
    await expect.poll(() => runLinks(runPage), { message: `the run page draws the panel's links ${state}` }).toEqual(await runLinks(panel))
    await expect(runPage.getByRole('list', { name: 'Steps of this run' }).locator('li[data-agent]').first(), 'the run page names the agents at its steps').toBeVisible()
  }
  try {
    await page.goto('/')
    const box = page.getByLabel('Ask, or describe a task')
    const newest = page.getByRole('list', { name: 'Conversation with the Planner' }).locator(':scope > li').last()
    await box.fill(`Why did ${name} stop?`)
    await box.press('Enter')
    await expect(newest).toHaveAttribute('data-answer', 'true')
    const opener = newest.locator(`[data-opens="run:${runId}"]`)
    await showRun(page, opener)
    await reach('stopped')
    await expect(panelLine, 'the stop is named in words too').toContainText('Stopped here')
    await expect(panelLine.locator('[data-face]'), 'the panel draws no faces').toHaveCount(0)
    await samePage('stopped')

    await panel.getByRole('button', { name: 'Retry', exact: true }).click()
    await expect
      .poll(async () => (await runLinks(panel)).join(' '), { message: 'the panel follows the retry: dashes into the step at work, then into the yes', intervals: [100], timeout: 90_000 })
      .toMatch(/^(solid )*(flow|wait)( todo)+$/)
    await reach('waiting')
    await samePage('waiting')

    await panel.getByRole('button', { name: 'Close' }).click()
    await holdRunAtWork(page, runId)
    await opener.click()
    await reach('at-work')
    await expect(panelLine.locator('[data-face]'), 'the panel draws no faces').toHaveCount(0)
    await panel.getByRole('button', { name: 'Close' }).click()
    await page.unrouteAll({ behavior: 'ignoreErrors' })

    await opener.click()
    await reach('waiting')
    await approve(backend, runId)
    await reach('done')
    await samePage('done')
  } finally {
    await context.close()
  }
  expect(found, found.join('\n')).toEqual([])
})

test('the check can fail: a seeded overflow, a clipped label, an overlap, two unequal buttons and a part-covered button are all caught', async ({ browser }) => {
  const context = await devContext(browser, 'alice', { reducedMotion: true })
  const page = await context.newPage()
  await page.goto('/workflows')
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
  await page.evaluate(seedControl)
  const kinds = new Set([...(await page.evaluate(measure)), ...(await page.evaluate(coverProblems))].map((p) => p.kind))
  expect([...kinds].sort(), 'the check names each seeded problem').toEqual(expect.arrayContaining([...CONTROL_KINDS].sort()))
  await context.close()
})

const LONG_CROSS = 'Colour them by team and order them by how long each one has waited, oldest first, with the name of whoever reported it beside each one'
/** The line over a drafted card once it is ready. The crosses and Ask the team show only while it is drafted, so nothing waits for them. */
const WHAT_TO_CHECK = 'The Planner wasn’t sure about'
const CARD_SHOTS: ReadonlySet<number> = new Set([1920, 1280, 900, 390])

/**
 * Each state of the Planner's answer, a long request included, and the Left out line on a workflow's page (spec 6.5 and 7). Since
 * ADR 0057 a clause the rules can't read sends the task to the drafter, so the line that says what to check stands above a drafted
 * card, which asks its own questions.
 */
for (const width of WIDTHS) {
  test(`the parts list fits with ticks, a long cross, a question, a clash and the part I can do, and so does Left out, as an Operator at ${String(width)} px`, async ({ browser, backend }) => {
    test.slow()
    // LangGraph is watched, so the own-time state is its own release check card (ADR 0053).
    await backend.freshWatchlist('alice')
    const drafts = async () => (await backend.get<{ drafts: { draft_id: string }[] }>('alice', '/api/v1/drafts')).drafts.map((draft) => draft.draft_id)
    const draftedIds = async () => (await backend.get<{ drafted: { drafted_id: string }[] }>('alice', '/api/v1/drafted-workflows')).drafted.map((one) => one.drafted_id)
    const before = await drafts()
    const draftedBefore = await draftedIds()
    const context = await devContext(browser, 'alice', { reducedMotion: true })
    const page = await context.newPage()
    await page.setViewportSize({ width, height: width > 900 ? 1000 : 844 })
    const box = page.getByLabel('Ask, or describe a task')
    const newest = page.getByRole('list', { name: 'Conversation with the Planner' }).locator(':scope > li').last()
    const found: string[] = []
    const check = async (state: string, name: string, part: Locator) => {
      await page.waitForLoadState('networkidle', { timeout: 5_000 }).catch(() => undefined)
      const problems = await fitProblems(page)
      if (CARD_SHOTS.has(width)) {
        // A tall window, so the whole answer is in the shot rather than cut off by the docked box.
        await page.setViewportSize({ width, height: 2400 })
        await part.screenshot({ path: path.join(OUT, 'shots', `r5-${name}-${String(width)}.png`), caret: 'hide' })
        await page.setViewportSize({ width, height: width > 900 ? 1000 : 844 })
      }
      if (problems.length) found.push(`${state} at ${String(width)} px:\n${describeProblems(problems).replace(/^/gm, '    ')}`)
    }
    // Each state is ready once all its words show: a drafted card once the draft beside it asks its first question.
    const states = [
      ['a drafted card with a question, under a long line on what to check', 'card', `Find bug tickets in MOCK with no update for 10 days and create one ticket that lists them. ${LONG_CROSS}.`, [WHAT_TO_CHECK], 'How often should it run?'],
      ['a drafted card under the part to check', 'part', 'Every Friday at 5pm, find tickets in MOCK with no update for 10 days that mention VPN and create one ticket that lists them', [WHAT_TO_CHECK], 'Who approves “Make the ticket” on each run?'],
      ['a watched software’s own time, its own release check', 'own-time', 'Watch LangGraph releases on the watchlist every Thursday at 7am', ['Thursday at 7:00'], null],
      ['a clash between two days', 'clash', 'Every Monday and Friday at 9am, find bug tickets in MOCK with no update for 10 days and create one ticket that lists them', ['Monday or Friday?'], null],
    ] as const
    // Since ADR 0081 a drafted card in the chat is compact and its questions are in the draft beside the chat, which a window 900 px
    // wide or narrower opens only when asked, over the chat.
    const draft = page.locator('[data-panel="draft"]')
    const narrow = width <= 900
    try {
      await page.goto('/')
      for (const [state, name, words, ready, asks] of states) {
        await box.fill(words)
        await box.press('Enter')
        await expect(newest).toHaveAttribute('data-answer', 'true')
        if (name === 'own-time') {
          const proceed = newest.getByRole('button', { name: 'Continue with Jira' })
          await expect(proceed).toBeVisible({ timeout: 90_000 })
          await expect(newest.getByRole('button', { name: 'View existing check' })).toBeVisible()
          await check('choosing a separate release check', 'own-time-choice', newest)
          await proceed.click()
        }
        for (const words of ready) await expect(newest).toContainText(words, { timeout: 90_000 })
        if (asks === null) {
          await check(state, name, newest)
          continue
        }
        if (narrow) await newest.getByRole('button', { name: 'Open the draft' }).click()
        await expect(draft).toContainText(asks, { timeout: 90_000 })
        await check(state, name, draft)
        if (narrow) {
          await draft.getByRole('group', { name: 'Show' }).getByRole('button', { name: 'Chat' }).click()
          await expect(draft).toBeHidden()
        }
      }
      const before = await page.evaluate(() => [window.scrollX, document.documentElement.scrollLeft])
      await newest.getByRole('button', { name: 'Monday', exact: true }).click()
      await expect(newest).toContainText('Every Monday at 9:00, Singapore time')
      expect(await page.evaluate(() => [window.scrollX, document.documentElement.scrollLeft]), 'answering a question never scrolls the app sideways (ANS-scroll-390)').toEqual(before)
      await check('a clash after the day is chosen', 'clash-chosen', newest)
      const made = await backend.post<{ use_case_id: string }>(
        'alice',
        '/api/v1/agent-use-cases',
        { name: `Left out ${randomUUID().slice(0, 6)}`, instruction: 'Find bug tickets in MOCK with no update for 10 days. Create one ticket that lists them.', agents: AGENTS, left_out: [LONG_CROSS, 'Friday'] },
        undefined,
        [201],
      )
      await page.goto(`/workflows/${made.use_case_id}`)
      await expect(page.getByRole('main')).toContainText('It was set up without those parts.')
      await check('a workflow page with Left out', 'left-out', page.getByRole('main'))
    } finally {
      await context.close()
      // The cards a newer answer replaced were kept as drafts, which alice's draft limit counts.
      await new Promise((resolve) => setTimeout(resolve, 1_500))
      for (const id of await drafts()) if (!before.includes(id)) await backend.send('DELETE', 'alice', `/api/v1/drafts/${id}`)
      // So are the drafted workflows its requests started, which Home lists as saved drafts.
      for (const id of await draftedIds()) if (!draftedBefore.includes(id)) await backend.send('POST', 'alice', `/api/v1/drafted-workflows/${id}/discard`)
    }
    expect(found, found.join('\n')).toEqual([])
  })
}

/** The read of one drafted workflow, which its card makes again and again while it is drafted. */
const ONE_DRAFTED = /\/api\/v1\/drafted-workflows\/[^/?]+$/

/** While a request is drafted, each part the Planner didn't read is a cross above its card, and one it can't do has Ask the team. Drafting is held there, as it can end before a check does. */
for (const width of WIDTHS) {
  test(`the crosses over a card being drafted fit, with Ask the team closed and open, as an Operator at ${String(width)} px`, async ({ browser, backend }) => {
    test.slow()
    const draftedIds = async () => (await backend.get<{ drafted: { drafted_id: string }[] }>('alice', '/api/v1/drafted-workflows')).drafted.map((one) => one.drafted_id)
    const before = await draftedIds()
    const context = await devContext(browser, 'alice', { reducedMotion: true })
    const page = await context.newPage()
    const height = width > 900 ? 1000 : 844
    await page.setViewportSize({ width, height })
    await page.route(ONE_DRAFTED, async (route) => {
      const response = await route.fetch()
      await route.fulfill({ response, json: { ...((await response.json()) as object), state: 'drafting', revision: 1, name: null } })
    })
    const box = page.getByLabel('Ask, or describe a task')
    const newest = page.getByRole('list', { name: 'Conversation with the Planner' }).locator(':scope > li').last()
    const crosses = newest.getByRole('list', { name: 'Each part of your request' })
    const found: string[] = []
    const check = async (state: string, name: string) => {
      const problems = await fitProblems(page)
      if (CARD_SHOTS.has(width)) {
        await page.setViewportSize({ width, height: 2400 })
        await newest.screenshot({ path: path.join(OUT, 'shots', `r5-${name}-${String(width)}.png`), caret: 'hide' })
        await page.setViewportSize({ width, height })
      }
      if (problems.length) found.push(`${state} at ${String(width)} px:\n${describeProblems(problems).replace(/^/gm, '    ')}`)
    }
    const send = async (words: string) => {
      await box.fill(words)
      await box.press('Enter')
      await expect(newest).toHaveAttribute('data-answer', 'true')
      await expect(newest).toContainText('Drafting your workflow')
    }
    try {
      await page.goto('/')
      await send(`Find bug tickets in MOCK with no update for 10 days and create one ticket that lists them. ${LONG_CROSS}.`)
      await expect(crosses).toContainText('I can’t tell a ticket’s reporter yet.')
      await check('long crosses over a card being drafted', 'drafting-crosses')
      await send('Every Friday at 5pm, find tickets in MOCK with no update for 10 days that mention VPN and create one ticket that lists them')
      const ask = crosses.getByRole('button', { name: 'Ask the team' })
      await expect(ask).toBeVisible()
      await check('a part it can’t do, with Ask the team', 'drafting-ask')
      await ask.click()
      await expect(crosses.getByLabel('What should the team know?')).toBeVisible()
      await check('Ask the team open beside its part', 'drafting-ask-open')
    } finally {
      await page.unrouteAll({ behavior: 'ignoreErrors' })
      await context.close()
      // Only the page was held at drafting. The platform refuses to discard one until it has really been drafted.
      for (const id of (await draftedIds()).filter((one) => !before.includes(one)))
        await expect.poll(async () => (await backend.send('POST', 'alice', `/api/v1/drafted-workflows/${id}/discard`)).status, { timeout: 90_000 }).toBeLessThan(300)
    }
    expect(found, found.join('\n')).toEqual([])
  })
}

/** Each state of the edit card (spec 6.7): asking, ready, saved, undone, an Undo the platform refused, a workflow she doesn't have, and a choice of two. */
for (const width of WIDTHS) {
  test(`the edit card fits asking, ready, saved, undone, refused, missing and with two choices, as an Operator at ${String(width)} px`, async ({ browser, backend }) => {
    test.slow()
    const morning = await scheduledWorkflow(backend, `Morning check ${tag()}`, { day: 'weekdays', at: '08:00' })
    const both = tag()
    await scheduledWorkflow(backend, `Friday digest ${both}`, { day: 'friday', at: '16:00' })
    await scheduledWorkflow(backend, `Friday follow-up ${both}`, { day: 'weekdays', at: '08:00' })
    const context = await devContext(browser, 'alice', { reducedMotion: true })
    const page = await context.newPage()
    await page.setViewportSize({ width, height: width > 900 ? 1000 : 844 })
    const found: string[] = []
    const check = async (state: string, name: string, part: Locator) => {
      const problems = await fitProblems(page)
      if (CARD_SHOTS.has(width)) {
        await page.setViewportSize({ width, height: 2400 })
        await part.screenshot({ path: path.join(OUT, 'shots', `r8-${name}-${String(width)}.png`), caret: 'hide' })
        await page.setViewportSize({ width, height: width > 900 ? 1000 : 844 })
      }
      if (problems.length) found.push(`${state} at ${String(width)} px:\n${describeProblems(problems).replace(/^/gm, '    ')}`)
    }
    try {
      await page.goto('/')
      const hour = await askAndWait(page, `make the ${morning.name} run at 9`)
      await expect(editCard(hour)).toContainText('At 9:00 or 21:00?')
      await check('the edit card asking for the time', 'asking', hour)
      const ready = await askAndWait(page, `make the ${morning.name} run on Mondays only`)
      await expect(editCard(ready)).toContainText('Mon 8:00')
      await check('the edit card ready to save', 'ready', ready)
      await editCard(ready).getByRole('button', { name: 'Save change' }).click()
      await expect(editCard(ready)).toContainText('Saved as version 3.')
      await check('the edit card once saved', 'saved', ready)
      await editCard(ready).getByRole('button', { name: /^Undo/ }).click()
      await expect(editCard(ready)).toContainText('Back to ')
      await check('the edit card once undone', 'undone', ready)
      const again = await askAndWait(page, `make the ${morning.name} run on Fridays only`)
      const reread = rereadOf(page, morning.id)
      await editCard(again).getByRole('button', { name: 'Save change' }).click()
      await expect(editCard(again)).toContainText('Saved as version 5.')
      await reread
      expect((await backend.saveWorkflowSchedule('carol', morning.id, { day: 'sunday', at: '07:00' })).status).toBe(200)
      await editCard(again).getByRole('button', { name: /^Undo/ }).click()
      await expect(editCard(again).getByRole('alert')).toContainText('changed again since, so Undo would throw that change away.')
      await check('the edit card after a refused Undo', '409', again)
      const missing = await askAndWait(page, 'Make the React check run on Mondays only')
      await expect(missing).toContainText('You don’t have a React check.')
      await check('a check she doesn’t have', 'missing', missing)
      const which = await askAndWait(page, `make the Friday ${both} one run at 10am`)
      await expect(which).toContainText('Which workflow?')
      await check('a choice of two workflows', 'choices', which)
    } finally {
      await context.close()
    }
    expect(found, found.join('\n')).toEqual([])
  })
}
