import type { PartReply, PlannerReply, QuestionReply, SetupCardReply } from '../../api/types'
import { teamTime } from '../workflows/times'
import { whenSaid } from './card'
import type { CardKept } from './cardMemory'
import type { Message, ReadRetry } from './threadState'

type Plan = SetupCardReply | PartReply
type PlanMessage = { id: number; plan: Plan }

/** Mirrors the server's current_plan. A saved draft or workflow choice has its own target. */
function keepsPlan(reply: PlannerReply): boolean {
  switch (reply.answer) {
    case 'offline':
    case 'refused':
    case 'abilities':
    case 'needs_me':
    case 'didnt_follow':
      return true
    case 'question':
      return !reply.draft_focus
    case 'reply':
      return reply.context === 'plan' || reply.context === 'cancel_choice' || (!reply.context && reply.form === 'answer' && !reply.about?.length && !reply.software && !reply.offer && !reply.offered?.length)
    default:
      return false
  }
}

/** A reopened card belongs to this screen. Read its current selection without sending saved
 * words to the Planner, restoring an old chat or treating the card as a verified plan. */
export function savedTimingAnswer(messages: readonly Message[], typed: string, kept: (id: number) => CardKept | undefined) {
  const last = messages.at(-1)
  const id = last?.kind === 'card' ? last.id : last?.kind === 'reply' ? last.savedCard : undefined
  if (id === undefined || !/^(?:when|what time|how often) (?:will|would|does) (?:it|this|that|this draft|the draft) run[?.!]?$/i.test(typed)) return null
  const card = messages.find(message => message.id === id)
  const current = kept(id)
  if (card?.kind !== 'card' || !card.start.resumed || !current || current.draft !== card.start.resumed.draft_id
    || current.phase.kind !== 'open' || current.keeping !== 'keeps') return null
  const { when } = current.form
  const schedule = whenSaid(when)
  const text = !schedule
    ? 'This draft needs a schedule. Choose When on the card to finish it.'
    : when.often === 'manual'
      ? 'This draft would run only when you start it.'
      : 'This draft would run ' + schedule.charAt(0).toLowerCase() + schedule.slice(1) + ', ' + teamTime() + '.'
  const reply: QuestionReply = { answer: 'question', text, looked_at: [], about_software: [], parts: [], trace_id: null }
  return { type: 'answered', typed, savedCard: id, reply } as const
}

/** Local card values have not passed through the chat. Decline an old reference without
 * sending those values to the server as facts or instructions. */
export function releasePlan(messages: readonly Message[], kept: (id: number) => CardKept | undefined): boolean {
  const { live } = planThread(messages)
  if (live === undefined) {
    const last = messages.findLast(message => message.kind !== 'me' && message.kind !== 'thinking' && !(message.kind === 'reply' && message.reply.answer === 'offline'))
    return last?.kind === 'card' || last?.kind === 'drafted' || (last?.kind === 'reply' && (last.typed === '' || last.savedCard !== undefined))
  }
  const card = kept(live)
  return !!card && (card.edited === true || card.phase.kind !== 'open' || card.keeping === 'handed_over')
}

/** Never offer a detached sentence to the drafter when a checked plan is already selected. */
export function retryForPlan(messages: readonly Message[], chat: string): ReadRetry | null {
  const { live } = planThread(messages)
  if (live === undefined) return null
  const card = messages.find(message => message.id === live)
  if (card?.kind !== 'reply' || card.reply.answer !== 'setup_card' || !card.reply.chat_editable) return null
  return { chat, planId: live, name: card.reply.name }
}

/** A side question, an unanswered request and a retry leave the current plan in place.
 * Only a correction the server actually composed can replace it without a separate save. */
export function planThread(messages: readonly Message[]) {
  let current: PlanMessage | null = null
  let choice: number | undefined
  const replaced = new Set<number>()
  const before = new Map<number, PlanMessage>()
  for (const message of messages) {
    if (message.kind === 'me' || message.kind === 'thinking') continue
    if (message.kind !== 'reply') {
      choice = undefined
      current = null
      continue
    }
    const reply = message.reply
    // Only a side answer about this plan or a failed read preserves the outstanding choice.
    if (reply.answer === 'reply' && reply.context === 'plan') {
      if (reply.form === 'clarify') choice = current && reply.choices.length > 0 ? message.id : undefined
    } else if (reply.answer !== 'offline') choice = undefined
    if (keepsPlan(reply)) continue
    if (reply.answer === 'part' || (reply.answer === 'setup_card' && !reply.also)) {
      if (reply.request && current) {
        before.set(message.id, current)
        replaced.add(current.id)
      }
      current = { id: message.id, plan: reply }
    } else current = null
  }
  return { live: current?.id, choice, replaced, before }
}

/** Describe the difference between cards, never claim that an external change took place. */
export function changedPlan(before: Plan, after: Plan): string | null {
  const changes: string[] = []
  if (after.answer === 'setup_card' && after.ticket) {
    // The workflow may have a suffix to distinguish it from one with the same name.
    // The title on the Jira ticket is always the one the person chose.
    const previous = before.answer === 'setup_card' ? before.ticket : null
    const { title, details } = after.ticket
    if (title && title !== previous?.title) changes.push(`The ticket would be called “${title}”.`)
    if (details && details !== previous?.details) changes.push('I’ve updated the ticket description in the plan.')
  } else if (before.name !== after.name) changes.push(`I’ve called the plan “${after.name}”.`)
  for (const row of after.rows) {
    if (row.state !== 'understood' && row.state !== 'changed') continue
    if (!row.text || before.rows.some(old => old.kind === row.kind && old.text === row.text)) continue
    switch (row.kind) {
      case 'schedule':
        changes.push(row.text === 'Only run it manually' ? 'The plan now runs only when you start it.' : `I’ve changed the plan to ${row.text.replace(/^(Every|Each|Daily|Weekly|On|At)\b/, start => start.toLowerCase())}.`)
        break
      case 'look_for':
        if (after.answer === 'setup_card' && after.ticket?.reminder) break
        changes.push(`It would now look for “${row.text}”.`)
        break
      case 'where':
        changes.push(`The new destination is “${row.text}”.`)
        break
    }
  }
  return changes.length === 1 ? changes[0] ?? null : changes.length > 1 ? 'I’ve updated the plan below.' : null
}
