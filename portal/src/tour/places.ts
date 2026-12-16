import { settingsTabsFor, type SettingsTab } from '../screens/settings/settings'
import { DECISION_ID } from '../screens/run/Chat'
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

/** The first one drawn on the page, in view or not. */
export function placeOnPage(place: TourPlace): HTMLElement | null {
  for (const element of document.querySelectorAll<HTMLElement>(PLACES[place])) if (element.getClientRects().length > 0) return element
  return null
}

/** The buttons that decide something, on a deploy approval or a run, which the card keeps clear of. */
export const decisionOnPage = (): HTMLElement | null => document.querySelector<HTMLElement>(`${marked('decision')}, #${DECISION_ID}`)
