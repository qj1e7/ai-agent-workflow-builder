import type { Locator, Page } from '@playwright/test'
import { assertClean, watchPage } from '../support/test'
import { connectMockModel } from './support/settings'
import { newestAnswer } from './support/edit'
import { expect, test } from './support/test'
import { devContext, personMenuButton } from './support/ui'

const NO_PARTS = { parts: [], trace_id: null }
const WORKFLOW = 'uc_focus'
const WEEKDAYS_8 = { day: 'weekdays', at: '08:00' }
const MONDAY_8 = { day: 'monday', at: '08:00' }
const workflowAt = (version: number, schedule: typeof WEEKDAYS_8) => ({ use_case_id: WORKFLOW, name: 'Morning check', state: 'live', version, schedule: { ...schedule, time_zone: 'Asia/Singapore' }, next_run_at: null })

const EDIT = { ...NO_PARTS, answer: 'edit', use_case_id: WORKFLOW, name: 'Morning check', watchlist: false, missing: null, software: null, choices: [], before: WEEKDAYS_8, after: MONDAY_8, hour: null, cant: null, holds_save: false, leaves_out_days: false }
const OPENS_WATCHLIST = { ...EDIT, watchlist: true, after: null, cant: 'only_schedule' }

/** One answer of each way the chat hands focus on: a card takes it at its heading, a question in its field, and words leave it in the box. */
const ANSWERS = [
  {
    name: 'a card',
    reply: { ...NO_PARTS, answer: 'watchlist', word: 'releases', software: 'LangGraph', already_listed: null, also: null, covers: [] },
    says: 'LangGraph',
    target: (page: Page) => newestAnswer(page).getByRole('heading', { level: 3 }).first(),
  },
  {
    name: 'a question with its own field',
    reply: { ...NO_PARTS, answer: 'which_software', word: 'add' },
    says: 'Which software should I watch?',
    target: (page: Page) => newestAnswer(page).getByLabel('Software name'),
  },
  {
    name: 'words',
    reply: { ...NO_PARTS, answer: 'question', text: 'LangGraph is up to date.', looked_at: ['watchlist'], about_software: ['LangGraph'] },
    says: 'LangGraph is up to date.',
    target: (page: Page) => box(page),
  },
]

const box = (page: Page) => page.getByLabel('Ask, or describe a task')
const menu = (page: Page) => page.getByRole('menu', { name: 'You' })

/** Holds one call to the platform until the returned function lets this answer in. Other methods on the same address go through. */
async function holdBack(page: Page, method: string, url: string, json: unknown, status = 200): Promise<() => void> {
  let letIn = (): void => undefined
  const held = new Promise<void>((resolve) => {
    letIn = resolve
  })
  await page.route(url, async (route) => {
    if (route.request().method() !== method) return route.fallback()
    await held
    await route.fulfill({ status, json })
  })
  return letIn
}

async function send(page: Page, text: string): Promise<void> {
  await box(page).fill(text)
  await box(page).press('Enter')
  await expect(newestAnswer(page)).not.toHaveAttribute('data-answer')
}

async function openPersonMenu(page: Page): Promise<void> {
  await personMenuButton(page).click()
  await expect(menu(page).locator(':focus'), 'the menu opens with focus in it').toHaveCount(1)
}

/** Home moves focus in the same draw as the answer, or just after it, so the check waits past both. */
async function expectFocusKept(page: Page, place: Locator, why: string): Promise<void> {
  await page.evaluate(() => new Promise((resolve) => setTimeout(resolve, 100)))
  await expect(place, why).toBeVisible()
  expect(await place.evaluate((node) => node.contains(document.activeElement)), why).toBe(true)
}

test.describe('what arrives never takes focus from someone who has moved on', () => {
  test.beforeAll(async ({ baseURL }) => {
    await connectMockModel(String(baseURL))
  })

  for (const { name, reply, says, target } of ANSWERS) {
    test(`an answer that is ${name} leaves the person menu open with focus in it, and is still read out`, async ({ browser }) => {
      const context = await devContext(browser, 'alice')
      const page = await context.newPage()
      const watch = watchPage(page)
      const letIn = await holdBack(page, 'POST', '**/api/v1/planner/answer', reply)
      await page.goto('/')
      await send(page, 'Help me with LangGraph')
      await openPersonMenu(page)
      letIn()
      await expect(newestAnswer(page)).toHaveAttribute('data-answer', 'true')
      await expectFocusKept(page, menu(page), 'the menu is still open, with focus in it')
      await expect(page.getByRole('main').locator('[role="status"][aria-live="polite"]').filter({ hasText: says }), 'the answer is read out').toHaveCount(1)
      assertClean(watch)
      await context.close()
    })

    test(`an answer that is ${name} moves focus as before for someone who stayed in the box`, async ({ browser }) => {
      const context = await devContext(browser, 'alice')
      const page = await context.newPage()
      const letIn = await holdBack(page, 'POST', '**/api/v1/planner/answer', reply)
      await page.goto('/')
      await send(page, 'Help me with LangGraph')
      await expect(box(page)).toBeFocused()
      letIn()
      await expect(newestAnswer(page)).toHaveAttribute('data-answer', 'true')
      await expect(target(page)).toBeFocused()
      await context.close()
    })
  }

  test('an answer leaves someone reading the side panel there', async ({ browser }) => {
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    await page.route('**/api/v1/planner/answer', (route) => route.fulfill({ json: OPENS_WATCHLIST }))
    await page.goto('/')
    await box(page).fill('Rename the watchlist')
    await box(page).press('Enter')
    await newestAnswer(page).getByRole('button', { name: 'Open the Watchlist' }).click()
    const panel = page.locator('#side-panel')
    await expect(panel.getByRole('heading', { level: 2 }).first()).toBeFocused()
    const letIn = await holdBack(page, 'POST', '**/api/v1/planner/answer', ANSWERS[0]!.reply)
    await send(page, 'Help me with LangGraph')
    await panel.getByRole('button', { name: 'Close' }).focus()
    letIn()
    await expect(newestAnswer(page)).toHaveAttribute('data-answer', 'true')
    await expectFocusKept(page, panel, 'focus stays in the panel')
    await context.close()
  })

  test('a workflow or a draft opened from its link leaves the person menu open when it arrives late', async ({ browser }) => {
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    const letWorkflowIn = await holdBack(page, 'GET', `**/api/v1/use-cases/${WORKFLOW}`, workflowAt(2, WEEKDAYS_8))
    await page.goto(`/?change=${WORKFLOW}`)
    await expect(box(page)).toBeVisible()
    await openPersonMenu(page)
    letWorkflowIn()
    await expect(page.locator('[data-card="edit"]')).toBeVisible()
    await expectFocusKept(page, menu(page), 'the menu is still open after the edit card arrived')

    const letDraftsIn = await holdBack(page, 'GET', '**/api/v1/drafts', { drafts: [] })
    await page.goto('/?draft=00000000-0000-4000-8000-000000000000')
    await expect(box(page)).toBeVisible()
    await openPersonMenu(page)
    letDraftsIn()
    await expect(page.getByText('That draft is gone. Ask for it again below.')).toBeVisible()
    await expectFocusKept(page, menu(page), 'the menu is still open after the draft was found gone')
    await context.close()
  })

  test('a workflow or a draft opened from its link still takes focus when nobody moved it', async ({ browser }) => {
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    await page.route(`**/api/v1/use-cases/${WORKFLOW}`, (route) => route.fulfill({ json: workflowAt(2, WEEKDAYS_8) }))
    await page.goto(`/?change=${WORKFLOW}`)
    await expect(page.locator('[data-card="edit"]').getByRole('heading', { level: 3 })).toBeFocused()
    await page.route('**/api/v1/drafts', (route) => route.fulfill({ json: { drafts: [] } }))
    await page.goto('/?draft=00000000-0000-4000-8000-000000000000')
    await expect(page.getByText('That draft is gone. Ask for it again below.')).toBeVisible()
    await expect(box(page)).toBeFocused()
    await context.close()
  })

  /** Each press on a chat card that swaps its button for something new once the platform answers. */
  const PRESSES = [
    {
      name: 'Save change',
      reply: EDIT,
      held: ['PUT', `**/api/v1/use-cases/${WORKFLOW}/schedule`, workflowAt(3, MONDAY_8), 200] as const,
      press: (page: Page) => newestAnswer(page).getByRole('button', { name: 'Save change' }).click(),
      done: (page: Page) => newestAnswer(page).getByText('Saved', { exact: true }),
      target: (page: Page) => newestAnswer(page).getByRole('heading', { level: 3 }),
    },
    {
      name: 'Remove from watchlist',
      reply: { ...NO_PARTS, answer: 'remove_software', software: 'node js', matches: [{ software_id: 'sw_focus', name: 'node js', source: 'nodejs/node' }], watched: ['node js'] },
      held: ['DELETE', '**/api/v1/watchlist/software/sw_focus', null, 200] as const,
      press: (page: Page) => newestAnswer(page).getByRole('button', { name: /^Remove from watchlist/ }).click(),
      done: (page: Page) => newestAnswer(page).getByText('Removed from the watchlist.'),
      target: (page: Page) => newestAnswer(page).getByRole('button', { name: /^Undo/ }),
    },
    {
      name: 'Save the request',
      reply: { ...NO_PARTS, answer: 'cant', cant: [{ kind: 'do', text: 'email it to the team', note: 'I can’t send email yet.', needs: 'new_system', system: 'email', instead: null, unsupported: false }], alternative: null, draft_words: null },
      held: ['POST', '**/api/v1/team-requests', { request_id: 'req_focus', delivery: null }, 201] as const,
      press: async (page: Page) => {
        await newestAnswer(page).getByRole('button', { name: 'Ask the team' }).click()
        await newestAnswer(page).getByRole('button', { name: 'Save the request' }).click()
      },
      done: (page: Page) => newestAnswer(page).getByText('Saved as a request for the team.'),
      target: (page: Page) => newestAnswer(page).getByRole('status').filter({ hasText: 'Saved as a request for the team.' }),
    },
  ]

  for (const { name, reply, held: [method, url, json, status], press, done, target } of PRESSES) {
    test(`${name}: what it turns into takes focus, but never from words typed in the box or from the person menu meanwhile`, async ({ browser }) => {
      for (const meanwhile of ['nothing', 'box', 'menu'] as const) {
        const context = await devContext(browser, 'alice')
        const page = await context.newPage()
        await page.route(`**/api/v1/use-cases/${WORKFLOW}`, (route) => route.fulfill({ json: workflowAt(2, WEEKDAYS_8) }))
        await page.route(`**/api/v1/use-cases/${WORKFLOW}/versions`, (route) => route.fulfill({ json: { versions: [] } }))
        await page.route('**/api/v1/planner/answer', (route) => route.fulfill({ json: reply }))
        const letIn = await holdBack(page, method, url, json, status)
        await page.goto('/')
        await box(page).fill('Help me with this')
        await box(page).press('Enter')
        await expect(newestAnswer(page)).toHaveAttribute('data-answer', 'true')
        await press(page)
        if (meanwhile === 'box') await box(page).fill('And another thing')
        if (meanwhile === 'menu') await openPersonMenu(page)
        letIn()
        await expect(done(page)).toBeVisible()
        if (meanwhile === 'nothing') await expect(target(page)).toBeFocused()
        if (meanwhile === 'box') await expectFocusKept(page, box(page), 'focus stays in the box')
        if (meanwhile === 'menu') await expectFocusKept(page, menu(page), 'the menu is still open')
        await context.close()
      }
    })
  }
})
