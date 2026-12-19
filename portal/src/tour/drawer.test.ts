import { describe, expect, it } from 'vitest'
import { tourNeedsDrawer } from './drawer'
import type { TourPlace } from './places'
import { STEPS } from './steps'

const step = (id: string) => {
  const found = STEPS.find((one) => one.id === id)
  if (!found) throw new Error(`no step ${id}`)
  return found
}
/** A page where only these places are drawn, as in a narrow window with the drawer shut: none of the rail's. */
const page = (...places: TourPlace[]) => (place: TourPlace) => places.includes(place)

describe('tourNeedsDrawer', () => {
  it('opens the drawer for a step whose thing is in the rail', () => {
    expect(tourNeedsDrawer(step('settings'), true, false, page(), '/')).toBe(true)
    expect(tourNeedsDrawer(step('open-workflow'), true, false, page(), '/')).toBe(true)
    expect(tourNeedsDrawer(step('teams'), true, false, page(), '/')).toBe(true)
  })

  it('opens it for the person menu, and keeps it open while that menu holds the step’s item', () => {
    expect(tourNeedsDrawer(step('act-as'), true, false, page(), '/')).toBe(true)
    expect(tourNeedsDrawer(step('what-it-can-do'), true, false, page(), '/')).toBe(true)
    expect(tourNeedsDrawer(step('what-it-can-do'), true, false, page('what-it-can-do'), '/')).toBe(true)
  })

  it('does not open it for a step whose thing is on the page', () => {
    expect(tourNeedsDrawer(step('describe'), true, false, page('planner-box'), '/')).toBe(false)
    expect(tourNeedsDrawer(step('needs-you'), true, false, page('needs-you'), '/')).toBe(false)
    expect(tourNeedsDrawer(step('people'), true, false, page('settings-people'), '/settings')).toBe(false)
  })

  it('opens it for the way to a step’s thing when the thing is not on the page', () => {
    expect(tourNeedsDrawer(step('describe'), true, false, page(), '/workflows')).toBe(true)
    expect(tourNeedsDrawer(step('history'), true, false, page(), '/')).toBe(true)
  })

  it('does not open it where the way there is the page the person is on', () => {
    expect(tourNeedsDrawer(step('describe'), true, false, page(), '/')).toBe(false)
  })

  it('never opens it in a window where the rail is a column, once a step is done, or with no step', () => {
    expect(tourNeedsDrawer(step('settings'), false, false, page(), '/')).toBe(false)
    expect(tourNeedsDrawer(step('settings'), true, true, page(), '/')).toBe(false)
    expect(tourNeedsDrawer(null, true, false, page(), '/')).toBe(false)
  })
})
