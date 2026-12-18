import path from 'node:path'
import { randomUUID } from 'node:crypto'
import type { Locator, Page } from '@playwright/test'
import { expectAccessible } from '../support/axe'
import { assertClean, watchPage } from '../support/test'
import type { Backend } from './support/stack'
import { expect, test } from './support/test'
import { devContext, OUT, shot } from './support/ui'

// ENGINE-PLAN E8: Open in n8n in the More menu of a workflow and of a run (ADR 0066, no tabs), for people with n8n access only. The sketch's "Alice, with n8n access" is Carol here: the
// stack's Alice is an Approver too, and an Approver can never hold n8n access. Alice gives Carol n8n access for this file and
// takes it away again at the end, so no other spec meets a Carol who has it. People have n8n access only where they can edit
// in the sandbox n8n (ADR 0058, decision 6), so on a stack with no sandbox editor linked these are skipped.

const NO_SANDBOX = 'needs a stack whose sandbox n8n editor is linked (SANDBOX_EDITOR_URL): only there does n8n access show'

const AGENTS = [{ card_id: 'crd_version_checker', values: { 'GitHub repository': 'langchain-ai/langgraph', 'Jira project': 'MOCK' } }]
const EVERY_BLOCK_WORKS = 'Every n8n block works here, HTTP Request and Code included.'

const views = (page: Page): Locator => page.getByRole('main').getByRole('group', { name: 'View' })

async function n8nAccess(backend: Backend, on: boolean): Promise<void> {
  const answer = await backend.send('PUT', 'alice', '/api/v1/people/carol/n8n-access', { n8n_access: on })
  expect(answer.status, `Alice ${on ? 'gives Carol' : 'takes away Carol’s'} n8n access: ${JSON.stringify(answer.body)}`).toBe(200)
}

async function noSideways(page: Page): Promise<void> {
  const over = await page.evaluate(() => document.scrollingElement!.scrollWidth - document.scrollingElement!.clientWidth)
  expect(over, 'nothing wider than the window; the canvas scrolls inside its own box').toBeLessThanOrEqual(0)
}

test.describe('Open in n8n in the More menu of a workflow and of a run', () => {
  let useCaseId = ''
  let runId = ''
  let editable = false

  test.beforeAll(async ({ backend }) => {
    useCaseId = await backend.setUpLive('alice', { name: `In n8n ${randomUUID().slice(0, 6)}`, instruction: 'Check LangGraph for a new release and raise a ticket in MOCK.', agents: AGENTS })
    // Its own run, as the Software watchlist is never changed in n8n, so a run of it offers no Open in n8n.
    runId = await backend.checkNow('alice', useCaseId)
    await backend.waitForState(runId, ['awaiting_approval'])
    await n8nAccess(backend, true)
    editable = (await backend.get<{ n8n_access?: boolean }>('carol', '/api/v1/me')).n8n_access === true
  })

  test.beforeEach(() => {
    if (process.env['E2E_SIMULATION'] === 'on') expect(editable, 'Carol has n8n access where the stack has a sandbox n8n').toBe(true)
    test.skip(!editable, NO_SANDBOX)
  })

  test.afterAll(async ({ backend }) => {
    await n8nAccess(backend, false)
    await backend.declineWaitingChecks(useCaseId)
    await backend.delete('alice', `/api/v1/use-cases/${useCaseId}`, [200, 404])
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

  test('her run page has no In n8n tab, and Open in n8n is one item in its More menu', async ({ browser }, info) => {
    const context = await devContext(browser, 'carol')
    const page = await context.newPage()
    await page.goto(`/runs/${runId}`)
    await expect(views(page), 'no tabs on a run').toHaveCount(0)
    await expect(page.getByRole('main').locator('svg title').filter({ hasText: /\(done\)/ }), 'no n8n canvas in the page').toHaveCount(0)
    await page.getByRole('main').getByRole('button', { name: 'More', exact: true }).click()
    await expect(page.getByRole('menuitem', { name: 'Open in n8n' })).toBeVisible()
    await expectAccessible(page, path.join(OUT, 'axe'), 'e8-run-more-n8n')
    await shot(page, info, 'e8-run-more-carol')
    await page.keyboard.press('Escape')
    await context.close()
  })

  test('Bob, an Approver, has no Open in n8n on a workflow or a run, and the address can’t open a tab for him; nor does Alice, who has no n8n access', async ({ browser }, info) => {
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
    await expect(page.getByRole('main').getByRole('button', { name: 'More', exact: true }), 'nothing to put in More on his run page').toHaveCount(0)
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

  test('at 390 px wide nothing spills sideways on a workflow or its run', async ({ browser }) => {
    const narrow = await devContext(browser, 'carol', { phone: true, reducedMotion: true })
    const page = await narrow.newPage()
    await page.goto(`/workflows/${useCaseId}`)
    await noSideways(page)
    await page.goto(`/runs/${runId}`)
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
    await noSideways(page)
    await narrow.close()
  })
})
