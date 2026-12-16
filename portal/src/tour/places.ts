import { settingsTabsFor, type SettingsTab } from '../screens/settings/settings'
import type { DECISION_ID } from '../screens/run/Chat'
import type { MarkedPlace } from './mark'

const marked = (place: MarkedPlace) => `[data-tour="${place}"]`

/** Settings draws one button per entry of its own list, in order. */
const settingsTab = (id: SettingsTab) => `[aria-label="Settings sections"] > button:nth-of-type(${settingsTabsFor().findIndex((tab) => tab.id === id) + 1})`

/** How to find each place on the page. */
export const PLACES = {
  home: marked('home'),
  'planner-box': marked('planner-box'),
  'needs-you': marked('needs-you'),
  'needs-deploy': '[data-home-item][data-kind="deploy"]',
  'rail-home': marked('rail-home'),
  'rail-workflows': marked('rail-workflows'),
  'rail-settings': marked('rail-settings'),
  teams: marked('teams'),
  'person-menu': marked('person-menu'),
  'what-it-can-do': marked('what-it-can-do'),
  workflows: marked('workflows'),
  'workflow-row': marked('workflow-row'),
  'workflow-history': `${marked('workflow-history')} > summary`,
  'approval-details': '[data-details] > details > summary',
  'settings-people': settingsTab('people'),
  'settings-advanced': settingsTab('advanced'),
} as const

export type TourPlace = keyof typeof PLACES

const drawn = (element: Element): boolean => element.getClientRects().length > 0

/** The first one drawn on the page, in view or not. */
export function placeOnPage(place: TourPlace): HTMLElement | null {
  for (const element of document.querySelectorAll<HTMLElement>(PLACES[place])) if (drawn(element)) return element
  return null
}

/** The run's own id for it. Only the type is imported, so a new id fails the type check and the run page's code stays out of the tour's. */
const RUN_DECISION: typeof DECISION_ID = 'decision'

/** What the card never covers: an open menu, every button of a decision, and each button that acts with the buttons right beside it, such as Keep it beside Yes. */
export function keepClear(): readonly Element[] {
  const found = new Set(document.querySelectorAll(`[role="menu"], ${marked('decision')} button, #${RUN_DECISION} button`))
  for (const button of document.querySelectorAll('button[data-acts]')) for (const beside of button.parentElement?.children ?? []) if (beside.matches('button')) found.add(beside)
  return [...found].filter(drawn)
}
