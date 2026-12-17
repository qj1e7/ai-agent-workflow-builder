import { randomUUID } from 'node:crypto'
import type { Browser, Page } from '@playwright/test'
import { watchPage, assertClean } from '../support/test'
import { connectMockModel } from './support/settings'
import type { Backend } from './support/stack'
import { expect, test } from './support/test'
import { devContext, shot } from './support/ui'

/**
 * What changed since a workflow last worked, on its stopped run's page (#516). The practice Jira's create screen is changed through
 * its dev route, as in 16-live-check-run, so the workflow's ticket no longer fits and the run stops.
 */

const AGENTS = [{ card_id: 'crd_version_checker', values: { 'GitHub repository': 'langchain-ai/langgraph', 'Jira project': 'MOCK' } }]
/** As long as 16-live-check-run waits for a run the live check stops. */
const STOPS_WITHIN = 150_000
const putRight = (backend: Backend) => backend.post('alice', '/api/v1/dev/practice-jira/fields', { change: 'reset' }, undefined, [204])
const readFresh = (backend: Backend, useCaseId: string) => backend.post('alice', `/api/v1/dev/live-check/${useCaseId}/now`, undefined, undefined, [204])

async function stops(backend: Backend, useCaseId: string): Promise<string> {
  await backend.post('alice', '/api/v1/dev/practice-jira/fields', { change: 'required', project: 'MOCK', issue_type: 'Task', field: 'components' }, undefined, [204])
  await readFresh(backend, useCaseId)
  const runId = await backend.checkNow('alice', useCaseId)
  await backend.waitForState(runId, ['failed'], STOPS_WITHIN)
  await putRight(backend)
  await readFresh(backend, useCaseId)
  return runId
}

async function works(backend: Backend, useCaseId: string): Promise<string> {
  const runId = await backend.checkNow('alice', useCaseId)
  await backend.waitForState(runId, ['awaiting_approval'])
  return runId
}

async function approve(backend: Backend, runId: string): Promise<void> {
  const approvalId = await backend.approvalIdOf(runId)
  const { digest } = await backend.get<{ digest: string }>('bob', `/api/v1/approvals/${approvalId}`)
  await backend.post('bob', `/api/v1/approvals/${approvalId}/decisions`, { step: 0, verdict: 'approve', digest }, undefined, [201])
  await backend.waitForState(runId, ['succeeded'])
}

const changed = (page: Page) => page.getByRole('region', { name: 'What changed since it last worked' })

async function asPerson(browser: Browser, user: string, runId: string, see: (page: Page) => Promise<void>): Promise<void> {
  const context = await devContext(browser, user, { reducedMotion: true })
  const page = await context.newPage()
  const watch = watchPage(page)
  await page.goto(`/runs/${runId}`)
  await see(page)
  assertClean(watch)
  await context.close()
}

test.describe('What changed since it last worked', () => {
  test.beforeAll(async ({ baseURL }) => {
    await connectMockModel(String(baseURL))
  })

  let workflow: string | null = null

  test.afterEach(async ({ backend }) => {
    await putRight(backend)
    if (workflow) {
      await backend.declineWaitingChecks(workflow)
      await backend.delete('alice', `/api/v1/use-cases/${workflow}`, [200, 404])
    }
    workflow = null
  })

  test('LIVE-what-changed: a first run that stops has never worked, and a later stop names the version that went live since it did', async ({ browser, backend }, info) => {
    const id = await backend.setUpLive('alice', { name: `What changed ${randomUUID().slice(0, 6)}`, instruction: 'Check LangGraph for a new release and raise a ticket in MOCK.', agents: AGENTS })
    workflow = id

    const first = await stops(backend, id)
    await asPerson(browser, 'bob', first, async (page) => {
      await expect(changed(page)).toContainText('This workflow hasn’t worked yet, so there’s no earlier run to compare.')
    })

    const good = await works(backend, id)
    await asPerson(browser, 'alice', good, async (page) => {
      await expect(page.getByRole('main')).toContainText('Waiting for approval')
      await expect(changed(page), 'a run that didn’t stop has nothing to explain').toHaveCount(0)
    })
    await approve(backend, good)

    const saved = await backend.saveWorkflowSchedule('carol', id, { day: 'monday', at: '09:00' })
    expect(saved.status).toBe(200)
    const second = await stops(backend, id)
    for (const user of ['alice', 'bob']) {
      await asPerson(browser, user, second, async (page) => {
        await expect(changed(page)).toContainText(/Version \d+ went live on .+\. Carol saved its schedule\./)
        await expect(changed(page)).toContainText(/It last worked on .+\./)
        await changed(page).getByText('More about this version', { exact: true }).click()
        await expect(changed(page)).toContainText('Now runs every Monday at 9:00.')
        await expect(changed(page).getByRole('button'), 'the stop keeps its one main button').toHaveCount(0)
        await shot(page, info, `what-changed-${user}`)
      })
    }
  })
})
