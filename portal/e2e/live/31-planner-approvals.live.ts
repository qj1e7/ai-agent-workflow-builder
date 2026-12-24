import { readFileSync } from 'node:fs'
import type { Page } from '@playwright/test'
import type { ApprovalView, HomeOut } from '../../src/api/types'
import { expect, test } from '../support/test'
import { homeOf, mockApi } from './support/mockApi'

const fixture = (name: string): unknown => JSON.parse(readFileSync(new URL(`../../../contracts/fixtures/${name}.json`, import.meta.url), 'utf8'))

async function openQueue(page: Page, change: 'declined' | 'paged' = 'declined') {
  await page.setViewportSize({ width: 1280, height: 720 })
  await page.clock.install({ time: new Date('2026-11-03T02:16:00Z') })
  await page.addInitScript(() => localStorage.setItem('portal.dev-user', 'bob'))
  const base = homeOf('bob') as HomeOut
  const [item] = base.approvals
  const original = fixture('approvals/apr_01JB8.bob') as ApprovalView
  const requests = ['Access checks', 'Release checks', 'Ticket summary', 'Weekly report'].map((use_case_name, i) => ({
    ...item!, use_case_name, run_id: `run_${String(i)}`, approval_id: `apr_${String(i)}`, use_case_id: `uc_${String(i)}`,
  }))
  const home = { ...base, confirmations: [], deploy_approvals: [], approvals: requests, approvals_total: requests.length }
  const approvals = requests.map(({ approval_id, run_id, use_case_name, use_case_id }) => ({
    ...original, approval_id, run_id, use_case_name, use_case_id,
  }))
  const api = await mockApi(page, {
    '/me': { ...(fixture('settings/me.approval_off') as object), id: 'bob', display: 'Bob', roles: ['approver'], approval_off: null },
    '/home': home,
    ...Object.fromEntries(approvals.map((approval) => [`/approvals/${approval.approval_id}`, approval])),
    ...Object.fromEntries(requests.map(({ run_id }) => [`/runs/${run_id}`, { ...(fixture('views/success.awaiting_approval') as object), run_id }])),
  })
  await page.route('**/api/v1/planner/answer', (route) => route.fulfill({ json: fixture('planner/answer.needs_me') }))
  await page.goto('/')
  const box = page.getByLabel('Ask, or describe a task')
  await box.fill('What waits for me?')
  await box.press('Enter')
  const chat = page.getByRole('list', { name: 'Conversation with the Planner' })
  const review = chat.getByRole('button', { name: 'Review and decide' })
  await expect(review).toHaveCount(3)
  await expect(review.first()).toHaveAccessibleDescription('Access checks · Requested by Alice')
  await expect(chat.getByRole('button', { name: 'View all 4 requests' })).toBeInViewport()

  // Only the Home refresh tells this tab the request left the first page.
  const reads: string[] = []
  page.on('request', (request) => {
    const path = new URL(request.url()).pathname
    if (path.startsWith('/api/v1/approvals/')) reads.push(path)
  })
  home.approvals = requests.slice(1)
  if (change === 'declined') {
    const first = approvals[0]!
    first.you_can_decide = false
    first.why_not = 'not_open'
    first.steps = first.steps.map((step) => ({ ...step, status: 'declined', decided_by: 'carol', decided_at: '2026-11-03T02:16:15Z' }))
    home.approvals_total = 3
  }
  const firstCard = chat.locator('[data-run-card="run_0"]')
  return { api, chat, review, firstCard, reads }
}

test('the Planner keeps the fourth request reachable when another Approver decides the first', async ({ page }) => {
  const { api, chat, review, firstCard, reads } = await openQueue(page)
  await page.clock.fastForward(16_000)
  await expect(chat).toContainText('3 requests still need your approval.')
  const queue = chat.getByRole('button', { name: 'View all 3 requests' })
  await expect(queue).toBeInViewport({ ratio: 0.99 })
  await expect(firstCard).toContainText('Declined. Nothing was written.')
  await expect(review).toHaveCount(2)
  await expect(review.first()).toHaveAccessibleDescription('Release checks · Requested by Alice')
  await expect(review.first()).toBeInViewport({ ratio: 0.99 })
  await page.clock.fastForward(16_000)
  expect(reads).toEqual(['/api/v1/approvals/apr_0'])
  await queue.press('Enter')
  await expect(page.locator('#side-panel [data-opens="approval:apr_3"]')).toBeVisible()
  expect(api.writes).toEqual([])
})


test('if checking a removed request fails, Planner hides the old decision and can read it again', async ({ page }) => {
  const { api, chat, review, firstCard } = await openQueue(page)
  const approval = '**/api/v1/approvals/apr_0'
  await page.route(approval, (route) => route.fulfill({ status: 503, json: { detail: 'Temporarily unavailable.' } }))
  await page.clock.fastForward(16_000)
  await expect(chat).toContainText('3 requests still need your approval.')
  await expect(review).toHaveCount(2)
  await expect(firstCard).toContainText('I couldn’t read that request just now.')
  await expect(firstCard).not.toContainText('Declined')
  await page.unroute(approval)
  await firstCard.getByRole('button', { name: 'Try again' }).click()
  await expect(firstCard).toContainText('Declined. Nothing was written.')
  expect(api.writes).toEqual([])
})

test('a request pushed off the first page can still be open', async ({ page }) => {
  const { api, chat, firstCard, reads } = await openQueue(page, 'paged')
  await page.clock.fastForward(16_000)
  await expect(chat).toContainText('4 requests still need your approval.')
  await expect.poll(() => reads).toEqual(['/api/v1/approvals/apr_0'])
  await expect(firstCard.getByRole('button', { name: 'Review and decide' })).toBeVisible()
  await page.clock.fastForward(16_000)
  await expect(firstCard).toContainText('Needs your approval')
  expect(reads).toEqual(['/api/v1/approvals/apr_0'])
  expect(api.writes).toEqual([])
})
