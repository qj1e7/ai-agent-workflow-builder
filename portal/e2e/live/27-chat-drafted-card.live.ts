import { readFileSync } from 'node:fs'
import type { Page, Route } from '@playwright/test'
import { expect, test } from '../support/test'
import { homeOf, mockApi } from './support/mockApi'

const fixture = (name: string): unknown => JSON.parse(readFileSync(new URL(`../../../contracts/fixtures/${name}.json`, import.meta.url), 'utf8'))
const DRAFTED = fixture('builder/drafted.approval-off') as { drafted_id: string }
const STARTED = { trace_id: null, answer: 'draft_started', drafted_id: DRAFTED.drafted_id, refused: null, parts: [] }
const EDIT = fixture('planner/answer.edit')

const box = (page: Page) => page.getByLabel('Ask, or describe a task')
const said = (page: Page) => page.getByRole('list', { name: 'Conversation with the Planner' }).locator(':scope > li')

async function ask(page: Page, text: string): Promise<void> {
  await box(page).fill(text)
  await box(page).press('Enter')
}

test('a drafted workflow’s card shows once: the next answer moves the address back to the chat and never opens the draft again', async ({ page }) => {
  await page.addInitScript(() => window.localStorage.setItem('portal.dev-user', 'alice'))
  await mockApi(page, { '/me': fixture('settings/me.approval_off'), '/home': homeOf('alice'), [`/drafted-workflows/${DRAFTED.drafted_id}`]: DRAFTED })
  const replies = [STARTED, EDIT]
  await page.route('**/api/v1/planner/answer', async (route: Route) => {
    const json = replies.shift()
    if (json === undefined) throw new Error('no answer scripted')
    await route.fulfill({ json })
  })
  await page.goto('/')

  await ask(page, 'Every Monday at 9am, list the open bugs in KAN in one new ticket in KAN')
  await expect(said(page)).toHaveCount(2)
  await expect(page).toHaveURL(new RegExp(`[?&]drafted=${DRAFTED.drafted_id}`))

  const opening = await page.evaluateHandle(() => {
    const messages: string[] = []
    const monitor = new MutationObserver(records => {
      for (const record of records) {
        for (const node of record.addedNodes) {
          if (node.textContent?.includes('Opening your draft')) messages.push(node.textContent)
        }
      }
    })
    monitor.observe(document.body, { childList: true, subtree: true })
    return { messages, monitor }
  })
  await ask(page, 'make the Weekly report run at 10am')
  await expect(said(page)).toHaveCount(4)
  await expect(page, 'the newest answer is no drafted card, so the address goes back to the chat').not.toHaveURL(/drafted=/)
  // A second card would join after the answer, once the drafted workflow is read again for the address.
  await page.waitForTimeout(1500)
  await expect(said(page)).toHaveCount(4)
  expect(await opening.evaluate(({ messages, monitor }) => {
    monitor.disconnect()
    return messages
  })).toEqual([])
  await opening.dispose()
})
