import path from 'node:path'
import type { Locator, Page, TestInfo } from '@playwright/test'
import { expectAccessible } from '../support/axe'
import { expect, test } from '../support/test'
import { homeOf, mockApi, NO_MODEL } from './support/mockApi'
import { OUT, personMenuButton, shot } from './support/ui'

/**
 * Help and tour (issue #519): each role's whole tour, by doing what each step says on the real screens. The API is answered from the
 * shared fixtures, so no Planner is asked and the test can prove that the tour sends and changes nothing.
 */

/** 700 px is a drawer: the tour opens it while a step points at one of its items (ADR 0081). */
const WIDTHS = [1440, 700] as const

interface Person {
  readonly id: string
  readonly display: string
  readonly roles: readonly string[]
  readonly can_act_as?: boolean
}

const CAROL: Person = { id: 'carol', display: 'Carol', roles: ['operator'] }
const BOB: Person = { id: 'bob', display: 'Bob', roles: ['approver'] }
const ERIN: Person = { id: 'erin', display: 'Erin', roles: ['admin'], can_act_as: true }

interface Doing {
  readonly title: string
  /** What the ring must sit on when the step is first said. */
  readonly at: (page: Page) => Locator
  readonly act: (page: Page) => Promise<void>
}

const rail = (page: Page, name: string) => page.getByRole('navigation', { name: 'Browse' }).getByRole('link', { name: new RegExp(`^${name}`) })
const card = (page: Page) => page.locator('[data-tour-card]')
const ring = (page: Page) => page.locator('[data-tour-ring]')
const needRow = (page: Page, says: string) => page.getByRole('main').getByRole('listitem').filter({ hasText: says }).getByRole('link')
const needsYou = (page: Page) => page.getByRole('main').getByRole('region', { name: /^Needs you/ })
const workflowRow = (page: Page) => page.getByRole('region', { name: 'All workflows' }).getByRole('listitem').first()
const settingsTab = (page: Page, name: string) => page.getByRole('group', { name: 'Settings sections' }).getByRole('button', { name, exact: true })

const seeNeeds = (opening: string): Doing => ({
  title: 'See what needs you',
  at: needsYou,
  act: (page) => needRow(page, opening).click(),
})

const OPEN_WORKFLOW: Doing = {
  title: 'Open a workflow',
  at: (page) => rail(page, 'Workflows'),
  act: async (page) => {
    await rail(page, 'Workflows').click()
    await expectRingOn(page, workflowRow(page))
    await workflowRow(page).getByRole('link').click()
  },
}

const SEE_HISTORY: Doing = {
  title: 'See what it has done',
  at: (page) => page.getByRole('main').getByRole('button', { name: 'Versions and runs', exact: true }),
  act: (page) => page.getByRole('main').getByRole('button', { name: 'Versions and runs', exact: true }).click(),
}

const TOURS: readonly { readonly role: string; readonly person: Person; readonly home: unknown; readonly steps: readonly Doing[] }[] = [
  {
    role: 'Operator',
    person: CAROL,
    home: homeOf('alice'),
    steps: [
      {
        title: 'Say what you want done',
        at: (page) => page.locator('#planner-box'),
        act: (page) => page.locator('#planner-box').fill('Tell me when langchain-ai/langgraph has a new release'),
      },
      seeNeeds('Jira isn’t answering'),
      OPEN_WORKFLOW,
      SEE_HISTORY,
      {
        title: 'See what it can do',
        at: personMenuButton,
        act: async (page) => {
          await (await personMenu(page)).click()
          const item = page.getByRole('menuitem', { name: 'What it can do' })
          await expectRingOn(page, item)
          await item.click()
        },
      },
    ],
  },
  {
    role: 'Approver',
    person: BOB,
    home: homeOf('bob'),
    steps: [
      seeNeeds('needs your approval to go live'),
      {
        title: 'Read before you approve',
        at: (page) => page.locator('summary', { hasText: 'Details' }),
        act: (page) => page.locator('summary', { hasText: 'Details' }).click(),
      },
      {
        title: 'Find approval requests',
        at: (page) => page.getByRole('button', { name: /^Practice Teams/ }),
        act: async (page) => {
          await page.getByRole('button', { name: /^Practice Teams/ }).click()
          await expect(page.getByRole('dialog', { name: /^Practice Teams/ })).toBeVisible()
          await page.waitForTimeout(1500)
          await expect(card(page).getByRole('heading'), 'the tick waits behind the drawer until it is closed').toHaveText('Find approval requests')
          await page.getByRole('dialog', { name: /^Practice Teams/ }).getByRole('button', { name: 'Close' }).click()
        },
      },
      OPEN_WORKFLOW,
      SEE_HISTORY,
    ],
  },
  {
    role: 'Admin',
    person: ERIN,
    home: homeOf('bob'),
    steps: [
      seeNeeds('needs your approval to go live'),
      { title: 'Open Settings', at: (page) => rail(page, 'Settings'), act: (page) => rail(page, 'Settings').click() },
      { title: 'See who can do what', at: (page) => settingsTab(page, 'People'), act: (page) => settingsTab(page, 'People').click() },
      { title: 'Find the AI model', at: (page) => settingsTab(page, 'Advanced'), act: (page) => settingsTab(page, 'Advanced').click() },
      { title: 'Find Act as', at: personMenuButton, act: async (page) => (await personMenu(page)).click() },
    ],
  },
]

async function signIn(page: Page, person: Person, answers: Readonly<Record<string, unknown>>) {
  await page.addInitScript((id) => window.localStorage.setItem('portal.dev-user', id), person.id)
  return mockApi(page, { '/me': { on_list: true, n8n_access: false, time_zone: 'Asia/Singapore', approval_off: null, real_person: null, can_act_as: false, ...person }, ...answers })
}

/** In a window of 860 px or narrower the person sits in the menu drawer, which the header's button opens. */
async function personMenu(page: Page): Promise<Locator> {
  const menu = page.getByRole('button', { name: 'Open the menu' })
  if (!(await personMenuButton(page).isVisible()) && (await menu.isVisible())) await menu.click()
  return personMenuButton(page)
}

/** Shuts the menu drawer the person opened by hand. Escape closes it, as it does for anyone using the keyboard. */
async function closeMenu(page: Page): Promise<void> {
  if (await page.getByRole('dialog', { name: /menu$/ }).isVisible()) await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog', { name: /menu$/ })).toBeHidden()
}

/** Help and tour, at the rail's foot above the person (ADR 0081). In a narrow window it is in the menu drawer. */
const helpButton = (page: Page): Locator => page.getByRole('navigation', { name: 'Browse' }).getByRole('button', { name: 'Help and tour' })

async function pressHelp(page: Page): Promise<void> {
  const help = helpButton(page)
  const menu = page.getByRole('button', { name: 'Open the menu' })
  // Wait for navigation to render before choosing the rail or the drawer.
  await expect(help.or(menu).first()).toBeVisible()
  if (!(await help.isVisible())) await menu.click()
  await help.click()
}

async function openTour(page: Page): Promise<void> {
  await pressHelp(page)
  await expect(card(page)).toBeVisible()
}

/** The ring goes all the way round the thing, or round the part of it that is on the screen, and the card covers none of it. */
async function expectRingOn(page: Page, thing: Locator): Promise<void> {
  const measure = async () => {
    const [target, drawn, says] = await Promise.all([thing.boundingBox(), ring(page).boundingBox({ timeout: 500 }).catch(() => null), card(page).boundingBox()])
    const view = page.viewportSize()
    if (!target || !drawn || !says || !view) return 'the thing, the ring or the card is not drawn'
    const right = Math.min(target.x + target.width, view.width - 2)
    const bottom = Math.min(target.y + target.height, view.height - 2)
    const round = drawn.x <= Math.max(2, target.x) && drawn.y <= Math.max(2, target.y) && drawn.x + drawn.width >= right && drawn.y + drawn.height >= bottom
    if (!round) return `the ring ${JSON.stringify(drawn)} is not round ${JSON.stringify(target)}`
    const clear = says.x >= target.x + target.width || says.x + says.width <= target.x || says.y >= bottom || says.y + says.height <= target.y
    return clear ? 'round it, and the card is clear of it' : `the card ${JSON.stringify(says)} covers ${JSON.stringify(target)}`
  }
  await expect.poll(measure, { message: 'the ring is on the real thing' }).toBe('round it, and the card is clear of it')
}

/** The card lies inside the window, its words fit it, and the page does not scroll sideways. */
async function expectFits(page: Page): Promise<void> {
  const problems = await page.evaluate(() => {
    const says = document.querySelector('[data-tour-card]')
    const at = says?.getBoundingClientRect()
    const { clientWidth, scrollWidth } = document.documentElement
    return [
      !says || !at || at.left < 0 || at.top < 0 || at.right > clientWidth || at.bottom > window.innerHeight ? 'the card leaves the window' : null,
      says && says.scrollWidth > says.clientWidth ? 'the words spill out of the card' : null,
      scrollWidth > clientWidth ? 'the page scrolls sideways' : null,
    ].filter((problem) => problem !== null)
  })
  expect(problems).toEqual([])
}

async function doTour(page: Page, info: TestInfo, role: string, width: number, steps: readonly Doing[]): Promise<void> {
  for (const [index, step] of steps.entries()) {
    const name = `tour-${role.toLowerCase()}-${width}-${index + 1}`
    await expect(card(page).getByRole('heading')).toHaveText(step.title)
    await expect(card(page)).toContainText(`Step ${index + 1} of ${steps.length}`)
    await expectRingOn(page, step.at(page))
    await expectFits(page)
    await shot(page, info, name)
    await expectAccessible(page, path.join(OUT, 'axe'), name)
    await step.act(page)
    await expect(card(page), 'the step ticks off because the person did it').toContainText('Done')
  }
  await expect(card(page).getByRole('heading')).toHaveText('That’s the tour')
  await expect(card(page)).toContainText(`You did all ${steps.length} steps.`)
  await expect(ring(page)).toHaveCount(0)
  await expectFits(page)
  await shot(page, info, `tour-${role.toLowerCase()}-${width}-end`)
}

for (const { role, person, home, steps } of TOURS) {
  test(`the ${role} does the whole tour by using the app, and it sends and changes nothing`, async ({ page }, info) => {
    const api = await signIn(page, person, { '/home': home })
    await page.goto('/')
    await openTour(page)
    for (const width of WIDTHS) {
      await page.setViewportSize({ width, height: 900 })
      await doTour(page, info, role, width, steps)
      await page.goto('/')
      await card(page).getByRole('button', { name: 'Start again' }).click()
      await expect(card(page)).toContainText(`Step 1 of ${steps.length}`)
    }
    expect(api.writes, 'the tour only reads').toEqual([])
  })
}

test('the tour works by keyboard alone, keeps its place, and gives focus back to Help and tour', async ({ page }) => {
  await signIn(page, CAROL, { '/home': homeOf('alice') })
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.goto('/')
  await helpButton(page).focus()
  await page.keyboard.press('Enter')
  await expect(card(page), 'focus goes to the card, so a screen reader reads it').toBeFocused()
  await expect(ring(page)).toBeVisible()
  expect(await ring(page).evaluate((element) => element.getAnimations().length), 'the ring does not pulse with reduced motion').toBe(0)

  await page.keyboard.press('Tab')
  await expect(card(page).getByRole('button', { name: 'Skip this step' })).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(card(page).getByRole('heading')).toHaveText('See what needs you')
  await page.waitForTimeout(200)
  await expect(card(page).getByRole('button', { name: 'Skip this step' }), 'focus stays on the button as the card changes').toBeFocused()

  await needRow(page, 'Jira isn’t answering').focus()
  await page.keyboard.press('Enter')
  await expect(card(page)).toContainText('Done')
  await expect(card(page).getByRole('heading')).toHaveText('Open a workflow')

  await page.reload()
  await expect(card(page).getByRole('heading'), 'a reload keeps the place').toHaveText('Open a workflow')
  await card(page).getByRole('button', { name: 'Leave the tour' }).focus()
  await page.keyboard.press('Enter')
  await expect(card(page)).toHaveCount(0)
  await expect(ring(page)).toHaveCount(0)
  await expect(helpButton(page)).toBeFocused()

  await openTour(page)
  await expect(card(page).getByRole('heading'), 'Help and tour goes on from there').toHaveText('Open a workflow')
})

test('on day one, with nothing to point at, each step says so and can be skipped, at every width', async ({ page }) => {
  await signIn(page, { ...CAROL, roles: ['operator', 'approver'] }, { '/home': homeOf('day-one'), '/use-cases': { use_cases: [] }, '/watchlist': { watchlist: null }, '/settings/model': NO_MODEL })
  await page.goto('/')
  await openTour(page)
  const skip = card(page).getByRole('button', { name: 'Skip this step' })
  const says = async (title: string, words: string) => {
    await expect(card(page).getByRole('heading')).toHaveText(title)
    await expect(card(page)).toContainText(words)
    await expect(ring(page)).toHaveCount(0)
    for (const width of [360, 700, 1440, 1920]) {
      await page.setViewportSize({ width, height: 800 })
      await page.waitForTimeout(150)
      await expectFits(page)
    }
  }
  await says('Say what you want done', 'The box isn’t here yet, because no AI model is connected.')
  await skip.click()
  await says('See what needs you', 'Nothing needs you right now.')
  await skip.click()
  await says('Read before you approve', 'Nothing waits to go live right now.')
  await skip.click()
  await expect(card(page).getByRole('heading')).toHaveText('Find approval requests')
  await skip.click()
  await rail(page, 'Workflows').click()
  await says('Open a workflow', 'There is no workflow to open yet.')
  await skip.click()
  await says('See what it has done', 'There is no workflow to open yet')
  await skip.click()
  await skip.click()
  await expect(card(page)).toContainText('You did 0 steps and skipped 7.')
  await expect(card(page), 'focus stays on the card when its button goes').toBeFocused()
})

const TEAMS_WORDS = 'Approve and Decline affect real requests. Press Close to continue the tour.'
/** The drawer's note names where live notices go when a channel is connected, so only its promise about Approve and Decline is fixed. */
const DRAWER_WORDS = /Practice copy\..*But Approve and Decline (here )?are real\./

for (const [state, destination] of [
  ['connected', 'Approval requests and alerts about stopped runs go to Operations in Microsoft Teams.'],
  ['not_connected', 'This inbox receives approval requests and alerts about stopped runs.'],
  ['cant_open', 'Approval notices can’t reach Teams. Check Approvals for pending requests.'],
] as const) {
  test(`the Practice Teams step explains where notices go when the approval channel is ${state}`, async ({ page }) => {
    const api = await signIn(page, BOB, {
      '/home': homeOf('bob'),
      '/settings/teams': { rows: [{ kind: 'approvals', state, channel: 'Operations' }] },
    })
    await page.goto('/')
    await openTour(page)
    const skip = card(page).getByRole('button', { name: 'Skip this step' })
    await skip.click()
    await expect(card(page).getByRole('heading')).toHaveText('Read before you approve')
    await skip.click()
    await expect(card(page)).toContainText('Press Practice Teams.')
    await expect(card(page)).toContainText(destination)
    await expect(card(page)).toContainText(TEAMS_WORDS)
    await expectFits(page)
    expect(api.writes).toEqual([])
  })
}

test('what the steps say about Enter, Teams and Act as is what the app does', async ({ page }) => {
  const api = await signIn(page, { ...CAROL, roles: ['operator', 'approver', 'admin'], can_act_as: true }, { '/home': homeOf('bob') })
  await page.goto('/')
  await openTour(page)
  const heading = card(page).getByRole('heading')

  await expect(card(page)).toContainText('What you type is sent only when you press Enter or Send. You don’t need to send it.')
  await page.locator('#planner-box').fill('Tell me when langchain-ai/langgraph has a new release')
  await expect(heading, 'typing is enough to finish the step').toHaveText('See what needs you')
  expect(api.writes, 'typing sends nothing').toEqual([])
  await page.locator('#planner-box').press('Enter')
  await expect.poll(() => api.writes, { message: 'Enter sends, as the step says' }).not.toEqual([])

  const skip = card(page).getByRole('button', { name: 'Skip this step' })
  await page.goto('/')
  await skip.click()
  await expect(heading).toHaveText('Read before you approve')
  await skip.click()
  await expect(heading).toHaveText('Find approval requests')
  await expect(card(page)).toContainText('Press Practice Teams.')
  await expect(card(page)).toContainText(TEAMS_WORDS)
  // The mock has no Teams settings here. Keep the warning without guessing a destination.
  await expect(card(page)).not.toContainText(/This inbox receives|go to .* in Microsoft Teams/)
  await page.getByRole('button', { name: /^Practice Teams/ }).click()
  const drawer = page.getByRole('dialog')
  await expect(drawer, 'the drawer makes the same promise').toContainText(DRAWER_WORDS)
  const before = api.writes.length
  await drawer.getByRole('button', { name: 'Decline', exact: true }).click()
  await expect.poll(() => api.writes.slice(before), { message: 'Decline there decides the real request' }).toEqual(['POST /api/v1/approvals/apr_01JB8/decisions'])
  await drawer.getByRole('button', { name: 'Close' }).click()

  while ((await heading.textContent()) !== 'Find Act as') await skip.click()
  await expect(card(page)).toContainText('What you do then is recorded as them. The activity log and the settings history name you too.')
})

/** Every different thing the card's live region has held, with the page it was held on, as a screen reader would meet them. */
async function recordSaid(page: Page): Promise<() => Promise<readonly string[]>> {
  await page.addInitScript(() => {
    const said: string[] = []
    Object.assign(window, { tourSaid: said })
    new MutationObserver(() => {
      const region = document.querySelector('[data-tour-card] [aria-live]')
      const now = region ? `${window.location.pathname} ${region.textContent}` : null
      if (now !== null && now !== said.at(-1)) said.push(now)
    }).observe(document, { subtree: true, childList: true, characterData: true, attributes: true })
  })
  return () => page.evaluate(() => (window as unknown as { tourSaid: string[] }).tourSaid)
}

test('the card says nothing about a thing until it knows whether the thing is there', async ({ page }) => {
  await signIn(page, { ...CAROL, roles: ['operator', 'approver'] }, { '/home': homeOf('day-one') })
  const allSaid = await recordSaid(page)
  await page.goto('/')
  await openTour(page)
  const heading = card(page).getByRole('heading')
  const skip = card(page).getByRole('button', { name: 'Skip this step' })
  await expect(card(page)).toContainText('Type a task in this box')
  await rail(page, 'Workflows').click()
  await expect(card(page)).toContainText('Press Home in the menu.')
  await rail(page, 'Home').click()
  await expect(card(page)).toContainText('Type a task in this box')
  await skip.click()
  await expect(card(page)).toContainText('Nothing needs you right now.')
  await skip.click()
  await expect(card(page)).toContainText('Nothing waits to go live right now.')
  await skip.click()
  await expect(heading).toHaveText('Find approval requests')

  const said = await allSaid()
  expect(said.some((words) => words.includes('Nothing needs you right now.')), 'the record sees what the card says').toBe(true)
  expect(said.filter((words) => words.includes('Open one.')), 'nothing to open on this Home').toEqual([])
  expect(said.filter((words) => words.includes('Press Details')), 'no approval is open').toEqual([])
  expect(said.filter((words) => words.startsWith('/workflows') && words.includes('Type a task')), 'the box is on another page').toEqual([])
})

test('two tabs keep one tour, and neither takes back a step the other did', async ({ page, context }) => {
  const second = await context.newPage()
  for (const tab of [page, second]) await signIn(tab, CAROL, { '/home': homeOf('alice') })
  await page.goto('/')
  await openTour(page)
  await second.goto('/')
  const [here, there] = [card(page).getByRole('heading'), card(second).getByRole('heading')]
  await expect(there).toHaveText('Say what you want done')

  await page.locator('#planner-box').fill('Tell me when langchain-ai/langgraph has a new release')
  await expect(here).toHaveText('See what needs you')
  await card(page).getByRole('button', { name: 'Skip this step' }).click()
  await expect(here).toHaveText('Open a workflow')
  await expect(there, 'the other tab follows without a reload').toHaveText('Open a workflow')

  await card(second).getByRole('button', { name: 'Skip this step' }).click()
  await expect(there).toHaveText('See what it has done')
  await expect(here).toHaveText('See what it has done')
  await page.reload()
  await expect(here, 'what the first tab did is still kept').toHaveText('See what it has done')
  await expect(card(page).locator('[data-mark="done"]')).toHaveCount(1)
  await expect(card(page).locator('[data-mark="skipped"]')).toHaveCount(2)

  await card(second).getByRole('button', { name: 'Leave the tour' }).click()
  await expect(card(page)).toHaveCount(0)
})

/** 640 by 360 is a 1280 by 720 window at 200% zoom. The three narrow sizes have the rail as a drawer, which the tour opens for its steps. */
const SIZES = [
  { width: 1440, height: 900 },
  { width: 700, height: 900 },
  { width: 360, height: 640 },
  { width: 640, height: 360 },
] as const

/** Scrolls the page from top to bottom and looks, at each stop, at every button with one of these names and every open menu. */
async function expectNeverCovers(page: Page, names: readonly string[], when: string): Promise<void> {
  const { covers, met } = await page.evaluate(async (wanted) => {
    const covers: string[] = []
    const met = new Set<string>()
    const drawnAgain = async () => {
      for (let frames = 0; frames < 4; frames += 1) await new Promise((done) => requestAnimationFrame(done))
    }
    const end = () => document.documentElement.scrollHeight - window.innerHeight
    for (let y = 0; y < end() + 40; y += 40) {
      window.scrollTo({ top: y, behavior: 'instant' })
      await drawnAgain()
      const card = document.querySelector('[data-tour-card]')
      const says = card?.getBoundingClientRect()
      const shown = card && getComputedStyle(card).opacity !== '0'
      for (const thing of document.querySelectorAll('button, [role="menu"]')) {
        const name = thing.getAttribute('role') === 'menu' ? 'the menu' : (thing.textContent ?? '').trim()
        const at = thing.getBoundingClientRect()
        if ((name !== 'the menu' && !wanted.includes(name)) || at.width === 0 || at.bottom <= 0 || at.top >= window.innerHeight) continue
        met.add(name)
        if (says && shown && at.left < says.right && at.right > says.left && at.top < says.bottom && at.bottom > says.top) covers.push(`${name}, scrolled ${y}`)
      }
    }
    return { covers, met: [...met] }
  }, names)
  expect(covers, `${when}: what the card covers`).toEqual([])
  expect(met.sort(), `${when}: what was looked at`).toEqual([...names].sort())
}

for (const size of SIZES) {
  test(`the card never covers Approve, Decline, a confirm button or an open menu, at ${size.width} by ${size.height}`, async ({ page }) => {
    const api = await signIn(page, { ...BOB, roles: ['approver', 'admin'], can_act_as: true }, { '/home': homeOf('bob'), '/settings/approval': { choice: 'always_ask', last_change: null, you_can_change: true, waiting: null } })
    await page.setViewportSize(size)
    await page.goto('/')
    await openTour(page)
    const heading = card(page).getByRole('heading')
    await (await personMenu(page)).click()
    await expect(page.getByRole('menuitem', { name: /^Carol/ })).toBeVisible()
    await expectNeverCovers(page, ['the menu'], 'the person menu')
    // Escape shuts the menu where, in a drawer, it lies over the person's button.
    await page.keyboard.press('Escape')
    await expect(page.getByRole('menu')).toHaveCount(0)
    await closeMenu(page)

    await needRow(page, 'needs your approval to go live').click()
    await expect(heading).toHaveText('Read before you approve')
    await expect(page.getByRole('button', { name: 'Approve and deploy' })).toBeVisible()
    await expectNeverCovers(page, ['Approve and deploy', 'Decline'], 'a deploy approval')
    await page.getByRole('button', { name: 'Decline', exact: true }).click()
    await page.getByRole('button', { name: 'Not needed', exact: true }).click()
    await expectNeverCovers(page, ['Decline', 'Cancel'], 'declining a deploy')

    await page.goto('/approvals/apr_01JB8')
    await expect(page.getByRole('button', { name: 'Approve', exact: true })).toBeVisible()
    await expectNeverCovers(page, ['Approve', 'Decline'], 'a run’s approval')

    // The tour holds the drawer open while a step points into it, and in a narrow window that covers the page. Go on to the Settings steps.
    await page.evaluate(() => {
      const skipped = Object.fromEntries(['needs-you', 'read-approval', 'teams', 'open-workflow', 'history', 'settings'].map((id) => [id, 'skipped']))
      window.localStorage.setItem('portal.tour.bob', JSON.stringify({ open: true, passed: skipped }))
    })
    await page.goto('/settings?tab=approval')
    await page.getByText('Ask by risk', { exact: true }).click()
    const confirm = page.getByRole('group', { name: /Ask by risk/ }).getByRole('button').last()
    await expect(confirm).toBeVisible()
    await expectNeverCovers(page, ['Cancel', (await confirm.textContent())!.trim()], 'a confirm button in Settings')
    expect(api.writes).toEqual([])
  })
}

test('at 200% zoom Help and tour can be reached at the foot of the menu drawer, under its longest list', async ({ page }) => {
  await signIn(page, { ...BOB, roles: ['operator', 'approver', 'admin'], can_act_as: true }, { '/home': homeOf('bob') })
  await page.setViewportSize({ width: 640, height: 360 })
  await page.goto('/')
  await openTour(page)
  await expectFits(page)
})

test('where the card can’t fit it folds to one line, and opens and folds again by mouse and keyboard', async ({ page }) => {
  await signIn(page, BOB, { '/home': homeOf('bob') })
  await page.setViewportSize({ width: 360, height: 400 })
  await page.goto('/')
  await openTour(page)
  await needRow(page, 'needs your approval to go live').click()
  await expect(card(page).getByRole('heading')).toHaveText('Read before you approve')
  await page.getByRole('button', { name: 'Approve and deploy' }).evaluate((button) => button.scrollIntoView({ block: 'center', behavior: 'instant' }))

  const more = card(page).getByRole('button', { name: 'Show more' })
  const skip = card(page).getByRole('button', { name: 'Skip this step' })
  await expect(more).toBeVisible()
  await expect(skip).toBeHidden()
  expect((await card(page).boundingBox())!.height, 'one line').toBeLessThan(64)
  await expectFits(page)
  await expectAccessible(page, path.join(OUT, 'axe'), 'tour-folded')

  await more.click()
  await expect(skip).toBeVisible()
  await expect(more).toBeHidden()
  await page.getByRole('heading', { level: 1 }).dispatchEvent('pointerdown', { bubbles: true })
  await expect(more, 'a press on the page folds it').toBeVisible()

  await more.focus()
  await page.keyboard.press('Enter')
  await expect(skip).toBeVisible()
  await expect(card(page), 'focus stays on the card').toBeFocused()
  await card(page).getByRole('button', { name: 'Show less' }).focus()
  await page.keyboard.press('Enter')
  await expect(more).toBeVisible()
  await expect(card(page)).toBeFocused()
})

test('the tour’s code is loaded only once somebody starts it or has one going', async ({ page }) => {
  await signIn(page, CAROL, { '/home': homeOf('alice') })
  const asked: string[] = []
  page.on('request', (request) => {
    const { pathname } = new URL(request.url())
    if (/\/Tour-[^/]*\.js$/.test(pathname)) asked.push(pathname)
  })
  await page.goto('/')
  await expect(page.locator('#planner-box')).toBeVisible()
  await page.waitForLoadState('networkidle')
  expect(asked, 'a person with no tour going never loads it').toEqual([])
  await openTour(page)
  expect(asked).not.toEqual([])
  asked.length = 0
  await page.reload()
  await expect(card(page), 'a tour that is going comes back').toBeVisible()
  expect(asked).not.toEqual([])
})

test('Help and tour says so when its code can’t be loaded', async ({ page }) => {
  await signIn(page, CAROL, { '/home': homeOf('alice') })
  await page.route(/\/Tour-[^/]*\.js$/, (route) => route.abort())
  await page.goto('/')
  await pressHelp(page)
  await expect(page.getByRole('status').filter({ hasText: 'Help and tour didn’t load. Reload the page, then try again.' })).toBeAttached()
  await expect(card(page)).toHaveCount(0)
  await expect(helpButton(page), 'focus is not lost').toBeFocused()
})

test('the Teams drawer itself says that its Approve and Decline are real, with no tour going', async ({ page }) => {
  await signIn(page, BOB, { '/home': homeOf('bob') })
  for (const size of [{ width: 720, height: 450 }, { width: 512, height: 384 }]) {
    await page.setViewportSize(size)
    await page.goto('/')
    await (await personMenu(page)).waitFor()
    await page.getByRole('button', { name: /^Practice Teams/ }).click()
    await expect(page.getByRole('dialog').getByText(DRAWER_WORDS)).toBeInViewport({ ratio: 1 })
  }
})

test('Escape leaves the tour, after whatever lies above the page has taken its own', async ({ page }) => {
  await signIn(page, CAROL, { '/home': homeOf('alice') })
  await page.goto('/')
  await openTour(page)

  await (await personMenu(page)).click()
  await expect(page.getByRole('menu')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('menu')).toHaveCount(0)
  await expect(card(page), 'the menu took that Escape').toBeVisible()

  await page.getByRole('button', { name: /^Practice Teams/ }).click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toBeHidden()
  await expect(card(page), 'the drawer took that one').toBeVisible()

  await page.locator('#planner-box').focus()
  await page.keyboard.press('Escape')
  await expect(card(page)).toHaveCount(0)
  await expect(page.locator('#planner-box'), 'focus stays where the person was').toBeFocused()

  await openTour(page)
  await page.keyboard.press('Escape')
  await expect(card(page)).toHaveCount(0)
  await expect(helpButton(page), 'focus was on the card, so it goes back to Help and tour').toBeFocused()
})

test('the ring is not drawn across an open menu, and comes back when the menu closes', async ({ page }) => {
  await signIn(page, { ...BOB, roles: ['operator', 'approver', 'admin'], can_act_as: true }, { '/home': homeOf('bob') })
  await page.setViewportSize({ width: 640, height: 360 })
  await page.goto('/')
  await openTour(page)
  await expect(ring(page)).toBeVisible()
  await (await personMenu(page)).click()
  await expect(page.getByRole('menu')).toBeVisible()
  // The ring goes where the open menu lies over its thing. Where the menu leaves the thing clear, as the menu drawer can, the ring may stay.
  const across = () =>
    page.evaluate(() => {
      const drawn = document.querySelector('[data-tour-ring]')?.getBoundingClientRect()
      const menu = document.querySelector('[role="menu"]')?.getBoundingClientRect()
      if (!drawn || !menu) return false
      return !(drawn.right <= menu.left || drawn.left >= menu.right || drawn.bottom <= menu.top || drawn.top >= menu.bottom)
    })
  await expect.poll(across, { message: 'no ring is drawn across the open menu' }).toBe(false)
  await page.keyboard.press('Escape')
  await expect(ring(page)).toBeVisible()
})

test('the ring comes back when opening a menu has scrolled the page away from its thing', async ({ page }) => {
  await signIn(page, BOB, { '/home': homeOf('bob') })
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.setViewportSize({ width: 512, height: 384 })
  await page.goto('/')
  await openTour(page)
  await expect(ring(page)).toBeInViewport()
  const top = async () => (await ring(page).boundingBox())?.y ?? 0
  const brought = await top()
  await (await personMenu(page)).click()
  await expect(page.getByRole('menu')).toBeVisible()
  // The ring goes along with the page, or, where the open menu now lies over Needs you, it is not drawn across the menu (the test
  // above). Which one depends on how tall the menu drawer is in this window. A ring that is gone while its thing is clear fails.
  const along = async (): Promise<boolean> => {
    // A ring that steps aside is taken off the page, so it is measured without waiting for it to come back.
    const drawn = await ring(page).boundingBox({ timeout: 250 }).catch(() => null)
    if (drawn) return drawn.y > brought
    const [thing, menu] = await Promise.all([needsYou(page).boundingBox(), page.getByRole('menu').boundingBox()])
    if (!thing || !menu) return false
    return !(thing.x + thing.width <= menu.x || thing.x >= menu.x + menu.width || thing.y + thing.height <= menu.y || thing.y >= menu.y + menu.height)
  }
  await expect.poll(along, 'the menu scrolled the page, and the ring went along, or stepped aside for the menu').toBe(true)
  await page.keyboard.press('Escape')
  await expect(page.getByRole('menu')).toHaveCount(0)
  await expect(ring(page)).toBeInViewport()
})

test('an Admin’s person menu opens on its first entry, however late the People list comes', async ({ page }) => {
  await signIn(page, ERIN, { '/home': homeOf('bob') })
  await page.route('**/api/v1/people', async (route) => {
    await new Promise((done) => setTimeout(done, 700))
    await route.fallback()
  })
  await page.setViewportSize({ width: 640, height: 360 })
  await page.goto('/')
  await (await personMenu(page)).click()
  await expect(page.getByRole('menu')).toBeFocused()
  await expect(page.getByRole('menuitem', { name: /^Alice/ })).toBeFocused()
  await expect(page.getByRole('menuitem').first()).toBeFocused()
})

test('in a narrow window the tour opens the menu drawer for a step that points into it, and shuts it when the step or the tour ends', async ({ page }, info) => {
  await signIn(page, CAROL, { '/home': homeOf('alice') })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/')
  await openTour(page)
  const drawer = page.getByRole('dialog', { name: /menu$/ })
  const skip = card(page).getByRole('button', { name: 'Skip this step' })
  await expect(card(page).getByRole('heading')).toHaveText('Say what you want done')
  await expect(drawer, 'a step that points at the page leaves the drawer shut').toBeHidden()

  await skip.click()
  await skip.click()
  await expect(card(page).getByRole('heading')).toHaveText('Open a workflow')
  await expect(drawer, 'the step points at Workflows, which sits in the drawer').toBeVisible()
  await expectRingOn(page, rail(page, 'Workflows'))
  await shot(page, info, 'tour-drawer-390')
  await expect(page.getByRole('navigation', { name: 'Browse' }).getByRole('link', { name: 'Release check' }), 'Recent workflows show in the drawer').toBeVisible()

  await rail(page, 'Workflows').click()
  await expect(page).toHaveURL(/\/workflows$/)
  await expect(drawer, 'pressing the item is the step, and the drawer closes after the page opens').toBeHidden()

  await page.goto('/')
  await expect(card(page).getByRole('heading')).toHaveText('Open a workflow')
  await expect(drawer).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(card(page), 'Escape leaves the tour').toHaveCount(0)
  await expect(drawer, 'and shuts the drawer the tour opened').toBeHidden()
  await expect(page.getByRole('button', { name: 'Open the menu' }), 'focus is not lost with it').toBeFocused()

  await page.getByRole('button', { name: 'Open the menu' }).click()
  await expect(drawer, 'the person can still open it by hand').toBeVisible()
  await page.keyboard.press('Escape')
  await expect(drawer).toBeHidden()
})
