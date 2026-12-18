import path from 'node:path'
import type { Page } from '@playwright/test'
import { expectAccessible } from '../support/axe'
import { assertClean, watchPage } from '../support/test'
import { openSettings, SettingsApi } from './support/settings'
import { expect, test } from './support/test'
import { devContext, OUT, shot } from './support/ui'

/**
 * AI usage on Settings, Advanced (#520). This stack has no Langfuse, so the platform's own answer is that nothing is counted. The
 * months with numbers, and Langfuse not answering, are mocked in the browser, in the shape of contracts/fixtures/settings/ai-usage.*.json.
 */

const usage = (calls: number, tokensIn: number, tokensOut: number, cost: number | null, withoutCost = 0) => ({
  calls,
  tokens_in: tokensIn,
  tokens_out: tokensOut,
  cost_usd: cost,
  calls_without_cost: withoutCost,
})
const MONTHS = ['2026-12', '2026-11']
const DECEMBER = {
  state: 'counted',
  month: '2026-12',
  so_far: true,
  months: MONTHS,
  workflows: [{ use_case_id: 'uc_releases', name: 'LangGraph release check', deleted: false, usage: usage(34, 212_400, 17_900, 0.6038) }],
  planner_chat: usage(128, 1_104_000, 60_800, 2.816),
  judge: usage(74, 81_400, 22_200, 0.7696),
  untied: null,
  total: usage(236, 1_397_800, 100_900, 4.1894),
  models_without_price: [],
  failed_without_cost: 0,
  no_calls_before: null,
}
const NOVEMBER = {
  ...DECEMBER,
  month: '2026-11',
  so_far: false,
  workflows: [{ use_case_id: 'uc_releases', name: 'LangGraph release check', deleted: false, usage: usage(12, 67_300, 5_700, null, 12) }],
  planner_chat: usage(64, 540_000, 30_100, 1.381),
  judge: usage(31, 34_100, 9_300, 0.3224),
  untied: usage(1, 9_400, 800, 0.0031),
  total: usage(108, 650_800, 45_900, 1.7065, 12),
  models_without_price: ['azure_ai/claude-haiku-5-5'],
  no_calls_before: '2026-11-14',
}

const section = (page: Page) => page.getByRole('region', { name: 'AI usage' })

/** Langfuse's months, as the platform sends them. `down` makes Langfuse not answer. */
async function mockLangfuse(page: Page, langfuse: { down: boolean }): Promise<(string | null)[]> {
  const asked: (string | null)[] = []
  await page.route('**/api/v1/settings/ai-usage**', async (route) => {
    const month = new URL(route.request().url()).searchParams.get('month')
    asked.push(month)
    await route.fulfill({ json: langfuse.down ? { state: 'not_read' } : month === '2026-11' ? NOVEMBER : DECEMBER })
  })
  return asked
}

test('AI-USAGE-not-counted: with no Langfuse, an Admin reads that nothing is counted, and an Operator gets no section and no answer', async ({ browser, baseURL }) => {
  for (const [who, sees] of [
    ['alice', true],
    ['carol', false],
  ] as const) {
    const context = await devContext(browser, who, { reducedMotion: true })
    const page = await context.newPage()
    const watch = watchPage(page)
    await openSettings(page, 'model')
    await expect(page.getByRole('heading', { level: 2, name: 'Team defaults' })).toBeVisible()
    if (sees) {
      await expect(section(page)).toContainText('AI calls aren’t counted here, because Langfuse, which records them, isn’t set up.')
      await expect(section(page).getByRole('table')).toHaveCount(0)
    } else {
      await expect(section(page)).toHaveCount(0)
    }
    assertClean(watch)
    await context.close()
  }
  const api = await SettingsApi.connect(String(baseURL))
  expect((await api.send('carol', 'GET', '/api/v1/settings/ai-usage')).status).toBe(403)
  await api.dispose()
})

test('AI-USAGE-months: an Admin reads a month’s calls and cost, picks the month before, and tries again when Langfuse doesn’t answer', async ({ browser }, info) => {
  const context = await devContext(browser, 'alice', { reducedMotion: true })
  const page = await context.newPage()
  const langfuse = { down: false }
  const asked = await mockLangfuse(page, langfuse)
  const watch = watchPage(page)
  await openSettings(page, 'model')
  const month = section(page).getByLabel('Month')
  const row = (name: string) => section(page).getByRole('row', { name: new RegExp(`^${name}`) })

  await expect(month.locator('option:checked')).toHaveText('December 2026, so far')
  await expect(row('LangGraph release check')).toContainText('US$0.60')
  await expect(row('Checking the Planner’s answers')).toContainText('US$0.77')
  await expect(row('All AI calls counted')).toContainText('US$4.19')
  await section(page).scrollIntoViewIfNeeded()
  await expectAccessible(page, path.join(OUT, 'axe'), 'ai-usage')
  await shot(page, info, 'ai-usage-1440')

  await month.selectOption({ label: 'November 2026' })
  await expect(row('LangGraph release check')).toContainText('Cost not known for 12 calls')
  await expect(row('Not tied to a workflow')).toContainText('Under US$0.01')
  await expect(section(page)).not.toContainText('US$0.00')
  await expect(section(page)).toContainText('Langfuse had no price for azure_ai/claude-haiku-5-5 when these calls were made.')
  await expect(section(page)).toContainText('Langfuse has no calls from before 14 November 2026.')
  expect(asked).toEqual([null, '2026-11'])

  await page.setViewportSize({ width: 700, height: 900 })
  const table = section(page).getByRole('table')
  const hidden = await table.evaluate((el) => el.scrollWidth - (el.parentElement?.clientWidth ?? 0))
  expect(hidden, 'every column shows at 700 px').toBeLessThanOrEqual(0)
  await table.scrollIntoViewIfNeeded()
  await shot(page, info, 'ai-usage-700')

  langfuse.down = true
  await page.reload()
  await expect(section(page)).toContainText('Langfuse, which records them, didn’t answer.')
  await expect(table).toHaveCount(0)
  langfuse.down = false
  await section(page).getByRole('button', { name: 'Try again' }).click()
  await expect(row('All AI calls counted')).toContainText('US$4.19')

  langfuse.down = true
  await month.selectOption({ label: 'November 2026' })
  await expect(section(page)).toContainText('Langfuse, which records them, didn’t answer.')
  await expect(month.locator('option:checked')).toHaveText('November 2026')
  langfuse.down = false
  await month.selectOption({ label: 'December 2026, so far' })
  await expect(row('All AI calls counted')).toContainText('US$4.19')
  assertClean(watch)
  await context.close()
})
