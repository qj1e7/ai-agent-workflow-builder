import path from 'node:path'
import type { Page } from '@playwright/test'
import { expectAccessible } from '../support/axe'
import { assertClean, watchPage } from '../support/test'
import { expect, test } from './support/test'
import { connectMockModel } from './support/settings'
import { devContext, needsHeadingCount, needsOnHome, OUT, shot } from './support/ui'

test.beforeAll(async ({ baseURL }) => {
  await connectMockModel(String(baseURL))
})

const needsYou = (page: Page) => page.getByRole('list', { name: 'Needs you' })
const itemOf = (page: Page, approvalId: string) => page.locator(`li[data-home-item="approval:${approvalId}"]`)
const waitingOnOthers = (page: Page) => page.getByRole('region', { name: 'Waiting on others' })

async function markThisPage(page: Page): Promise<void> {
  await page.evaluate(() => {
    ;(window as unknown as { __homeNotReloaded: boolean }).__homeNotReloaded = true
  })
}

async function notReloaded(page: Page): Promise<boolean> {
  return page.evaluate(() => (window as unknown as { __homeNotReloaded?: boolean }).__homeNotReloaded === true)
}

test('bob sees the approval that ends soonest first on Home and opens alice’s request at the decision', async ({ browser, backend }, info) => {
  const { approvalId } = await backend.waitingRun('alice')
  // Other runs can still be waiting. Home shows the earliest deadline on the page first.
  const { approvals } = await backend.get<{ approvals: { approval_id: string; expires_at: string }[] }>('bob', '/api/v1/home')
  const [soonest] = approvals.sort((a, b) => a.expires_at.localeCompare(b.expires_at))
  if (!soonest) throw new Error('Bob has no pending approval on Home')
  const context = await devContext(browser, 'bob')
  const page = await context.newPage()
  const watch = watchPage(page)
  await page.goto('/')
  const first = needsYou(page).locator('li[data-home-item]').first()
  await expect(first).toHaveAttribute('data-home-item', `approval:${soonest.approval_id}`)
  const request = itemOf(page, approvalId)
  await expect(request).toBeVisible()
  await expect(request).toContainText(/needs your approval/)
  await expect(request.getByRole('link')).toHaveCount(1)
  await expect(request.getByRole('link')).toHaveAttribute('href', `/approvals/${approvalId}`)
  await expect(page.getByRole('main').getByRole('button', { name: /^Approve/ }), 'nothing is decided on Home').toHaveCount(0)
  await shot(page, info, 'p11-06-bob-home')

  await request.getByRole('link').click()
  await expect(page).toHaveURL(new RegExp(`/approvals/${approvalId}$`))
  await expect(page.locator('#decision'), 'the request’s page lands on the decision').toBeFocused()
  await expect(page.getByRole('button', { name: 'Approve', exact: true })).toBeVisible()
  assertClean(watch)
  await context.close()
})

test('Home is the box, its chips and one Needs you list: no board of workflow tiles, no group headings, and each item once (ADR 0066, point 5)', async ({ browser, backend }, info) => {
  const { approvalId } = await backend.waitingRun('alice')
  const context = await devContext(browser, 'bob')
  const page = await context.newPage()
  await page.goto('/')
  await expect(itemOf(page, approvalId)).toBeVisible()
  await expect(page.locator('ul[data-board]'), 'the board of workflow tiles is gone').toHaveCount(0)
  await expect(page.getByRole('main').getByText('Your workflows', { exact: true }), 'no board heading').toHaveCount(0)
  await expect(page.getByRole('main').getByRole('heading', { name: /^(Do now|Set up)$/ }), 'Needs you has no group headings').toHaveCount(0)
  await expect(itemOf(page, approvalId), 'Needs you says it once').toHaveCount(1)
  const keys = await needsYou(page).locator('li[data-home-item]').evaluateAll((all) => all.map((li) => li.getAttribute('data-home-item')))
  expect(new Set(keys).size, 'each item shows once').toBe(keys.length)
  const edges = await page.evaluate(() => ['form', 'ul[aria-label="Needs you"]'].map((query) => document.querySelector(query)?.getBoundingClientRect().left ?? -1))
  expect(Math.max(...edges) - Math.min(...edges), 'the box and Needs you start at one left edge').toBeLessThanOrEqual(1)
  for (const width of [1280, 800]) {
    await page.setViewportSize({ width, height: 900 })
    const gap = await page.evaluate(() => {
      const rows = [...document.querySelectorAll('ul[aria-label="Needs you"] li[data-home-item]')].map((row) => row.getBoundingClientRect())
      const across = rows.find((row, index) => index > 0 && row.top === rows[0]?.top)
      return across && rows[0] ? across.left - rows[0].right : 16
    })
    expect(gap, `tiles are apart at ${String(width)} px`).toBeGreaterThan(0)
  }
  await shot(page, info, 'mc-board-bob-home')
  await context.close()
})

test('Needs you has filter tabs that only narrow the rows already shown, and View all to Approvals shows with the Approvals tab alone', async ({ browser, backend }) => {
  const { approvalId } = await backend.waitingRun('alice')
  const context = await devContext(browser, 'bob')
  const page = await context.newPage()
  await page.goto('/')
  await expect(itemOf(page, approvalId)).toBeVisible()
  const tabs = page.getByRole('group', { name: 'Show in Needs you' })
  await expect(tabs.getByRole('button'), 'the four tabs').toHaveText(['All', 'Approvals', 'Issues', 'Follow-ups'])
  const viewAll = page.getByRole('main').getByRole('link', { name: 'View all' })
  const all = await needsYou(page).locator('li[data-home-item]').count()
  await tabs.getByRole('button', { name: 'Approvals' }).click()
  await expect(itemOf(page, approvalId), 'the waiting yes is under Approvals').toBeVisible()
  await expect(viewAll.first(), 'Approvals lists these rows, so View all there is honest').toHaveAttribute('href', '/approvals')
  await tabs.getByRole('button', { name: 'Issues' }).click()
  await expect(itemOf(page, approvalId), 'a yes is not an issue').toHaveCount(0)
  await tabs.getByRole('button', { name: 'All' }).click()
  await expect(needsYou(page).locator('li[data-home-item]'), 'All shows every row again').toHaveCount(all)
  await context.close()
})

test('alice sees no Waiting on others on Home or Workflows, and the run she started reads Live, waiting for an Approver’s yes, on its workflow’s row', async ({ browser, backend }, info) => {
  const { runId, approvalId } = await backend.waitingRun('alice')
  const context = await devContext(browser, 'alice')
  const page = await context.newPage()
  await page.goto('/')
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
  await expect(waitingOnOthers(page)).toHaveCount(0)
  await expect(itemOf(page, approvalId)).toHaveCount(0)
  await expect(page.getByRole('button', { name: /^Approve/ })).toHaveCount(0)
  await shot(page, info, 'p11-06-alice-home')
  await page.goto('/workflows')
  await expect(page.locator('li[data-workflow-id]').filter({ hasText: 'Software watchlist' })).toContainText(/Last run\s*Today \d+:\d\d\s*·\s*Waiting for approval/)
  const pill = page.locator('li[data-workflow-id]').filter({ hasText: 'Software watchlist' }).locator('[data-life]')
  expect((await pill.boundingBox())?.height ?? 99, 'the state column fits its longest pill on one line').toBeLessThan(34)
  await expect(waitingOnOthers(page)).toHaveCount(0)
  await expect(page.locator(`a[href="/runs/${runId}"], a[href="/approvals/${approvalId}"]`), 'Needs you offers alice no run she can’t decide').toHaveCount(0)
  await context.close()
})

test('bob approves on the run page, and the item has left Home when he comes back, without a reload', async ({ browser, backend }) => {
  const { approvalId } = await backend.waitingRun('alice')
  const context = await devContext(browser, 'bob')
  const page = await context.newPage()
  await page.goto('/')
  await expect(itemOf(page, approvalId)).toBeVisible()
  await markThisPage(page)
  await itemOf(page, approvalId).getByRole('link').click()
  await page.getByRole('button', { name: 'Approve', exact: true }).click()
  await expect(page.locator('[data-run-pill]', { hasText: /^(Approved by Bob|Done)$/ })).toBeVisible()
  await page.getByRole('navigation', { name: 'Browse' }).filter({ visible: true }).getByRole('link', { name: /^Home/ }).click()
  await expect(page.locator('#planner-box')).toBeVisible()
  await expect(itemOf(page, approvalId)).toHaveCount(0)
  expect(await notReloaded(page), 'Home updated without a reload').toBe(true)
  await context.close()
})

test('a yes from the Teams card’s link takes the item off Home at once, without a reload', async ({ browser, backend }, info) => {
  const { approvalId } = await backend.waitingRun('alice')
  const context = await devContext(browser, 'bob')
  const page = await context.newPage()
  await page.goto('/')
  await expect(itemOf(page, approvalId)).toBeVisible()
  await markThisPage(page)
  await page.getByRole('button', { name: /^Practice Teams/ }).click()
  const message = page.getByRole('dialog', { name: 'Practice Teams' }).locator(`li[data-approval-id="${approvalId}"]`)
  await message.scrollIntoViewIfNeeded()
  // The card's link opens the approval page, and Bob decides there. The drawer closes first, so its own Approve is not in the way.
  await message.getByRole('link', { name: 'Open in AI Workflow Builder' }).click()
  await expect(page.getByRole('dialog', { name: 'Practice Teams' })).toBeHidden()
  await page.locator('#decision').getByRole('button', { name: 'Approve', exact: true }).click()
  await page.getByRole('navigation', { name: 'Browse' }).getByRole('link', { name: /^Home/ }).click()
  await expect(itemOf(page, approvalId)).toHaveCount(0, { timeout: 15_000 })
  await page.getByRole('button', { name: /^Practice Teams/ }).click()
  await expect(message).toContainText('Approved by Bob', { timeout: 30_000 })
  await page.keyboard.press('Escape')
  expect(await notReloaded(page), 'Home updated without a reload').toBe(true)
  await shot(page, info, 'p11-06-after-teams-yes')
  await context.close()
})

test('what needs an Approver is one number on Home, on Home in the rail and in its rows, and Workflows has none (principle 7)', async ({ browser, backend }) => {
  const { approvalId } = await backend.waitingRun('alice')
  const context = await devContext(browser, 'bob')
  const page = await context.newPage()
  const menu = page.getByRole('navigation', { name: 'Browse' }).filter({ visible: true })
  await page.goto('/')
  await expect(itemOf(page, approvalId)).toBeVisible()
  const onHome = Number((await page.getByRole('heading', { level: 1 }).innerText()).replace(/\D/g, ''))
  expect(onHome, 'his Home’s heading counts what needs him').toBeGreaterThan(0)
  await expect(menu.getByRole('link', { name: `Home, ${onHome === 1 ? '1 thing needs' : `${String(onHome)} things need`} you` }), 'Home in the rail carries the same count').toBeVisible()
  expect(await needsOnHome(page), 'his heading is the Needs you rows on Home, every one reached with Show more').toBe(onHome)
  expect(await needsHeadingCount(page), 'an Approver’s Needs you heading adds no second number').toBeNull()

  await menu.getByRole('link', { name: /^Workflows/ }).click()
  await expect(page).toHaveURL(/\/workflows$/)
  await expect(menu.getByRole('link', { name: 'Workflows', exact: true }), 'only Home’s rail item has a count').toBeVisible()
  await expect(page.getByRole('main').getByRole('heading', { name: /^Needs you/ }), 'Workflows has no Needs you').toHaveCount(0)
  await expect(page.getByRole('main').locator('li[data-home-item]'), 'Workflows lists no need').toHaveCount(0)
  await context.close()
})

for (const phone of [false, true]) {
  test(`Home passes WCAG 2.2 AA and does not scroll sideways at ${phone ? '390' : '1440'} px`, async ({ browser, backend }) => {
    await backend.waitingRun('alice')
    const context = await devContext(browser, 'bob', { phone })
    const page = await context.newPage()
    await page.goto('/')
    await expect(needsYou(page)).toBeVisible()
    await page.waitForFunction(() => document.getAnimations().length === 0)
    await expectAccessible(page, path.join(OUT, 'axe'), `home-bob-${phone ? 'phone' : 'desktop'}`)
    const widths = await page.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.clientWidth])
    expect(widths[0], 'no sideways scroll').toBeLessThanOrEqual(widths[1] ?? 0)
    await context.close()
  })
}
