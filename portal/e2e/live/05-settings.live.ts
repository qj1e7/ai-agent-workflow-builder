import path from 'node:path'
import type { Page } from '@playwright/test'
import { expectAccessible } from '../support/axe'
import { expect, test } from './support/test'
import { connectAndSave, everythingOnThePage, MOCK_MODEL, openSettings, personRow, roleBox, settingsTab, SettingsApi, signedInAs } from './support/settings'
import { OUT, shot } from './support/ui'

const ONLY_OPERATORS = 'Only Operators change settings.'

let api: SettingsApi

test.beforeAll(async () => {
  api = await SettingsApi.connect(process.env['BASE_URL'] ?? 'http://localhost:8080')
})

test.afterAll(async () => {
  await api.dispose()
})

test('Settings opens on Connections, and People and permissions lists everyone with their roles', async ({ page }, info) => {
  await page.goto('/settings')
  await expect(settingsTab(page, 'Connections')).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByRole('heading', { level: 2, name: 'Connections' })).toBeVisible()
  await settingsTab(page, 'People and permissions').click()
  await expect(page).toHaveURL(/\/settings\?tab=people$/)
  await expect(settingsTab(page, 'People and permissions')).toBeFocused()
  for (const [email, name] of [
    ['alice@example.test', 'Alice'],
    ['bob@example.test', 'Bob'],
    ['carol@example.test', 'Carol'],
  ] as const) {
    await expect(personRow(page, email)).toContainText(name)
  }
  await expect(roleBox(page, 'Approver', 'Bob')).toBeChecked()
  await expect(roleBox(page, 'Operator', 'Bob')).not.toBeChecked()
  await shot(page, info, 'p10-01-people')
})

test('while approval.switch is planned, Settings shows no Approval tab and its address opens Connections', async ({ page }) => {
  const registry = (await (await page.request.get('/api/v1/capabilities')).json()) as { capabilities: { id: string; state: string }[] }
  test.skip(registry.capabilities.find((capability) => capability.id === 'approval.switch')?.state !== 'planned', 'the approval switch is ready on this stack')
  await page.goto('/settings?tab=approval')
  await expect(settingsTab(page, 'Connections')).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByRole('heading', { level: 2, name: 'Connections' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Approval', exact: true })).toHaveCount(0)
})

test('an Operator adds a person, asks for them as an Approver, and another Approver confirms it', async ({ browser }, info) => {
  const suffix = Date.now().toString(36)
  const email = `mei.${suffix}@example.test`
  const name = `Mei ${suffix}`
  const alice = await signedInAs(browser, 'alice')
  const page = await alice.newPage()
  try {
    await openSettings(page, 'people')
    await page.getByLabel('Work email').fill(email)
    await page.getByLabel('Name', { exact: true }).fill(name)
    await page.getByRole('button', { name: 'Add', exact: true }).click()
    await expect(page.locator('#people-notice')).toContainText(`Added ${name}.`)
    await expect(personRow(page, email)).toContainText('Hasn’t signed in yet')
    await roleBox(page, 'Approver', name).click()
    await expect(personRow(page, email)).toContainText('Approver: waiting for another Approver to confirm')
    await expect(personRow(page, email).getByRole('button')).toHaveCount(0)
    await shot(page, info, 'p10-02-asked')

    const bob = await signedInAs(browser, 'bob')
    const bobPage = await bob.newPage()
    await openSettings(bobPage, 'people')
    await personRow(bobPage, email).getByRole('button', { name: `Confirm ${name} as an Approver` }).click()
    await expect(bobPage.locator('#people-notice')).toContainText(`${name} is now an Approver.`)
    await expect(personRow(bobPage, email).getByText('Operator and Approver', { exact: true })).toBeVisible()
    await shot(bobPage, info, 'p10-03-confirmed')
    await bob.close()
    expect((await api.person(email))?.approver).toBe(true)
  } finally {
    const added = await api.person(email)
    if (added) await api.send('alice', 'DELETE', `/api/v1/people/${added.id}`)
    await alice.close()
  }
})

test('Connections lists Jira, GitHub and Teams with what uses each, and Check now says what it found', async ({ page }, info) => {
  await openSettings(page, 'connections')
  for (const name of ['Jira', 'GitHub', 'Teams']) await expect(page.getByRole('article').filter({ has: page.getByRole('heading', { level: 3, name }) })).toBeVisible()
  const jira = page.locator('[data-connection="jira"]')
  await expect(jira).toContainText('Practice copy')
  await expect(jira).toContainText('Read Jira tickets')
  await expect(page.getByRole('main')).not.toContainText('Replace the key')
  await jira.getByRole('button', { name: 'Check now for Jira' }).click()
  await expect(jira.getByRole('status')).toContainText(/^(Checked just now\.|Not checked yet\.)/)
  await expect(jira).toContainText(/Checked today, \d+:\d\d/)
  await shot(page, info, 'n19-01-connections')
  const teams = page.locator('[data-connection="teams"]')
  await teams.getByRole('button', { name: 'Check now for Teams' }).click()
  const said = (await teams.getByRole('status').innerText()).trim()
  if (/answered/.test(said)) expect(said).toBe('Checked just now. Teams answered.')
  else expect(said).not.toMatch(/Checked just now/)
})

test('Connections works by keyboard alone', async ({ page }) => {
  await openSettings(page, 'connections')
  await settingsTab(page, 'Connections').focus()
  const check = page.getByRole('button', { name: 'Check now for Jira' })
  for (let presses = 0; presses < 8 && !(await check.evaluate((el) => el === document.activeElement)); presses += 1) await page.keyboard.press('Tab')
  await expect(check).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(page.locator('[data-connection="jira"]').getByRole('status')).toBeVisible()
})

test('an Approver who is not an Operator sees every tab read-only', async ({ browser }, info) => {
  const bob = await signedInAs(browser, 'bob')
  const page = await bob.newPage()
  for (const tab of ['connections', 'model', 'people'] as const) {
    await openSettings(page, tab)
    await expect(page.getByRole('main')).toContainText(ONLY_OPERATORS)
    await expect(page.getByRole('main').locator('form')).toHaveCount(0)
    const editable = await page.getByRole('main').locator('input:not([disabled]), select:not([disabled]), textarea:not([disabled])').count()
    expect(editable, `${tab}: fields bob could change`).toBe(0)
    await expect(page.getByRole('main').locator(':is(button, input, select, textarea):disabled, [aria-disabled="true"]'), `${tab}: no dead control`).toHaveCount(0)
  }
  await expect(page.getByRole('main').getByRole('checkbox')).toHaveCount(0)
  await expect(personRow(page, 'alice@example.test').getByText('Operator and Approver', { exact: true })).toBeVisible()
  await expect(personRow(page, 'bob@example.test').getByText('Approver', { exact: true })).toBeVisible()
  await shot(page, info, 'p10-04-read-only')
  await bob.close()
})

const REMOVE_BOB = 'Remove Bob as an Approver? Another Approver has to confirm before they can approve again.'

/** Records each request that would change Bob's Approver role, by method. */
function bobApproverRequests(page: Page): string[] {
  const sent: string[] = []
  page.on('request', (request) => {
    if (request.url().includes('/api/v1/people/bob/approver')) sent.push(request.method())
  })
  return sent
}

test('unticking an Approver asks first, and Keep it or Escape sends nothing and gives focus back to the box', async ({ page }) => {
  await openSettings(page, 'people')
  const sent = bobApproverRequests(page)
  const row = personRow(page, 'bob@example.test')
  const box = roleBox(page, 'Approver', 'Bob')
  const keep = row.getByRole('button', { name: 'Keep it' })
  await expect(box).toBeChecked()

  await box.click()
  await expect(row.getByRole('group', { name: 'Remove Bob as an Approver' })).toContainText(REMOVE_BOB)
  await expect(keep, 'focus lands on the safe choice').toBeFocused()
  await expect(box, 'nothing changed yet').toBeChecked()
  await keep.click()
  await expect(row).not.toContainText(REMOVE_BOB)
  await expect(box, 'Keep it gives focus back to the box').toBeFocused()
  await expect(box).toBeChecked()

  await box.press('Space')
  await expect(keep).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(row).not.toContainText(REMOVE_BOB)
  await expect(box, 'Escape gives focus back to the box').toBeFocused()
  await expect(box).toBeChecked()
  expect(sent, 'asking and keeping send nothing').toEqual([])
})

test('removing an Approver when only two are left explains the rule and changes nothing', async ({ page }) => {
  const approvers = (await api.people()).filter((person) => person.approver).map((person) => person.id)
  test.skip(approvers.length !== 2, `needs exactly two Approvers, found ${approvers.join(', ')}`)
  await openSettings(page, 'people')
  const sent = bobApproverRequests(page)
  const row = personRow(page, 'bob@example.test')
  await roleBox(page, 'Approver', 'Bob').click()
  await expect(row).toContainText(REMOVE_BOB)
  expect(sent, 'the untick alone sends nothing').toEqual([])
  await row.getByRole('button', { name: 'Yes, remove Approver' }).click()
  await expect(row).toContainText('At least 2 people must be Approvers, so nobody has to approve their own work.')
  await expect(roleBox(page, 'Approver', 'Bob')).toBeChecked()
  await expect(roleBox(page, 'Approver', 'Bob')).toBeFocused()
  expect(sent).toEqual(['DELETE'])
})

test('an Operator connects the mock model, and only the key’s last two characters ever show', async ({ page }, info) => {
  const before = await api.model()
  const key = `live-${Date.now().toString(36)}-not-a-real-key-zq`
  try {
    await openSettings(page)
    await connectAndSave(page, { key })
    if (await page.locator('#model-waiting').isVisible()) await api.confirmAddress('bob')
    await page.reload()
    await expect(page.locator('#model-now')).toContainText(`API key ending zq`)
    await expect(page.locator('#model-now')).toContainText(MOCK_MODEL)
    expect(await everythingOnThePage(page)).not.toContain(key.slice(0, -2))
    await shot(page, info, 'p10-05-model')
  } finally {
    if (before.active === null) await api.send('alice', 'DELETE', '/api/v1/settings/model')
  }
})

for (const phone of [false, true]) {
  test(`WCAG 2.2 AA: no violations on either Settings tab at ${phone ? 'phone' : 'desktop'} width`, async ({ browser }) => {
    const alice = await signedInAs(browser, 'alice', { phone })
    const page = await alice.newPage()
    for (const tab of ['connections', 'model', 'people'] as const) {
      await openSettings(page, tab)
      await expectAccessible(page, path.join(OUT, 'axe'), `settings-${tab}-${phone ? 'phone' : 'desktop'}`)
      const widths = await page.evaluate(() => ({ scroll: document.documentElement.scrollWidth, client: document.documentElement.clientWidth }))
      expect(widths.scroll, `${tab}: no sideways scroll`).toBeLessThanOrEqual(widths.client)
    }
    await alice.close()
  })
}
