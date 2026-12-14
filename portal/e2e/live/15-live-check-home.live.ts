import path from 'node:path'
import { randomUUID } from 'node:crypto'
import { expectAccessible } from '../support/axe'
import { assertClean, watchPage } from '../support/test'
import { expect, test } from './support/test'
import { devContext, OUT, shot } from './support/ui'

// ADR 0067, PR 7: Home and the workflow page show the live check. The workflow writes a new ticket in Jira project MOCK with our own
// block, so only a Jira admin can fix a write that stops fitting (ADR 0066, 13 Dec amendment): no button, and the line says who. The
// practice Jira makes Component required, a run starts and is stopped before anything runs, and Home has one row for it. Home's row is
// a tile, one link to the workflow's page, with the title first and the line under it.

const AGENTS = [{ card_id: 'crd_version_checker', values: { 'GitHub repository': 'langchain-ai/langgraph', 'Jira project': 'MOCK' } }]
const FIELDS = '/api/v1/dev/practice-jira/fields'
// Runs the daily check of one workflow now and confirms it, so a doesn't-fit reading is a row at once (it only reads).
const checkTheRow = (useCaseId: string) => `/api/v1/dev/live-check/${useCaseId}/now`
// Not anchored: the row's text starts with its title, and the page's line with "Last run stopped before anything ran.".
const NOW_NEEDS = /Jira project MOCK now needs .+ on new tickets\./

test.describe('a write that no longer fits shows on Home and on the workflow page', () => {
  const name = `Live check ${randomUUID().slice(0, 6)}`
  let useCaseId = ''

  test.beforeAll(async ({ backend }) => {
    useCaseId = await backend.setUpLive('alice', { name, instruction: 'Check LangGraph for a new release and raise a ticket in MOCK.', agents: AGENTS })
  })

  test.afterAll(async ({ backend }) => {
    await backend.send('POST', 'alice', FIELDS, { change: 'reset' })
    if (useCaseId === '') return
    await backend.declineWaitingChecks(useCaseId)
    await backend.delete('alice', `/api/v1/use-cases/${useCaseId}`, [200, 404])
  })

  test('one Needs you row says it was stopped before anything ran, and the page says the same with no button', async ({ backend, browser }, info) => {
    const made = await backend.send('POST', 'alice', FIELDS, { change: 'required', project: 'MOCK', issue_type: 'Task', field: 'components' })
    expect(made.status, `the practice Jira makes Component required: ${JSON.stringify(made.body)}`).toBe(204)
    const read = await backend.send('POST', 'alice', checkTheRow(useCaseId))
    expect(read.status, `the daily check reads and confirms: ${JSON.stringify(read.body)}`).toBe(204)
    const runId = await backend.checkNow('alice', useCaseId)
    await backend.waitForState(runId, ['failed'], 150_000)

    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    const watch = watchPage(page)
    await page.goto('/')
    const row = page.locator(`li[data-home-item="live_check:${useCaseId}"]`)
    await expect(row, 'one row for the workflow').toHaveCount(1)
    await expect(row).toContainText(`${name} was stopped before anything ran`)
    await expect(row).toContainText(NOW_NEEDS)
    await expect(row).toContainText('A Jira admin can')
    await expect(row.getByRole('button'), 'our block has no button on the row').toHaveCount(0)
    await expect(row.getByRole('link'), 'the row is one link, to the workflow’s page').toHaveCount(1)
    await expect(row.getByRole('link')).toHaveAttribute('href', `/workflows/${useCaseId}`)
    await expect(page.locator(`li[data-home-item="stopped:${runId}"]`), 'the stopped run is part of the row, not a second item').toHaveCount(0)
    await shot(page, info, 'live-check-home')

    await page.goto(`/workflows/${useCaseId}`)
    const main = page.getByRole('main')
    await expect(main.getByRole('heading', { level: 1, name })).toBeVisible()
    await expect(main.getByText(/^Last run stopped before anything ran\. /), 'the page says the run was stopped').toHaveCount(1)
    await expect(main.getByText(NOW_NEEDS), 'the page says what no longer fits').toHaveCount(1)
    await expect(main.getByText(/A Jira admin can/), 'and who can fix it').toHaveCount(1)
    await expect(main.getByRole('button', { name: 'Open in n8n' }), 'our block has no button').toHaveCount(0)
    await expect(main.getByRole('link', { name: 'Open the run' }), 'the live check is the one line, so the run isn’t offered beside it').toHaveCount(0)
    await expectAccessible(page, path.join(OUT, 'axe'), 'live-check-workflow')
    await shot(page, info, 'live-check-workflow')
    assertClean(watch)
    await context.close()
  })

  test('once the field is put back, the daily check reads again and the row and the page line go', async ({ backend, browser }) => {
    const reset = await backend.send('POST', 'alice', FIELDS, { change: 'reset' })
    expect(reset.status).toBe(204)
    const read = await backend.send('POST', 'alice', checkTheRow(useCaseId))
    expect(read.status, `the daily check reads again: ${JSON.stringify(read.body)}`).toBe(204)
    const context = await devContext(browser, 'alice')
    const page = await context.newPage()
    await page.goto('/')
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
    await expect(page.locator(`li[data-home-item="live_check:${useCaseId}"]`), 'a reading that fits clears the row').toHaveCount(0, { timeout: 60_000 })
    await page.goto(`/workflows/${useCaseId}`)
    await expect(page.getByRole('main').getByText(NOW_NEEDS), 'and the page line').toHaveCount(0)
    await context.close()
  })
})
