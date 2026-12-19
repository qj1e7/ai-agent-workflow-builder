import { expect, type Browser, type BrowserContext, type Locator, type Page, type TestInfo } from '@playwright/test'
import { mkdir } from 'node:fs/promises'
import path from 'node:path'

export const OUT = path.resolve('e2e/out/live')

export const DESKTOP = { width: 1440, height: 900 }
const PHONE = { width: 390, height: 844 }

export function openContext(browser: Browser, { phone = false } = {}): Promise<BrowserContext> {
  return browser.newContext({
    ...(phone ? { viewport: PHONE, isMobile: true, hasTouch: true } : { viewport: DESKTOP }),
    locale: 'en-SG',
    timezoneId: 'Asia/Singapore',
  })
}

export async function devContext(browser: Browser, user: string, { phone = false, reducedMotion = false } = {}): Promise<BrowserContext> {
  const context = await browser.newContext({
    ...(phone ? { viewport: PHONE, isMobile: true, hasTouch: true } : { viewport: DESKTOP }),
    locale: 'en-SG',
    timezoneId: 'Asia/Singapore',
    ...(reducedMotion ? { reducedMotion: 'reduce' as const } : {}),
  })
  await context.addInitScript((id) => {
    try {
      window.localStorage.setItem('portal.dev-user', id)
    } catch {
      // A page without storage signs in as the default person.
    }
  }, user)
  return context
}

/** The round initial at the rail's foot, which opens the person menu (not the other menus on a page). */
export function personMenuButton(page: Page): Locator {
  return page.locator('button[aria-haspopup="menu"]').filter({ hasText: /, (Operator|Approver|Admin|No role)/ })
}

/** Act as someone from the person menu: an Admin stays signed in as themselves and the page becomes that person's (ADR 0069). */
export async function actAs(page: Page, who: string): Promise<void> {
  await personMenuButton(page).click()
  await page.getByRole('menuitem', { name: new RegExp(`^${who}\\b`) }).click()
}

/** Back to me, from the person menu, while acting as someone. */
export async function backToMe(page: Page): Promise<void> {
  await personMenuButton(page).click()
  await page.getByRole('menuitem', { name: 'Back to me' }).click()
}

/** Saves a shot of the viewport under e2e/out/live/shots, after a pause for CSS transitions. */
export async function shot(page: Page, info: TestInfo, name: string): Promise<void> {
  const dir = path.join(OUT, 'shots')
  await mkdir(dir, { recursive: true })
  await page.waitForTimeout(900)
  await page.screenshot({ path: path.join(dir, `${name}.png`), caret: 'hide' })
  info.annotations.push({ type: 'shot', description: name })
}

/** Presses Show more under a list until it goes, so every row the list counts is drawn, and says how many rows there are then. */
export async function showEvery(list: Locator, rows: Locator): Promise<number> {
  const more = list.getByRole('button', { name: 'Show more', exact: true })
  while ((await more.count()) > 0) {
    const before = await rows.count()
    await more.click()
    await expect.poll(async () => (await more.count()) === 0 || (await rows.count()) > before, { message: 'Show more drew the next rows' }).toBe(true)
  }
  return rows.count()
}

/**
 * The rows of Needs you on Home, every one, after Show more has read each page. Needs you is one list there, and Home is the only
 * place that lists it (ADR 0066, point 5), so this is the number the heading, the rail, the strip and the Planner's answer must match.
 */
export async function needsOnHome(page: Page): Promise<number> {
  // Home draws its hero, and so its Needs you, once its box is there. After a click on the rail the address changes before the page does.
  await expect(page.locator('[data-hero]')).toBeVisible()
  const section = page.getByRole('main').getByRole('region', { name: /^Needs you/ })
  await expect(section.locator('li[data-home-item]').first()).toBeVisible()
  return showEvery(section, section.locator('li[data-home-item]'))
}

/** The number in Home's Needs you heading, such as "Needs you 6". An Approver's heading has none, so this is null there. */
export async function needsHeadingCount(page: Page): Promise<number | null> {
  const heading = page.getByRole('main').getByRole('heading', { level: 2, name: /^Needs you/ })
  const digits = (await heading.innerText()).replace(/\D/g, '')
  return digits === '' ? null : Number(digits)
}

/** A page someone who isn't an Operator reads: one note naming the Operators, and no control there that is dead. */
export async function expectReadOnly(page: Page, what: string): Promise<void> {
  const main = page.getByRole('main')
  const note = main.getByText(/^Only Operators change /)
  await expect(note).toHaveCount(1)
  await expect(note).toHaveText(new RegExp(`^Only Operators change ${what}\\. Ask .*Alice.*Carol.*\\.$`))
  await expect(note).not.toContainText('Bob')
  await expect(main.locator(':is(button, input, select, textarea):disabled, [aria-disabled="true"]')).toHaveCount(0)
}

/** "Run history (3 updates)", the run's history, folded once the run needs the person or is over. */
const HISTORY = /(?:Run|Details and) history \(\d+ updates?\)/

/** Opens Run history when it is folded, so its steps, its run line and its agent messages can be read. Shut or open, it leaves it open. */
export async function showHistory(scope: Page | Locator): Promise<void> {
  const details = scope.locator('details').filter({ hasText: HISTORY }).first()
  const summary = details.locator('summary').first()
  await summary.waitFor()
  // The app opens and folds it as the run moves on, so a click can land just after the app's own and close it again.
  await expect(async () => {
    if (!(await details.evaluate((element) => (element as HTMLDetailsElement).open))) await summary.click({ timeout: 2_000 })
    await expect(details).toHaveJSProperty('open', true, { timeout: 1_000 })
  }).toPass({ timeout: 15_000 })
}

/** The reasons Decline opens, before anything is declined (spec 10.4). */
export const declineReasons = (scope: Page | Locator): Locator => scope.getByRole('group', { name: /^Why\? Optional\./ })

/** Decline asks why first. This picks the reason when there is one, then declines. */
export async function decline(scope: Page | Locator, reason?: string): Promise<void> {
  await scope.getByRole('button', { name: 'Decline' }).click()
  const why = declineReasons(scope)
  if (reason !== undefined) await why.getByRole('button', { name: reason }).click()
  await why.getByRole('button', { name: 'Decline' }).click()
}

/**
 * An answer about one run shows it beside the chat by itself on a wide screen, and offers Open on a narrow one (the sketch's
 * auto-open). Waits for the first, presses the second.
 */
export async function showRun(page: Page, opener: Locator): Promise<void> {
  if ((page.viewportSize()?.width ?? 0) > 900) await expect(page.locator('#side-panel'), 'on a wide screen the run opens beside the chat by itself').toBeVisible({ timeout: 20_000 })
  else await opener.click()
}

/**
 * Picks one action on the workflow page. Pause, Roll back, Open in n8n and Delete are in the More menu (ADR 0066, point 4). Run now is the page's
 * main button on a workflow with a Change button (the prototype's layout), and in More on any other, so it is pressed where it is.
 */
export async function pickFromMore(page: Page, name: string): Promise<void> {
  const button = page.getByRole('main').getByRole('button', { name, exact: true })
  if ((await button.count()) > 0) {
    await button.click()
    return
  }
  await page.getByRole('main').getByRole('button', { name: 'More', exact: true }).click()
  await page.getByRole('menuitem', { name }).click()
}

/** Opens one tab of a workflow page. The other tabs' panels are out of the accessibility tree until their tab is pressed. */
export async function openTab(page: Page, tab: 'Overview' | 'Steps' | 'Versions and runs'): Promise<void> {
  const button = page.getByRole('main').getByRole('group', { name: 'Workflow sections' }).getByRole('button', { name: tab, exact: true })
  if ((await button.getAttribute('aria-pressed')) !== 'true') await button.click()
  await expect(button).toHaveAttribute('aria-pressed', 'true')
}

/** Opens the runs and versions on a workflow page. They used to be a fold called History. */
export async function openFold(page: Page, summary: 'History'): Promise<void> {
  if (summary === 'History') await openTab(page, 'Versions and runs')
}

/**
 * The draft's pane beside the chat (ADR 0081, point 7). It opens by itself on a wide window, and Open the draft in the chat's card opens it
 * on a narrow one or after it was closed. Its bar at the foot holds the one button.
 */
export async function draftPane(page: Page): Promise<Locator> {
  const pane = page.locator('[data-panel="draft"]')
  const open = page.getByRole('button', { name: 'Open the draft' }).last()
  await expect(pane.or(open)).toBeVisible({ timeout: 30_000 })
  if (!(await pane.isVisible())) await open.click()
  await expect(pane).toBeVisible()
  return pane
}

/** Opens one of the pane's tabs: Steps, Overview, Safety check or Checks. */
export async function draftTab(pane: Locator, name: 'Steps' | 'Overview' | 'Safety check' | 'Checks'): Promise<void> {
  const tab = pane.getByRole('group', { name: 'Draft sections' }).getByRole('button', { name: new RegExp(`^${name}`) })
  await tab.click()
  await expect(tab).toHaveAttribute('aria-pressed', 'true')
}

/** The box's Examples list (ADR 0081), which stands in for chips under the box. */
export const examplesList = (page: Page): Locator => page.getByRole('dialog', { name: 'Try the Planner' })

/** Opens the box's Examples list and picks one, which sends it to the Planner at once. */
export async function pickExample(page: Page, name: string): Promise<void> {
  await page.getByRole('button', { name: 'Examples', exact: true }).click()
  await examplesList(page).getByRole('button', { name, exact: true }).click()
}
