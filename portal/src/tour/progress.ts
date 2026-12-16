import type { TourPlace } from './places'
import type { TourStep } from './steps'

/** How far one person got. Kept by step, not by number, so a step added or removed later never shifts what they did. */
export interface TourProgress {
  readonly open: boolean
  readonly passed: Readonly<Record<string, 'done' | 'skipped'>>
}

export type TourAction = { readonly type: 'open' | 'leave' | 'again' } | { readonly type: 'pass'; readonly id: string; readonly how: 'done' | 'skipped' }

export const FRESH: TourProgress = { open: false, passed: {} }

export const stepNow = (steps: readonly TourStep[], { passed }: TourProgress): TourStep | null => steps.find((step) => !(step.id in passed)) ?? null

export function moveTour(progress: TourProgress, action: TourAction, steps: readonly TourStep[]): TourProgress {
  switch (action.type) {
    case 'open':
      return { open: true, passed: stepNow(steps, progress) === null ? {} : progress.passed }
    case 'leave':
      return { ...progress, open: false }
    case 'again':
      return { open: true, passed: {} }
    case 'pass':
      return { ...progress, passed: { ...progress.passed, [action.id]: action.how } }
  }
}

/** What the device kept. Anything it can't read starts the tour afresh. */
export function parseTour(raw: string | null): TourProgress {
  try {
    const kept: unknown = JSON.parse(raw ?? 'null')
    if (typeof kept !== 'object' || kept === null || !('open' in kept) || !('passed' in kept)) return FRESH
    const { open, passed } = kept
    if (typeof open !== 'boolean' || typeof passed !== 'object' || passed === null) return FRESH
    const entries = Object.entries(passed)
    return entries.every(([, how]) => how === 'done' || how === 'skipped') ? { open, passed: Object.fromEntries(entries) } : FRESH
  } catch {
    return FRESH
  }
}

/** Said when neither the thing nor a way to it is on the page, as while a page loads or when it fails to. */
export const NOT_HERE = 'It isn’t on this page right now. You can skip this step.'

export interface Said {
  /** What the ring sits on, or null when there is nothing to point at. */
  readonly place: TourPlace | null
  readonly say: string
  readonly why: string | null
  /** The step's own thing, not a stand-in for it. */
  readonly itself: boolean
}

export function lookOf(step: TourStep, onPage: (place: TourPlace) => boolean, pathname: string): Said {
  const [thing, ...others] = step.looks
  if (onPage(thing.place)) return { place: thing.place, say: thing.say, why: step.why ?? null, itself: true }
  const look = others.find((other) => other.leadsTo !== pathname && onPage(other.place))
  return { place: look === undefined || look.absent ? null : look.place, say: look?.say ?? NOT_HERE, why: null, itself: false }
}

export interface Box {
  readonly left: number
  readonly top: number
  readonly width: number
  readonly height: number
}

/** The card's corner: bottom right, bottom left or top right. */
export type Corner = 'right' | 'left' | 'top'

/** The window, less the rail on its left or top and a box docked at its foot. */
export interface View {
  readonly width: number
  readonly height: number
  readonly left: number
  readonly top: number
  readonly foot: number
}

export const CARD_GAP = 16

function cornerBox(corner: Corner, card: Pick<Box, 'width' | 'height'>, view: View): Box {
  return {
    ...card,
    left: corner === 'left' ? view.left + CARD_GAP : view.width - card.width - CARD_GAP,
    top: corner === 'top' ? view.top + CARD_GAP : view.height - view.foot - card.height - CARD_GAP,
  }
}

const shared = (aFrom: number, aSize: number, bFrom: number, bSize: number) => Math.max(0, Math.min(aFrom + aSize, bFrom + bSize) - Math.max(aFrom, bFrom))

const CORNERS: readonly Corner[] = ['right', 'left', 'top']

/** Where the card goes: clear of what the step points at, then covering as little of `others` as it can. It stays in its corner while no other is better. */
export function cornerFor(now: Corner, card: Pick<Box, 'width' | 'height'>, view: View, target: Box | null, others: readonly Box[]): Corner {
  const covers = (corner: Corner, boxes: readonly Box[]) => {
    const at = cornerBox(corner, card, view)
    return boxes.reduce((sum, box) => sum + shared(at.left, at.width, box.left, box.width) * shared(at.top, at.height, box.top, box.height), 0)
  }
  const least = (from: readonly Corner[], boxes: readonly Box[]) => {
    const fewest = Math.min(...from.map((corner) => covers(corner, boxes)))
    return from.filter((corner) => covers(corner, boxes) === fewest)
  }
  const best = least(least(CORNERS, target ? [target] : []), others)
  return best.includes(now) ? now : (best[0] ?? now)
}
