import type { DraftedApprovalView, DraftedItemView, DraftedSetUpView, DraftedWorkflowView, DraftSettingView, N8nBlockView, UseCaseState } from '../../api/types'
import { runWhen } from '../workflows/times'
import { BLOCK_ICON, type Station } from '../run/runModel'
import type { StageTone } from '../run/words'
import { DECLINED, WAITING } from '../run/approvalWords'

export interface PillWords {
  readonly label: string
  readonly tone: StageTone | 'on'
}

/** The title while the drafter has no name for the workflow yet. */
export const DRAFTING_TITLE = 'Drafting it as an n8n workflow'

/** The quiet link on a card that sends its words to the drafter (ADR 0053, item 5). */
export const ANY_BLOCK = 'Build it with any n8n block'

const DRAFTING: PillWords = { label: 'Drafting', tone: 'new' }
/** Draft: a drafted workflow before its check is asked for, and a saved card on Workflows. */
export const DRAFT: PillWords = { label: 'Draft', tone: 'quiet' }
const IN_N8N: PillWords = { label: 'In n8n', tone: 'quiet' }
const ON: PillWords = { label: 'On', tone: 'on' }
const PAUSED: PillWords = { label: 'Paused', tone: 'quiet' }
const DISCARDED: PillWords = { label: 'Discarded', tone: 'quiet' }

/**
 * The one pill, on the card and wherever the drafted workflow is listed. While its one-time check waits or was declined, the approval's
 * own pill, as its approval page shows it to the person who asked. Once approved, it reads as the workflow it was set up as (`life`):
 * a Draft until that is on or paused. A draft that could not be made has none, and is never listed.
 */
export function draftedPill(state: DraftedItemView['state'], inN8n?: boolean, life?: UseCaseState): PillWords
export function draftedPill(state: DraftedWorkflowView['state'], inN8n?: boolean, life?: UseCaseState): PillWords | null
export function draftedPill(state: DraftedWorkflowView['state'], inN8n = false, life?: UseCaseState): PillWords | null {
  switch (state) {
    case 'drafting':
      return DRAFTING
    case 'draft':
      return inN8n ? IN_N8N : DRAFT
    case 'approved':
      return life === 'on' ? ON : life === 'paused' || life === 'changed_outside' ? PAUSED : DRAFT
    case 'waiting':
      return WAITING
    case 'declined':
      return DECLINED
    case 'not_drafted':
      return null
    case 'discarded':
      return DISCARDED
  }
}

/** The one-time check, one line on the card (ADR 0053, item 3): an Approver's yes to this exact version before it first runs. */
export const ONE_TIME_CHECK = 'An Approver checks it once before it first runs.'
export const checkedOnceWords = (by: string): string => `${by} checked it once.`
export const WAITING_FOR_CHECK = 'Waiting for an Approver to check it.'
/** A version changed after its check, in the platform's own words (`CHANGED`), which name the button beside them. */
export const CHANGED_SINCE_CHECK = 'Changed since it was approved. Press Turn on to ask for the check again.'
/** After the check, Turn on works as on any set-up card. */
export const TURN_ON_NOW = 'Press Turn on. I do a test run, which writes nothing, and turn it on if the test passes.'

/** The heading of a draft the drafter couldn't make, which its words then don't say again. */
export const NOT_DRAFTED_TITLE = 'I couldn’t draft that'

export const draftedTitle = (view: Pick<DraftedWorkflowView, 'name' | 'state'>): string =>
  view.name ?? (view.state === 'drafting' ? DRAFTING_TITLE : view.state === 'not_drafted' ? NOT_DRAFTED_TITLE : 'The n8n workflow')

/** Why a draft wasn't made, past the words its heading already says. Empty when they are all it says. */
export const notDraftedWords = (said: string | null): string => (said ?? '').replace(/^\s*I couldn['’]t draft that\.?\s*/i, '')

export const revisionWords = (revision: number): string => `Revision ${String(revision)}`

/** Where a drafted workflow's card opens again: Home, which puts it in the chat. */
export const draftedPath = (draftedId: string): string => `/?drafted=${encodeURIComponent(draftedId)}`

/** A drafted workflow's row on Workflows: its name, and when it was saved or sent, in the card's own words. Its pill says the rest. */
export function draftedRowWords(item: DraftedItemView, now: Date): { readonly name: string; readonly sub: string } {
  const saved = `Last saved ${runWhen(item.saved_at, now)}.`
  const sub = item.state === 'waiting' ? `Sent for approval ${runWhen(item.sent_at ?? item.saved_at, now)}.` : item.state === 'approved' ? SETTING_UP : saved
  return { name: draftedTitle(item), sub }
}

/** An older revision's card settles into this one line, so only the newest card asks anything. */
export const settledWords = (revision: number, newest: number): string => `${revisionWords(revision)}. ${revisionWords(newest)} is below.`

export const IN_N8N_WORDS = 'Open in the sandbox editor, with practice keys only.'
export const inN8nByWords = (name: string): string => `${name} has it open in the sandbox.`

export const EDIT_IN_SANDBOX = 'Edit in the sandbox'
export const DONE_IN_SANDBOX = 'Done in the sandbox'
export const STOP_EDITING = 'Stop editing'
export const SURE_STOP_EDITING = 'Stop editing? What you changed in the sandbox isn’t kept.'

/** Discard sits last on a draft its drafter may drop, and asks first, in Stop editing's way. */
export const DISCARD = 'Discard'
export const KEEP_THE_DRAFT = 'Keep the draft'
export const YES_DISCARD = 'Yes, discard it'
export const DISCARDED_WORDS = 'Discarded. Nothing was set up.'
export const sureDiscard = (view: Pick<DraftedWorkflowView, 'state'>): string =>
  view.state === 'waiting' ? 'Discard this draft? Its waiting approval is withdrawn, and you can’t get it back.' : 'Discard this draft? You can’t get it back.'
const SANDBOX_BUILDING = 'Building it in the sandbox.'
const SANDBOX_BUILT = 'Built in the sandbox. It has only practice keys, which are fake logins, so nothing there reaches a real system.'
const SANDBOX_NO_ANSWER = 'The sandbox didn’t answer.'
const REFUSED_ADVICE = 'Ask for a change and say what to do differently.'
/** The platform's words when it won't send a draft because the sandbox didn't answer. Try again stands in their place. */
export const SANDBOX_DIDNT_ANSWER = "The sandbox didn't answer. Try again."

export interface SandboxLine {
  readonly words: string
  readonly refused: boolean
}

/** Where the draft stands in the sandbox n8n (ADR 0058), as the platform reports it. Nothing where there is no sandbox, or it has no say now. */
export function sandboxLine(view: Pick<DraftedWorkflowView, 'state' | 'sandbox'>): SandboxLine | null {
  const sandbox = view.sandbox
  if (view.state !== 'draft' || sandbox === null || sandbox === undefined) return null
  switch (sandbox.state) {
    case 'building':
      return { words: SANDBOX_BUILDING, refused: false }
    case 'built':
      return { words: SANDBOX_BUILT, refused: false }
    case 'not_answered':
      return { words: SANDBOX_NO_ANSWER, refused: false }
    case 'refused': {
      const said = sandbox.findings.map((finding) => `n8n said: “${finding.replace(/\.$/, '')}”.`).join(' ')
      const first = sandbox.sent_back ? 'The sandbox refused it, even after I tried a fix.' : 'The sandbox refused it.'
      return { words: `${first} ${said} ${REFUSED_ADVICE}`, refused: true }
    }
    case 'removed':
    case 'unavailable':
      return null
  }
}

/** Whether Try again stands where Turn on would be: the platform won't send the draft because the sandbox didn't answer, and nothing else stops it first. */
export const sandboxTryAgain = (view: Pick<DraftedWorkflowView, 'sandbox' | 'why_not_send'>): boolean => view.sandbox?.state === 'not_answered' && view.why_not_send === SANDBOX_DIDNT_ANSWER

/** What a draft open in n8n says at the left of its foot: how to use it for the person who opened it, and who has it for anyone else. Null when it is not open there. */
export function inN8nWords(view: Pick<DraftedWorkflowView, 'state' | 'in_n8n'>): string | null {
  const held = view.in_n8n
  if (held === null || view.state !== 'draft') return null
  return held.editor_url === null ? inN8nByWords(held.by_name) : IN_N8N_WORDS
}

/** The setting the server asks now, or null. */
export const questionOf = (view: DraftedWorkflowView): DraftSettingView | null => view.settings.find((setting) => setting.id === view.question) ?? null

export const guessesOf = (view: DraftedWorkflowView): DraftSettingView[] => view.settings.filter((setting) => setting.mark === 'guessed')

/** Needed settings that cannot be answered now, such as a write key an Operator adds later. */
export const waitingOf = (view: DraftedWorkflowView): DraftSettingView[] => view.settings.filter((setting) => setting.mark === 'needed' && setting.waits !== null)

export const typedPlaceholder = (kind: DraftSettingView['kind']): string => (kind === 'run_time' ? 'Like 7:45 or 6pm' : 'Type it here')

/**
 * The small step line: the blocks in the order a run meets them, with Start from the Portal left out, since it is a second way to
 * start the same steps, and Record the run, which the platform puts after every trigger.
 */
export function stationsOf(blocks: readonly N8nBlockView[]): Station[] {
  return blocks
    .filter((block) => block.kind !== 'start' && block.kind !== 'record')
    .map((block, index) => ({
      key: `${String(index)}:${block.name}`,
      spot: block.kind === 'ask' ? { at: 'gate' } : block.kind === 'write' ? { at: 'write' } : { at: 'agent', index },
      label: block.name,
      icon: BLOCK_ICON[block.kind],
      agent: null,
      state: 'todo',
      face: 'idle',
      under: null,
    }))
}

/** What the check added, or null when it added nothing. */
export function addedWords(added: number): string | null {
  if (added <= 0) return null
  return `Added ${String(added)} ${added === 1 ? 'thing' : 'things'} every workflow needs.`
}

export const flagsWords = (flags: number): string => `${String(flags)} ${flags === 1 ? 'flag' : 'flags'}.`

export const CANCELLED_WAITING_WORDS = 'This revision cancelled the waiting approval.'

export const lowerFirst = (words: string): string => words.charAt(0).toLowerCase() + words.slice(1)

export const declinedWords = (approval: DraftedApprovalView | null): string => {
  const by = approval?.decided_by ?? null
  const why = approval?.reason ?? null
  const head = by === null ? 'Declined' : `Declined by ${by}`
  return `${head}${why === null ? '' : `: ${lowerFirst(why)}`}. Nothing was set up.`
}

export const approvedWords = (approval: DraftedApprovalView | null): string => (approval?.decided_by ? `Approved by ${approval.decided_by}.` : 'Approved.')

export type SetUpLine =
  | { readonly kind: 'setting_up'; readonly words: string }
  | { readonly kind: 'set_up'; readonly words: string; readonly useCaseId: string | null }
  | { readonly kind: 'failed'; readonly words: string }
  | { readonly kind: 'refused'; readonly words: string }

/** Where an approved draft stands, in the words the card and the approval page both use. */
export const SETTING_UP = 'Setting it up in n8n.'

export function setUpLine(setUp: DraftedSetUpView): SetUpLine {
  if (setUp.state === 'setting_up') return { kind: 'setting_up', words: SETTING_UP }
  if (setUp.state === 'set_up') return { kind: 'set_up', words: 'Set up as a draft.', useCaseId: setUp.use_case_id }
  return { kind: setUp.state, words: setUp.words ?? (setUp.state === 'failed' ? 'n8n didn’t take it.' : CHANGED_SINCE_CHECK) }
}

/** The words above the box while a change is being asked for. */
export const changingWords = (name: string, revision: number): string => `Changing “${name}”, ${lowerFirst(revisionWords(revision))}`

export const CHANGE_PLACEHOLDER = 'Say what to change, like “post at 9 instead”'
