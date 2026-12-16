import { notOnTheList } from '../api/me'
import type { Me, Role } from '../api/types'
import { TEAMS_NOTE } from '../shell/TeamsPanel'
import type { TourPlace } from './places'

/** One thing a step can say, while `place` is on the page. */
export interface Look {
  readonly place: TourPlace
  readonly say: string
  /** The place proves that what the step is about isn't there, such as a list that is empty. Nothing is pointed at. */
  readonly absent?: true
  /** The address this place leads to. On that address already, it is no way there. */
  readonly leadsTo?: string
}

export interface TourStep {
  readonly id: string
  readonly roles: readonly Role[]
  readonly onlyFor?: (me: Me) => boolean
  readonly label: string
  /** The thing itself first, then the nearest stand-ins for when it isn't on the page. The first one on the page is what the card says. */
  readonly looks: readonly [Look, ...Look[]]
  /** Said under the thing itself. */
  readonly why?: string
  /** What the person does to the first look's place to finish the step: press it, open something in it, or type in it. */
  readonly done: 'press' | 'open' | 'type'
}

const HOME: Look = { place: 'rail-home', say: 'Press Home in the menu.', leadsTo: '/' }
const WORKFLOWS: Look = { place: 'rail-workflows', say: 'Press Workflows in the menu.', leadsTo: '/workflows' }
const SETTINGS: Look = { place: 'rail-settings', say: 'Press Settings in the menu.', leadsTo: '/settings' }

/** Every step of every role's tour, in order. A step never asks anyone to send, approve, change or delete: the furthest it goes is typing in the Planner's box and opening pages. */
export const STEPS: readonly TourStep[] = [
  {
    id: 'describe',
    roles: ['operator'],
    label: 'Say what you want done',
    looks: [
      { place: 'planner-box', say: 'Type a task in this box, in your own words. Try “Tell me when langchain-ai/langgraph has a new release”.' },
      { place: 'home', say: 'The box isn’t here yet, because no AI model is connected. An Admin can connect one in Settings.', absent: true },
      HOME,
    ],
    why: 'Nothing is sent until you press Enter or Send. You don’t need to send it.',
    done: 'type',
  },
  {
    id: 'needs-you',
    roles: ['operator', 'approver', 'admin'],
    label: 'See what needs you',
    looks: [
      { place: 'needs-you', say: 'Needs you lists what waits for you. Open one. Opening it changes nothing.' },
      { place: 'home', say: 'Nothing needs you right now. When something does, it shows here, with a number beside Home.', absent: true },
      HOME,
    ],
    done: 'open',
  },
  {
    id: 'read-approval',
    roles: ['approver'],
    label: 'Read before you approve',
    looks: [
      { place: 'approval-details', say: 'This page says what the workflow does and what looks risky. Press Details for the rest.' },
      { place: 'needs-deploy', say: 'Open the one that waits to go live.' },
      { place: 'home', say: 'Nothing waits to go live right now. When something does, its page says what it does and what looks risky.', absent: true },
      HOME,
    ],
    why: 'Nothing goes live because you opened it.',
    done: 'press',
  },
  {
    id: 'teams',
    roles: ['approver'],
    label: 'Look at Teams',
    looks: [{ place: 'teams', say: 'Press Teams. When a run stops or needs an approval, its message shows there.' }],
    why: `${TEAMS_NOTE} But Approve and Decline there are real. Press Close to carry on.`,
    done: 'press',
  },
  {
    id: 'open-workflow',
    roles: ['operator', 'approver'],
    label: 'Open a workflow',
    looks: [
      { place: 'workflow-row', say: 'Each row says a workflow’s state and its last run. Open one.' },
      { place: 'workflows', say: 'There is no workflow to open yet. Each one shows here once it is set up.', absent: true },
      WORKFLOWS,
    ],
    done: 'press',
  },
  {
    id: 'history',
    roles: ['operator', 'approver'],
    label: 'See what it has done',
    looks: [
      { place: 'workflow-history', say: 'Press History to see its runs.' },
      { place: 'workflow-row', say: 'Open a workflow first.' },
      { place: 'workflows', say: 'There is no workflow to open yet, so there is no history to see.', absent: true },
      WORKFLOWS,
    ],
    done: 'press',
  },
  {
    id: 'what-it-can-do',
    roles: ['operator'],
    label: 'See what it can do',
    looks: [
      { place: 'what-it-can-do', say: 'Press What it can do. It lists what the app can do today.' },
      { place: 'person-menu', say: 'Press your round initial, then What it can do.' },
    ],
    done: 'press',
  },
  {
    id: 'settings',
    roles: ['admin'],
    label: 'Open Settings',
    looks: [SETTINGS],
    why: 'It opens on Connections: the systems workflows can use, and whether each one answers.',
    done: 'press',
  },
  {
    id: 'people',
    roles: ['admin'],
    label: 'See who can do what',
    looks: [{ place: 'settings-people', say: 'Press People. It lists everyone and their roles, and how approval works.' }, SETTINGS],
    why: 'Looking changes nothing.',
    done: 'press',
  },
  {
    id: 'advanced',
    roles: ['admin'],
    label: 'Find the AI model',
    looks: [{ place: 'settings-advanced', say: 'Press Advanced. It holds the AI model and the team’s usual choices.' }, SETTINGS],
    done: 'press',
  },
  {
    id: 'act-as',
    roles: ['admin'],
    onlyFor: (me) => me.can_act_as === true && me.real_person == null,
    label: 'Find Act as',
    looks: [{ place: 'person-menu', say: 'Press your round initial. Under Act as, you can use the app as someone else.' }],
    why: 'What you do then is recorded as them. The activity log and the settings history name you too.',
    done: 'press',
  },
]

/** The person's own tour: the steps of each role they hold, each step once. */
export function stepsFor(me: Me | null): readonly TourStep[] {
  if (me === null || notOnTheList(me)) return []
  return STEPS.filter((step) => step.roles.some((role) => me.roles.includes(role)) && (step.onlyFor?.(me) ?? true))
}
