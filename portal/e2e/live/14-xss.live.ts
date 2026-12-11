import { expect, test } from './support/test'
import type { Route } from '@playwright/test'

const PAYLOADS = [
  '<img src=x onerror="window.__xssExecutionCount=1">',
  '<svg onload="window.__xssExecutionCount=2"></svg>',
  '</span><script>window.__xssExecutionCount=3</script>',
  '<a href="javascript:window.__xssExecutionCount=4">open</a>',
]

const messages = PAYLOADS.map((payload, index) => ({
  id: `tm_xss_${index}`,
  ts: new Date(Date.UTC(2026, 11, 11, 10, index)).toISOString(),
  channel: 'XSS regression test',
  text: payload,
  link: `/approvals/apr_xss_${index}`,
  run_id: `run_xss_${index}`,
  approval_id: `apr_xss_${index}`,
  card: {
    type: 'AdaptiveCard',
    version: '1.4',
    fallbackText: 'An approval request is waiting.',
    body: [{ type: 'RichTextBlock', inlines: [{ type: 'TextRun', text: payload }] }],
    actions: [],
  },
}))

test('untrusted card text stays text in the browser and the live page sends a strict CSP', async ({ page }) => {
  await page.addInitScript(() => {
    Reflect.set(window, '__xssExecutionCount', 0)
  })
  await page.route('**/api/v1/teams-stub/messages', (route: Route) =>
    route.fulfill({ json: { messages } }),
  )

  const response = await page.goto('/')
  const csp = response?.headers()['content-security-policy'] ?? ''
  expect(csp).toContain("script-src 'self'")
  expect(csp).not.toMatch(/unsafe-inline|unsafe-eval/i)

  await page.getByRole('button', { name: /^Teams, practice copy/ }).click()
  const rows = page.locator('ol[aria-label="Messages"] > li')
  await expect(rows).toHaveCount(PAYLOADS.length)

  for (const [index, payload] of PAYLOADS.entries()) {
    const row = rows.nth(index)
    await expect(row).toContainText(payload)
    await expect(row.locator('img[src="x"], svg[onload], script, a[href^="javascript:"]')).toHaveCount(0)
  }

  const executions = await page.evaluate(() => Number(Reflect.get(window, '__xssExecutionCount')))
  expect(executions).toBe(0)
})
