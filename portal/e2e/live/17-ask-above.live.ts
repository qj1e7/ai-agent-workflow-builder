import path from 'node:path'
import type { Browser, Locator, Page, TestInfo } from '@playwright/test'
import { expectAccessible } from '../support/axe'
import { assertClean, watchPage } from '../support/test'
import { askAndWait, newestAnswer } from './support/edit'
import { connectMockModel, openSettings, signedInAs } from './support/settings'
import type { Backend } from './support/stack'
import { expect, test } from './support/test'
import { devContext, draftPane, draftTab, OUT, shot } from './support/ui'

/**
 * An Ask an Approver step that asks only above a number of records (ADR 0070, section 5), on real n8n: an Operator sets the number on
 * the draft, an Approver reads it before it goes live, a run at the number asks nobody and says so, and one above it waits. An Admin
 * sets the usual number, which a new draft starts at as a guess.
 */

/** LangGraph's releases on the mock GitHub, which reach the step as one item each. */
const RELEASES = 22
const POSTS = 'Draft an n8n workflow that every Monday at 09:00 checks langchain-ai/langgraph for a new release and posts each release in #support in Slack'
const BAD_NUMBER = 'Use a whole number from 1 to 100.'

const draftOf = (page: Page, answer: Locator): Locator => answer.locator('section', { has: page.locator('[data-draft-pill]') })
const stepRow = (card: Locator): Locator => card.getByRole('listitem').filter({ hasText: 'Approval step' })

async function drafted(page: Page, words: string): Promise<Locator> {
  await page.goto('/')
  await askAndWait(page, words)
  const details = page.getByRole('list', { name: 'Plan details' })
  await expect(details.getByText(words, { exact: true }), 'Carol can review her full request before drafting').toBeVisible()
  await expect(details, 'the review explains what still needs checking').toContainText('Check the generated steps')
  await expect(page.getByRole('main')).not.toContainText('I can’t put results in Slack')
  await page.getByRole('button', { name: 'Create draft', exact: true }).click()
  const chat = draftOf(page, newestAnswer(page))
  await expect(chat.locator('[data-draft-pill]')).toHaveText('Draft', { timeout: 90_000 })
  const card = await draftPane(page)
  await draftTab(card, 'Overview')
  const anyone = card.getByRole('button', { name: 'Any Approver on the team' })
  await expect(anyone.or(stepRow(card)).first()).toBeVisible()
  if ((await anyone.count()) > 0) await anyone.click()
  await expect(stepRow(card)).toBeVisible()
  return card
}

/** Bob reads the number on the deploy approval page and approves it. Returns the workflow's id. */
async function approvedByBob(browser: Browser, backend: Backend, info: TestInfo, card: Locator, number: number): Promise<string> {
  const posts = async () => (await backend.teamsMessages()).filter((message) => message.link.startsWith('/deploy-approvals/'))
  const before = new Set((await posts()).map((message) => message.id))
  const posted = async () => (await posts()).find((message) => !before.has(message.id))
  await card.getByRole('button', { name: 'Send for approval' }).click()
  await expect.poll(posted, { message: 'the deploy approval is posted in Teams', timeout: 30_000 }).toBeDefined()
  const context = await devContext(browser, 'bob', { reducedMotion: true })
  const bob = await context.newPage()
  const watch = watchPage(bob)
  await bob.goto((await posted())?.link ?? '')
  const asks = bob.getByRole('main').locator('[data-decision-card] [data-about="records"]')
  await expect(asks, 'the page says when nobody is asked, before he approves').toContainText(`A run asks an Approver only above ${number} records. At ${number} or fewer, nobody is asked.`)
  await expectAccessible(bob, path.join(OUT, 'axe'), `ask-above-deploy-${number}`)
  await shot(bob, info, `ask-above-deploy-${number}`)
  await bob.getByRole('button', { name: 'Approve and deploy', exact: true }).click()
  const open = bob.getByRole('link', { name: 'Open it' })
  await expect(open).toBeVisible({ timeout: 90_000 })
  const id = (await open.getAttribute('href'))?.split('/').at(-1) ?? ''
  assertClean(watch)
  await context.close()
  return id
}

test.describe('Ask above a number', () => {
  const made: string[] = []

  test.beforeAll(async ({ baseURL }) => {
    await connectMockModel(String(baseURL))
  })

  test.afterAll(async ({ backend }) => {
    for (const id of made) await backend.delete('alice', `/api/v1/use-cases/${id}`, [200, 404])
  })

  test('ASK-ABOVE-not-asked: Carol answers the card’s question, Bob approves the number, and a run at it asks nobody and says so', async ({ browser, backend }, info) => {
    const context = await devContext(browser, 'carol', { reducedMotion: true })
    const carol = await context.newPage()
    const watch = watchPage(carol)
    const card = await drafted(carol, `${POSTS}, and asks an Approver only above ${RELEASES} records`)

    const main = carol.getByRole('main')
    await expect(card, 'the draft keeps the reviewed Slack channel').toContainText(/Slack\W+#support\b/)
    await expect(main, 'it never says it can’t do what the draft does').not.toContainText('I can’t put results in Slack')
    const row = stepRow(card)
    await expect(row, 'a number in her words is asked about, never used by itself').toContainText('When should “Ask an Approver” ask?')
    await expect(card.getByRole('button', { name: 'Send for approval' }), 'the draft can’t go before she answers').toHaveCount(0)
    for (const name of ['Every time', `Only above ${RELEASES} records`, 'Only above 20 records', 'Another number']) await expect(row.getByRole('button', { name, exact: true })).toBeVisible()
    await expectAccessible(carol, path.join(OUT, 'axe'), 'ask-above-question')
    await shot(carol, info, 'ask-above-question')
    await row.getByRole('button', { name: `Only above ${RELEASES} records`, exact: true }).click()

    const number = row.getByLabel('Records, 1 to 100')
    await expect(number).toHaveValue(String(RELEASES))
    await expect(row.getByRole('button', { name: 'Only above', exact: true })).toHaveAttribute('aria-pressed', 'true')
    await number.fill('150')
    await expect(row.getByRole('alert')).toHaveText(BAD_NUMBER)
    await expect(card.getByRole('button', { name: 'Fix the number first' }), 'the button says what to fix').toBeDisabled()
    await shot(carol, info, 'ask-above-bad-number')
    await number.fill(String(RELEASES))
    await expect(row.getByRole('alert')).toHaveCount(0)
    await expect(card, 'the Approves row says the same number').toContainText(`Then any Approver except you, only above ${RELEASES} records.`)
    await expect(card.getByRole('button', { name: 'Send for approval' })).toBeEnabled()
    // Under the mouse too: the choice in use once lost its dark background there and kept its light words.
    await row.getByRole('button', { name: 'Only above', exact: true }).hover()
    await expectAccessible(carol, path.join(OUT, 'axe'), 'ask-above-chosen')
    await shot(carol, info, 'ask-above-chosen')

    const id = await approvedByBob(browser, backend, info, card, RELEASES)
    made.push(id)
    await carol.goto(`/workflows/${id}`)
    await expect(carol.getByRole('main'), 'the step names who can approve, and above how many').toContainText(`above ${RELEASES} records`)
    await expect(carol.getByRole('main'), 'the page never says it was set up without the number it has').not.toContainText('It was set up without')
    await shot(carol, info, 'ask-above-workflow')

    const runId = await backend.checkNow('carol', id)
    await backend.waitForState(runId, ['succeeded'])
    await carol.goto(`/runs/${runId}`)
    await expect(main).toContainText(`Nobody was asked. ${RELEASES} records, and it asks above ${RELEASES}.`)
    await expect(main.getByText('Not asked', { exact: true })).toBeVisible()
    await expect(main, 'n8n’s own block posted, so the page never says nothing changed').not.toContainText('Changed nothing')
    await expectAccessible(carol, path.join(OUT, 'axe'), 'ask-above-not-asked')
    await shot(carol, info, 'ask-above-not-asked')

    assertClean(watch)
    await context.close()
  })

  test('ASK-ABOVE-asked: a run above the number waits for Bob, whose page says why it asked', async ({ browser, backend }, info) => {
    const above = RELEASES - 1
    const context = await devContext(browser, 'carol', { reducedMotion: true })
    const carol = await context.newPage()
    const card = await drafted(carol, `${POSTS}, and asks an Approver only above ${above} records`)
    await stepRow(card)
      .getByRole('button', { name: `Only above ${above} records`, exact: true })
      .click()
    const id = await approvedByBob(browser, backend, info, card, above)
    made.push(id)
    const runId = await backend.checkNow('carol', id)
    await backend.waitForState(runId, ['awaiting_approval'])

    const bobContext = await devContext(browser, 'bob', { reducedMotion: true })
    const bob = await bobContext.newPage()
    const watch = watchPage(bob)
    await bob.goto(`/runs/${runId}`)
    await expect(bob.getByRole('main')).toContainText(`${RELEASES} records. This step asks above ${above}.`)
    await expect(bob.getByRole('main')).not.toContainText('Nobody was asked')
    await expectAccessible(bob, path.join(OUT, 'axe'), 'ask-above-asked')
    await shot(bob, info, 'ask-above-asked')
    await bob.getByRole('button', { name: 'Approve', exact: true }).click()
    await backend.waitForState(runId, ['succeeded'])
    await expect(bob.getByRole('main').getByText('Not asked', { exact: true })).toHaveCount(0)
    await shot(bob, info, 'ask-above-approved')

    assertClean(watch)
    await bobContext.close()
    await context.close()
  })

  test('ASK-ABOVE-usual: Alice sets the usual number, Carol’s next draft starts at it as a guess, and Every time takes it off', async ({ browser, backend }, info) => {
    const adminContext = await signedInAs(browser, 'alice')
    const alice = await adminContext.newPage()
    const watch = watchPage(alice)
    const NAME = 'Records before an Approver is asked'
    try {
      await openSettings(alice, 'defaults')
      const row = alice.getByRole('list', { name: 'Team defaults' }).getByRole('listitem').filter({ hasText: NAME })
      await row.getByRole('button', { name: `Change ${NAME}` }).click()
      await row.getByRole('textbox').fill('0')
      await row.getByRole('textbox').press('Enter')
      await expect(row.getByRole('alert')).toHaveText(BAD_NUMBER)
      await row.getByRole('textbox').fill('25')
      await row.getByRole('textbox').press('Enter')
      await expect(row).toContainText('25 records')
      await expect(alice.getByRole('region', { name: 'Changes' })).toContainText('Alice moved the records before an Approver is asked from 20 to 25.')
      await expectAccessible(alice, path.join(OUT, 'axe'), 'ask-above-settings')
      await shot(alice, info, 'ask-above-settings')

      const context = await devContext(browser, 'carol', { reducedMotion: true })
      const carol = await context.newPage()
      const card = await drafted(carol, `${POSTS}, after an Approver says so`)
      const step = stepRow(card)
      await expect(step.getByLabel('Records, 1 to 100')).toHaveValue('25')
      await expect(step).toContainText('From team defaults. A guess you can change.')
      await shot(carol, info, 'ask-above-guess')
      await step.getByRole('button', { name: 'Every time', exact: true }).click()
      await expect(step.getByLabel('Records, 1 to 100')).toHaveCount(0)
      await expect(card).toContainText('Then any Approver except you, on each run.')
      await shot(carol, info, 'ask-above-every-time')
      await context.close()
      assertClean(watch)
    } finally {
      await backend.send('PUT', 'alice', '/api/v1/settings/team-defaults/ask_above', { value: '20' })
      await adminContext.close()
    }
  })
})
