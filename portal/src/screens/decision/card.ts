import { ApiError } from '../../api/client'
import type { DecisionCard, DecisionLine } from '../../api/types'

export const lineText = (line: DecisionLine): string => line.map((piece) => piece.text).join('')

/**
 * What to say to someone who pressed a button after the request stopped waiting, in the card's own words. Null for a press the
 * platform took or may have taken, since only a refusal shows that it changed nothing, and while the request still waits.
 */
export function pressedLate(card: DecisionCard, error: unknown): DecisionLine | null {
  return error instanceof ApiError && (error.status === 403 || error.status === 409) ? card.late_press : null
}

/** The platform cuts a text it didn't write at 300 characters, and ends it in three dots (`theirs` in decision_card.py). */
const CUT_FROM = 299
/** Enough of a text's start to find it after the platform's own words, such as "a change to". */
const OPENING = 40
const UNSEEN = /[\p{C}\p{Default_Ignorable_Code_Point}\u2800]+/gu

/** A text as the card draws it, before any cut: one line, with a mark where a reader would see nothing. */
const asDrawn = (text: string): string =>
  text
    .trim()
    .replace(/\s+/g, ' ')
    .replace(/(?<=\p{So})\ufe0f/gu, '')
    .replace(UNSEEN, '\ufffd')

function textsIn(value: unknown, leftOut: object): readonly string[] {
  if (typeof value === 'string') return [value]
  if (typeof value !== 'object' || value === null || value === leftOut) return []
  return Object.values(value).flatMap((one) => textsIn(one, leftOut))
}

export interface CutText {
  readonly label: string
  readonly text: string
}

/** Each text the card cut, whole, from what the page read with it, the card itself left out. The page shows it below the card (ADR 0075, section 1). */
export function cutTexts(card: DecisionCard, from: unknown): readonly CutText[] {
  const lines = [
    { label: 'Title', line: card.title },
    ...card.rows.flatMap((row) => row.lines.map((line) => ({ label: row.label, line }))),
    { label: 'Where it stands', line: card.stands },
  ]
  const cuts = lines.flatMap(({ label, line }) =>
    line.filter((piece) => !piece.ours && piece.text.endsWith('…') && [...piece.text].length >= CUT_FROM).map((piece) => ({ label, shown: piece.text.slice(0, -1) })),
  )
  if (cuts.length === 0) return []
  const whole = [...new Set(textsIn(from, card).map(asDrawn))].filter((text) => text.length > OPENING)
  const found = cuts.flatMap(({ label, shown }) => {
    const text = whole.find((one) => {
      const at = shown.toLowerCase().indexOf(one.slice(0, OPENING).toLowerCase())
      const rest = shown.slice(at)
      return at >= 0 && one.length > rest.length && one.toLowerCase().startsWith(rest.toLowerCase())
    })
    return text === undefined ? [] : [{ label, text }]
  })
  return found.filter(({ text }, index) => found.findIndex((one) => one.text === text) === index)
}
