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

export interface CutText {
  readonly label: string
  readonly text: string
}

/** The whole of each text the card cut short, under its row's label. Each is its own entry, even when two read alike, so none can stand in for another. */
export function cutTexts(card: DecisionCard): readonly CutText[] {
  const lines = [
    { label: 'Title', line: card.title },
    ...card.rows.flatMap((row) => row.lines.map((line) => ({ label: row.label, line }))),
    { label: 'Where it stands', line: card.stands },
  ]
  return lines.flatMap(({ label, line }) => line.flatMap(({ full }) => (typeof full === 'string' ? [{ label, text: full }] : [])))
}
