import { createContext, useContext, useEffect } from 'react'
import type { TourPlace } from './places'
import { lookOf } from './progress'
import type { TourStep } from './steps'

/** Where the tour points inside the rail, or inside a menu the rail holds. In a narrow window all of it sits in the drawer. */
const IN_RAIL: ReadonlySet<TourPlace> = new Set(['rail-home', 'rail-workflows', 'rail-settings', 'teams', 'person-menu', 'what-it-can-do'])
/** What the rail always holds, so it is there as soon as the drawer is open. The person's menu items are there only while that menu is open. */
const ALWAYS_IN_RAIL: ReadonlySet<TourPlace> = new Set(['rail-home', 'rail-workflows', 'rail-settings', 'teams', 'person-menu'])

/**
 * Whether the tour needs the menu drawer open: a narrow window, a step that has not been done yet, and a look that points into the
 * rail. The look is the one the step would say with the drawer open, since a closed drawer shows none of its items and would say
 * nothing was there.
 */
export function tourNeedsDrawer(step: TourStep | null, drawerMode: boolean, ticked: boolean, onPage: (place: TourPlace) => boolean, pathname: string): boolean {
  if (step === null || !drawerMode || ticked) return false
  const place = lookOf(step, (one) => onPage(one) || ALWAYS_IN_RAIL.has(one), pathname).place
  return place !== null && IN_RAIL.has(place)
}

export interface TourDrawer {
  /** The rail is a drawer behind the header's menu button. */
  readonly drawerMode: boolean
  /** The tour asks for the drawer to be open, or lets it go. */
  readonly request: (open: boolean) => void
}

/** The seam between the tour and the shell: the tour never presses the menu button, it asks the shell. */
export const TourDrawerContext = createContext<TourDrawer>({ drawerMode: false, request: () => undefined })

/** Keeps the drawer open for as long as `needs` holds, and lets it go when the step, the tour or the page goes. */
export function useTourDrawer(needs: boolean): void {
  const { request } = useContext(TourDrawerContext)
  useEffect(() => {
    request(needs)
    return () => request(false)
  }, [needs, request])
}
