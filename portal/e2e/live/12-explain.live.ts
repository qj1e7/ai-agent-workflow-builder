import path from 'node:path'
import type { Locator, Page } from '@playwright/test'
import { expectAccessible } from '../support/axe'
import { assertClean, watchPage } from '../support/test'
import { askAndWait, tag } from './support/edit'
import { connectMockModel } from './support/settings'
import type { Backend } from './support/stack'
import { expect, test } from './support/test'
import { devContext, openFold, OUT, shot } from './support/ui'

/**
 * Explain in the chat (ADR 0051, section 6): the Planner's answer to “explain the …” is the sentence the workflow's page shows,
 * with Open the workflow, and no report. Code reads the request and builds the answer, so no model is asked. The Explain page is
 * gone: no row, workflow page, version or side panel links to it, and an old Explain address opens the workflow's page.
 */

const DAILY_8 = { day: 'every_day', at: '08:00' }

// Both release checks share this word. It sits inside "release check", so a workflow named just "Release check", as the Home specs leave, never answers for them.
const OURS = tag()

interface Made {
  readonly id: string
  readonly name: string
}

/** A release check that reads one repository and creates Jira tickets in MOCK after approval, as the Planner's version checker lays it out. */
async function releaseCheck(backend: Backend, name: string, repository: string): Promise<Made> {
  const agents = [{ card_id: 'crd_version_checker', values: { 'GitHub repository': repository, 'Jira project': 'MOCK' } }]
  const id = await backend.setUpLive('alice', { name, instruction: `Check ${repository} for a new release and raise a ticket in MOCK.`, agents, schedule: DAILY_8 })
  return { id, name }
}

const panel = (page: Page): Locator => page.locator('#side-panel')
const panelHeading = (page: Page): Locator => page.locator('#side-panel-h')

/** The sentence a release check's page shows, as the chat's answer says it too. */
const says = (scope: Locator, repository: string): Locator => scope.getByText(new RegExp(`check ${repository.replace('/', '\\/')} on GitHub for a new release`))

async function expectNoReport(scope: Locator): Promise<void> {
  await expect(scope.getByText(/Step by step|Who approves each write|Reworded|Code’s wording/), 'no report').toHaveCount(0)
}

test.describe('Explain this workflow', () => {
  let fastapi: Made
  let terraform: Made
  let versioned: Made
  const others: Made[] = []

  test.beforeAll(async ({ backend, baseURL }) => {
    await connectMockModel(String(baseURL))
    fastapi = await releaseCheck(backend, `FastAPI release ${OURS} check`, 'fastapi/fastapi')
    terraform = await releaseCheck(backend, `Terraform release ${OURS} check`, 'hashicorp/terraform')
    versioned = await releaseCheck(backend, `Versioned check ${tag()}`, 'fastapi/fastapi')
    // The chat's card shows five workflows, and See all workflows only when there are more.
    for (let more = 0; more < 3; more += 1) others.push(await releaseCheck(backend, `Another check ${tag()}`, 'fastapi/fastapi'))
    const saved = await backend.saveWorkflowSchedule('alice', versioned.id, { day: 'monday', at: '09:00' })
    expect(saved.status, `alice moves ${versioned.name} to version 2: ${JSON.stringify(saved.body)}`).toBe(200)
  })

  test.afterAll(async ({ backend }) => {
    for (const made of [fastapi, terraform, versioned, ...others]) await backend.delete('alice', `/api/v1/use-cases/${made.id}`, [200, 404])
  })

  test('EXPLAIN-gone: no Explain on a Workflows row, the workflow page, its versions or the side panel, and an old Explain address opens the workflow’s page', async ({ browser }, info) => {
    for (const person of ['alice', 'bob'] as const) {
      const context = await devContext(browser, person, { reducedMotion: true })
      const page = await context.newPage()
      const watch = watchPage(page)
      await page.goto('/workflows')
      const row = page.locator(`li[data-workflow-id="${versioned.id}"]`)
      await expect(row.getByRole('link', { name: new RegExp(`^${versioned.name}`) }), person).toBeVisible()
      await expect(row.getByRole('link', { name: /^Explain/ }), `${person}: no Explain on the row`).toHaveCount(0)

      await page.goto(`/workflows/${versioned.id}`)
      await openFold(page, 'History')
      await expect(page.getByRole('list', { name: 'Versions, newest first' }).getByRole('listitem'), 'both versions are listed').toHaveCount(2)
      await expect(page.getByRole('main').getByRole('link', { name: /^Explain/ }), `${person}: no Explain on the page or a version`).toHaveCount(0)
      await expect(page.getByRole('main').getByRole('button', { name: /^Explain/ })).toHaveCount(0)
      if (person === 'alice') await shot(page, info, 'explain-gone-workflow-page')

      await page.goto(`/workflows/${fastapi.id}/explain?version=1`)
      await expect(page, 'an old Explain address opens the workflow’s page').toHaveURL(new RegExp(`/workflows/${fastapi.id}$`))
      await expect(page.getByRole('heading', { level: 1 })).toHaveText(fastapi.name)
      await expect(page.getByRole('main')).not.toContainText('Step by step')
      assertClean(watch)
      await context.close()
    }

    const context = await devContext(browser, 'alice', { reducedMotion: true })
    const page = await context.newPage()
    await page.goto('/')
    await askAndWait(page, 'Check my workflows')
    await page.getByRole('button', { name: 'See all workflows' }).last().click()
    const listed = panel(page).locator(`li[data-workflow-id="${fastapi.id}"]`)
    await expect(listed).toBeVisible()
    await expect(listed.getByRole('button', { name: /^Explain/ }), 'no Explain beside a row in the panel').toHaveCount(0)
    await listed.getByRole('button', { name: new RegExp(`^${fastapi.name}`) }).first().click()
    await expect(panelHeading(page)).toHaveText(fastapi.name)
    await expect(panel(page).getByRole('link', { name: /^Explain/ }), 'no Explain in the workflow’s panel').toHaveCount(0)
    await expectAccessible(page, path.join(OUT, 'axe'), 'explain-gone-panel')
    await context.close()
  })

  test('EXPLAIN-chat: “explain the FastAPI release check” answers with the sentence its page shows and Open the workflow, and no report', async ({ browser }, info) => {
    const context = await devContext(browser, 'alice', { reducedMotion: true })
    const page = await context.newPage()
    const watch = watchPage(page)
    await page.goto('/')
    const answer = await askAndWait(page, `explain the ${fastapi.name}`)
    await expect(answer.getByRole('heading', { level: 3, name: fastapi.name })).toBeVisible()
    const sentence = says(answer, 'fastapi/fastapi')
    await expect(sentence).toHaveText('Every day at 8:00, check fastapi/fastapi on GitHub for a new release. If there is one, create an upgrade ticket in Jira project MOCK, after approval.')
    await expectNoReport(answer)
    await expect(answer.getByRole('button', { name: 'Open the workflow' })).toHaveCount(1)
    await shot(page, info, 'explain-chat-sentence')

    const said = (await sentence.innerText()).trim()
    await answer.getByRole('button', { name: 'Open the workflow' }).click()
    await expect(panelHeading(page)).toHaveText(fastapi.name)
    await expect(panel(page).getByText(said, { exact: true }), 'the side panel shows the same sentence').toBeVisible()
    await page.goto(`/workflows/${fastapi.id}`)
    await expect(page.getByRole('main').getByText(said, { exact: true }), 'the workflow’s page shows the same sentence').toBeVisible()
    assertClean(watch)
    await context.close()
  })

  test('EXPLAIN-which: words that match several workflows ask Which workflow?, a choice explains it, and words that match none say so', async ({ browser }) => {
    const context = await devContext(browser, 'alice', { reducedMotion: true })
    const page = await context.newPage()
    await page.goto('/')
    const which = await askAndWait(page, `explain the release ${OURS} check`)
    await expect(which.getByRole('heading', { level: 3, name: 'Which workflow?' })).toBeVisible()
    await which.getByRole('button', { name: terraform.name, exact: true }).click()
    const chosen = page.getByRole('list', { name: 'Conversation with the Planner' }).locator(':scope > li').last()
    await expect(chosen.getByRole('heading', { level: 3, name: terraform.name })).toBeVisible({ timeout: 30_000 })
    await expect(says(chosen, 'hashicorp/terraform')).toBeVisible()

    const none = await askAndWait(page, 'explain the Kubernetes check')
    await expect(none.getByRole('heading', { level: 3, name: 'I can’t find a workflow called that.' })).toBeVisible()
    await expect(none).toContainText('I looked for “Kubernetes check”.')
    await none.getByRole('button', { name: 'Check my workflows' }).click()
    await expect(panelHeading(page)).toHaveText('Workflows')
    await context.close()
  })

  test('EXPLAIN-it: “explain it” explains the workflow open in the side panel', async ({ browser }) => {
    const context = await devContext(browser, 'alice', { reducedMotion: true })
    const page = await context.newPage()
    await page.goto('/')
    await askAndWait(page, 'Check my workflows')
    await page.getByRole('button', { name: 'See all workflows' }).last().click()
    await panel(page).locator(`li[data-workflow-id="${terraform.id}"]`).getByRole('button', { name: new RegExp(`^${terraform.name}`) }).first().click()
    await expect(panelHeading(page)).toHaveText(terraform.name)
    const answer = await askAndWait(page, 'explain it')
    await expect(answer.getByRole('heading', { level: 3, name: terraform.name })).toBeVisible({ timeout: 30_000 })
    await expect(says(answer, 'hashicorp/terraform')).toBeVisible()
    await expectNoReport(answer)
    await context.close()
  })
})
