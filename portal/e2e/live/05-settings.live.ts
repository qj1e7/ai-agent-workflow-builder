import { readFile } from 'node:fs/promises'
import path from 'node:path'
import type { Page } from '@playwright/test'
import { expectAccessible } from '../support/axe'
import { expect, test } from './support/test'
import { connectAndSave, everythingOnThePage, MOCK_MODEL, openSettings, personRow, roleBox, settingsTab, SettingsApi, signedInAs } from './support/settings'
import { OUT, shot } from './support/ui'

const ONLY_ADMINS = 'Only Admins change settings.'

/** A day this many days from now, as a date box takes it. Far enough that Home warns of nothing. */
const inDays = (days: number) => new Date(Date.now() + days * 86_400_000).toISOString().slice(0, 10)

let api: SettingsApi

test.beforeAll(async () => {
  api = await SettingsApi.connect(process.env['BASE_URL'] ?? 'http://localhost:8080')
})

test.afterAll(async () => {
  await api.dispose()
})

test('Settings opens on Connections, and People lists everyone with their roles', async ({ page }, info) => {
  await page.goto('/settings')
  await expect(settingsTab(page, 'Connections')).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByRole('heading', { level: 2, name: 'Systems' })).toBeVisible()
  await settingsTab(page, 'People').click()
  await expect(page).toHaveURL(/\/settings\?tab=people$/)
  await expect(settingsTab(page, 'People')).toBeFocused()
  for (const [email, name] of [
    ['alice@example.test', 'Alice'],
    ['bob@example.test', 'Bob'],
    ['carol@example.test', 'Carol'],
  ] as const) {
    await expect(personRow(page, email)).toContainText(name)
  }
  await expect(roleBox(page, 'Approver', 'Bob')).toBeChecked()
  await expect(roleBox(page, 'Admin', 'Bob')).toBeChecked()
  await expect(roleBox(page, 'Operator', 'Bob')).not.toBeChecked()
  await shot(page, info, 'p10-01-people')
})

test('while approval.switch is planned, there is no Approval tab, its address opens People, and People shows no approval control', async ({ page, backend }) => {
  const registry = await backend.get<{ capabilities: { id: string; state: string }[] }>('alice', '/api/v1/capabilities')
  test.skip(registry.capabilities.find((capability) => capability.id === 'approval.switch')?.state !== 'planned', 'the approval control is ready on this stack')
  await page.goto('/settings?tab=approval')
  await expect(settingsTab(page, 'People')).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByRole('group', { name: 'Settings sections' }).getByRole('button', { name: /^Approval/ })).toHaveCount(0)
  await expect(page.getByRole('heading', { level: 2, name: 'Approval', exact: true })).toHaveCount(0)
  await page.goto('/settings?tab=people')
  await expect(page.getByRole('heading', { level: 2, name: 'People' })).toBeVisible()
  await expect(page.getByRole('heading', { level: 2, name: 'Approval', exact: true })).toHaveCount(0)
})

test('the Approval tab opens from its address, and People no longer holds the approval control', async ({ page, backend }) => {
  const registry = await backend.get<{ capabilities: { id: string; state: string }[] }>('alice', '/api/v1/capabilities')
  test.skip(registry.capabilities.find((capability) => capability.id === 'approval.switch')?.state !== 'ready', 'the approval control is not ready on this stack')
  await page.goto('/settings?tab=approval')
  await expect(settingsTab(page, 'Approval')).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByRole('heading', { level: 2, name: 'Approval', exact: true })).toBeVisible()
  await settingsTab(page, 'People').click()
  await expect(page.getByRole('heading', { level: 2, name: 'People' })).toBeVisible()
  await expect(page.getByRole('heading', { level: 2, name: 'Approval', exact: true })).toHaveCount(0)
})

test('an Admin adds a person, asks for them as an Approver, and a second Admin confirms it', async ({ browser }, info) => {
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
    await expect(personRow(page, email)).toContainText('Approver: waiting for a second Admin to confirm')
    await expect(personRow(page, email).getByRole('button')).toHaveCount(0)
    await shot(page, info, 'p10-02-asked')

    const bob = await signedInAs(browser, 'bob')
    const bobPage = await bob.newPage()
    await openSettings(bobPage, 'people')
    await personRow(bobPage, email).getByRole('button', { name: `Confirm ${name} as an Approver` }).click()
    await expect(bobPage.locator('#people-notice')).toContainText(`${name} is now an Approver.`)
    // Bob is an Admin, so he sees the roles as boxes he can change (ADR 0069).
    await expect(roleBox(bobPage, 'Operator', name)).toBeChecked()
    await expect(roleBox(bobPage, 'Approver', name)).toBeChecked()
    await shot(bobPage, info, 'p10-03-confirmed')
    await bob.close()
    expect((await api.person(email))?.approver).toBe(true)
  } finally {
    const added = await api.person(email)
    if (added) await api.send('alice', 'DELETE', `/api/v1/people/${added.id}`)
    await alice.close()
  }
})

test('Systems shows the seeded systems with what each reads and changes, and an old Connections link opens it', async ({ page }, info) => {
  await openSettings(page, 'systems')
  // Jira has two cards: the key workflows read with, and the account approved changes are made with (ADR 0061).
  for (const name of ['Jira', 'Jira, for approved changes', 'Slack']) await expect(page.getByRole('article', { name, exact: true })).toBeVisible()
  const jira = page.locator('[data-system="jira"]')
  await expect(jira).toContainText('Added when the platform was set up.')
  await expect(jira).toContainText('Reads')
  await expect(jira).toContainText('Changes')
  await expect(page.getByRole('main')).toContainText(/\d+ of \d+ working\./)
  await shot(page, info, 'dg9-01-systems')
  await page.goto('/settings?tab=connections')
  await expect(settingsTab(page, 'Connections')).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByRole('heading', { level: 2, name: 'Systems' })).toBeVisible()
})

test('Check now on a system says what it found, by keyboard alone', async ({ page }) => {
  await openSettings(page, 'systems')
  await settingsTab(page, 'Connections').focus()
  const check = page.getByRole('button', { name: 'Check now for Jira' })
  for (let presses = 0; presses < 12 && !(await check.evaluate((el) => el === document.activeElement)); presses += 1) await page.keyboard.press('Tab')
  await expect(check).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(page.locator('[data-system="jira"]').getByRole('status')).toContainText(/^(Checked just now\.|Jira has no test)/)
})

test('an Operator adds Zendesk from the picker, and a wrong key shows the platform’s words and saves nothing', async ({ page }, info) => {
  await openSettings(page, 'systems')
  const before = await page.locator('[data-system]').count()
  await page.getByRole('button', { name: 'Add a system' }).click()
  await page.getByRole('searchbox', { name: 'Find a system' }).fill('zen')
  await expect(page.getByRole('list', { name: 'Systems n8n can connect to' }).getByRole('listitem')).toHaveCount(1)
  await page.getByRole('button', { name: 'Zendesk' }).click()
  await expect(page.getByText('Fill in what Zendesk needs')).toBeVisible()
  await expect(page.getByText(/^Fill in .* first$/)).toBeVisible()
  await page.getByLabel(/^Subdomain/).fill('not-a-real-team')
  await page.getByLabel(/^Email/).fill('nobody@example.test')
  await page.getByLabel(/^API Token/).fill('not-a-real-token')
  await page.getByRole('button', { name: 'Test connection' }).click()
  await expect(page.getByRole('alert')).toContainText(/Zendesk/)
  await expect(page.getByRole('button', { name: 'Test connection' })).toBeVisible()
  await shot(page, info, 'dg9-02-wrong-key')
  await page.getByRole('button', { name: 'Cancel' }).click()
  await expect(page.locator('[data-system]')).toHaveCount(before)
  await expect(page.locator('[data-system="zendesk"]')).toHaveCount(0)
  expect(await everythingOnThePage(page)).not.toContain('not-a-real-token')
})

test('an Admin connects a Confluence the company hosts: a refused token saves nothing, and the card shows no token', async ({ page }, info) => {
  await openSettings(page, 'systems')
  const card = page.locator('[data-system="confluence"]')
  // A retry on the same stack finds it added, since no system is ever removed.
  if ((await card.count()) > 0) await card.getByRole('button', { name: /Confluence$/ }).last().click()
  else {
    await page.getByRole('button', { name: 'Add a system' }).click()
    await page.getByRole('searchbox', { name: 'Find a system' }).fill('conf')
    await page.getByRole('button', { name: 'Confluence' }).click()
  }
  await expect(page.getByRole('group', { name: 'Where is your Confluence?' })).toBeVisible()
  const address = page.getByLabel(/^Web address/)
  const token = page.getByLabel(/^Access token/)

  // A site at atlassian.net signs in with a service account, and never asks for an access token (ADR 0071).
  await address.fill('https://codesparks.atlassian.net')
  await expect(page.getByLabel(/^Client secret/)).toBeVisible()
  await expect(token).toHaveCount(0)
  // Or a person signs in. The stack has no stand-in for Atlassian's sign-in page, so this stops at the form.
  await page.getByRole('radio', { name: 'By signing in' }).check()
  await expect(page.getByText('Tested against a stand-in, not yet a real Atlassian site.')).toBeVisible()
  await expect(page.getByText(/\/connect\/atlassian$/)).toBeVisible()
  await expect(page.getByRole('button', { name: 'Test connection' })).toHaveCount(0)
  await address.fill('http://mock-confluence:8400/wiki')
  await token.fill('not-a-real-token')
  // Nobody guesses when the token ends (ADR 0071, build step 6).
  await expect(page.getByText('Fill in Token end date first')).toBeVisible()
  await page.getByLabel(/^Token end date/).selectOption('Pick a day')
  await page.getByLabel(/^Day it ends/).fill(inDays(40))
  await page.getByRole('button', { name: 'Test connection' }).click()
  await expect(page.getByRole('alert')).toContainText('Confluence didn’t accept this token.')
  await shot(page, info, 'k3-01-refused-token')

  await token.fill('mock-confluence-access-token')
  await page.getByRole('button', { name: 'Test connection' }).click()
  // A live workflow from an earlier test may read the Confluence the settings gave, so the form asks first.
  const use = page.getByRole('button', { name: /^Use / })
  await expect(use.or(page.getByRole('button', { name: 'Done' }))).toBeVisible()
  if (await use.isVisible()) await use.click()
  await expect(page.getByLabel('Add or fix Confluence').getByText('Confluence knows this token. Which pages it can read wasn’t checked.')).toBeVisible()
  await page.getByRole('button', { name: 'Done' }).click()
  await expect(card).toContainText('http://mock-confluence:8400/wiki')
  await expect(card).toContainText('Workflow reader')
  await expect(card).toContainText('None. Our Read block only reads.')
  await expect(card).toContainText('The token ends on')
  await shot(page, info, 'k3-02-card')
  expect(await everythingOnThePage(page)).not.toContain('mock-confluence-access-token')
})

test('an Admin reads what Google Sheets needs, and a whole key file pasted as the key saves nothing', async ({ page }, info) => {
  await openSettings(page, 'systems')
  await page.getByRole('button', { name: 'Add a system' }).click()
  await page.getByRole('searchbox', { name: 'Find a system' }).fill('sheets')
  await page.getByRole('button', { name: 'Google Sheets' }).click()
  await expect(page.getByText('Workflows can use any sheet shared with this account, for anyone who builds them.')).toBeVisible()
  await expect(page.getByText('Tested against a stand-in, not yet a real Google account.')).toBeVisible()

  await page.getByLabel(/^Service account email/).fill('workflows@made-up-project.iam.gserviceaccount.com')
  await page.getByLabel(/^Private key/).fill('{ "type": "service_account", "project_id": "a-made-up-file" }')
  await page.getByRole('button', { name: 'Test connection' }).click()
  await expect(page.getByRole('alert')).toContainText('Paste only the value of private_key, from BEGIN PRIVATE KEY to END PRIVATE KEY')
  await shot(page, info, 'k8-01-whole-key-file')
  await expect(page.getByRole('alert')).not.toContainText('a-made-up-file')

  await page.getByRole('button', { name: 'Cancel' }).click()
  await expect(page.locator('[data-system="sheets"]')).toHaveCount(0)
  expect(await everythingOnThePage(page)).not.toContain('a-made-up-file')
})

test('Team defaults lists the five defaults for an Admin, and gives an Operator who is no Admin no button to change them', async ({ page, browser }) => {
  await openSettings(page, 'defaults')
  await expect(settingsTab(page, 'Advanced')).toHaveAttribute('aria-pressed', 'true')
  const rows = page.getByRole('list', { name: 'Team defaults' }).getByRole('listitem')
  await expect(rows).toHaveCount(5)
  await expect(page.getByRole('main')).toContainText('It never guesses a time to run.')
  const carol = await signedInAs(browser, 'carol')
  const carolPage = await carol.newPage()
  await openSettings(carolPage, 'defaults')
  await expect(carolPage.getByRole('main')).toContainText('Admins change these.')
  await expect(carolPage.getByRole('list', { name: 'Team defaults' }).getByRole('button')).toHaveCount(0)
  await carol.close()
})

test('an Operator who is not an Admin sees every tab read-only', async ({ browser }, info) => {
  const carol = await signedInAs(browser, 'carol')
  const page = await carol.newPage()
  for (const tab of ['systems', 'model', 'people', 'approval'] as const) {
    await openSettings(page, tab)
    await expect(page.getByRole('main')).toContainText(tab === 'systems' ? 'Everyone can see if a system works. Admins add, update, fix and remove them.' : tab === 'approval' ? 'Always ask' : ONLY_ADMINS)
    await expect(page.getByRole('main').locator('form')).toHaveCount(0)
    const editable = await page.getByRole('main').locator('input:not([disabled]), select:not([disabled]), textarea:not([disabled])').count()
    expect(editable, `${tab}: fields carol could change`).toBe(0)
    await expect(page.getByRole('main').locator(':is(button, input, select, textarea):disabled, [aria-disabled="true"]'), `${tab}: no dead control`).toHaveCount(0)
    await expect(page.getByRole('main').getByRole('checkbox'), `${tab}: no box to tick`).toHaveCount(0)
    if (tab !== 'people') continue
    // People is its own tab since Approval moved out of it (ADR 0081), so each person's roles are read there, as words.
    await expect(personRow(page, 'alice@example.test').getByText('Operator, Approver and Admin', { exact: true })).toBeVisible()
    await expect(personRow(page, 'bob@example.test').getByText('Approver and Admin', { exact: true })).toBeVisible()
    await shot(page, info, 'p10-04-read-only')
  }
  await carol.close()
})

const REMOVE_BOB = 'Remove Bob as an Approver? It ends now. Making them an Approver again needs a second Admin.'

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

test('an Admin connects the mock model, and only the key’s last two characters ever show', async ({ page }, info) => {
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

test('an Admin downloads who approved what, the history names them, and nobody else is offered it', async ({ browser }, info) => {
  const alice = await signedInAs(browser, 'alice')
  const carol = await signedInAs(browser, 'carol')
  try {
    const page = await alice.newPage()
    await openSettings(page, 'approval')
    const form = page.getByRole('form', { name: 'Who approved what' })
    const from = await form.getByLabel('From').inputValue()
    const to = await form.getByLabel('To').inputValue()
    const [download] = await Promise.all([page.waitForEvent('download'), form.getByRole('button', { name: 'Download' }).click()])

    const name = `who-approved-what-${from}-to-${to}.csv`
    expect(download.suggestedFilename()).toBe(name)
    await expect(form.getByRole('status')).toHaveText(`Downloaded ${name}.`)
    const lines = (await readFile(await download.path(), 'utf8')).trimEnd().split('\r\n')
    expect(lines[0]).toContain('"What kind","Workflow or setting","Version","Risk level","Asked by"')
    expect(lines.at(-1)).toMatch(/^"End of file\. \d+ rows?, .*Downloaded by Alice \(alice@example\.test\)/)
    const history = page.getByRole('group').filter({ hasText: 'Downloads of who approved what' })
    await history.getByText(/^Downloads of who approved what/).click()
    await expect(history.getByRole('listitem').first()).toContainText('Alice downloaded who approved what, ')
    await shot(page, info, 'p10-07-who-approved-what')

    await form.getByLabel('From').fill('2099-01-01')
    await form.getByRole('button', { name: 'Download' }).click()
    await expect(form.getByRole('status')).toHaveText('Pick a From date that is on or before the To date.')

    const asCarol = await carol.newPage()
    await openSettings(asCarol, 'approval')
    await expect(asCarol.getByText('Always ask', { exact: true })).toBeVisible()
    await expect(asCarol.getByRole('heading', { name: 'Who approved what' })).toHaveCount(0)
  } finally {
    await alice.close()
    await carol.close()
  }
})

for (const phone of [false, true]) {
  test(`WCAG 2.2 AA: no violations on either Settings tab at ${phone ? 'phone' : 'desktop'} width`, async ({ browser }) => {
    const alice = await signedInAs(browser, 'alice', { phone })
    const page = await alice.newPage()
    for (const tab of ['systems', 'model', 'people', 'approval'] as const) {
      await openSettings(page, tab)
      await expectAccessible(page, path.join(OUT, 'axe'), `settings-${tab}-${phone ? 'phone' : 'desktop'}`)
      const widths = await page.evaluate(() => ({ scroll: document.documentElement.scrollWidth, client: document.documentElement.clientWidth }))
      expect(widths.scroll, `${tab}: no sideways scroll`).toBeLessThanOrEqual(widths.client)
    }
    await alice.close()
  })
}
