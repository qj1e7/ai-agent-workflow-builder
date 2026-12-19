import type { Page } from '@playwright/test'
import path from 'node:path'
import { expectAccessible } from '../support/axe'
import { outOfVisualOrder, walkTabs, withoutVisibleFocus } from '../support/keyboard'
import { connectMockModel } from './support/settings'
import { expect, test } from './support/test'
import { openContext, OUT, personMenuButton, shot } from './support/ui'

/** The small line above Home's heading, as in the chat-first sketch. */
const GREETING = (name: string) => new RegExp(`^Good (morning|afternoon|evening), ${name}$`)
/** An Operator's Home asks the sketch's question, on day one too. */
const HOME_ALICE = 'What can I help you with today?'

test.beforeAll(async ({ baseURL }) => {
  await connectMockModel(String(baseURL))
})

const RAIL = [
  { label: 'Home', path: '/', heading: HOME_ALICE },
  { label: 'Workflows', path: '/workflows', heading: 'Workflows' },
  { label: 'Activity', path: '/activity', heading: 'Activity' },
  { label: 'Approvals', path: '/approvals', heading: 'Approvals' },
] as const

const PAGES = [...RAIL.map(({ path: to, label }) => ({ label, path: to })), { label: 'Settings', path: '/settings' }]

/** Axe reads colours as they are drawn, so it waits for a panel's opening animation to end. */
const settled = (page: Page) => page.waitForFunction(() => document.getAnimations().length === 0)

const mainMenu = (page: Page) => page.getByRole('navigation', { name: 'Browse' })
/** The rail's four items, above its foot of Teams, the practice Jira, Settings and the person. */
const railItems = (page: Page) => mainMenu(page).getByRole('list').getByRole('link')
const heading = (page: Page) => page.getByRole('heading', { level: 1 })

async function slowHome(page: Page): Promise<void> {
  await page.route('**/api/v1/home', async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 300))
    await route.continue()
  })
}

/** An Operator's Home is drawn once its box is there, and an Approver's once Needs you or All quiet is. */
async function loaded(page: Page): Promise<void> {
  const main = page.getByRole('main')
  await expect(main.getByRole('status').filter({ hasText: /^Loading/ })).toHaveCount(0)
  if (new URL(page.url()).pathname !== '/') return
  const drawn = main.locator('[data-home-item]').or(main.getByText('All quiet', { exact: true })).or(main.locator('#planner-box'))
  await expect(drawn.first()).toBeVisible()
  // The chips wait on the watchlist and the capability registry, which can answer after the box draws.
  await expect(main.getByRole('group', { name: /^(Suggestions|Starting points)$/ }).getByRole('button').first()).toBeVisible()
}

/** A rail link's text. A count sits beside its name, so a reused stack with something waiting reads “Home2”. Only Home and Approvals have one (ADR 0081). */
const linkText = (label: string) => new RegExp(label === 'Home' || label === 'Approvals' ? `^${label}\\d*$` : `^${label}$`)

/** A rail link's name, which carries its count once known: Home's Needs you and Approvals' waiting for you. */
const linkName = (label: string) =>
  new RegExp(label === 'Home' ? '^Home(, (1 thing needs|\\d+ things need) you)?$' : label === 'Approvals' ? '^Approvals(, (1 thing waits|\\d+ things wait) for you)?$' : `^${label}$`)

/**
 * In a window of 860 px or narrower the rail is a drawer, which the header's menu button opens over the page. It slides 24 px in
 * from the left edge, so what is in it is measured once the slide has ended. With reduced motion it does not slide at all.
 */
const openMenu = async (page: Page) => {
  await page.getByRole('button', { name: 'Open the menu' }).click()
  const drawer = page.getByRole('dialog', { name: /menu$/ })
  await expect(drawer).toBeVisible()
  await drawer.evaluate((node) =>
    Promise.all(
      node
        .getAnimations({ subtree: true })
        .filter((animation) => animation.effect?.getComputedTiming().endTime !== Infinity)
        .map((animation) => animation.finished),
    ),
  )
}

test('Home greets the signed-in person and the rail reads Home, Workflows, Activity, Approvals', async ({ page }, info) => {
  await page.goto('/')
  await expect(heading(page)).toHaveText(HOME_ALICE)
  await expect(page.getByRole('main').getByText(GREETING('Alice'))).toBeVisible()
  await expect(page.getByRole('banner'), 'the slim header names the page').toContainText('Home')
  await expect(mainMenu(page)).toContainText('Alice, Operator, Approver and Admin')
  await expect(railItems(page)).toHaveText(RAIL.map((item) => linkText(item.label)))
  await expect(mainMenu(page).getByRole('link', { name: 'New workflow' }), 'New workflow has no entry in the rail').toHaveCount(0)
  await expect(mainMenu(page).getByRole('link', { name: linkName('Home') })).toHaveAttribute('aria-current', 'page')
  await expect(page).toHaveTitle('What can I help you with today? · AI Workflow Builder')
  await shot(page, info, 'p1-01-home')
})

test('each rail item changes the URL and opens a page with its own heading', async ({ page }, info) => {
  await slowHome(page)
  await page.goto('/settings')
  for (const item of RAIL) {
    await mainMenu(page).getByRole('link', { name: linkName(item.label) }).click()
    await expect(page).toHaveURL(new RegExp(`${item.path === '/' ? '/$' : `${item.path}$`}`))
    await expect(heading(page)).toHaveText(item.heading)
    await loaded(page)
    await expect(heading(page), 'a page change puts focus on the new heading, and it is still there once the page has loaded').toBeFocused()
    await expect(mainMenu(page).getByRole('link', { name: linkName(item.label) })).toHaveAttribute('aria-current', 'page')
    await shot(page, info, `p1-02-rail-${item.label.toLowerCase().replaceAll(' ', '-')}`)
  }
})

test('Back and Forward walk across three pages', async ({ page }) => {
  await page.goto('/')
  await mainMenu(page).getByRole('link', { name: linkName('Workflows') }).click()
  await page.getByRole('link', { name: 'Settings', exact: true }).click()
  await expect(heading(page)).toHaveText('Settings')
  await page.goBack()
  await expect(page).toHaveURL(/\/workflows$/)
  await expect(heading(page)).toHaveText('Workflows')
  await page.goBack()
  await expect(page).toHaveURL(/\/$/)
  await expect(heading(page)).toHaveText(HOME_ALICE)
  await page.goForward()
  await expect(heading(page)).toHaveText('Workflows')
  await page.goForward()
  await expect(page).toHaveURL(/\/settings$/)
  await expect(heading(page)).toHaveText('Settings')
})

test('Settings at the rail’s foot opens Settings, and a path that does not exist says so', async ({ page }, info) => {
  await page.goto('/')
  await mainMenu(page).getByRole('link', { name: 'Settings', exact: true }).click()
  await expect(page).toHaveURL(/\/settings$/)
  await expect(heading(page)).toHaveText('Settings')
  await expect(mainMenu(page).getByRole('link', { name: 'Settings', exact: true })).toHaveAttribute('aria-current', 'page')

  await page.goto('/nowhere')
  await expect(heading(page)).toHaveText('Page not found')
  await shot(page, info, 'p1-03-not-found')
  await page.getByRole('link', { name: 'Go to Home' }).click()
  await expect(page).toHaveURL(/\/$/)
  await expect(heading(page)).toHaveText(HOME_ALICE)
})

test('Teams opens a dialog, Escape closes it, and focus goes back to the Teams button', async ({ page }, info) => {
  await page.goto('/')
  const teams = page.getByRole('button', { name: /^Teams, practice copy/ })
  await teams.click()
  const dialog = page.getByRole('dialog', { name: 'Teams, practice copy' })
  await expect(dialog).toContainText('Microsoft Teams')
  await expect(dialog).toContainText('Practice copy. Nothing reaches the real Teams.')
  await expect(dialog.getByRole('button', { name: 'Close Teams' })).toBeFocused()
  await shot(page, info, 'p1-04-teams')
  await page.keyboard.press('Escape')
  await expect(dialog).toBeHidden()
  await expect(teams).toBeFocused()
})

test('Teams closes with its Close button, or with a click outside it, and focus goes back to the Teams button', async ({ page }) => {
  await page.goto('/')
  const teams = page.getByRole('button', { name: /^Teams, practice copy/ })
  const dialog = page.getByRole('dialog', { name: 'Teams, practice copy' })
  await teams.click()
  await expect(dialog.getByRole('button', { name: 'Close Teams' })).toHaveText('Close')
  await dialog.getByRole('button', { name: 'Close Teams' }).click()
  await expect(dialog).toBeHidden()
  await expect(teams).toBeFocused()

  await teams.click()
  await expect(dialog).toBeVisible()
  await page.mouse.click(30, 300)
  await expect(dialog).toBeHidden()
  await expect(teams).toBeFocused()
})

test('Tab and Shift+Tab stay inside the open Teams drawer', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('button', { name: /^Teams, practice copy/ }).click()
  const dialog = page.getByRole('dialog', { name: 'Teams, practice copy' })
  await expect(dialog.getByRole('button', { name: 'Close Teams' })).toBeFocused()
  for (const key of ['Tab', 'Shift+Tab']) {
    for (let press = 0; press < 12; press += 1) {
      await page.keyboard.press(key)
      expect(await dialog.evaluate((node) => node.contains(document.activeElement)), `focus after ${String(press + 1)} ${key} presses`).toBe(true)
    }
  }
})

test('Teams pressed before the signed-in person is known still puts focus on Close', async ({ page }) => {
  await page.route('**/api/v1/me', async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 1500))
    await route.continue()
  })
  await page.goto('/')
  await page.getByRole('button', { name: /^Teams, practice copy/ }).click()
  const dialog = page.getByRole('dialog', { name: 'Teams, practice copy' })
  await expect(dialog).toContainText('Microsoft Teams')
  await expect(dialog.getByRole('button', { name: 'Close Teams' })).toBeFocused()
})

test('Alice acts as Bob from the person menu, and Bob can open Settings', async ({ page }, info) => {
  await page.goto('/')
  await personMenuButton(page).click()
  const menu = page.getByRole('menu', { name: 'You' })
  await expect(menu.getByRole('group', { name: 'Act as' })).toBeVisible()
  await menu.getByRole('menuitem', { name: /^Bob\b/ }).click()
  await expect(page.getByRole('button', { name: /acting as Bob/ })).toBeVisible()
  const rail = mainMenu(page)
  await expect(rail).toContainText('Bob')
  await expect(rail).toContainText('Approver')
  await expect(rail).not.toContainText('Operator')
  await expect(page.getByRole('main').getByText(GREETING('Bob'))).toBeVisible()
  await shot(page, info, 'p1-05-acting-as-bob')

  await page.getByRole('link', { name: 'Settings', exact: true }).click()
  await expect(heading(page)).toHaveText('Settings')
  // Settings opens on Systems. Bob is one of the seed's two Admins (ADR 0069), so it tells him he may change them. 05-settings checks
  // every tab is read-only for Carol, an Operator who is no Admin.
  await expect(page.getByRole('main')).toContainText('Any Admin can add, update, fix or remove a system.')
  await shot(page, info, 'p1-06-settings-approver')
})

test('Tab reaches every rail control with a visible focus ring, and the skip link moves focus to the heading', async ({ page }, info) => {
  await page.goto('/')
  await expect(heading(page)).toBeVisible()
  await loaded(page)
  const walk = await walkTabs(page)
  const labels = walk.stops.map((stop) => stop.label)
  expect(labels[0], `the skip link is the first stop; stops: ${labels.join(', ')}`).toBe('Skip to main content')
  for (const name of ['Home', 'Workflows', 'Activity', 'Approvals', 'Teams, practice copy', 'Settings', 'Help and tour', 'Alice']) {
    expect(labels.filter((label) => label.includes(name)).length, `Tab reaches ${name}; stops: ${labels.join(', ')}`).toBeGreaterThan(0)
  }
  expect(walk.unreached, 'controls Tab never reached').toEqual([])
  expect(withoutVisibleFocus(walk.stops), 'stops whose focus ring is missing or the same as at rest').toEqual([])
  expect(outOfVisualOrder(walk.stops), 'Tab moves that go against the visual order').toEqual([])

  await page.reload()
  await expect(heading(page)).toBeVisible()
  await page.keyboard.press('Tab')
  const skip = page.getByRole('button', { name: 'Skip to main content' })
  await expect(skip).toBeFocused()
  await shot(page, info, 'p1-07-skip-link')
  await page.keyboard.press('Enter')
  await expect(heading(page)).toBeFocused()
  await page.keyboard.press('Tab')
  await expect(mainMenu(page).getByRole('link', { name: linkName('Home') }), 'Tab goes on from the heading, not back to the rail').not.toBeFocused()
})

for (const [size, options] of [
  ['desktop', {}],
  ['phone', { phone: true }],
] as const) {
  test(`WCAG 2.2 AA: no violations on every page at ${size} width`, async ({ browser }, info) => {
    const context = await openContext(browser, options)
    const page = await context.newPage()
    for (const item of PAGES) {
      await page.goto(item.path)
      await expect(heading(page)).toBeVisible()
      await expectAccessible(page, path.join(OUT, 'axe'), `${item.label.toLowerCase().replaceAll(' ', '-')}-${size}`)
    }
    await page.goto('/')
    if (size === 'phone') await openMenu(page)
    await personMenuButton(page).click()
    await expect(page.getByRole('menu', { name: 'You' })).toBeVisible()
    await settled(page)
    await expectAccessible(page, path.join(OUT, 'axe'), `home-person-menu-${size}`)
    // The person menu covers the rail above the person in a narrow window, so it closes before Teams is pressed, as a person would close it.
    await page.keyboard.press('Escape')
    await expect(page.getByRole('menu', { name: 'You' })).toBeHidden()
    await page.getByRole('button', { name: /^Teams, practice copy/ }).click()
    // In a narrow window the menu drawer is a dialog too, and Teams opens from inside it.
    await expect(page.getByRole('dialog', { name: 'Teams, practice copy' })).toBeVisible()
    await settled(page)
    await expectAccessible(page, path.join(OUT, 'axe'), `home-teams-${size}`)
    await shot(page, info, `p1-08-teams-${size}`)
    await context.close()
  })
}

test('at 390 px wide the page does not scroll sideways, and every rail item can be reached from the menu', async ({ browser }, info) => {
  const context = await openContext(browser, { phone: true })
  const page = await context.newPage()
  await page.goto('/')
  await expect(heading(page)).toBeVisible()
  await expect(mainMenu(page), 'the rail is hidden until the header’s menu button opens it').toBeHidden()
  for (const [label, to, words] of [
    ['Workflows', /\/workflows$/, 'Workflows'],
    ['Home', /\/$/, HOME_ALICE],
  ] as const) {
    await openMenu(page)
    const item = mainMenu(page).getByRole('link', { name: linkName(label) })
    const box = await item.boundingBox()
    expect(box, `${label} is on the screen`).not.toBeNull()
    expect((box?.x ?? -1) >= 0 && (box?.x ?? 0) + (box?.width ?? 0) <= 390, `${label} fits within 390 px`).toBe(true)
    await item.click()
    await expect(page.getByRole('dialog'), 'choosing an item closes the menu').toBeHidden()
    await expect(page).toHaveURL(to)
    await expect(heading(page)).toHaveText(words)
    const widths = await page.evaluate(() => ({ scroll: document.documentElement.scrollWidth, client: document.documentElement.clientWidth }))
    expect(widths.scroll, `${label}: no sideways scroll`).toBeLessThanOrEqual(widths.client)
  }
  await openMenu(page)
  for (const control of [mainMenu(page).getByRole('button', { name: /^Teams, practice copy/ }), mainMenu(page).getByRole('link', { name: 'Settings', exact: true }), mainMenu(page).getByRole('button', { name: 'Help and tour' })]) {
    const box = await control.boundingBox()
    expect((box?.x ?? -1) >= 0 && (box?.x ?? 0) + (box?.width ?? 0) <= 390, 'the rail’s foot fits within 390 px').toBe(true)
  }
  await expect(mainMenu(page).getByRole('img', { name: 'AI Workflow Builder' })).toBeVisible()
  await shot(page, info, 'p1-09-phone')
  await context.close()
})

test('the menu drawer: Escape closes it and gives focus back to the button, and so does a press outside it', async ({ browser }) => {
  const context = await browser.newContext({ viewport: { width: 700, height: 844 }, locale: 'en-SG', timezoneId: 'Asia/Singapore' })
  const page = await context.newPage()
  await page.goto('/')
  await expect(heading(page)).toBeVisible()
  const button = page.getByRole('button', { name: 'Open the menu' })
  await openMenu(page)
  await expect(mainMenu(page).getByRole('link', { name: linkName('Home') }), 'focus moves into the menu').toBeFocused()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toBeHidden()
  await expect(button).toBeFocused()
  await openMenu(page)
  await page.mouse.click(690, 400)
  await expect(page.getByRole('dialog')).toBeHidden()
  await expect(button).toBeFocused()
  await context.close()
})

test('WCAG 2.2 AA: no violations on every page at 860 px, where the rail is a drawer, and with the drawer open', async ({ browser }) => {
  const context = await browser.newContext({ viewport: { width: 860, height: 844 }, locale: 'en-SG', timezoneId: 'Asia/Singapore' })
  const page = await context.newPage()
  for (const item of PAGES) {
    await page.goto(item.path)
    await expect(heading(page)).toBeVisible()
    await expectAccessible(page, path.join(OUT, 'axe'), `${item.label.toLowerCase().replaceAll(' ', '-')}-860`)
  }
  await page.goto('/')
  await openMenu(page)
  await settled(page)
  await expectAccessible(page, path.join(OUT, 'axe'), 'menu-860')
  await context.close()
})

test('wider than 1150 px the rail shows its labels, up to 1150 px icons only, and at 860 px it is a drawer', async ({ browser }) => {
  for (const [width, mode] of [
    [1280, 'full'],
    [1150, 'icons'],
    [861, 'icons'],
    [860, 'drawer'],
  ] as const) {
    const context = await browser.newContext({ viewport: { width, height: 900 }, locale: 'en-SG', timezoneId: 'Asia/Singapore' })
    const page = await context.newPage()
    await page.goto('/')
    await expect(heading(page)).toBeVisible()
    if (mode === 'drawer') {
      await expect(mainMenu(page)).toBeHidden()
      await expect(page.getByRole('button', { name: 'Open the menu' })).toBeVisible()
    } else {
      const links = await railItems(page).evaluateAll((all) => all.map((a) => a.getBoundingClientRect()).map((r) => ({ x: r.x, w: r.width })))
      expect(new Set(links.map((l) => Math.round(l.x))).size, `at ${String(width)} px the rail is one column`).toBe(1)
      expect((links[0]?.w ?? 0) > 100, `at ${String(width)} px the labels are ${mode === 'full' ? 'shown' : 'hidden'}`).toBe(mode === 'full')
      for (const item of RAIL) await expect(mainMenu(page).getByRole('link', { name: linkName(item.label) }), 'a link is named even with no label shown').toBeVisible()
    }
    const room = await page.evaluate(() => document.documentElement.clientWidth)
    const filled = (await page.getByRole('main').boundingBox())?.width ?? 0
    expect(filled, `at ${String(width)} px the page fills the window beside the rail`).toBeGreaterThanOrEqual(room - (mode === 'full' ? 221 : mode === 'icons' ? 71 : 0) - 1)
    await context.close()
  }
})

test('at 390 px the open menu keeps its counts and its foot on the screen, with Home at 12 or more and Teams at 3', async ({ browser }) => {
  const context = await openContext(browser, { phone: true })
  const page = await context.newPage()
  await page.route('**/api/v1/home', async (route) => {
    const response = await route.fetch()
    const home = (await response.json()) as Record<string, unknown>
    await route.fulfill({ response, json: { ...home, approvals_total: 12 } })
  })
  await page.goto('/')
  await expect(heading(page)).toBeVisible()
  await openMenu(page)
  const bar = mainMenu(page)
  await expect(bar.getByRole('link', { name: /^Home, \d{2,} things need you/ })).toBeVisible()
  await expect(bar.getByRole('link', { name: /^Approvals, \d{2,} things wait for you/ })).toBeVisible()
  const widths = await page.evaluate(() => ({ scroll: document.documentElement.scrollWidth, client: document.documentElement.clientWidth }))
  expect(widths.scroll, 'no sideways scroll').toBeLessThanOrEqual(widths.client)
  for (const control of [bar.getByRole('link', { name: 'Settings', exact: true }), bar.getByRole('button', { name: /Alice/ })]) {
    const at = await control.boundingBox()
    expect((at?.x ?? -1) >= 0 && (at?.x ?? 0) + (at?.width ?? 0) <= 390, 'the gear and the person stay on the screen').toBe(true)
  }
  await context.close()
})
