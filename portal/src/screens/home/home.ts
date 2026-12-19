import { andList, crossedWords, upperFirst, type Left } from './card'
import { connectorLabel, starterName } from '../../api/labels'
import type { AddressItem, CapabilitiesView, FixItem, LiveCheckItem, RepositoryMovedItem, PlannerAnswerIn, ApprovalItem, ConfirmationItem, ConnectionItem, DeclinedItem, DraftItem, FollowingUpItem, HomeOut, QuestionItem, DeployApprovalItem, StoppedItem, SettingsNewsItem, UnansweredItem, WaitingItem } from '../../api/types'
import { deployTitle } from '../drafted/drafted'
import { count, declineTail, factsOf, stageWords, withCurrentNames } from '../run/words'
import { requestKindWords, requestPath } from '../workflows/requests'
import { movedHeadline, notFoundHeadline, softwarePath } from '../software/software'
import { liveCheckLine, START_AGAIN, stopLead } from '../liveCheckWords'
import { endsWhen, lineWhen, newNamesLabel, newNamesOffer, OPEN_IN_N8N, renamingWords, runWhen, STILL_READS, TURN_IT_BACK_ON } from '../workflows/workflow'
import type { PanelItem } from '../../ui/sidePanel'
import { TEST_AGAIN } from '../run/testAgain'
import { toolOfCapability, type Tool } from './tool'

/** Where Settings holds a connection: the AI model has its own tab, and every other connection is under Systems. */
export const connectionPath = (id: string): string => (id === 'model' ? '/settings?tab=model' : '/settings?tab=systems')

export type Need =
  | { readonly kind: 'approval'; readonly key: string; readonly at: string; readonly item: ApprovalItem }
  | { readonly kind: 'connection'; readonly key: string; readonly at: string; readonly item: ConnectionItem }
  | { readonly kind: 'address'; readonly key: string; readonly at: string; readonly item: AddressItem }
  | { readonly kind: 'fix'; readonly key: string; readonly at: string; readonly item: FixItem }
  | { readonly kind: 'moved'; readonly key: string; readonly at: string; readonly item: RepositoryMovedItem }
  | { readonly kind: 'live_check'; readonly key: string; readonly at: string; readonly item: LiveCheckItem }
  | { readonly kind: 'confirmation'; readonly key: string; readonly at: string; readonly item: ConfirmationItem }
  | { readonly kind: 'deploy'; readonly key: string; readonly at: string; readonly item: DeployApprovalItem }
  | { readonly kind: 'stopped'; readonly key: string; readonly at: string; readonly item: StoppedItem }
  | { readonly kind: 'declined'; readonly key: string; readonly at: string; readonly item: DeclinedItem }
  | { readonly kind: 'unanswered'; readonly key: string; readonly at: string; readonly item: UnansweredItem }
  | { readonly kind: 'news'; readonly key: string; readonly at: string; readonly item: SettingsNewsItem }
  | { readonly kind: 'question'; readonly key: string; readonly at: string; readonly item: QuestionItem }
  | { readonly kind: 'reply'; readonly key: string; readonly at: string; readonly item: FollowingUpItem }

export interface Needs {
  readonly shown: readonly Need[]
  readonly total: number
}

const KIND_ORDER: Record<Need['kind'], number> = { stopped: 0, approval: 1, deploy: 1, question: 2, fix: 2, live_check: 2, declined: 3, unanswered: 3, connection: 4, address: 5, moved: 5, confirmation: 6, news: 6, reply: 7 }

/** Needs you is one list with no headings (ADR 0066, point 5). Inside it, what to act on comes before what to set up. */
export type NeedGroup = 'now' | 'set'

/**
 * Stops, approvals, declined test runs, requests nobody answered and replies are Do now, and so is a connection that doesn't work, because it stops every run (no AI model,
 * Jira not answering). A key that still works but runs out soon, software whose address moved, a workflow whose repository moved, and confirmations are Set up.
 */
export function groupOf(need: Need): NeedGroup {
  switch (need.kind) {
    case 'stopped':
    case 'approval':
    case 'deploy':
    case 'declined':
    case 'unanswered':
    case 'question':
    case 'fix':
    case 'live_check':
    case 'reply':
      return 'now'
    case 'connection':
      return need.item.state === 'working' ? 'set' : 'now'
    case 'address':
    case 'moved':
    case 'confirmation':
    case 'news':
      return 'set'
  }
}

const GROUP_ORDER: Record<NeedGroup, number> = { now: 0, set: 1 }

/** The keys of the rows in the order Needs you draws them. */
export const drawnKeys = (needs: readonly Need[]): string[] => [...needs].sort((a, b) => GROUP_ORDER[groupOf(a)] - GROUP_ORDER[groupOf(b)]).map((need) => need.key)

/** No AI model leads Do now, as in the prototype, because nothing that needs the model can run until it is connected. */
const rankOf = (need: Need): number => (need.kind === 'connection' && noModel(need.item) ? -1 : KIND_ORDER[need.kind])

/** When a request stops waiting for this person's yes, for the rows that ask one. */
const endsOf = (need: Need): string | null => (need.kind === 'approval' || need.kind === 'deploy' ? need.item.expires_at : null)

/** Of two requests of the same rank, the one that ends sooner leads. */
const soonerFirst = (a: Need, b: Need): number => {
  const [one, other] = [endsOf(a), endsOf(b)]
  return one === null || other === null ? 0 : one.localeCompare(other)
}

const urgentFirst = (a: Need, b: Need) =>
  GROUP_ORDER[groupOf(a)] - GROUP_ORDER[groupOf(b)] || rankOf(a) - rankOf(b) || soonerFirst(a, b) || b.at.localeCompare(a.at) || a.key.localeCompare(b.key)

export const needsTotal = (home: HomeOut) =>
  home.approvals_total +
  home.confirmations.length +
  home.deploy_approvals.length +
  home.stopped_total +
  home.fixes.length +
  home.declined_total +
  home.unanswered.length +
  home.settings_news.length +
  home.questions_for_me_total +
  home.connections.length +
  home.addresses.length +
  home.repositories_moved.length +
  home.live_checks.length +
  home.replied.length

/** What the person may decide: a run, a deploy or a setting that waits for a second Admin. Counted as `needsTotal` counts them, so Home and Approvals never disagree. */
export const approvalsTotal = (home: HomeOut) => home.approvals_total + home.deploy_approvals.length + home.confirmations.length

const DECIDED_KINDS: ReadonlySet<Need['kind']> = new Set(['approval', 'deploy', 'confirmation'])

/** Needs you's rows for a decision, in Needs you's order, with the count the rail shows. */
export function approvalNeedsOf(home: HomeOut): Needs {
  return { shown: needsOf(home).shown.filter((need) => DECIDED_KINDS.has(need.kind)), total: approvalsTotal(home) }
}

/** The runs Needs you on Workflows offers an action on, so the list of workflows under it need not offer the same run again. */
export const runsInNeeds = (home: HomeOut): ReadonlySet<string> =>
  new Set(needsOf(home).shown.flatMap((need) => (need.kind === 'approval' || need.kind === 'stopped' ? [need.item.run_id] : [])))

/** The list Needs you is made from: Do now before Set up, and inside each group the most urgent first. */
export function needsOf(home: HomeOut, limit = Infinity): Needs {
  const all: Need[] = [
    ...home.approvals.map((item): Need => ({ kind: 'approval', key: `approval:${item.approval_id}`, at: item.started_at, item })),
    ...home.connections.map((item): Need => ({ kind: 'connection', key: `connection:${item.id}`, at: item.checked_at ?? '', item })),
    ...home.fixes.map((item): Need => ({ kind: 'fix', key: `fix:${item.use_case_id}`, at: '', item })),
    ...home.addresses.map((item): Need => ({ kind: 'address', key: `address:${item.software_id}`, at: item.checked_at ?? '', item })),
    ...home.repositories_moved.map((item): Need => ({ kind: 'moved', key: `moved:${item.use_case_id}`, at: '', item })),
    ...home.live_checks.map((item): Need => ({ kind: 'live_check', key: `live_check:${item.use_case_id}`, at: item.live_check.confirmed_at, item })),
    ...home.confirmations.map((item): Need => ({ kind: 'confirmation', key: `confirmation:${item.confirmation_id}`, at: item.asked_at, item })),
    ...home.deploy_approvals.map((item): Need => ({ kind: 'deploy', key: `deploy:${item.approval_id}`, at: item.sent_at, item })),
    ...home.stopped.map((item): Need => ({ kind: 'stopped', key: `stopped:${item.run_id}`, at: item.stopped_at, item })),
    ...home.declined.map((item): Need => ({ kind: 'declined', key: `declined:${item.run_id}`, at: item.declined_at, item })),
    ...home.unanswered.map((item): Need => ({ kind: 'unanswered', key: `unanswered:${item.approval_id}`, at: item.ended_at, item })),
    ...home.settings_news.map((item): Need => ({ kind: 'news', key: `news:${item.id}`, at: item.changed_at, item })),
    ...home.questions_for_me.map((item): Need => ({ kind: 'question', key: `question:${item.question_id}`, at: item.asked_at, item })),
    ...home.replied.map((item): Need => ({ kind: 'reply', key: `reply:${item.request_id}`, at: item.latest_reply?.replied_at ?? item.asked_at, item })),
  ].sort(urgentFirst)
  return { shown: all.slice(0, limit), total: needsTotal(home) }
}

/** The requests waiting for this person’s yes, from the same list as Needs you, so the two never disagree. */
export function approvalsOf(home: HomeOut): Needs {
  return { shown: needsOf(home).shown.filter((need) => need.kind === 'approval'), total: home.approvals_total }
}

/** What waits for the yes of someone who isn’t an Operator, in the sketch’s words, for the chat’s answer and, with no full stop, their Home’s heading. */
export function approverLine(home: HomeOut): string {
  const total = needsTotal(home)
  if (total === 0) return 'Nothing needs your approval.'
  const bare = home.approvals.length === home.approvals_total && home.approvals.every((item) => item.changes === 0)
  if (total === home.approvals_total && bare) return `${count(total, 'request')} ${total === 1 ? 'waits' : 'wait'} for your approval.`
  if (total === home.approvals_total) return `${count(total, 'change')} ${total === 1 ? 'needs' : 'need'} your approval.`
  return total === 1 ? '1 thing needs you.' : `${total} things need you.`
}

/** Their Home’s heading: the same words as their answer, as a heading. */
export const approverHeading = (home: HomeOut): string => approverLine(home).replace(/\.$/, '')

export interface Suggestion {
  readonly label: string
  readonly ask: PlannerAnswerIn
  /** Answered on the page from the watchlist, with no model, instead of going to the Planner. */
  readonly local?: 'behind'
  /** The tool the chip is about, when the platform names one, so the chip can wear its mark. */
  readonly tool?: Tool
}

/** The sketch’s three chips for someone who isn’t an Operator. Each is an intent, so none asks the model. */
export const APPROVER_SUGGESTIONS: readonly Suggestion[] = [
  { label: 'What waits for me?', ask: { intent: 'needs_me' } },
  { label: 'What did I decide?', ask: { intent: 'decided' } },
  { label: 'What can you do?', ask: { intent: 'abilities' } },
]

/** The sketch’s three once software is on the watchlist. None asks the model: two are intents the platform answers, and the middle one is read from the watchlist itself. */
const WATCHED_CHIPS: readonly Suggestion[] = [
  { label: 'What needs me?', ask: { intent: 'needs_me' } },
  { label: 'Which software is behind?', ask: { text: 'Which software has a newer version?' }, local: 'behind', tool: 'list' },
  { label: 'What can you do?', ask: { intent: 'abilities' } },
]

/** The chip's tool, only when every capability the example needs belongs to the same tool. */
function toolFor(needs: readonly string[]): { tool: Tool } | Record<string, never> {
  const tools = new Set(needs.map((id) => toolOfCapability(id)))
  const [only] = tools
  return tools.size === 1 && only ? { tool: only } : {}
}

/** The platform's examples as suggestions. Its first three are Home's chips, as the registry orders them (`CHIP_EXAMPLES`). */
function examplesOf(capabilities: CapabilitiesView | undefined): Suggestion[] {
  return (capabilities?.examples ?? []).map((example) => ({
    label: example.text,
    ask: example.kind === 'learn' ? { intent: 'abilities' } : { text: example.text },
    ...toolFor(example.needs),
  }))
}

const CHIPS = 3

/**
 * The chips under the box. The team’s focus is software versioning (8 Nov 2026), so they are about the watchlist. With none
 * watched, they are the platform’s first three examples, where “What can you do?” is an intent. Until the watchlist has loaded
 * there are none, so the set never flips.
 */
export function suggestionsOf(watched: number | undefined, capabilities: CapabilitiesView | undefined): readonly Suggestion[] {
  if (watched === undefined) return []
  if (watched > 0) return WATCHED_CHIPS
  return examplesOf(capabilities).slice(0, CHIPS)
}

/**
 * The box's Examples list (Direction B's "Try the Planner", ADR 0081). An Operator sees the platform's example requests, each built
 * from what it can do now, then the questions anyone may ask. Someone who isn't an Operator sees their own three questions. Which
 * software is behind is there once something is watched, since the watchlist answers it.
 */
export function examplesListOf(operator: boolean, watched: number | undefined, capabilities: CapabilitiesView | undefined): readonly Suggestion[] {
  if (!operator) return APPROVER_SUGGESTIONS
  const requests = examplesOf(capabilities).filter((example) => !('intent' in example.ask))
  const behind = WATCHED_CHIPS.filter((chip) => chip.local === 'behind' && (watched ?? 0) > 0)
  return [
    ...requests,
    { label: 'What needs me?', ask: { intent: 'needs_me' } },
    { label: 'What did I decide?', ask: { intent: 'decided' } },
    ...behind,
    { label: 'What can you do?', ask: { intent: 'abilities' } },
  ]
}

export type Tone = 'wait' | 'bad' | 'tool' | 'info' | 'off'

export interface ItemWords {
  readonly tone: Tone
  readonly title: string
  readonly meta: string
  readonly lines: readonly string[]
  readonly note: string | null
  readonly why: string | null
}

function starterOf(item: ApprovalItem): string {
  if (item.started_by_name !== null) return starterName(item.started_by_name, item.trigger)
  return item.trigger === 'schedule' ? 'a schedule' : 'someone no longer on the list'
}

function approvalWords(item: ApprovalItem, now: Date): ItemWords {
  const tickets = item.first_changes.length === item.changes && item.first_changes.every((change) => change.operation === 'create_ticket')
  const title = item.changes === 0 ? 'A run’s next steps wait for your approval' : `${count(item.changes, tickets ? 'ticket' : 'change')} ${item.changes === 1 ? 'is' : 'are'} waiting for your approval`
  const step = item.steps > 1 ? ` · Step ${item.step + 1} of ${item.steps}` : ''
  const lines = item.first_changes.map((change) => change.title ?? `A change in ${connectorLabel(change.connector)}`)
  const unlisted = item.changes - item.first_changes.length
  return {
    tone: 'wait',
    title,
    meta: `${item.use_case_name} · Started by ${starterOf(item)}, ${runWhen(item.started_at, now)}${step}`,
    lines: unlisted > 0 ? [...lines, `and ${unlisted} more`] : lines,
    note: null,
    why: null,
  }
}

/** A change's or a fix's name is a phrase, so its row starts with a capital. A workflow's own name stays as it is written everywhere (walk, 12 Dec 2026). */
const startsAWord = (name: string): string => (/^an? (change|fix)\b/.test(name) ? upperFirst(name) : name)

/** A drafted workflow's deploy approval, in the page's own words, as the Approvers who can say yes read it. */
function deployWords(item: DeployApprovalItem): ItemWords {
  return { tone: 'wait', title: item.name, meta: deployTitle(item.kind, item.sent_by_name, item.made_by_name ?? null), lines: [], note: null, why: null }
}

type RoleKind = Extract<ConfirmationItem['kind'], 'approver' | 'admin' | 'operator'>

const ROLE_WORDS: Record<RoleKind, { readonly a: string; readonly name: string; readonly note: string | null }> = {
  approver: { a: 'an Approver', name: 'Approver', note: 'Approvers can approve changes in Jira, Teams and other systems.' },
  admin: { a: 'an Admin', name: 'Admin', note: 'Admins change Settings and confirm each other’s setup changes.' },
  operator: { a: 'an Operator', name: 'Operator', note: null },
}

const isRoleKind = (kind: ConfirmationItem['kind']): kind is RoleKind => kind in ROLE_WORDS

/** Where Settings reviews a confirmation: the address on the AI model tab, the approval control in its own section, a role on People. */
function confirmationPath(kind: ConfirmationItem['kind']): string {
  if (kind === 'model_address') return '/settings?tab=model'
  return kind === 'approval' ? '/settings?tab=approval' : '/settings?tab=people'
}

function confirmationWords(item: ConfirmationItem, now: Date): ItemWords {
  const meta = `Asked by ${item.asked_by_name}, ${runWhen(item.asked_at, now)}`
  if (isRoleKind(item.kind)) {
    const role = ROLE_WORDS[item.kind]
    const name = item.about_name ?? 'a new person'
    // Ending a role waits only when it is the asker's own (ADR 0069), so it reads as giving it up.
    const title = item.on ? `Confirm ${name} as ${role.a}` : `Confirm ${name} giving up the ${role.name} role`
    return { tone: 'tool', title, meta, lines: [], note: item.on ? role.note : null, why: null }
  }
  if (item.kind === 'approval') {
    // It is on for Ask by risk, and not for Off.
    return {
      tone: 'tool',
      title: item.on ? 'Confirm moving to Ask by risk' : 'Confirm turning approval off',
      meta,
      lines: [],
      note: `${item.on ? 'A workflow that only reads and reports could go live without an Approver.' : 'Deploy to live would no longer wait for an Approver.'} The request ends after 24 hours.`,
      why: null,
    }
  }
  return {
    tone: 'tool',
    title: 'Confirm a new AI model address',
    meta: `${item.summary} · Asked by ${item.asked_by_name}`,
    lines: [],
    note: 'Agents would send their prompts to this address. Until you confirm it, runs keep using the current model.',
    why: null,
  }
}

/** The platform lists the AI model while none is set up. Without it the Planner and every agent workflow stop, so the row says so. */
const noModel = (item: ConnectionItem): boolean => item.id === 'model' && item.state === 'not_set_up'

const NO_MODEL: ItemWords = {
  tone: 'bad',
  title: 'No AI model connected',
  meta: 'Settings, AI model',
  lines: [],
  note: 'Until a model is connected, the Planner can’t read new requests and agent workflows can’t run. Only the Software watchlist keeps going, with a simple summary.',
  why: null,
}

function connectionWords(item: ConnectionItem, now: Date): ItemWords {
  if (noModel(item)) return NO_MODEL
  const down = item.state !== 'working'
  return {
    tone: down ? 'bad' : 'wait',
    title: item.problem ?? `${item.name} needs attention`,
    meta: item.last_ok_at ? `${item.name} · Last seen working ${runWhen(item.last_ok_at, now)}` : item.name,
    lines: [],
    note: item.fix,
    why: null,
  }
}

/**
 * Why the platform turned a workflow off, and for a change made in n8n the next step its page offers an Operator, in the banner's words.
 * For a system that moved the step follows, as `movedStepOf` names it, since only the platform's answer says whether Deploy to live
 * again may be pressed.
 */
const TURNED_OFF_WHY: Readonly<Record<TurnedOff, string>> = {
  system_moved: 'A system it uses has another address or account now.',
  changed_in_n8n: 'Someone changed it in n8n outside the platform. Put it back to undo the change.',
}

/** The workflow whose next step its page's banner decides (`movedStep`): one turned off because a system it uses moved. */
export const movedStepOf = (need: Need): string | null => (need.kind === 'fix' && need.item.why === 'system_moved' ? need.item.use_case_id : null)

type TurnedOff = Extract<FixItem['why'], 'system_moved' | 'changed_in_n8n'>

const turnedOff = (why: FixItem['why']): why is TurnedOff => why === 'system_moved' || why === 'changed_in_n8n'

function fixWords(item: FixItem): ItemWords {
  if (turnedOff(item.why)) return { tone: 'bad', title: `${item.use_case_name} was turned off`, meta: 'Turned off', lines: [], note: null, why: TURNED_OFF_WHY[item.why] }
  return { tone: 'bad', title: `${item.use_case_name} needs a fix`, meta: 'Needs a fix', lines: [], note: null, why: null }
}

function movedNote(item: RepositoryMovedItem): string {
  if (item.renaming !== null) return renamingWords(item.renaming)
  const still = item.moves.length > 1 ? STILL_READS.replace('repository', 'repositories') : STILL_READS
  return `${still} ${newNamesOffer(item.moves)}`
}

function movedWords(item: RepositoryMovedItem): ItemWords {
  return { tone: 'wait', title: `${item.use_case_name} reads a repository that moved`, meta: 'Repository moved', lines: item.lines, note: movedNote(item), why: null }
}

/**
 * One row for a workflow whose write no longer fits (ADR 0067). A run the check stopped is part of this row, so it says so. The meta holds
 * what no longer fits and who can fix it, so the row and the workflow's page say the same sentence.
 */
function liveCheckWords(item: LiveCheckItem, mayOpenN8n: boolean): ItemWords {
  const title = item.run_stopped ? `${item.use_case_name} was stopped before anything ran` : `${item.use_case_name} can’t write its tickets`
  return { tone: item.run_stopped ? 'bad' : 'wait', title, meta: liveCheckLine(item.live_check, mayOpenN8n), lines: [], note: null, why: null }
}

function addressWords(item: AddressItem): ItemWords {
  return {
    tone: 'bad',
    title: item.moved_to ? movedHeadline(item.name, item.repo, item.moved_to) : notFoundHeadline(item.name, item.repo),
    meta: `Software watchlist · ${item.name}`,
    lines: [],
    note: item.moved_to ? 'Only our list changes if you use the new address.' : 'It may have moved to another repository. Remove it and add it again at its new address.',
    why: null,
  }
}

function stoppedWords(item: StoppedItem, now: Date, modelOff: boolean): ItemWords {
  // A run the live check stopped says the check's lead, as its run page does, and nothing about a retry that may stop again (ADR 0067).
  if (item.reason === 'LiveCheck' && item.live_check_words) return { tone: 'bad', title: `${item.use_case_name} stopped`, meta: runWhen(item.stopped_at, now), lines: [], note: stopLead({ result: item.live_check_result ?? 'no_answer', words: item.live_check_words }), why: null }
  return {
    tone: 'bad',
    title: `${item.use_case_name} stopped`,
    meta: runWhen(item.stopped_at, now),
    lines: [],
    note: item.retryable && modelOff ? CAN_RUN_AGAIN : null,
    why: withCurrentNames(`${item.what_happened ?? item.advice.explanation} ${item.advice.suggestion}`),
  }
}

/**
 * The person's own test run an Approver declined, with the rest of the declined record under it (spec 10.5). When the platform says a new
 * test run of the draft would make no run (`test_refused`, ADR 0061, amended 6 Dec 2026), its words say why in place of the button.
 */
function declinedWords(item: DeclinedItem, now: Date, modelOff: boolean): ItemWords {
  const tail = declineTail({ reason: item.decline_reason })
  const refused = item.test_refused ?? null
  return {
    tone: 'off',
    title: `${item.declined_by_name ?? 'An Approver'} declined your check`,
    meta: `${item.use_case_name} · ${runWhen(item.declined_at, now)}`,
    lines: [],
    note: refused !== null ? `${tail} ${refused}` : modelOff ? `${tail} ${CAN_TEST_AGAIN}` : tail,
    why: null,
  }
}

/** What an unanswered request of each kind left undone, and how to ask again (ADR 0076, section 5). A change or a fix is dropped with its request. */
const ASK_AGAIN: Readonly<Record<UnansweredItem['kind'], string>> = {
  run: 'Nothing was written. Run it again to ask again.',
  draft: 'Nothing went live. Press Deploy to live to ask again.',
  again: 'Nothing went live. Press Deploy to live again to ask again.',
  change: 'Nothing went live, and the change was dropped. Make it again to ask again.',
  fix: 'Nothing went live, and the fix was dropped. Ask for a fix again.',
}

function unansweredWords(item: UnansweredItem, now: Date): ItemWords {
  return { tone: 'off', title: 'Nobody answered in time', meta: `${startsAWord(item.name)} · ${runWhen(item.ended_at, now)}`, lines: [], note: ASK_AGAIN[item.kind], why: null }
}

/** Another Admin's change to the reminders or the backup Approvers (ADR 0076). Nothing to decide, so it only says what changed. */
function newsWords(item: SettingsNewsItem, now: Date): ItemWords {
  return { tone: 'info', title: 'The approval settings changed', meta: runWhen(item.changed_at, now), lines: [], note: item.said, why: null }
}

/** An Approver's question on a request this person made, which waits for their answer (spec 10.4). */
function questionWords(item: QuestionItem): ItemWords {
  return {
    tone: 'info',
    title: `${item.asked_by_name ?? 'An Approver'} asked you about ${item.use_case_name}`,
    meta: 'The request is still waiting for approval',
    lines: [],
    note: `“${item.text}”`,
    why: null,
  }
}

const REPLY_SHOWN = 160

function replyWords(item: FollowingUpItem, now: Date): ItemWords {
  const reply = item.latest_reply
  const said = reply ? reply.text : ''
  return {
    tone: 'info',
    title: `${reply ? reply.replied_by_name : 'The team'} replied to your ${item.kind === 'support' ? 'report' : 'request'}`,
    meta: `${requestKindWords(item.kind)} · ${reply ? runWhen(reply.replied_at, now) : runWhen(item.asked_at, now)}`,
    lines: [],
    note: said.length > REPLY_SHOWN ? `${said.slice(0, REPLY_SHOWN - 1).trimEnd()}…` : said,
    why: null,
  }
}

export function wordsOf(need: Need, now: Date, modelOff = false, mayOpenN8n = false): ItemWords {
  switch (need.kind) {
    case 'live_check':
      return liveCheckWords(need.item, mayOpenN8n)
    case 'approval':
      return approvalWords(need.item, now)
    case 'connection':
      return connectionWords(need.item, now)
    case 'address':
      return addressWords(need.item)
    case 'moved':
      return movedWords(need.item)
    case 'fix':
      return fixWords(need.item)
    case 'confirmation':
      return confirmationWords(need.item, now)
    case 'deploy':
      return deployWords(need.item)
    case 'stopped':
      return stoppedWords(need.item, now, modelOff)
    case 'declined':
      return declinedWords(need.item, now, modelOff)
    case 'unanswered':
      return unansweredWords(need.item, now)
    case 'news':
      return newsWords(need.item, now)
    case 'question':
      return questionWords(need.item)
    case 'reply':
      return replyWords(need.item, now)
  }
}

/** A row’s dot: red when something broke, amber when something waits on the person. */
export type LineTone = 'err' | 'wait'

/** One row of Needs you as the sketch writes it: what it is about in bold, then what happened, with a shorter form for the strip. */
export interface NeedLine {
  readonly tone: LineTone
  readonly subject: string
  readonly rest: string
  readonly short: string
}

const CONNECTION_STATE: Record<ConnectionItem['state'], string> = {
  working: 'needs attention',
  needs_attention: 'needs attention',
  not_answering: 'isn’t answering',
  not_set_up: 'isn’t set up',
  not_checked: 'hasn’t been checked',
}

/** "at 10:14" today, else "Wed 4 Nov at 10:14". */
const atWhen = (iso: string, now: Date): string => runWhen(iso, now).replace(/^Today, /, 'at ').replace(/^(.+), (\d+:\d+)$/, '$1 at $2')

/** "today", else the day, such as "Wed 18 Nov". */
export const onDay = (iso: string, now: Date): string => {
  const day = lineWhen(iso, now)
  return day.startsWith('Today') ? 'today' : day
}

const line = (tone: LineTone, subject: string, rest: string, short = rest): NeedLine => ({ tone, subject, rest, short })

function confirmationLine(item: ConfirmationItem): NeedLine {
  if (isRoleKind(item.kind)) {
    const role = ROLE_WORDS[item.kind]
    const name = item.about_name ?? 'A new person'
    return item.on ? line('wait', name, `waits to be confirmed as ${role.a}`, 'waits to be confirmed') : line('wait', name, `asked to give up the ${role.name} role`, 'waits to be confirmed')
  }
  if (item.kind === 'approval') return line('wait', item.asked_by_name, item.on ? 'asked to move approval to Ask by risk' : 'asked to turn approval off', 'waits to be confirmed')
  return line('wait', 'A new AI model address', 'waits to be confirmed')
}

/** When a key that still works ends. A day that passed is only what was said of it, so it never reads as expired. */
export const keyEndWords = (expiresAt: string, now: Date): string => {
  const day = onDay(expiresAt, now)
  return day !== 'today' && new Date(expiresAt) < now ? `end date was ${day}` : `expires ${day}`
}

function connectionLine(item: ConnectionItem, now: Date): NeedLine {
  if (item.state === 'working' && item.expires_at) return line('wait', `${item.name} key`, keyEndWords(item.expires_at, now))
  return line(item.state === 'working' ? 'wait' : 'err', item.name, CONNECTION_STATE[item.state])
}

/** A run's stage words after its name, as a row and the strip write them: "FastAPI release check stopped". */
const afterName = (words: string): string => words.charAt(0).toLowerCase() + words.slice(1)

const andEnds = (expiresAt: string | null, now: Date): string => (expiresAt === null ? '' : `, ends ${endsWhen(expiresAt, now)}`)

export function lineOf(need: Need, now: Date): NeedLine {
  switch (need.kind) {
    case 'stopped': {
      const stopped = afterName(stageWords(factsOf('failed'), (id) => id))
      return line('err', need.item.use_case_name, `${stopped} ${atWhen(need.item.stopped_at, now)}`, stopped)
    }
    case 'approval':
      return line('wait', need.item.use_case_name, `needs your approval${andEnds(need.item.expires_at, now)}`, 'needs your approval')
    case 'deploy':
      return line('wait', startsAWord(need.item.name), `needs your approval to go live${andEnds(need.item.expires_at, now)}`, 'needs your approval')
    case 'connection':
      return connectionLine(need.item, now)
    case 'address':
      return need.item.moved_to
        ? line('wait', need.item.name, `moved to ${need.item.moved_to} on GitHub`, 'moved')
        : line('wait', need.item.name, 'can’t be found on GitHub', 'not found')
    case 'moved':
      return line('wait', need.item.use_case_name, 'reads a repository that moved', 'repository moved')
    case 'live_check':
      return need.item.run_stopped ? line('err', need.item.use_case_name, 'was stopped before anything ran', 'stopped before anything ran') : line('wait', need.item.use_case_name, 'can’t write its tickets', 'can’t write')
    case 'fix':
      return turnedOff(need.item.why) ? line('err', need.item.use_case_name, 'was turned off', 'turned off') : line('err', need.item.use_case_name, 'needs a fix')
    case 'confirmation':
      return confirmationLine(need.item)
    case 'declined':
      return line('wait', need.item.declined_by_name ?? 'An Approver', `declined your check of ${need.item.use_case_name}`, 'declined your check')
    case 'unanswered':
      return line('wait', 'Nobody answered in time', `for ${need.item.name}`, 'nobody answered in time')
    case 'news':
      return line('wait', 'The approval settings', 'changed')
    case 'question':
      return line('wait', need.item.asked_by_name ?? 'An Approver', `asked you about ${need.item.use_case_name}`, 'asked you a question')
    case 'reply':
      return line('wait', need.item.latest_reply?.replied_by_name ?? 'The team', `replied to your ${need.item.kind === 'support' ? 'report' : 'request'}`, 'replied')
  }
}

/** `item` is set when the chat opens it in the side panel. Anywhere else it opens `to`, its page. */
export type Action =
  | { readonly kind: 'open'; readonly label: string; readonly to: string; readonly item?: PanelItem }
  | { readonly kind: 'retry'; readonly label: string; readonly runId: string }
  | { readonly kind: 'test'; readonly label: string; readonly useCaseId: string }
  | { readonly kind: 'n8n'; readonly label: string; readonly useCaseId: string }
  | { readonly kind: 'rename'; readonly label: string; readonly useCaseId: string }

const runItem = (runId: string): PanelItem => ({ kind: 'run', id: runId })
export const approvalItem = (runId: string): PanelItem => ({ kind: 'approval', id: runId })

/**
 * The buttons of an item. `moved` names the press for a workflow turned off because a system it uses moved, as `movedPress` reads
 * the platform's deploy-again answer: Turn it back on until it has answered.
 */
export function actionsOf(need: Need, modelOff = false, moved: string = TURN_IT_BACK_ON, mayOpenN8n = false): readonly Action[] {
  switch (need.kind) {
    // Our block has no button, and a person who can't open the copy has none, as the workflow's page (ADR 0066, 13 Dec amendment, point 1).
    case 'live_check':
      return need.item.live_check.fix_by === 'n8n_copy' && mayOpenN8n ? [{ kind: 'n8n', label: OPEN_IN_N8N, useCaseId: need.item.use_case_id }] : []
    case 'approval':
      return [{ kind: 'open', label: 'Review and decide', to: `/runs/${need.item.run_id}`, item: approvalItem(need.item.run_id) }]
    case 'deploy':
      return [{ kind: 'open', label: 'Review and decide', to: need.item.link }]
    case 'connection':
      return noModel(need.item)
        ? [{ kind: 'open', label: 'Connect a model', to: '/settings?tab=model' }]
        : [{ kind: 'open', label: 'See it in Settings', to: connectionPath(need.item.id), item: { kind: 'connection', id: need.item.id } }]
    case 'address':
      return [{ kind: 'open', label: 'Show it on the watchlist', to: softwarePath(need.item.software_id), item: { kind: 'software', id: need.item.software_id } }]
    case 'moved':
      return need.item.renaming === null
        ? [{ kind: 'rename', label: newNamesLabel(need.item.moves), useCaseId: need.item.use_case_id }]
        : [{ kind: 'open', label: 'Open the workflow', to: `/workflows/${need.item.use_case_id}` }]
    case 'unanswered':
      return [{ kind: 'open', label: 'Open the workflow', to: `/workflows/${need.item.use_case_id}` }]
    case 'fix':
      return [{ kind: 'open', label: fixLabel(need.item.why, moved), to: `/workflows/${need.item.use_case_id}` }]
    case 'confirmation':
      return [{ kind: 'open', label: 'Review in Settings', to: confirmationPath(need.item.kind) }]
    case 'news':
      return [{ kind: 'open', label: 'See it in Settings', to: '/settings?tab=approval' }]
    case 'stopped':
      return stoppedActions(need.item.run_id, need.item.retryable, modelOff, need.item.reason === 'LiveCheck')
    case 'declined':
      return declinedActions(need.item, modelOff)
    case 'question':
      return [{ kind: 'open', label: `Answer ${need.item.asked_by_name ?? 'the question'}`, to: `/runs/${need.item.run_id}`, item: runItem(need.item.run_id) }]
    case 'reply':
      return [{ kind: 'open', label: 'Read the reply', to: requestPath(need.item.request_id) }]
  }
}

const fixLabel = (why: FixItem['why'], moved: string): string => (why === 'system_moved' ? moved : turnedOff(why) ? TURN_IT_BACK_ON : 'See what to fix')

/** Where Open on the pinned line goes: the item's own page, which is the first thing its row offers that opens a page. */
export function openPathOf(need: Need): string {
  const open = actionsOf(need).find((action) => action.kind === 'open')
  if (need.kind === 'live_check' || need.kind === 'moved') return `/workflows/${need.item.use_case_id}`
  return open?.to ?? (need.kind === 'stopped' ? `/runs/${need.item.run_id}` : '/workflows')
}

/**
 * What opens in the side panel (spec 3.5): a stop, a declined test run or a question opens its run, a request its approval, a
 * software that can't be found its row, and a connection that needs attention its state. Anything else follows its own first action, to its page.
 */
export function panelItemOf(need: Need): PanelItem | null {
  switch (need.kind) {
    case 'approval':
      return approvalItem(need.item.run_id)
    case 'stopped':
    case 'declined':
    case 'question':
      return runItem(need.item.run_id)
    case 'address':
      return { kind: 'software', id: need.item.software_id }
    case 'connection':
      return noModel(need.item) ? null : { kind: 'connection', id: need.item.id }
    case 'confirmation':
    case 'fix':
    case 'moved':
    case 'live_check':
    case 'deploy':
    case 'unanswered':
    case 'news':
    case 'reply':
      return null
  }
}

export interface Pinned {
  readonly need: Need
  /** The rest of Needs you, so `more + 1` is the one number every place shows. */
  readonly more: number
}

/** The most urgent of the grouped needs, or null when nothing needs the person. */
export function pinnedOf(home: HomeOut): Pinned | null {
  const [need] = needsOf(home).shown
  return need === undefined ? null : { need, more: Math.max(0, needsTotal(home) - 1) }
}

/** On Home with no AI model the hero already offers Connect a model, so the model's row points to it instead of offering a second button. */
export const CONNECT_ABOVE = 'Connect one with the button above.'
export const NO_MODEL_TITLE = NO_MODEL.title
export const isModelNeed = (need: Need): boolean => need.kind === 'connection' && need.item.id === 'model'

export const CAN_RUN_AGAIN = 'Can run again once an AI model is connected.'
export const CAN_TEST_AGAIN = 'A check can start again once an AI model is connected.'

/**
 * A declined test run opens the run, and lets its owner, an Operator, try the workflow again as a new test run. With no AI model
 * that run would stop at once, so only the reading stays, and the row says why.
 */
export function declinedActions(item: DeclinedItem, modelOff = false): readonly Action[] {
  const open: Action = { kind: 'open', label: 'See the run', to: `/runs/${item.run_id}`, item: runItem(item.run_id) }
  return modelOff || (item.test_refused ?? null) !== null ? [open] : [open, { kind: 'test', label: TEST_AGAIN, useCaseId: item.use_case_id }]
}

/**
 * A stopped run offers Retry when the platform says it can be retried, and always a way to read why it stopped.
 * With no AI model a retry would fail again, so the run waits and only the reading stays (spec 5.4).
 */
export function stoppedActions(runId: string, retryable: boolean, modelOff = false, byLiveCheck = false): readonly Action[] {
  const item = runItem(runId)
  if (retryable && modelOff) return [{ kind: 'open', label: 'See the run', to: `/runs/${runId}`, item }]
  return retryable
    ? [
        { kind: 'retry', label: byLiveCheck ? START_AGAIN : 'Retry the run', runId },
        { kind: 'open', label: 'See the run', to: `/runs/${runId}`, item },
      ]
    : [{ kind: 'open', label: 'See why it stopped', to: `/runs/${runId}`, item }]
}

export function retryProblem(error: unknown, words: (error: unknown) => string): string {
  return `Could not retry the run. ${words(error)}`
}

/** What a Retry press that lost the race says: who retried the run first, by the name its log gives them. */
export function retriedFirstWords(by: string | null, me: string | undefined, nameOf: (id: string) => string): string {
  if (by === null) return 'This run isn’t stopped any more. Someone may have retried it already.'
  return `${by === me ? 'You' : upperFirst(nameOf(by))} already retried this run.`
}

export interface RowWords {
  readonly name: string
  readonly sub: string
}

function whyNotYours(item: WaitingItem): string {
  switch (item.because) {
    case 'started':
      return item.trigger === 'schedule' ? 'Your schedule started it' : 'You started it'
    case 'retried':
      return 'You retried it'
    case 'owns':
      return 'It is your workflow'
    case 'decided_earlier':
      return 'You already approved an earlier step'
  }
}

export function waitingWords(item: WaitingItem, now: Date): RowWords & { readonly to: string } {
  return {
    name: `Waiting for ${item.because === 'decided_earlier' ? 'another' : 'an'} Approver on ${item.use_case_name}`,
    sub: `${whyNotYours(item)} · ${lineWhen(item.started_at, now)}`,
    to: `/runs/${item.run_id}`,
  }
}

/** The four steps of the removed New workflow screen, which a draft saved by it still counts in. */
const OLD_DRAFT_STEPS = 4

/** `left` is what setupLeft says of the saved card, or null when the draft holds no card (an old four-step draft, or only words). */
export function draftWords(draft: DraftItem, now: Date, left?: Left | null): RowWords {
  const saved = `Last saved ${runWhen(draft.saved_at, now)}.`
  const why =
    left === undefined
      ? draft.step === null
        ? ''
        : `Step ${draft.step} of ${OLD_DRAFT_STEPS}. `
      : left === null
        ? 'Only your words are saved. '
        : left.choices.length > 0
          ? `Needs ${andList(left.choices)}. `
          : left.leftOut.length > 0
            ? `${crossedWords(left.leftOut.length)} `
            : 'Nothing is unclear. '
  return { name: draft.name ?? 'New workflow', sub: `${why}${saved}` }
}

