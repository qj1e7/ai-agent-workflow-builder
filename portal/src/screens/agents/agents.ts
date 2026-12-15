import { connectorLabel } from '../../api/labels'
import type { CardView, ToolId, ToolView } from '../../api/types'

export interface PlatformAgent {
  readonly id: string
  readonly what: string
  readonly reach: string
  readonly steps: readonly string[]
  readonly rules: readonly string[]
}

/** The agents the platform ships with. They are not cards, so they come from this list and not from the API. */
export const PLATFORM_AGENTS: readonly PlatformAgent[] = [
  {
    id: 'planner',
    what: 'Answers questions about your watchlist and sets up software to watch.',
    reach: 'It only plans.',
    steps: [
      'Read the task and say what it understood',
      'Pick saved agents that fit, or draft a new agent card',
      'Send release checks to the Software watchlist',
    ],
    rules: ['Never chooses who approves', 'Can only give an agent tools from the tool list'],
  },
  {
    id: 'troubleshooter',
    what: 'When a run stops, it explains why in plain words, and says whether you can fix it or support should.',
    reach: 'It reads the run’s own record.',
    steps: ['Read the stopped run’s record', 'Explain what went wrong in plain words', 'Say whether you can fix it, or support should'],
    rules: ['Only explains. It never changes a run', 'Fix it for me drafts a change. It goes live only through Deploy to live.'],
  },
  {
    id: 'fix_drafter',
    what: 'When you ask for a fix, it drafts the smallest change to the block where a run stopped.',
    reach: 'It changes a copy, never a real system.',
    steps: ['Read the cause and the failed block', 'Draft the smallest change to that block', 'Try again with what the check showed'],
    rules: ['Never changes a block outside the failed part', 'Never removes or moves an approval step', 'Never changes a setting a person filled in'],
  },
  {
    id: 'scenario_writer',
    what: 'When you ask for a fix, it writes the scenarios the fix is tried in.',
    reach: 'It writes cases that touch no real system.',
    steps: ['Read the workflow and where the run stopped', 'Write scenarios that fit this workflow', 'Add a scenario when something is not covered'],
    rules: ['Never runs a scenario itself', 'Never uses a system the workflow does not use'],
  },
]

export const PLATFORM_NOTE = 'This agent is part of the platform, so only the team that runs the platform can change it.'
export const CHANGE_LATER_NOTE = 'Changing an agent in plain English is coming later.'
const TOOLS_UNAVAILABLE_WORDS = 'The tool list is not available right now.'

export function toolsUnavailableWords(cardsBelow: boolean): string {
  return cardsBelow ? `${TOOLS_UNAVAILABLE_WORDS} The agent cards below are still here.` : TOOLS_UNAVAILABLE_WORDS
}

export const PLATFORM_AGENT_MARK = 'Platform agent'

export function systemOf(tool: ToolId): string {
  const [system = tool] = tool.split('.')
  return connectorLabel(system)
}

export function kindLabel(kind: ToolView['kind']): string {
  return kind === 'write' ? 'Changes data' : 'Reads only'
}

export function approvalWords(min: number | null): string {
  if (min === null || min <= 0) return 'Asking an Approver is optional'
  return min === 1 ? 'At an Ask an Approver step, 1 Approver' : `At an Ask an Approver step, ${min} Approvers, one after the other`
}

export function toolCountWords(count: number): string {
  return count === 1 ? '1 tool' : `${count} tools`
}

export type Access = 'none' | 'reads' | 'writes'

export function accessLabel(access: Access): string {
  return { none: 'No access to other systems', reads: 'Reads only', writes: 'Changes data' }[access]
}

/** The tool list can be down while the cards load, so an approval on the card counts as a write too. */
export function cardAccess(card: Pick<CardView, 'tools' | 'approvals'>, kinds: ReadonlyMap<ToolId, ToolView['kind']>): Access {
  if (card.tools.length === 0) return 'none'
  if (card.approvals.length > 0 || card.tools.some((tool) => kinds.get(tool) === 'write')) return 'writes'
  return 'reads'
}

/** A starter card's id reads crd_version_checker, which is the id its face and colours are keyed on. */
export function faceId(card: Pick<CardView, 'card_id'>): string {
  return card.card_id.replace(/^crd_/, '')
}

/**
 * The tools the Version checker runs itself on the Software watchlist (ADR 0025). No card can use them,
 * so they are not on the card. They show beside its card tools, so the Agents and Tools tabs agree.
 */
export function watchlistTools(card: Pick<CardView, 'card_id' | 'starter'>, tools: Iterable<ToolView>): readonly ToolView[] {
  if (!card.starter || faceId(card) !== 'version_checker') return []
  return [...tools].filter((tool) => !tool.in_cards)
}

export const WATCHLIST_NOTE = 'On the Software watchlist, it also reads Maven Central and npm, and looks up known vulnerabilities in OSV and NVD.'

export function versionWords(card: Pick<CardView, 'starter' | 'version'>): string {
  return card.starter ? `Version ${card.version}. Ships with the platform` : `Version ${card.version}`
}

export type CanDoView = 'can' | 'agents' | 'tools'

/** Which view of What it can do an address asks for. An agent's address opens the Agents view, where its tile is. */
export function viewOf(show: string | null, agent: string | null): CanDoView {
  if (show === 'agents' || show === 'tools') return show
  return agent === null ? 'can' : 'agents'
}

export const WHAT_IT_CAN_DO_PATH = '/what-it-can-do'
export const WHAT_IT_CAN_DO_TITLE = 'What it can do'

/** Where What it can do, or one agent in it, lives. The old Settings address and the old Agent library address both lead here. */
export function whatItCanDoPath({ show = null, agent = null }: { show?: string | null; agent?: string | null } = {}): string {
  const params = new URLSearchParams()
  const view = viewOf(show, agent)
  if (view !== 'can') params.set('show', view)
  if (agent !== null) params.set('agent', agent)
  const query = params.toString()
  return query === '' ? WHAT_IT_CAN_DO_PATH : `${WHAT_IT_CAN_DO_PATH}?${query}`
}

const agentsWords = (count: number) => (count === 1 ? '1 agent' : `${count} agents`)

/** The words of the page's one line, as the pieces its two links hold. A count the page can't read is left out, never guessed. */
export function countWords(agents: number | null, tools: number | null): { readonly agents: string | null; readonly tools: string | null } {
  return { agents: agents === null ? null : agentsWords(agents), tools: tools === null ? null : toolCountWords(tools) }
}

export const CAN_DO_LEAD_END = 'An agent uses only what is listed here.'

/** True when an address names an agent that has a page to open: a platform agent, or a card the platform lists. */
export function agentShown(agentId: string | null, cards: readonly Pick<CardView, 'card_id'>[] | undefined): boolean {
  if (agentId === null) return false
  return PLATFORM_AGENTS.some((agent) => agent.id === agentId) || (cards?.some((card) => card.card_id === agentId) ?? false)
}
