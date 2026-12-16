import type { FixOffer, FixView, TroubleshootingOut } from '../../api/types'

/** The stop's one next step, as the AI troubleshooter names it. */
export type NextStep = TroubleshootingOut['answers']['next']
import { fixEnd, type FixHandBack, type FixState } from './runModel'
import { failureText, fit } from './support'
import { fixWords } from './words'

/** Where a fix stands. The platform's state wins once it answers, the activity until then, and the deadline over both while nothing ended it. */
export type FixStage = FixView['state']

export const ONLY_OPERATORS = 'An Operator can ask for a fix.'
export const OPERATOR_ANSWERS = 'An Operator answers this.'
export const DISCARD_FIX = 'Discard'
export const KEEP_THE_FIX = 'Keep the fix'
export const YES_DISCARD_FIX = 'Yes, discard it'
/** Discard asks first: a fix waiting for an Approver has its approval withdrawn, and a discarded fix can't be got back. */
export const sureDiscardFix = (view: Pick<FixView, 'state'>): string =>
  view.state === 'waiting' ? 'Discard this fix? Its waiting approval is withdrawn, and you can’t get it back.' : 'Discard this fix? You can’t get it back.'
export const HANDED_BACK_HEAD = 'I couldn’t fix this. Here’s the cause and what I tried.'
export const NEXT_STEP = 'Open the workflow and change it yourself, or report this to support.'

/** The platform's words for each reason a fix is handed back (HANDED_BACK in monitoring/fix_events.py). */
export const HAND_BACK_WORDS: Readonly<Record<FixHandBack, string>> = {
  no_cause: 'The cause couldn’t be confirmed.',
  no_progress: 'A round made no progress.',
  no_answer: 'The Fix drafter didn’t answer.',
  widened: 'The fix did more than a fix may do, so the platform refused it.',
  round_limit: 'I reached the limit of 3 rounds.',
  handoff_limit: 'I reached the limit of 12 hand-offs.',
  cost_limit: 'I reached the cost limit for one fix.',
  time_limit: 'I reached the time limit for one fix.',
  gave_up: 'I found no change that works.',
  not_replayed: 'The practice copies couldn’t replay the stop, so no fix could be proven.',
}
export const TIME_LIMIT = HAND_BACK_WORDS.time_limit
/** The most of the stop's words a hand-back shows, since n8n may quote a long value the run read. All of them wait behind Details above it. */
const STOP_ROOM = 240
const STOPPED_WITH = 'The run stopped with this message:'

const STAGES: Readonly<Record<NonNullable<ReturnType<typeof fixEnd>> | 'drafting', FixStage>> = { drafting: 'drafting', proposed: 'ready', handed_back: 'handed_back' }

/** The fix's stage: the platform's own state. A proposal the activity has handed in reads as ready, to be deployed to live. */
export function fixStageOf(fix: FixState | null, view: Pick<FixView, 'fix_id' | 'state'> | undefined, now: number): FixStage | null {
  if (fix === null) return null
  const own = view !== undefined && view.fix_id === fix.id ? view.state : null
  if (own === 'drafting' && now >= fix.endsBy) return 'handed_back'
  const stage = own ?? STAGES[fixEnd(fix, now) ?? 'drafting']
  return stage
}

/** The one sentence under the stop. The platform's once it answers about this fix, and the activity's until then. */
export function fixLine(fix: FixState, view: Pick<FixView, 'fix_id' | 'state' | 'said'> | undefined, now: number): string {
  const own = view !== undefined && view.fix_id === fix.id ? view : null
  if (own === null || (own.state === 'drafting' && now >= fix.endsBy)) return fixWords(fix, now)
  return own.said
}

/** Why a fix was handed back: the platform's words for this fix once it answers, the same as its hand-back in the run's history, and the reason code the hand-back carried until then. The time limit when only the deadline passed. Null while the fix goes on. When no cause was confirmed, the message the run stopped with (`stopped`) follows, so the person sees what to change. Its own words say whether n8n or the platform wrote it. */
export function handedBackWords(fix: FixState, view: Pick<FixView, 'fix_id' | 'why_handed_back'> | undefined, now: number, stopped: string): string | null {
  if (fixEnd(fix, now) !== 'handed_back') return null
  const own = view !== undefined && view.fix_id === fix.id ? view.why_handed_back : null
  const why = own || (fix.why === null ? TIME_LIMIT : HAND_BACK_WORDS[fix.why])
  const message = fix.why === 'no_cause' ? fit(failureText(stopped), STOP_ROOM) : ''
  return message === '' ? why : `${why} ${STOPPED_WITH} ${message}`
}

export type Ask = { readonly is: 'button' } | { readonly is: 'note'; readonly words: string } | { readonly is: 'change'; readonly words: string }

const ASK_AGAIN: ReadonlySet<FixStage> = new Set(['declined', 'dropped'])

/**
 * What a stopped run offers about a fix, from the platform's own answer to whether one can start (the run's fix_offer). An
 * Operator gets the button when it can, beside Retry too, since a block whose own setting broke may also be retried. When the
 * cause is one a fix can't change, such as a block's code, an Operator gets the step the platform names in its place, Change it,
 * with its reason, beside Retry too, and only the reason when Change it is already the stop's step. When it can't for any other
 * reason, an Operator reads the platform's reason in its plain words, beside Retry too, so a fix never goes missing without a word
 * (walk 8, S1a-15). An Approver reads why they can't ask, and nothing when a fix couldn't start anyway. Nothing shows while a fix
 * is under way or done, and again only after a no.
 */
export function askFix({ operator, next, offer, stage }: { operator: boolean; next: NextStep | undefined; offer: FixOffer | null | undefined; stage: FixStage | null }): Ask | null {
  if (offer === null || offer === undefined) return null
  if (stage !== null && !ASK_AGAIN.has(stage)) return null
  if (!offer.can && offer.instead === 'change' && offer.why_not !== null) return operator ? { is: next === 'change' ? 'note' : 'change', words: offer.why_not } : null
  // Where Fix it for me isn't turned on, the platform says so only for a stop it would fix (builder/fixes.py, OFF), so no button goes missing without a word.
  if (!offer.can) return operator && offer.why_not !== null ? { is: 'note', words: offer.why_not } : null
  return operator ? { is: 'button' } : { is: 'note', words: ONLY_OPERATORS }
}

/** The stages where the platform lets someone press Deploy to live. A fix an Approver approved before Deploy to live existed reads approved, and needs no new approval. */
export const DEPLOYS: ReadonlySet<FixStage> = new Set(['ready', 'approved'])

/** Whether a fix has the stop's one main button: Fix it for me while offered, Change it in its place, Deploy to live while the platform lets this person press it, Review the fix for an Approver who didn't ask. */
export function fixLeads({ ask, stage, view, approverId }: { ask: Ask | null; stage: FixStage | null; view: Pick<FixView, 'can_deploy' | 'asked_by'> | undefined; approverId: string | null }): boolean {
  if (ask?.is === 'button' || ask?.is === 'change') return true
  if (stage !== null && DEPLOYS.has(stage)) return view?.can_deploy === true
  return stage === 'waiting' && approverId !== null && view !== undefined && view.asked_by !== approverId
}
