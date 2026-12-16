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
  at: (page) => page.locator('summary', { hasText: /^History/ }),
  act: (page) => page.locator('summary', { hasText: /^History/ }).click(),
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
          await personMenuButton(page).click()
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
        title: 'Look at Teams',
        at: (page) => page.getByRole('button', { name: /^Teams/ }),
        act: async (page) => {
          await page.getByRole('button', { name: /^Teams/ }).click()
          await expect(page.getByRole('dialog')).toBeVisible()
          await page.waitForTimeout(1500)
          await expect(card(page).getByRole('heading'), 'the tick waits behind the drawer until it is closed').toHaveText('Look at Teams')
          await page.getByRole('dialog').getByRole('button', { name: 'Close' }).click()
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
      { title: 'Find Act as', at: personMenuButton, act: (page) => personMenuButton(page).click() },
    ],
  },
]

async function signIn(page: Page, person: Person, answers: Readonly<Record<string, unknown>>) {
  await page.addInitScript((id) => window.localStorage.setItem('portal.dev-user', id), person.id)
  return mockApi(page, { '/me': { on_list: true, n8n_access: false, time_zone: 'Asia/Singapore', approval_off: null, real_person: null, can_act_as: false, ...person }, ...answers })
}

async function openTour(page: Page): Promise<void> {
  await personMenuButton(page).click()
  await page.getByRole('menuitem', { name: 'Help and tour' }).click()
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

test('the tour works by keyboard alone, keeps its place, and gives focus back to the person menu', async ({ page }) => {
  await signIn(page, CAROL, { '/home': homeOf('alice') })
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.goto('/')
  await personMenuButton(page).focus()
  await page.keyboard.press('Enter')
  await page.getByRole('menuitem', { name: 'Help and tour' }).focus()
  await page.keyboard.press('Enter')
  await expect(card(page), 'focus goes to the card, so a screen reader reads it').toBeFocused()
  await expect(ring(page)).toBeVisible()
  expect(await ring(page).evaluate((element) => element.getAnimations().length), 'the ring does not pulse with reduced motion').toBe(0)

  await page.keyboard.press('Tab')
  await expect(card(page).getByRole('button', { name: 'Skip this step' })).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(card(page).getByRole('heading')).toHaveText('See what needs you')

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
  await expect(personMenuButton(page)).toBeFocused()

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
  await expect(card(page).getByRole('heading')).toHaveText('Look at Teams')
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
