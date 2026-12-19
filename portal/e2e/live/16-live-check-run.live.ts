import { randomUUID } from 'node:crypto'
import type { Page } from '@playwright/test'
import { watchPage, assertClean } from '../support/test'
import { connectMockModel } from './support/settings'
import type { Backend } from './support/stack'
import { expect, test } from './support/test'
import { devContext, shot } from './support/ui'

/**
 * The live check's stops on the run page and the approval page (ADR 0067, sections 3, 5 and 6). The practice Jira's create screen is
 * changed through its dev route, so a live workflow's ticket no longer fits, and each test puts it right again.
 *
 * A run's start reuses a Fits reading of the same Jira project for 10 minutes (ADR 0067, section 5), and earlier specs keep one, so a
 * change to the practice Jira is read fresh first, by the daily check's dev route (it only reads). An Approver's yes always reads fresh.
 */

const AGENTS = [{ card_id: 'crd_version_checker', values: { 'GitHub repository': 'langchain-ai/langgraph', 'Jira project': 'MOCK' } }]
const FIELD = 'components'
const heading = (page: Page) => page.getByRole('heading', { level: 1 })

async function liveWorkflow(backend: Backend, label: string): Promise<string> {
  return backend.setUpLive('alice', { name: `Live check ${label} ${randomUUID().slice(0, 6)}`, instruction: 'Check LangGraph for a new release and raise a ticket in MOCK.', agents: AGENTS })
}

const makeRequired = (backend: Backend) => backend.post('alice', '/api/v1/dev/practice-jira/fields', { change: 'required', project: 'MOCK', issue_type: 'Task', field: FIELD }, undefined, [204])
const putRight = (backend: Backend) => backend.post('alice', '/api/v1/dev/practice-jira/fields', { change: 'reset' }, undefined, [204])
const answering = (backend: Backend, on: boolean) => backend.post('alice', '/api/v1/dev/practice-jira/answering', { answering: on })
const readFresh = (backend: Backend, useCaseId: string) => backend.post('alice', `/api/v1/dev/live-check/${useCaseId}/now`, undefined, undefined, [204])
/** As long as the Home spec waits for a run the live check stops. */
const STOPS_WITHIN = 150_000

test.describe('Live check stops', () => {
  test.beforeAll(async ({ baseURL }) => {
    await connectMockModel(String(baseURL))
  })

  let approvalCheck: string | null = null

  test.afterEach(async ({ backend }) => {
    await putRight(backend)
    await answering(backend, true)
    if (approvalCheck) await backend.declineWaitingChecks(approvalCheck)
    approvalCheck = null
  })

  test('LIVE-run: a run stopped for a missing field says so, ran nothing, and offers Start again quietly with no Fix it for me', async ({ browser, backend }, info) => {
    const id = await liveWorkflow(backend, 'field')
    await makeRequired(backend)
    await readFresh(backend, id)
    const runId = await backend.checkNow('alice', id)
    await backend.waitForState(runId, ['failed'], STOPS_WITHIN)
    const context = await devContext(browser, 'alice', { reducedMotion: true })
    const page = await context.newPage()
    const watch = watchPage(page)
    await page.goto(`/runs/${runId}`)
    const stop = page.getByRole('region', { name: 'Why it stopped' })
    await expect(stop, 'headed as Direction B heads it, then why').toContainText(/^Stopped before anything ran\s*Jira project MOCK now needs .+ on new tickets\./)
    await expect(stop, 'who can fix it follows the lead').toContainText(/A Jira admin can give .+ a default or take it off the create screen\./)
    await expect(stop).toContainText('Nothing was read or changed.')
    await expect(page.locator('li[data-state="err"]').first(), 'the first step says who stopped it').toContainText('Stopped by the live check')
    await expect(stop.getByRole('button', { name: 'Start again', exact: true }), 'one button, and it is Start again').toHaveCount(1)
    await expect(page.getByRole('button', { name: /Fix it for me/ })).toHaveCount(0)
    await expect(page.getByRole('button', { name: 'Retry', exact: true })).toHaveCount(0)
    await shot(page, info, 'live-check-run-field')
    assertClean(watch)
    await context.close()
  })

  test('LIVE-run-silent: a run stopped because Jira did not answer has Start again as its one main button, and starting again once Jira answers makes a new run', async ({ browser, backend }, info) => {
    const id = await liveWorkflow(backend, 'silent')
    await answering(backend, false)
    await readFresh(backend, id)
    const runId = await backend.checkNow('alice', id)
    await backend.waitForState(runId, ['failed'], STOPS_WITHIN)
    const context = await devContext(browser, 'alice', { reducedMotion: true })
    const page = await context.newPage()
    await page.goto(`/runs/${runId}`)
    const stop = page.getByRole('region', { name: 'Why it stopped' })
    await expect(stop).toContainText('Jira didn’t answer, so nothing ran.')
    await expect(stop).toContainText('Nothing was read or changed.')
    await expect(page.locator('li[data-state="err"]').first()).toContainText('Stopped by the live check')
    await shot(page, info, 'live-check-run-silent')
    await answering(backend, true)
    await stop.getByRole('button', { name: 'Start again', exact: true }).click()
    await expect(heading(page)).toBeVisible()
    await backend.waitToLeave(runId, 'failed')
    await context.close()
  })

  test('LIVE-approval: Bob presses Approve after the ticket stopped fitting, and the page says his yes was not taken and the request stays open', async ({ browser, backend }, info) => {
    const id = await liveWorkflow(backend, 'approval')
    approvalCheck = id
    const runId = await backend.checkNow('alice', id)
    await backend.waitForState(runId, ['awaiting_approval'])
    const approvalId = await backend.approvalIdOf(runId)
    await makeRequired(backend)
    const context = await devContext(browser, 'bob', { reducedMotion: true })
    const page = await context.newPage()
    const watch = watchPage(page)
    await page.goto(`/runs/${runId}`)
    await page.getByRole('button', { name: 'Approve', exact: true }).click()
    const refusal = page.getByRole('alert').filter({ hasText: 'your yes wasn’t taken' })
    await expect(refusal).toContainText(/now needs .+, so your yes wasn’t taken\. The request stays open\.$/)
    await expect(page.getByRole('button', { name: 'Approve', exact: true }), 'Approve stays the one button').toBeVisible()
    const kept = await backend.get<{ you_can_decide: boolean; steps: { status: string }[] }>('bob', `/api/v1/approvals/${approvalId}`)
    expect(kept.steps.map((step) => step.status), 'no yes was recorded').not.toContain('approved')
    await shot(page, info, 'live-check-approval-refused')
    assertClean(watch)
    await context.close()
  })
})
