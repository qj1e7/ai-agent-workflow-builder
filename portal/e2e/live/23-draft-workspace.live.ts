import { mkdirSync, readFileSync } from 'node:fs'
import path from 'node:path'
import type { Page } from '@playwright/test'
import { expectAccessible } from '../support/axe'
import { expect, test } from './support/test'
import { homeOf, mockApi } from './support/mockApi'
import { draftTab, OUT } from './support/ui'

/**
 * The draft beside the chat (ADR 0081, point 7), on a draft read from the shared fixtures: the chat's card is compact, the pane has four
 * tabs and one button in its bar, what a person typed in its settings survives a change of tab, and a narrow window swaps between Chat
 * and Workflow. The API is answered from fixtures, so nothing reaches a platform.
 */

const fixture = (name: string) => JSON.parse(readFileSync(new URL(`../../../contracts/fixtures/builder/${name}.json`, import.meta.url), 'utf8')) as { drafted_id: string }
const SHOTS = process.env['SHOTS'] ?? '/tmp/db-workspace-shots'
const CAROL = { id: 'carol', display: 'Carol', roles: ['operator'], on_list: true, n8n_access: false, time_zone: 'Asia/Singapore', approval_off: null, real_person: null, can_act_as: false }

async function open(page: Page, name: string, width = 1440): Promise<void> {
  const view = fixture(name)
  mkdirSync(SHOTS, { recursive: true })
  await page.setViewportSize({ width, height: 900 })
  await page.addInitScript((id) => window.localStorage.setItem('portal.dev-user', id), CAROL.id)
  await mockApi(page, { '/me': CAROL, '/home': homeOf('alice'), [`/drafted-workflows/${view.drafted_id}`]: view })
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.goto(`/?drafted=${view.drafted_id}`)
}

const pane = (page: Page) => page.locator('[data-panel="draft"]')
const tabs = (page: Page) => pane(page).getByRole('group', { name: 'Draft sections' }).getByRole('button')
const bar = (page: Page) => pane(page).locator('[data-bar]')
const shot = (page: Page, name: string) => page.screenshot({ path: path.join(SHOTS, `${name}.png`) })

test('on a wide window the draft opens by itself beside a compact card, with four tabs and its one button in the bar', async ({ page }) => {
  await open(page, 'drafted.ready')
  await expect(pane(page)).toBeVisible()
  const chat = page.getByRole('region', { name: 'Conversation' })
  await expect(chat.getByRole('heading', { level: 3 })).toHaveText('Release check')
  await expect(chat.getByText('Send for approval'), 'the card in the chat holds no button of the pane’s').toHaveCount(0)
  await expect(tabs(page)).toHaveText(['Steps', 'Overview', 'Safety check', 'Checks'])
  await expect(tabs(page).first()).toHaveAttribute('aria-pressed', 'true')
  await expect(bar(page).getByRole('button', { name: 'Send for approval', exact: true })).toBeVisible()
  await expect(bar(page).getByRole('button', { name: /^test|check again$/i })).toHaveCount(0)

  await expect(pane(page).getByRole('list', { name: 'Steps in order' }), 'the step cards are under Steps').toBeVisible()
  await expect(pane(page).getByRole('img', { name: /in n8n/ }), 'the n8n map waits in a closed disclosure').toBeHidden()
  await pane(page).getByText('The blocks in n8n', { exact: true }).click()
  await expect(pane(page).getByRole('img', { name: /in n8n/ }), 'the n8n map is under Steps once it is opened').toBeVisible()
  await shot(page, 'pane-steps-1440')
  await draftTab(pane(page), 'Overview')
  await expect(pane(page).locator('[data-in-short]')).toBeVisible()
  await expect(pane(page).getByRole('img', { name: /in n8n/ })).toBeHidden()
  await shot(page, 'pane-overview-1440')
  await draftTab(pane(page), 'Safety check')
  await expect(pane(page).getByRole('list', { name: 'Approval steps' })).toBeVisible()
  await shot(page, 'pane-safety-1440')
  await draftTab(pane(page), 'Checks')
  await shot(page, 'pane-checks-1440')
  await expect(bar(page).getByRole('button', { name: 'Send for approval', exact: true }), 'the button stays in view on every tab').toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'no sideways scroll').toBe(true)
  await expectAccessible(page, path.join(OUT, 'axe'), 'draft-pane')
})

test('a failed check opens the pane on Checks, with a dot on that tab', async ({ page }) => {
  await open(page, 'drafted.simulated')
  await expect(pane(page)).toBeVisible()
  await expect(tabs(page).nth(3)).toHaveAttribute('aria-pressed', 'true')
  await expect(tabs(page).nth(3)).toContainText('(needs you)')
  await expect(pane(page).getByText('Failed', { exact: true }).first()).toBeVisible()
  await shot(page, 'pane-checks-failed-1440')
})

test('a draft that asks opens on Overview, and the question an answer brings next shows there too, never in a closed tab', async ({ page }) => {
  await open(page, 'drafted.question')
  const first = fixture('drafted.question')
  // Each answer makes a new revision, as the platform's does: the next asks again, and the one after asks nothing.
  const after = [
    { ...fixture('drafted.ask-above-question'), revision: 2 },
    { ...fixture('drafted.ask-above'), revision: 3 },
  ]
  let now: object = first
  await page.route((url) => url.pathname.startsWith(`/api/v1/drafted-workflows/${first.drafted_id}`), async (route) => {
    if (route.request().method() === 'POST' && route.request().url().endsWith('/answers')) now = after.shift() ?? now
    await route.fulfill({ json: now })
  })
  await expect(pane(page)).toBeVisible()
  await expect(tabs(page).nth(1), 'the tab that holds the question is the open one').toHaveAttribute('aria-pressed', 'true')
  await expect(pane(page).getByText('Mondays, at what time?')).toBeVisible()
  await shot(page, 'pane-question-1440')
  await pane(page).getByRole('button', { name: '9:00', exact: true }).click()
  await expect(pane(page).getByText('When should “Ask an Approver” ask?'), 'the next question is in view').toBeVisible()
  await expect(tabs(page).nth(1)).toHaveAttribute('aria-pressed', 'true')
  await pane(page).getByRole('button', { name: 'Only above 20 records', exact: true }).click()
  await expect(pane(page).getByRole('listitem').filter({ hasText: 'Approval step' }).getByLabel('Records, 1 to 100'), 'the answered step stays in view').toBeVisible()
  await expect(tabs(page).nth(1), 'a revision that asks nothing keeps the tab').toHaveAttribute('aria-pressed', 'true')
})

test('a number typed in the settings stays when another tab is open and the button keeps waiting for it', async ({ page }) => {
  await open(page, 'drafted.ask-above')
  await draftTab(pane(page), 'Overview')
  const number = pane(page).getByLabel('Records, 1 to 100')
  await number.fill('7')
  await draftTab(pane(page), 'Safety check')
  await expect(number, 'hidden, not gone').toBeHidden()
  await expect(bar(page).getByRole('button', { name: 'Send for approval', exact: true }), 'the button still waits for the number it was not given').toBeDisabled()
  await draftTab(pane(page), 'Overview')
  await expect(number).toHaveValue('7')
  await number.fill('150')
  await expect(pane(page).getByRole('alert').first()).toBeVisible()
  await draftTab(pane(page), 'Checks')
  await expect(tabs(page).nth(1)).toContainText('(needs you)')
  await draftTab(pane(page), 'Overview')
  await expect(number).toHaveValue('150')
  await expect(bar(page).getByRole('button', { name: 'Fix the number first' })).toBeDisabled()
})

test('on a narrow window the pane covers the chat, Chat and Workflow switch between them, and Escape closes it', async ({ page }) => {
  await open(page, 'drafted.ready', 390)
  const openIt = page.getByRole('button', { name: 'Open the draft' })
  await expect(pane(page), 'it opens only when asked').toBeHidden()
  await shot(page, 'chat-card-390')
  await openIt.click()
  await expect(pane(page)).toBeVisible()
  const show = pane(page).getByRole('group', { name: 'Show' })
  await expect(show.getByRole('button')).toHaveText(['Chat', 'Workflow'])
  await expect(show.getByRole('button', { name: 'Workflow' })).toHaveAttribute('aria-pressed', 'true')
  await expect(show.getByRole('button', { name: 'Chat' })).toHaveAttribute('aria-pressed', 'false')
  await expect(pane(page).getByRole('button', { name: 'Close' })).toHaveCount(0)
  await expect(bar(page).getByRole('button', { name: 'Send for approval', exact: true })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'no sideways scroll').toBe(true)
  await shot(page, 'pane-steps-390')
  await draftTab(pane(page), 'Overview')
  await shot(page, 'pane-overview-390')
  await show.getByRole('button', { name: 'Chat' }).click()
  await expect(pane(page)).toBeHidden()
  await expect(openIt, 'focus goes back to the button that opened it').toBeFocused()
  await openIt.click()
  await expect(pane(page)).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(pane(page)).toBeHidden()
})
