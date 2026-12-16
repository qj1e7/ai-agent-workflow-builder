import type { TourProgress } from './kept'
import type { TourPlace } from './places'
import type { TourStep } from './steps'

export type TourAction = { readonly type: 'open' | 'leave' | 'again' } | { readonly type: 'pass'; readonly id: string; readonly how: 'done' | 'skipped' }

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
      // Another tab may have passed it first, and a step once done stays done.
      return progress.passed[action.id] === 'done' ? progress : { ...progress, passed: { ...progress.passed, [action.id]: action.how } }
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
