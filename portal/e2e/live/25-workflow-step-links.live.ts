import { readFileSync } from 'node:fs'
import type { Page } from '@playwright/test'
import { expect, test } from '../support/test'
import { homeOf, mockApi } from './support/mockApi'

const fixture = (name: string): unknown => JSON.parse(readFileSync(new URL(`../../../contracts/fixtures/${name}.json`, import.meta.url), 'utf8'))
const workflow = fixture('builder/use-case.ask-above') as { use_case_id: string; version: number }
const path = `/workflows/${workflow.use_case_id}`

async function setup(page: Page) {
  await page.addInitScript(() => window.localStorage.setItem('portal.dev-user', 'alice'))
  return mockApi(page, {
    '/me': { ...(fixture('settings/me.approval_off') as object), approval_off: null },
    '/home': homeOf('alice'),
    '/use-cases': { use_cases: [workflow] },
    [`/use-cases/${workflow.use_case_id}`]: workflow,
    [`/use-cases/${workflow.use_case_id}/change`]: { change: null },
  })
}

test('Effects unknown links each operation to its own step in the displayed version', async ({ page }) => {
  const api = await setup(page)
  await page.goto(path)
  const overview = page.locator('[data-panel="overview"]')
  const steps = page.locator('[data-panel="steps"]')
  for (const name of ['Resolve incidents', 'Find old incidents']) {
    const link = overview.getByRole('link', { name, exact: true })
    await link.focus()
    await page.keyboard.press('Enter')
    await expect(steps).toBeVisible()
    const target = steps.getByRole('listitem').filter({ hasText: name })
    await expect(target).toBeFocused()
    await expect(target).toBeInViewport()
    await page.reload()
    await expect(target).toBeFocused()
    await page.goBack()
    await expect(overview).toBeVisible()
  }

  await page.goto(`${path}?tab=steps&step=step_1&stepVersion=${String(workflow.version + 1)}`)
  await expect(steps).toContainText('isn’t available in this version')
  await expect(steps.locator('li:focus')).toHaveCount(0)
  await page.getByRole('button', { name: 'Overview', exact: true }).click()
  await expect(page).toHaveURL(path)
  expect(api.writes).toEqual([])
})

test('Back restores the search and keyboard focus to the workflow that was opened', async ({ page }) => {
  await setup(page)
  await page.goto('/workflows')
  const search = page.locator('#find-workflows')
  await search.fill('resolve')
  await expect(page).toHaveURL('/workflows?q=resolve')
  const link = page.locator(`main a[href="${path}"]`).first()
  await link.press('Enter')
  await expect(page.locator('[data-panel="overview"]')).toBeVisible()
  await page.goBack()
  await expect(search).toHaveValue('resolve')
  await expect(link).toBeFocused()
})

test('Team requests distinguishes a failed read from an empty inbox and retries in place', async ({ page }) => {
  await setup(page)
  let restored = false
  await page.route('**/api/v1/team-requests', async (route) => {
    if (!restored) return route.fulfill({ status: 503, json: {} })
    await route.fulfill({
      json: {
        requests: [{
          request_id: 'trq_TEST', status: 'open', kind: 'ask', asked_by: 'bob', asked_by_name: 'Bob',
          note: 'TEST - please ignore. QA case', asked_at: '2026-12-21T01:00:00Z', replies: [],
          posted_to_teams: true, practice: true, about: {},
        }],
      },
    })
  })
  await page.goto('/workflows')
  const inbox = page.getByRole('region', { name: 'Team requests' })
  const warning = inbox.getByText('Couldn’t load team requests.')
  await expect(warning).toBeVisible({ timeout: 15000 })
  restored = true
  await inbox.getByRole('button', { name: 'Try again' }).click()
  await expect(inbox.locator('[data-request="trq_TEST"] a')).toBeVisible()
  await expect(warning).toBeHidden()
})
