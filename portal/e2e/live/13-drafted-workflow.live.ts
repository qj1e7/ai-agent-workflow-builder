import path from 'node:path'
import { expectAccessible } from '../support/axe'
import { assertClean, watchPage } from '../support/test'
import { askAndWait } from './support/edit'
import { connectMockModel } from './support/settings'
import { expect, test } from './support/test'
import { devContext, draftPane, draftTab, OUT, shot } from './support/ui'

/**
 * A workflow drafted from words (ADR 0051, build steps 6 and 7): an Operator asks in the chat, the drafter lays it out, and the card
 * asks the settings it still needs one at a time. Deploy to live is its one button (ADR 0061): it asks an Approver, a different
 * Approver finds it in Needs you and decides on its own page with Approve and deploy, and the platform then moves it, tests it and
 * turns it on. The person who asked, changed it or answered its questions can never decide it.
 */

const WORDS = 'Draft an n8n workflow that every Monday at 09:00 checks langchain-ai/langgraph for a new release and raises a ticket in MOCK'
/** Names no time, so the card asks for one. */
const WORDS_NO_TIME = 'Draft an n8n workflow that every Monday checks langchain-ai/langgraph for a new release and raises a ticket in MOCK, for the questions'

test.describe('Drafted workflow', () => {
  let useCaseId: string | null = null

  test.beforeAll(async ({ baseURL }) => {
    await connectMockModel(String(baseURL))
  })

  test.afterAll(async ({ backend }) => {
    if (useCaseId !== null) await backend.delete('alice', `/api/v1/use-cases/${useCaseId}`, [200, 404])
  })

  test('DRAFTED-flow: Alice presses Send for approval, Bob presses Approve and deploy from Needs you, and the card says it is on', async ({ browser, backend }, info) => {
    const aliceContext = await devContext(browser, 'alice', { reducedMotion: true })
    const alice = await aliceContext.newPage()
    const watchAlice = watchPage(alice)
    await alice.goto('/')
    const answer = await askAndWait(alice, WORDS)

    // An answer makes a new revision that stays on this card, so the card is found by its pill and not by its revision.
    const card = answer.locator('section', { has: alice.locator('[data-draft-pill]') })
    await expect(card.locator('[data-draft-pill]'), 'the drafter works, then it is a Draft').toHaveText('Draft', { timeout: 90_000 })
    const pane = await draftPane(alice)
    await expect(card.getByRole('button', { name: 'Send for approval' }), 'the chat’s card is compact: the button is in the pane’s bar').toHaveCount(0)
    // The step line leaves the Portal start out. The canvas under it in the Steps tab is n8n's own map, so it keeps every block.
    await draftTab(pane, 'Steps')
    const stepLine = pane.getByRole('list', { name: 'Steps in order' })
    await expect(stepLine).toBeVisible()
    await expect(stepLine.getByText('Start from the Portal'), 'the step line leaves the Portal start out').toHaveCount(0)
    await draftTab(pane, 'Overview')
    await expect(pane.locator('[data-in-short]')).toBeVisible()
    const name = (await card.getByRole('heading', { level: 3 }).innerText()).trim()
    await expect(pane.getByText('Who approves “Make the ticket” on each run?'), 'the draft asks what it still needs').toBeVisible()
    await expect(pane.getByRole('button', { name: 'Send for approval' }), 'Send for approval stays off until nothing is needed').toHaveCount(0)
    await pane.getByRole('button', { name: 'Any Approver on the team' }).click()
    await expect(pane.getByText('Who approves “Make the ticket” on each run?')).toHaveCount(0)
    await expect(pane.getByRole('button', { name: 'Send for approval' })).toBeVisible()
    await expect(pane.getByRole('button', { name: 'Turn on' }), 'one button, no separate Turn on').toHaveCount(0)
    await expect(pane.getByRole('button', { name: 'Ask for a change' })).toBeVisible()
    await expectAccessible(alice, path.join(OUT, 'axe'), 'drafted-card')
    await shot(alice, info, 'drafted-card')

    const setUpPosts = async () => (await backend.teamsMessages()).filter((message) => message.link.startsWith('/deploy-approvals/'))
    const postedBefore = new Set((await setUpPosts()).map((message) => message.id))
    const postedNow = async () => (await setUpPosts()).find((message) => !postedBefore.has(message.id))
    await pane.getByRole('button', { name: 'Send for approval' }).click()
    await expect(card.getByText('Waiting for an Approver. You can’t approve your own draft.'), 'Send for approval asks an Approver first').toBeVisible({ timeout: 20_000 })
    await expect(pane.getByRole('button', { name: 'Send for approval' })).toHaveCount(0)
    await shot(alice, info, 'drafted-waiting')

    // The platform posts the request in Teams as a job of its own, so it can land a moment after the card says it waits.
    await expect.poll(postedNow, { message: 'the deploy approval is posted in Teams with a link to its page', timeout: 30_000 }).toBeDefined()
    const link = (await postedNow())?.link ?? ''

    // A second tab, so the chat that holds her card stays as it is.
    const aliceTab = await aliceContext.newPage()
    const watchAliceTab = watchPage(aliceTab)
    await aliceTab.goto(link)
    await expect(aliceTab.getByRole('heading', { level: 1 })).toHaveText(`Deploy to live: ${name}`)
    await expect(aliceTab.getByText('Waiting for an Approver. You can’t approve your own draft.'), 'the person who asked for it reads why, as her card says it, not a button, though she is an Approver').toBeVisible()
    // Exact names: the rail's person button, "Alice, Operator, Approver and Admin", holds the word too.
    await expect(aliceTab.getByRole('button', { name: 'Approve and deploy', exact: true })).toHaveCount(0)
    await expect(aliceTab.getByRole('button', { name: 'Decline', exact: true })).toHaveCount(0)
    await shot(aliceTab, info, 'deploy-approval-alice')
    await aliceTab.goto('/')
    await expect(aliceTab.locator(`a[href="${link}"]`), 'it is not in the Needs you of the person who made it').toHaveCount(0)

    const bobContext = await devContext(browser, 'bob', { reducedMotion: true })
    const bob = await bobContext.newPage()
    const watchBob = watchPage(bob)
    await bob.goto('/workflows')
    const bobRow = bob.locator('li[data-drafted]', { has: bob.locator(`a[href="${link}"]`) })
    await expect(bobRow, 'walk Z1, W3: Workflows lists it for whoever may decide it, and leads to the approval').toHaveCount(1)
    await expect(bobRow).toContainText('Needs your approval to go live.')
    await shot(bob, info, 'deploy-on-workflows-bob')
    await bob.goto('/')
    const row = bob.locator(`a[href="${link}"]`)
    await expect(row, 'one Needs you row for an Approver who can say yes').toHaveCount(1)
    await expect(row).toContainText(`${name} needs your approval to go live`)
    await shot(bob, info, 'deploy-needs-you-bob')
    await row.click()
    await expect(bob).toHaveURL(new RegExp(`${link}$`))
    await expect(bob.getByRole('heading', { level: 1 }), 'the decision card leads the page (ADR 0075)').toHaveText(`Deploy to live: ${name}`)
    await expect(bob.locator('[data-card-tag]')).toHaveText('Waiting for approval')
    const main = bob.getByRole('main')
    await expect(main.getByText('This needs your approval to go live.'), 'the badge alone says it (I2)').toHaveCount(0)
    for (const label of ['Asked by', 'When', 'Does', 'Changes', 'Risk', 'Who decides', 'Until']) await expect(main.locator('dt', { hasText: label }), `the ${label} row is in view (I2)`).toBeVisible()
    await expect(main.getByText('Waits for an Approver').first(), 'the rest waits under Details (I2)').toBeHidden()
    // The rest sits in one fold under the buttons, as the sketch draws the Approver's page (redrawn 6 Dec 2026).
    await main.locator('summary', { hasText: /^Details$/ }).click()
    await expect(main.getByText('Waits for an Approver').first(), 'each write says whether it waits for an Approver').toBeVisible()
    for (const heading of ['What it reads and changes', 'Settings', 'What the platform added and checked']) await expect(main.getByRole('heading', { name: heading, exact: true }), `${heading} is one press away, in Details`).toBeVisible()
    await expect(main.getByRole('region', { name: 'What the platform added and checked' }).getByText('Passed', { exact: true })).toBeVisible()
    await expect(bob.getByRole('main').getByRole('button', { name: 'More details' })).toHaveCount(0)
    await expectAccessible(bob, path.join(OUT, 'axe'), 'deploy-approval-bob')
    await shot(bob, info, 'deploy-approval-bob')
    await bob.getByRole('button', { name: 'Approve and deploy', exact: true }).click()
    await expect(bob.getByText(/^Approved by Bob at \d{2}:\d{2}\. Deployed to live\. The check passed, so it’s live\.$/), 'the page says where the deploy stands').toBeVisible({ timeout: 90_000 })
    const open = bob.getByRole('link', { name: 'Open it' })
    const href = await open.getAttribute('href')
    useCaseId = href?.split('/').at(-1) ?? null
    await shot(bob, info, 'deploy-approval-approved')

    await expect(card.getByText('Approved by Bob, and deployed to live. The check passed, so it’s live.'), 'the same card says who approved it').toBeVisible({ timeout: 30_000 })
    await expect(answer.locator('[data-draft-pill]').last(), 'the test run passed, so it is live').toHaveText('Live', { timeout: 90_000 })
    await shot(alice, info, 'drafted-on')

    await alice.goto('/workflows')
    const listed = alice.locator(`li[data-workflow-id="${useCaseId ?? ''}"]`)
    await expect(listed.getByText('Live', { exact: true }), 'Workflows lists it as Live, as the card says').toBeVisible()
    await shot(alice, info, 'drafted-on-workflows')

    assertClean(watchAlice)
    assertClean(watchAliceTab)
    assertClean(watchBob)
    await aliceContext.close()
    await bobContext.close()
  })

  test('DRAFTED-questions: a time the card cannot read stays a question, a time it can read goes on to the next one', async ({ browser }, info) => {
    const aliceContext = await devContext(browser, 'alice', { reducedMotion: true })
    const alice = await aliceContext.newPage()
    const watchAlice = watchPage(alice)
    await alice.goto('/')
    const answer = await askAndWait(alice, WORDS_NO_TIME)

    const card = answer.locator('section', { has: alice.locator('[data-draft-pill]') })
    await expect(card.locator('[data-draft-pill]')).toHaveText('Draft', { timeout: 90_000 })
    const pane = await draftPane(alice)
    await draftTab(pane, 'Overview')
    await expect(pane.getByText('Mondays, at what time?'), 'the words name no time, so it asks for one first').toBeVisible()
    await expect(pane.getByRole('button', { name: 'Send for approval' })).toHaveCount(0)
    await shot(alice, info, 'drafted-question-time')

    await pane.getByRole('button', { name: 'Type a time' }).click()
    await pane.getByRole('textbox', { name: 'Type a time' }).fill('9')
    await pane.getByRole('button', { name: 'Set' }).click()
    await expect(pane.getByRole('alert'), 'a time it cannot read stays a question, with the words under the box').toContainText("I couldn’t read a time in that.")
    await expect(pane.getByText('Mondays, at what time?')).toBeVisible()

    await pane.getByRole('textbox', { name: 'Type a time' }).fill('9:30')
    await pane.getByRole('button', { name: 'Set' }).click()
    await expect(pane.getByText('Mondays, at what time?')).toHaveCount(0)
    await expect(pane.getByText('Who approves “Make the ticket” on each run?'), 'the next question comes up').toBeVisible()
    await pane.getByRole('button', { name: 'Any Approver on the team' }).click()
    await expect(pane.getByRole('button', { name: 'Send for approval' })).toBeVisible()
    await expectAccessible(alice, path.join(OUT, 'axe'), 'drafted-card-answered')
    await shot(alice, info, 'drafted-question-answered')

    assertClean(watchAlice)
    await aliceContext.close()
  })
})
