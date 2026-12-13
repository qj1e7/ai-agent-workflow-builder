import path from 'node:path'
import { randomUUID } from 'node:crypto'
import type { Locator, Page } from '@playwright/test'
import { expectAccessible } from '../support/axe'
import { assertClean, watchPage } from '../support/test'
import type { Backend } from './support/stack'
import { expect, test } from './support/test'
import { devContext, OUT, shot } from './support/ui'

// ENGINE-PLAN E8: the In n8n tabs on a run, and Open in n8n in a workflow's More menu (ADR 0066), for people with n8n access only. The sketch's "Alice, with n8n access" is Carol here: the
// stack's Alice is an Approver too, and an Approver can never hold n8n access. Alice gives Carol n8n access for this file and
// takes it away again at the end, so no other spec meets a Carol who has it. People have n8n access only where they can edit
// in the sandbox n8n (ADR 0058, decision 6), so on a stack with no sandbox editor linked these are skipped.

const NO_SANDBOX = 'needs a stack whose sandbox n8n editor is linked (SANDBOX_EDITOR_URL): only there does n8n access show'

const AGENTS = [{ card_id: 'crd_version_checker', values: { 'GitHub repository': 'langchain-ai/langgraph', 'Jira project': 'MOCK' } }]
const EVERY_BLOCK_WORKS = 'Every n8n block works here, HTTP Request and Code included.'

const views = (page: Page): Locator => page.getByRole('main').getByRole('group', { name: 'View' })
const canvasTitle = (page: Page): Locator => page.getByRole('main').locator('svg title').first()

async function n8nAccess(backend: Backend, on: boolean): Promise<void> {
  const answer = await backend.send('PUT', 'alice', '/api/v1/people/carol/n8n-access', { n8n_access: on })
  expect(answer.status, `Alice ${on ? 'gives Carol' : 'takes away Carol’s'} n8n access: ${JSON.stringify(answer.body)}`).toBe(200)
}

async function noSideways(page: Page): Promise<void> {
  const over = await page.evaluate(() => document.scrollingElement!.scrollWidth - document.scrollingElement!.clientWidth)
  expect(over, 'nothing wider than the window; the canvas scrolls inside its own box').toBeLessThanOrEqual(0)
}

test.describe('the In n8n tab of a run and Open in n8n in a workflow’s More menu', () => {
  let useCaseId = ''
  let runId = ''
  let editable = false

  test.beforeAll(async ({ backend }) => {
    useCaseId = await backend.setUpLive('alice', { name: `In n8n ${randomUUID().slice(0, 6)}`, instruction: 'Check LangGraph for a new release and raise a ticket in MOCK.', agents: AGENTS })
    runId = (await backend.waitingRun('alice')).runId
    await n8nAccess(backend, true)
    editable = (await backend.get<{ n8n_access?: boolean }>('carol', '/api/v1/me')).n8n_access === true
  })

  test.beforeEach(() => {
    test.skip(!editable, NO_SANDBOX)
  })

  test.afterAll(async ({ backend }) => {
    await n8nAccess(backend, false)
    await backend.delete('alice', `/api/v1/use-cases/${useCaseId}`, [200, 404])
    const check = (await backend.run(runId)).use_case_id
    await backend.declineWaitingChecks(check)
  })

  test('an Operator with n8n access has no tabs on the workflow: Open in n8n is one item in More, and no sandbox copy button', async ({ browser }, info) => {
    const context = await devContext(browser, 'carol')
    const page = await context.newPage()
    const watch = watchPage(page)
    await page.goto(`/workflows/${useCaseId}`)
    await expect(page.getByRole('navigation', { name: 'Browse' })).toContainText('Carol, Operator, n8n access')
    const main = page.getByRole('main')
    await expect(views(page), 'no Summary and In n8n tabs on a workflow').toHaveCount(0)
    await expect(main.locator('svg title'), 'no canvas on the workflow page').toHaveCount(0)
    await expect(main).not.toContainText(EVERY_BLOCK_WORKS)
    await expect(main).not.toContainText(/sandbox/i)
    await expect(main.getByRole('button', { name: /Make a sandbox copy|Edit in the sandbox|Open in n8n editor/ }), 'no second way into n8n on the page').toHaveCount(0)
    await expect(main.getByText(/^Opens in n8n as/), 'the login line goes with the button').toHaveCount(0)
    await main.getByRole('button', { name: 'More', exact: true }).click()
    await expect(page.getByRole('menuitem', { name: 'Open in n8n' }), 'with n8n access and a sandbox, More opens the workflow’s sandbox copy').toBeVisible()
    await expect(page.getByRole('menuitem').last(), 'Delete is last').toHaveText('Delete')
    await expectAccessible(page, path.join(OUT, 'axe'), 'e8-workflow-more-n8n')
    await shot(page, info, 'e8-workflow-more-carol')
    await page.keyboard.press('Escape')
    assertClean(watch)
    await context.close()
  })

  test('she sees the run on its canvas, each block in the run’s state, waiting at the yes', async ({ browser }, info) => {
    const context = await devContext(browser, 'carol')
    const page = await context.newPage()
    await page.goto(`/runs/${runId}`)
    await expect(views(page).getByRole('button')).toHaveText(['Steps', 'In n8n'])
    await views(page).getByRole('button', { name: 'In n8n' }).click()
    await expect(canvasTitle(page)).toHaveText(/Ask an Approver \(waiting\)/)
    await expect(canvasTitle(page)).toHaveText(/\(done\)/)
    await expectAccessible(page, path.join(OUT, 'axe'), 'e8-run-in-n8n')
    await shot(page, info, 'e8-run-in-n8n-carol')
    await context.close()
  })

  test('Bob, an Approver, has no Open in n8n and no tab on a workflow, and the address can’t open one for him; nor does Alice, who has no n8n access', async ({ browser }, info) => {
    const context = await devContext(browser, 'bob')
    const page = await context.newPage()
    await page.goto(`/workflows/${useCaseId}?view=n8n`)
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
    await expect(views(page)).toHaveCount(0)
    await expect(page.getByRole('main')).not.toContainText(EVERY_BLOCK_WORKS)
    await expect(page.getByRole('main').getByRole('button', { name: 'More', exact: true }), 'an Approver has nothing in More').toHaveCount(0)
    await shot(page, info, 'e8-workflow-bob')
    await page.goto(`/runs/${runId}?view=n8n`)
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
    await expect(views(page)).toHaveCount(0)
    await expect(page.getByRole('main').locator('svg title')).toHaveCount(0)
    await context.close()
    const alice = await devContext(browser, 'alice')
    const hers = await alice.newPage()
    await hers.goto(`/workflows/${useCaseId}`)
    await expect(hers.getByRole('heading', { level: 1 })).toBeVisible()
    await expect(views(hers)).toHaveCount(0)
    await hers.getByRole('main').getByRole('button', { name: 'More', exact: true }).click()
    await expect(hers.getByRole('menuitem', { name: 'Open in n8n' }), 'Alice has no n8n access, so no item').toHaveCount(0)
    await alice.close()
  })

  test('at 390 px wide nothing spills sideways, and with reduced motion the canvas changes state without moving', async ({ browser }, info) => {
    const narrow = await devContext(browser, 'carol', { phone: true, reducedMotion: true })
    const page = await narrow.newPage()
    await page.goto(`/workflows/${useCaseId}`)
    await noSideways(page)
    for (const at of [`/runs/${runId}?view=n8n`]) {
      await page.goto(at)
      await expect(canvasTitle(page)).toBeAttached()
      await noSideways(page)
      const node = page.getByRole('main').locator('svg g[data-state][transform]').first()
      expect(await node.evaluate((el) => getComputedStyle(el).transitionDuration), 'reduced motion stops the state changes moving').toBe('0s')
    }
    await shot(page, info, 'e8-run-in-n8n-390')
    await narrow.close()
  })
})
