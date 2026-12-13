import type { CapabilityState, CapabilityView, CardView, ConnectionOut, ToolView } from '../../api/types'
import { runWhen } from '../workflows/times'

export type Group = 'ready' | 'needs_setup' | 'down'

export const GROUPS: readonly { readonly id: Group; readonly title: string }[] = [
  { id: 'ready', title: 'I can' },
  { id: 'needs_setup', title: 'Needs setup' },
  { id: 'down', title: 'Not working right now' },
]

/** The tab lists only the registry's `focus` lines, what the platform can do, and those are never planned or unsupported. A stray one reads as ready. */
export function groupOf(state: CapabilityState): Group {
  return state === 'planned' || state === 'unsupported' ? 'ready' : state
}

export const CAPABILITIES_UNAVAILABLE_WORDS = 'What the platform can do is not available right now.'
export const PLATFORM_DOES_WORDS = 'The platform does this for every workflow.'
const DRAFTER = 'workflows.draft'
export const CAPABILITIES_FOOT = 'A workflow goes live through Deploy to live. A run waits for an Approver only at an Ask an Approver step.'

const when = (iso: string, now: Date) => runWhen(iso, now).replace(/^Today/, 'today')
const dot = (words: string) => (/[.!?]$/.test(words) ? words : `${words}.`)

export function agentNames(capability: CapabilityView, cards: readonly CardView[] | undefined): readonly string[] {
  return capability.agents.map((id) => cards?.find((card) => card.card_id === id)?.name ?? id)
}

/** The sentence under a capability: why it is not ready, what to do, and which agents use it. */
export function capabilityNote(capability: CapabilityView, cards: readonly CardView[] | undefined, now: Date): string {
  const parts: string[] = []
  switch (capability.state) {
    case 'down':
      // Why first, in the platform's words, as the AI model's "Anthropic refused the last call: …", which no wait mends.
      if (capability.why) parts.push(dot(capability.why))
      if (capability.last_ok_at) parts.push(`Last seen working ${when(capability.last_ok_at, now)}.`)
      if (!capability.why) parts.push('Whatever uses it waits until it’s back.')
      if (capability.fix) parts.push(dot(capability.fix))
      break
    case 'needs_setup':
      if (capability.why) parts.push(dot(capability.why))
      if (capability.fix) parts.push(dot(capability.fix))
      break
    case 'planned':
    case 'unsupported':
      if (capability.why) parts.push(dot(capability.why))
      break
    case 'ready':
      break
  }
  // The drafter drafts only a task the Planner's own blocks can't lay out (ADR 0057), so "for every workflow" isn't true of it.
  if (capability.platform) {
    if (capability.id !== DRAFTER) parts.push(PLATFORM_DOES_WORDS)
  } else {
    const names = agentNames(capability, cards)
    if (names.length > 0 && capability.state !== 'planned' && capability.state !== 'unsupported') parts.push(`Used by ${names.join(', ')}.`)
  }
  return parts.join(' ')
}

const BROKEN: readonly ConnectionOut['state'][] = ['needs_attention', 'not_answering', 'not_set_up']

/**
 * The Settings tab that holds a line's fix. The registry blames the line's own connection first and the AI model second,
 * so the model tab is right only when the line's own connection is fine. With no connections to go on, a line that uses
 * a connection goes to Connections.
 */
export function settingsPathFor(capability: CapabilityView, connections?: readonly ConnectionOut[]): string {
  if (!capability.needs_model) return '/settings?tab=systems'
  if (capability.connection === null) return '/settings?tab=model'
  const own = connections?.find((c) => c.id === capability.connection)
  const model = connections?.find((c) => c.id === 'model')
  return own && !BROKEN.includes(own.state) && model && BROKEN.includes(model.state) ? '/settings?tab=model' : '/settings?tab=systems'
}

const RANK: Record<CapabilityState, number> = { down: 3, needs_setup: 2, ready: 1, planned: 0, unsupported: 0 }

export interface ToolHealth {
  readonly ok: boolean
  readonly label: string
  readonly text: string
}

/** A tool's health is the registry's, the same state Settings shows for its connection. Null when no capability carries the tool. */
export function toolHealth(tool: Pick<ToolView, 'id'>, capabilities: readonly CapabilityView[] | undefined, now: Date): ToolHealth | null {
  const carrying = (capabilities ?? []).filter((c) => c.tools.includes(tool.id))
  const worst = carrying.reduce<CapabilityView | null>((found, c) => (found === null || RANK[c.state] > RANK[found.state] ? c : found), null)
  if (worst === null) return null
  if (worst.state === 'down') {
    // Why in the registry's words, which name the AI model when its calls fail, not the system the tool reads (#476).
    const why = worst.why ? dot(worst.why) : worst.system ? `${worst.system} isn’t answering.` : null
    return { ok: false, label: 'Not working right now', text: [why, worst.last_ok_at ? `Last seen working ${when(worst.last_ok_at, now)}.` : null].filter(Boolean).join(' ') }
  }
  if (worst.state === 'needs_setup') return { ok: false, label: 'Needs setup', text: worst.fix ? dot(worst.fix) : '' }
  return { ok: true, label: 'Ready', text: worst.last_ok_at ? `Last seen working ${when(worst.last_ok_at, now)}.` : '' }
}
