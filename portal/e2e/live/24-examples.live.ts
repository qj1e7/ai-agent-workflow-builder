import { readFileSync } from 'node:fs'
import { expect, test } from './support/test'
import { homeOf, mockApi } from './support/mockApi'
import { examplesList, pickExample } from './support/ui'

/**
 * Examples in Home's box (ADR 0081, point 11), on an API answered from the shared fixtures, so nothing reaches a platform or a model:
 * the list opens and shuts by keyboard, and a pick asks the Planner once and leaves the list shut, also when the first message swaps
 * Home for the chat.
 */

const ABILITIES = JSON.parse(readFileSync(new URL('../../../contracts/fixtures/planner/answer.abilities.json', import.meta.url), 'utf8')) as unknown
const ALICE = { id: 'alice', display: 'Alice', roles: ['operator'], on_list: true, n8n_access: false, time_zone: 'Asia/Singapore', approval_off: null, real_person: null, can_act_as: false }

test('Examples opens Try the Planner, Escape shuts it with focus back on Examples, and a pick asks once and leaves it shut in the chat', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  // With reduced motion the first message swaps Home for the chat at once, with no fold to wait for.
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.addInitScript((id) => window.localStorage.setItem('portal.dev-user', id), ALICE.id)
  const api = await mockApi(page, { '/me': ALICE, '/home': homeOf('alice') })
  await page.route('**/api/v1/planner/answer', async (route) => {
    api.writes.push('POST /api/v1/planner/answer')
    await route.fulfill({ json: ABILITIES })
  })
  await page.goto('/')
  const examples = page.getByRole('button', { name: 'Examples', exact: true })
  await examples.focus()
  await page.keyboard.press('Enter')
  await expect(examplesList(page)).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(examplesList(page)).toHaveCount(0)
  await expect(examples).toBeFocused()

  await pickExample(page, 'What can you do?')
  await expect(page.getByRole('region', { name: 'Conversation' })).toContainText('What can you do?')
  await expect(page.getByRole('button', { name: 'New chat' }), 'Home became the chat').toBeVisible()
  // The chat draws the box anew. The list must stay shut there, or it would cover the conversation.
  await page.waitForTimeout(500)
  await expect(examplesList(page)).toHaveCount(0)
  expect(api.writes.filter((write) => write === 'POST /api/v1/planner/answer'), 'one pick asks the Planner once').toHaveLength(1)
})
