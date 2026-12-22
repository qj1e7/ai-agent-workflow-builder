import type { PartReply, SetupCardReply } from '../../api/types'
import type { Message } from './threadState'

type Plan = SetupCardReply | PartReply

/** A side question, an unanswered request and a retry leave the current plan in place.
 * Only a correction the server actually composed can replace it without a separate save. */
export function planThread(messages: readonly Message[]) {
  let current: { id: number; plan: Plan } | null = null
  const replaced = new Set<number>()
  const before = new Map<number, Plan>()
  for (const message of messages) {
    if (message.kind === 'me' || message.kind === 'thinking') continue
    if (message.kind !== 'reply') {
      current = null
      continue
    }
    const reply = message.reply
    if (reply.answer === 'offline' || reply.answer === 'refused' || (reply.answer === 'reply' && reply.context === 'plan')) continue
    if (reply.answer === 'part' || (reply.answer === 'setup_card' && !reply.also)) {
      if (reply.request && current) {
        before.set(message.id, current.plan)
        replaced.add(current.id)
      }
      current = { id: message.id, plan: reply }
    } else current = null
  }
  return { live: current?.id, replaced, before }
}

/** Describe the difference between cards, never claim that an external change took place. */
export function changedPlan(before: Plan, after: Plan): string | null {
  const changes: string[] = []
  if (before.name !== after.name) changes.push(`I’ve called the plan “${after.name}”.`)
  for (const row of after.rows) {
    if (row.state !== 'understood' && row.state !== 'changed') continue
    if (!row.text || before.rows.some(old => old.kind === row.kind && old.text === row.text)) continue
    switch (row.kind) {
      case 'schedule':
        changes.push(row.text === 'Only run it manually' ? 'The plan now runs only when you start it.' : `I’ve changed the plan to ${row.text}.`)
        break
      case 'look_for':
        changes.push(`It would now look for “${row.text}”.`)
        break
      case 'where':
        changes.push(`The new destination is “${row.text}”.`)
        break
    }
  }
  return changes.length === 1 ? changes[0] ?? null : changes.length > 1 ? 'I’ve updated the plan below.' : null
}
