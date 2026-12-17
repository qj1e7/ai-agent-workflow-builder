import { mkdir } from 'node:fs/promises'
import path from 'node:path'
import type { Page } from '@playwright/test'
import { expectAccessible } from '../support/axe'
import { expect, test } from '../support/test'
import { cardOf, KINDS, mockPlatform, pathOf, said, sinceApproved, STATES, type Card, type Kind, type State } from './support/decisionCards'
import { OUT } from './support/ui'

/**
 * The decision card in the app (ADR 0075, build step 2), in each state of the ADR's table and for each kind of request, from the
 * stories platform-api wrote. No stack answers here: support/decisionCards.ts does, so the spec also runs against `vite preview`.
 */

const WIDTHS = [1440, 1024] as const

const theCard = (page: Page) => page.getByRole('main').locator('[data-decision-card]')

async function opened(page: Page, kind: Kind): Promise<void> {
  await page.goto(pathOf(kind))
  await expect(theCard(page)).toBeVisible()
}

/** Every line of the card in its order, once each, read from what the page draws. */
async function expectWholeCard(page: Page, card: Card): Promise<void> {
  const shown = theCard(page)
  await expect(shown.getByRole('heading')).toHaveText(said(card.title))
  await expect(shown.locator('[data-card-tag]')).toHaveText(card.tag)
  await expect(shown.locator('dl > div > dt')).toHaveText(card.rows.map((row) => row.label))
  await expect(shown.locator('dl > div > dd > p')).toHaveText(card.rows.flatMap((row) => row.lines.map(said)))
  if (card.ai_summary) await expect(shown.locator('[data-ai-summary]')).toHaveText(card.ai_summary.label + card.ai_summary.text)
  else await expect(shown.locator('[data-ai-summary]')).toHaveCount(0)
  if (card.stands.length > 0) await expect(shown.locator('[data-stands]')).toHaveText(said(card.stands))
  else await expect(shown.locator('[data-stands]')).toHaveCount(0)
}

/** The whole page, since what a long request says goes past the window. */
async function shot(page: Page, name: string): Promise<void> {
  const dir = path.join(OUT, 'shots', 'decision-card')
  await mkdir(dir, { recursive: true })
  await page.screenshot({ path: path.join(dir, `${name}.png`), caret: 'hide', animations: 'disabled', fullPage: true })
}

const approveButton = (page: Page) => theCard(page).getByRole('button', { name: /^Approve/ })
const declineButton = (page: Page) => theCard(page).getByRole('button', { name: 'Decline', exact: true })

const NAMES: Readonly<Record<State, string>> = {
  waiting: 'Waiting',
  'one-of-two': 'One of two approved',
  approved: 'Approved',
  declined: 'Declined',
  expired: 'Expired',
  ended: 'Ended another way',
  invalid: 'Can’t be approved',
}

for (const state of STATES) {
  test(`DECISION-CARD: ${NAMES[state]}, on the deploy approval page and the run page`, async ({ page }) => {
    for (const kind of KINDS) {
      const card = cardOf(kind, state)
      await page.unrouteAll({ behavior: 'ignoreErrors' })
      await mockPlatform(page, kind, { card, state })
      for (const width of WIDTHS) {
        await page.setViewportSize({ width, height: 900 })
        await opened(page, kind)
        await expectWholeCard(page, card)
        const mayDecide = state === 'waiting' || state === 'one-of-two'
        await expect(approveButton(page), `${kind}: Approve shows only while an Approver may decide`).toHaveCount(mayDecide ? 1 : 0)
        await expect(declineButton(page)).toHaveCount(mayDecide ? 1 : 0)
        expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), `${kind} at ${width} never scrolls sideways`).toBe(0)
        await shot(page, `${kind}.${state}.${width}`)
      }
      await expectAccessible(page, path.join(OUT, 'axe'), `decision-card-${kind}-${state}`)
    }
  })
}

for (const kind of ['draft', 'run'] as const) {
  test(`DECISION-CARD: Already answered, a late press on the ${kind === 'run' ? 'run page' : 'deploy approval page'}`, async ({ page }) => {
    const decided = cardOf(kind, 'approved')
    const platform = await mockPlatform(page, kind, { card: cardOf(kind, 'waiting'), state: 'waiting' })
    await opened(page, kind)
    platform.tell({ card: decided, state: 'approved' })
    platform.answer(403, { refusal: 'not_open', message: 'It’s not waiting for approval any more.' })
    await approveButton(page).click()

    await expect(theCard(page).getByRole('alert')).toHaveText(said(decided.late_press ?? []))
    await expectWholeCard(page, decided)
    await expect(approveButton(page), 'the buttons are gone').toHaveCount(0)
    expect(platform.sent).toHaveLength(1)
    await expectAccessible(page, path.join(OUT, 'axe'), `decision-card-${kind}-late-press`)
    await shot(page, `${kind}.late-press.1440`)
  })

  test(`DECISION-CARD: the Approver’s own press on the ${kind === 'run' ? 'run page' : 'deploy approval page'} turns the card`, async ({ page }) => {
    const platform = await mockPlatform(page, kind, { card: cardOf(kind, 'waiting'), state: 'waiting' })
    await opened(page, kind)
    platform.tell({ card: cardOf(kind, 'approved'), state: 'approved' })
    await approveButton(page).click()
    await expectWholeCard(page, cardOf(kind, 'approved'))
    await expect(theCard(page).getByRole('alert')).toHaveCount(0)
    if (kind === 'draft') await expect(theCard(page).locator('[data-stands]'), 'focus goes to what came of the press, since the button is gone').toBeFocused()
  })
}

test('DECISION-CARD: someone who can’t decide reads the same card, with why in place of the buttons', async ({ page }) => {
  const card = cardOf('draft', 'waiting')
  await mockPlatform(page, 'draft', { card, state: 'waiting' }, (view) => ({ ...view, you_can_decide: false, why_not: 'You can’t approve it. You asked for it.' }), 'carol')
  await opened(page, 'draft')
  await expectWholeCard(page, card)
  await expect(theCard(page)).toContainText('You can’t approve it. You asked for it.')
  await expect(approveButton(page)).toHaveCount(0)
  await expect(declineButton(page)).toHaveCount(0)
})

for (const verdict of ['approve', 'decline'] as const) {
  test(`DECISION-CARD: ${verdict} sends the digest of the card on the screen, also once the platform holds a newer one`, async ({ page }) => {
    const digestOf = (which: string) => `sha256:${which.repeat(64)}`
    let held = digestOf('a')
    const platform = await mockPlatform(page, 'draft', { card: cardOf('draft', 'waiting'), state: 'waiting' }, (view) => ({ ...view, digest: held }))
    await opened(page, 'draft')
    held = digestOf('b')
    if (verdict === 'approve') await approveButton(page).click()
    else {
      await declineButton(page).click()
      await theCard(page).getByRole('list', { name: 'Reasons' }).getByRole('button').first().click()
      await declineButton(page).click()
    }
    await expect.poll(() => platform.sent.map(({ verdict: sent, digest }) => [sent, digest])).toEqual([[verdict, digestOf('a')]])
  })
}

/** A change as platform-api writes its card: the long name is cut alone, and each address keeps its real host. */
const REAL_HOST = `api.github.com.${'safe-looking-prefix.'.repeat(11)}attacker.example`
const NAME = 'Read every release of every project the team follows '.repeat(8).trim()
const MOVED = `the address changed from https://api.github.com to https://${REAL_HOST}`
const WHOLE = `Changed “${NAME}”: ${MOVED}, method changed, headerParameters changed, queryParameters changed.`
const LONG_CHANGE = { text: `${WHOLE.slice(0, 299).trimEnd()}… ${MOVED.slice(MOVED.indexOf('https'))}, method changed, headerParameters changed, queryParameters changed.`, ours: false, full: WHOLE }

test('DECISION-CARD: a change the card cut says so above the buttons, and its link leads to the whole of it', async ({ page }) => {
  const base = cardOf('change', 'waiting')
  const card: Card = { ...base, rows: base.rows.map((row) => (row.about === 'changed' ? { ...row, lines: [[LONG_CHANGE]] } : row)) }
  await mockPlatform(page, 'change', { card, state: 'waiting' })
  for (const width of WIDTHS) {
    await page.setViewportSize({ width, height: 900 })
    await opened(page, 'change')
    await expectWholeCard(page, card)
    const note = theCard(page).locator('[data-more-to-read]')
    await expect(note).toHaveText('Part of this is cut short. Read it whole below')
    const [above, button] = [await note.boundingBox(), await approveButton(page).boundingBox()]
    expect((above?.y ?? 0) + (above?.height ?? 0), 'the line sits above Approve').toBeLessThanOrEqual(button?.y ?? 0)
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), `nothing scrolls sideways at ${width}`).toBe(0)
    await shot(page, `change.cut.${width}`)
    await note.getByRole('link').press('Enter')
    await expect(page.getByRole('heading', { name: 'In full' })).toBeFocused()
    await expect(page.locator('[data-in-full] dd')).toHaveText(WHOLE)
    await expect(page.locator('[data-in-full] dd')).toBeInViewport()
  }
  await expectAccessible(page, path.join(OUT, 'axe'), 'decision-card-change-cut')
})

test('DECISION-CARD: a change after an approval names what moved since, and says which risks are new', async ({ page }) => {
  const whole = sinceApproved()
  const { card } = whole
  await mockPlatform(page, 'change', { card, state: 'one-of-two' }, (view) => ({ ...view, ...whole, approval: view.approval }))
  for (const width of [700, ...WIDTHS]) {
    await page.setViewportSize({ width, height: 900 })
    await opened(page, 'change')
    await expectWholeCard(page, card)
    await expect(theCard(page)).toContainText('2 differences from version 6 are on the page.')
    await expect(page.getByText('What differs from version 6')).toBeVisible()
    await expect(page.getByText('Version 6 keeps running until an Approver says yes.')).toBeVisible()
    await expect(theCard(page)).toContainText('GitLab: was https://git.old.example as gitlab-admin')
    await expect(theCard(page)).toContainText('It was in version 4 too, but GitLab’s address and a step before it changed.')
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), `nothing scrolls sideways at ${width}`).toBe(0)
    await shot(page, `change.since-approved.${width}`)
  }
  await approveButton(page).focus()
  await expect(approveButton(page)).toBeFocused()
  await expectAccessible(page, path.join(OUT, 'axe'), 'decision-card-since-approved')
})

test('DECISION-CARD: a run that read more than its card lists says so above the buttons, and one that shows it all says nothing', async ({ page }) => {
  const card = cardOf('run', 'one-of-two')
  await mockPlatform(page, 'run', { card, state: 'one-of-two' })
  for (const width of WIDTHS) {
    await page.setViewportSize({ width, height: 900 })
    await opened(page, 'run')
    const note = theCard(page).locator('[data-more-to-read]')
    await expect(note).toHaveText('The card shows only part of what the run read. Read each item in full below')
    await shot(page, `run.more-items.${width}`)
    await note.getByRole('link').click()
    await expect(page.getByRole('heading', { name: 'What the run read' })).toBeFocused()
  }
  await page.unrouteAll({ behavior: 'ignoreErrors' })
  await mockPlatform(page, 'run', { card: cardOf('run', 'waiting'), state: 'waiting' })
  await opened(page, 'run')
  await expect(approveButton(page)).toBeVisible()
  await expect(theCard(page).locator('[data-more-to-read]')).toHaveCount(0)
})

test('DECISION-CARD: text we didn’t write stays text, and one the card cut is whole below it', async ({ page }) => {
  const odd = '<img src=x onerror="document.title=\'owned\'"> **bold** [a link](https://evil.example)'
  const same = `${odd} ${'and one more reason to read all of it, '.repeat(12)}`
  const [reads, deletes] = [`${same}and it only reads.`, `${same}and it deletes every account.`]
  const cut = (full: string) => ({ text: `${full.slice(0, 299).trimEnd()}…`, ours: false, full })
  const base = cardOf('draft', 'waiting')
  const card: Card = { ...base, rows: base.rows.map((row) => (row.about === 'changed' ? { ...row, lines: [[{ text: odd, ours: false }], [cut(reads)], [cut(deletes)]] } : row)) }
  await mockPlatform(page, 'draft', { card, state: 'waiting' })
  await opened(page, 'draft')
  await expectWholeCard(page, card)
  await expect(theCard(page).locator('dl').locator('img, a, strong, em')).toHaveCount(0)
  await expect(page.locator('[data-in-full] dd'), 'two texts that start alike each show their own end').toHaveText([reads, deletes])
  await shot(page, 'draft.in-full.1440')
})

test('DECISION-CARD: what differs from the version in use is one press away by keyboard, with a way to the earlier approval', async ({ page }) => {
  const EARLIER = 'apr_01JFIRSTYES'
  const compared = {
    in_use: 6,
    changes: [`Changed “${NAME}”: ${MOVED}.`, 'Added “Post in Slack”.'],
    last_approved: 'The last version an Approver approved is version 4. Bob and Dan approved it on 3 Nov 2026.',
    last_approval_id: EARLIER,
  }
  const card = cardOf('change', 'waiting')
  await mockPlatform(page, 'change', { card, state: 'waiting' }, (view) => ({ ...view, compared }))
  for (const width of [700, ...WIDTHS]) {
    await page.setViewportSize({ width, height: 900 })
    await opened(page, 'change')
    await expectWholeCard(page, card)
    const part = page.locator('[data-compared]')
    const list = part.getByRole('list', { name: 'What differs from version 6' })
    await expect(list, 'folded until asked for').toBeHidden()
    await part.locator('summary').press('Enter')
    await expect(list.getByRole('listitem')).toHaveText(compared.changes)
    await expect(list, 'each line has its bullet').toHaveCSS('list-style-type', 'disc')
    await expect(part).toContainText('Version 6 was in use when this was sent.')
    await expect(part).toContainText(compared.last_approved)
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), `nothing scrolls sideways at ${width}`).toBe(0)
    await shot(page, `change.compared.${width}`)
  }
  await expectAccessible(page, path.join(OUT, 'axe'), 'decision-card-change-compared')
  await page.keyboard.press('Tab')
  await expect(page.getByRole('link', { name: 'Open that approval' })).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(new RegExp(`/deploy-approvals/${EARLIER}$`))
})

test('DECISION-CARD: a request from before the platform kept the last approved version draws without that part', async ({ page }) => {
  await mockPlatform(page, 'change', { card: cardOf('change', 'waiting'), state: 'waiting' }, (view) => ({ ...view, compared: null }))
  await opened(page, 'change')
  await expect(approveButton(page)).toBeVisible()
  await expect(page.locator('[data-compared]')).toHaveCount(0)
})
