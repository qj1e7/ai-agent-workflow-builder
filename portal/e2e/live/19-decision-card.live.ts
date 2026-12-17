import { mkdir } from 'node:fs/promises'
import path from 'node:path'
import type { Page } from '@playwright/test'
import { expectAccessible } from '../support/axe'
import { expect, test } from '../support/test'
import { cardOf, KINDS, mockPlatform, pathOf, said, STATES, type Card, type Kind, type State } from './support/decisionCards'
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
  await expect(theCard(page).locator('img, a, strong, em')).toHaveCount(0)
  await expect(page.locator('[data-in-full] dd'), 'two texts that start alike each show their own end').toHaveText([reads, deletes])
  await shot(page, 'draft.in-full.1440')
})
