import type { ExplainTouch, DeployAgainView, DeployApprovalView, DeployNeedsView, DraftedApprovalView, DraftedItemView, DeployView, ExplainFlag, DraftedWorkflowView, DraftSettingView, N8nBlockView, UseCaseState } from '../../api/types'
import { runWhen } from '../workflows/times'
import { BLOCK_ICON, type Station } from '../run/runModel'
import { andList, type StageTone } from '../run/words'
import { WAITING } from '../run/approvalWords'
import { STATE_LABEL } from '../workflows/stateWords'

/** The platform's own words with each straight apostrophe curled, as every other word on the page has it. */
export const curly = (words: string): string => words.replaceAll("'", '’')

export interface PillWords {
  readonly label: string
  readonly tone: StageTone | 'on'
}

/** The title while the drafter has no name for the workflow yet. */
export const DRAFTING_TITLE = 'Drafting your workflow'

/** The quiet link on a card that sends its words to the drafter (ADR 0053, item 5). */
export const ANY_BLOCK = 'Build it with any n8n block'

/** Drafting and Deploying are passing moments of a draft (ADR 0066): the word stays Draft, the tone says it is moving, and the line says which. */
const DRAFTING: PillWords = { label: STATE_LABEL.draft, tone: 'new' }
/** Draft: a drafted workflow before its check is asked for, and a saved card on Workflows. */
export const DRAFT: PillWords = { label: STATE_LABEL.draft, tone: 'quiet' }
const DEPLOYING_PILL: PillWords = { label: STATE_LABEL.draft, tone: 'wait' }
export const LIVE: PillWords = { label: STATE_LABEL.live, tone: 'on' }
const PAUSED: PillWords = { label: STATE_LABEL.paused, tone: 'quiet' }
/** Turned off by the platform is Paused too, in the bad tone, and its line says why (ADR 0066, point 3). */
const TURNED_OFF: PillWords = { label: STATE_LABEL.paused, tone: 'bad' }
const DISCARDED: PillWords = { label: 'Discarded', tone: 'quiet' }

/**
 * The one pill, on the card and wherever the drafted workflow is listed. While its one-time check waits, the approval's own pill, as
 * its approval page shows it to the person who asked. A declined draft is still a Draft (W16h A2): its line says who declined it. Once deployed, it reads as the workflow it went live as (`life`):
 * Live, unless that is paused since. A draft that could not be made has none, and is never listed.
 */
export function draftedPill(state: DraftedItemView['state'], life?: UseCaseState): PillWords
export function draftedPill(state: DraftedWorkflowView['state'], life?: UseCaseState): PillWords | null
export function draftedPill(state: DraftedWorkflowView['state'], life?: UseCaseState): PillWords | null {
  switch (state) {
    case 'drafting':
      return DRAFTING
    case 'draft':
      return DRAFT
    case 'deploying':
      return DEPLOYING_PILL
    case 'deployed':
      return life === 'paused' ? PAUSED : life === 'changed_outside' ? TURNED_OFF : life === 'draft' ? DRAFT : LIVE
    case 'waiting':
      return WAITING
    case 'declined':
      return DRAFT
    case 'not_drafted':
      return null
    case 'discarded':
      return DISCARDED
  }
}

/** The heading of a draft the drafter couldn't make, which its words then don't say again. */
export const NOT_DRAFTED_TITLE = 'I couldn’t draft that'
export const REQUEST_DETAILS = 'Include what starts the workflow, which app to use and the result you need.'

export const needsBookingSystem = (view: Pick<DraftedWorkflowView, 'state' | 'missing'>): boolean =>
  view.state === 'not_drafted' && view.missing === 'booking_system'

export const draftedTitle = (view: Pick<DraftedWorkflowView, 'name' | 'state' | 'missing'>): string =>
  needsBookingSystem(view) ? 'Which booking system should the workflow use?' :
    view.name ?? (view.state === 'drafting' ? DRAFTING_TITLE : view.state === 'not_drafted' ? NOT_DRAFTED_TITLE : 'The n8n workflow')

/** Why a draft wasn't made, past the words its heading already says. Empty when they are all it says. */
export const notDraftedWords = (said: string | null): string => (said ?? '').trim().replace(/^I couldn['’]t draft that\b\.?\s*/i, '')

export const revisionWords = (revision: number): string => `Revision ${String(revision)}`

/** Where a drafted workflow's card opens again: Home, which puts it in the chat. */
export const draftedPath = (draftedId: string): string => `/?drafted=${encodeURIComponent(draftedId)}`

/** A waiting draft's row for whoever may decide it, in the words of its row in Home's Needs you. */
export const YOURS_TO_DECIDE = 'Needs your approval to go live.'

/** Where a drafted workflow's row on Workflows leads: the approval, for whoever may decide it now, as Home's row does, else its card. */
export const draftedRowPath = (item: Pick<DraftedItemView, 'drafted_id' | 'approval_to_decide'>): string =>
  item.approval_to_decide ? `/deploy-approvals/${encodeURIComponent(item.approval_to_decide)}` : draftedPath(item.drafted_id)

/** A drafted workflow's row on Workflows: its name, and when it was saved or sent, in the card's own words. Its pill says the rest. */
export function draftedRowWords(item: DraftedItemView, now: Date): { readonly name: string; readonly sub: string } {
  const saved = `Last saved ${runWhen(item.saved_at, now)}.`
  const sub =
    item.state === 'waiting'
      ? item.approval_to_decide
        ? YOURS_TO_DECIDE
        : `Sent for approval ${runWhen(item.sent_at ?? item.saved_at, now)}.`
      : item.state === 'deploying'
        ? DEPLOYING
        : item.state === 'drafting'
          ? DRAFTING_NOW
          : item.state === 'declined'
            ? declinedHead(item.declined_by ?? null, item.reason ?? null)
            : item.in_n8n
              ? `${OPEN_FOR_EDITING} ${saved}`
              : saved
  return { name: draftedTitle(item), sub }
}

/** An older revision's card settles into this one line, so only the newest card asks anything. */
export const settledWords = (revision: number, newest: number): string => `${revisionWords(revision)}. ${revisionWords(newest)} is below.`

export const IN_N8N_WORDS = 'Open in n8n, with practice keys only.'
/** The page draws the revision its deploy moved. A newer one waits on its card, whose Deploy to live puts it into the same workflow (W16h A1). */
export const newerRevisionWords = (revision: number): string => `Revision ${String(revision)} is newer than this page. Deploy it from its card.`
export const OPEN_THE_DRAFT = 'Open the draft'
export const inN8nByWords = (name: string): string => `${name} has it open in the sandbox.`

export const EDIT_IN_SANDBOX = 'Edit in the sandbox'
export const DONE_IN_SANDBOX = 'Done in the sandbox'
/** The one button on a draft open in the sandbox: it reads the copy back (ADR 0066, amended 13 Dec 2026, point 6). */
export const DONE = 'Done in n8n'
export const STOP_EDITING = 'Stop editing'
export const SURE_STOP_EDITING = 'Stop editing? What you changed in the sandbox isn’t kept.'

/** Discard sits last on a draft its drafter may drop, and asks first, in Stop editing's way. */
export const DISCARD = 'Discard'
export const KEEP_THE_DRAFT = 'Keep the draft'
export const KEEP_THE_CHANGE = 'Keep the change'
export const YES_DISCARD = 'Yes, discard it'
export const DISCARDED_WORDS = 'Discarded. Nothing went live.'
export const sureDiscard = (view: Pick<DraftedWorkflowView, 'state'>): string =>
  view.state === 'waiting' ? 'Discard this draft? Its waiting approval is withdrawn, and you can’t get it back.' : 'Discard this draft? You can’t get it back.'
const SANDBOX_BUILDING = 'Building it in the sandbox.'
const SANDBOX_BUILT = 'Built in the sandbox. It has only practice keys, which are fake logins, so nothing there reaches a real system.'
const SANDBOX_NO_ANSWER = 'The sandbox didn’t answer.'
const REFUSED_ADVICE = 'Ask for a change and say what to do differently.'
/** The platform's words when it won't deploy a draft because the sandbox didn't answer. Try again stands in their place. */
export const SANDBOX_DIDNT_ANSWER = 'The sandbox didn’t answer. Try again.'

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

/** Whether Try again stands where Deploy to live would be: the platform won't deploy the draft because the sandbox didn't answer, and nothing else stops it first. */
export const sandboxTryAgain = (view: Pick<DraftedWorkflowView, 'sandbox' | 'why_not_deploy'>): boolean => view.sandbox?.state === 'not_answered' && view.why_not_deploy !== null && curly(view.why_not_deploy) === SANDBOX_DIDNT_ANSWER

/** What a draft open in n8n says at the left of its foot: how to use it for the person who opened it, and who has it for anyone else. Null when it is not open there. */
export function inN8nWords(view: Pick<DraftedWorkflowView, 'state' | 'in_n8n'>): string | null {
  const held = view.in_n8n
  if (held === null || view.state !== 'draft') return null
  if (held.editor_url === null) return inN8nByWords(held.by_name)
  return held.by_name ? `${held.by_name} has it open in n8n, with practice keys only.` : IN_N8N_WORDS
}

/** The setting the server asks now, or null. */
export const questionOf = (view: DraftedWorkflowView): DraftSettingView | null => view.settings.find((setting) => setting.id === view.question) ?? null

/** Guesses the Planner made itself. A team default is a guess too, but it gathers into the Defaults row. */
export const guessesOf = (view: DraftedWorkflowView): DraftSettingView[] => view.settings.filter((setting) => setting.mark === 'guessed' && setting.how !== 'default' && setting.kind !== 'ask_above' && setting.kind !== 'tell')

/** Where each Tell posts. Its row stays, with Change, however the place was given, as the words that named it may be misread. */
export const tellsOf = (view: DraftedWorkflowView): DraftSettingView[] => view.settings.filter((setting) => setting.kind === 'tell' && setting.mark !== 'needed')

export const defaultsOf = (view: DraftedWorkflowView): DraftSettingView[] => view.settings.filter((setting) => setting.mark === 'guessed' && setting.how === 'default' && setting.kind !== 'ask_above')

/** The Approval step rows: when each Ask an Approver step asks (ADR 0070, section 5). The one the platform asks now is the question, not a row. */
export const askRowsOf = (view: DraftedWorkflowView): DraftSettingView[] => view.settings.filter((setting) => setting.kind === 'ask_above' && setting.id !== view.question)

/** Places the person pasted a link to. Each is filled in from the link and can be changed. */
export const linksOf = (view: DraftedWorkflowView): DraftSettingView[] => view.settings.filter((setting) => setting.mark === 'filled' && setting.how === 'link' && setting.kind !== 'ask_above')

/** What a place is called in words, and what a link to one looks like. Only these three can be pasted. */
export const PLACE_WORDS: Readonly<Partial<Record<DraftSettingView['kind'], { readonly noun: string; readonly example: string }>>> = {
  jira_project: { noun: 'Jira project', example: 'https://codesparks.atlassian.net/jira/software/projects/SUP/boards/1' },
  confluence_page: { noun: 'Confluence page', example: 'https://codesparks.atlassian.net/wiki/spaces/SUP/pages/4821/Release+notes' },
  repository: { noun: 'GitHub repository', example: 'https://github.com/langchain-ai/langgraph' },
}

export const PASTE_A_LINK = 'Paste a link'
export const USE_LINK = 'Use link'
export const DEFAULTS_KEY = 'Defaults'
export const DEFAULTS_WORDS = 'Filled in from your team’s defaults. Change any of them.'
export const FROM_YOUR_LINK = 'From your link.'

/** Needed settings that cannot be answered now, such as a write key an Admin adds later. */
export const waitingOf = (view: DraftedWorkflowView): DraftSettingView[] => view.settings.filter((setting) => setting.mark === 'needed' && setting.waits !== null && setting.kind !== 'ask_above')

export const typedPlaceholder = (kind: DraftSettingView['kind']): string => (kind === 'run_time' ? 'Like 7:45 or 6pm' : 'Type it here')

/** The small step line of a draft, and the steps nothing leads into, which it draws no link into. */
export interface StepLine {
  readonly stations: Station[]
  readonly unjoined: ReadonlySet<string>
}

/** The blocks a block leads to, through Record the run, which the platform puts after every trigger. */
function ledTo(name: string, byName: ReadonlyMap<string, N8nBlockView>, seen: Set<string> = new Set()): string[] {
  const block = byName.get(name)
  if (block === undefined || seen.has(name)) return []
  seen.add(name)
  return block.next.flatMap(({ to }) => (byName.get(to)?.kind === 'record' ? ledTo(to, byName, seen) : [to]))
}

/**
 * The small step line: the blocks in the order a run meets them, with Record the run left out, and Start from the Portal left
 * out where it is a second way to start the steps a trigger starts. It shows where a person wired it to a step no trigger starts.
 * A link is drawn only where the step before really leads into the next, so a block left unconnected in n8n never reads as joined (walk 8, major 3; walk 9, m3).
 */
export function stepLineOf(blocks: readonly N8nBlockView[]): StepLine {
  const byName = new Map(blocks.map((block) => [block.name, block]))
  const others = blocks.filter((block) => block.kind !== 'start' && block.kind !== 'record')
  const started = new Set(others.flatMap((block) => ledTo(block.name, byName)))
  const shown = blocks.filter((block) => block.kind !== 'record' && (block.kind !== 'start' || ledTo(block.name, byName).some((to) => !started.has(to))))
  const reached = new Set(shown.flatMap((block) => ledTo(block.name, byName)))
  // A block nothing reaches and that leads nowhere sits last, so the line reads from the real start (walk 9, m3).
  const alone = (block: N8nBlockView): boolean => !reached.has(block.name) && ledTo(block.name, byName).length === 0
  const ordered = [...shown.filter((block) => !alone(block)), ...shown.filter(alone)]
  const stations = ordered.map(
    (block, index): Station => ({
      key: `${String(index)}:${block.name}`,
      spot: block.kind === 'ask' ? { at: 'gate' } : block.kind === 'write' ? { at: 'write' } : { at: 'agent', index },
      label: block.name,
      icon: BLOCK_ICON[block.kind],
      agent: null,
      state: 'todo',
      face: 'idle',
      under: null,
    }),
  )
  // A link is drawn only where the step before it really leads into it.
  const unjoined = stations.filter((_, index) => index === 0 || !ledTo(ordered[index - 1]!.name, byName).includes(ordered[index]!.name))
  return { stations, unjoined: new Set(unjoined.map((station) => station.key)) }
}

/** What the check added, or null when it added nothing. */
export function addedWords(added: number): string | null {
  if (added <= 0) return null
  return `Added ${String(added)} ${added === 1 ? 'thing' : 'things'} every workflow needs.`
}

/**
 * How many risk notes a version has, as the card and the deploy page say it. Risk notes never stop a version, so the count is a sentence, not a warning.
 * None means the checker added no note, never that the version is safe or was tested, so it says only that.
 */
export const riskyWords = (risky: number): string => (risky === 0 ? 'No extra risk notes.' : `${String(risky)} ${risky === 1 ? 'thing looks' : 'things look'} risky.`)

/** What the version can still change or post, beside a count of no risk notes, so no risk note never reads as nothing happens. Null when it only reads. */
export function changesWords(touches: readonly ExplainTouch[]): string | null {
  const said = touches.filter((touch) => touch.action !== 'reads').map((touch) => touch.phrase.map((piece) => piece.text).join(''))
  const unique = [...new Set(said)]
  return unique.length === 0 ? null : `It ${andList(unique)}.`
}

/** The report's risk notes: what looks risky, where and why. Every other kind of finding is a stop, a fix made for the person or a question, said elsewhere. */
export const riskNotes = (flags: readonly ExplainFlag[]): ExplainFlag[] => flags.filter((flag) => flag.clears === 'note')

/** Said once above the Approver's decision when a system the workflow posts to or changes isn't connected, so the page never reads as if it all works. */
export const NOT_CONNECTED_RISK = 'Posts nothing yet'

/**
 * What a system that isn't connected means for this workflow: "Teams isn’t connected, so it won’t post anything yet." Null when every system
 * it posts to or changes is connected. Built from the report's own facts, so no page decides it by itself.
 */
export function notConnectedWords(touches: readonly ExplainTouch[]): string | null {
  const gone = touches.filter((touch) => touch.not_connected && touch.system !== null)
  if (gone.length === 0) return null
  const names = [...new Set(gone.map((touch) => touch.system ?? ''))]
  const first = names[0] ?? ''
  const many = names.length > 1 || first.includes(' and ')
  const said = names.map((name, index) => (index === 0 ? name.charAt(0).toUpperCase() + name.slice(1) : name)).join(' and ')
  const verb = gone.every((touch) => touch.action === 'posts') ? 'post' : 'change'
  return `${said} ${many ? 'aren’t' : 'isn’t'} connected, so it won’t ${verb} anything yet.`
}

export const CANCELLED_WAITING_WORDS = 'This revision cancelled the waiting approval.'

export const lowerFirst = (words: string): string => words.charAt(0).toLowerCase() + words.slice(1)

export const NOTHING_WENT_LIVE = 'Nothing went live.'

/** What an ended deploy says: its own words, then that nothing went live unless they already say it. */
export const endedWords = (words: string | null): string =>
  words === null ? NOTHING_WENT_LIVE : /(never|nothing) went live/i.test(words) ? words : `${words} ${NOTHING_WENT_LIVE}`

/** Who declined a deploy and why, in the Approver's own words: one wording on the card, the list and the approval page (W16h A2). */
const declinedHead = (by: string | null, why: string | null): string => `${by === null ? 'An Approver' : by} declined it${why === null ? '' : `: ${why}`}.`

export const declinedWords = (approval: Pick<DraftedApprovalView, 'decided_by' | 'reason'> | null, reason: string | null = null): string =>
  `${declinedHead(approval?.decided_by ?? null, approval?.reason ?? reason)} ${NOTHING_WENT_LIVE}`

/** An approval that ended with no yes and no no, in the words the card and the approval page both use. */
export const GONE_WORDS = {
  expired: `No one answered in time. ${NOTHING_WENT_LIVE}`,
  withdrawn: `Withdrawn, because the draft was discarded. ${NOTHING_WENT_LIVE}`,
  replaced: `A newer revision replaced this one. ${NOTHING_WENT_LIVE}`,
} as const

export const DEPLOY_TO_LIVE = 'Deploy to live'
export const APPROVE_AND_DEPLOY = 'Approve and deploy'
/** The first of two Approvers' button: their yes asks the second, and puts nothing live (ADR 0070, section 3). */
export const APPROVE_THEN_ANOTHER = 'Approve and ask a second'
export const WHO_APPROVES_EACH_RUN = 'Who approves each run'
export const WHO_APPROVES_A_PROPOSAL = 'Who approves changes'
/** For a step that asks only above a number of records (ADR 0070, section 5), which may ask nobody on a run. */
export const whoApprovesAbove = (records: number): string => `Who approves above ${records} ${records === 1 ? 'record' : 'records'}`
/** What an Ask an Approver step after a proposal does, said once for the workflow page and the Approver's page (principle 7). */
export const proposalRule = (): string =>
  `A run that proposes a change waits for that yes, and Approvers get a notice in Teams. A run that proposes nothing isn’t asked and skips the steps after Yes.`
export const ON_PRACTICE_SYSTEMS = 'On practice copies'

/** Who says yes on each run at the workflow's Ask an Approver step, as the workflow page says it, for the person who sent the draft. */
export const askWho = (approvers: number, sentBy: string): string =>
  approvers === 1 ? `Any Approver but ${sentBy}, in the Portal.` : `${approvers} Approvers but ${sentBy}, one after the other, in the Portal.`

export const WAITING_FOR_APPROVER = 'Waiting for an Approver. You can’t approve your own draft.'
export const APPROVAL_OFF_WORDS = 'Approval is off, so it goes live as soon as you deploy it.'
/** The lines that say what a Draft pill no longer does (ADR 0066, point 3). */
const DRAFTING_NOW = 'It’s being drafted now.'
const OPEN_FOR_EDITING = 'Open for editing in n8n.'
export const DEPLOYING = 'It’s being deployed to live now.'
/** How a version nobody had to approve went live, on its card and its workflow's page (ADR 0070, section 6). */
export const LIVE_UNASKED = 'Deployed to live without an Approver, as it only reads and reports.'
const TEST_PASSED = 'The check passed, so it’s live.'
const DID_NOT_FINISH = 'It didn’t finish going live.'
const NOT_TAKEN = 'n8n didn’t take it.'

/**
 * The heading of a deploy approval page, and of its row in Needs you: whose draft it is, and who sent it when someone else pressed
 * Deploy to live (walk, 12 Dec 2026). A fix or a change names no draft, so its sender stands in.
 */
export const deployFrom = (sentBy: string, madeBy: string | null = null): string =>
  madeBy === null || madeBy === sentBy ? `Deploy to live, from ${sentBy}’s draft` : `Deploy to live, from ${madeBy}’s draft, sent by ${sentBy}`

/** The title of a fix's deploy approval page and of its Needs you row, in one place (I26). */
export const deployOfAFix = (askedBy: string): string => `Deploy to live, a fix from ${askedBy}’s request`
/** The same for a change to a live workflow. */
export const deployOfAChange = (madeBy: string): string => `Deploy to live, a change from ${madeBy}’s sandbox copy`

/** A deploy approval's title by what it asks about, as its page and its row in Needs you both say it. */
export function deployTitle(kind: 'draft' | 'change' | 'fix' | 'again', sentBy: string, madeBy: string | null): string {
  switch (kind) {
    case 'again':
      return AGAIN_TITLE
    case 'change':
      return deployOfAChange(madeBy ?? sentBy)
    case 'fix':
      return deployOfAFix(madeBy ?? sentBy)
    case 'draft':
      return deployFrom(sentBy, madeBy)
  }
}

export interface DeployLine {
  readonly tone: 'said' | 'ok' | 'note'
  readonly words: string
  /** Once the workflow is on, the way to it. */
  readonly useCaseId?: string | null
}

type Needs = DeployNeedsView | null | undefined

type RiskReason = DeployNeedsView['reasons'][number]

/** One reason in words: “Remove the old page” deletes something. A system has no quotes, and Teams posts names no block. */
const reasonWords = ({ about, because, words }: RiskReason): string => (about === null ? words : because === 'connected_by_a_party' ? `${about} ${words}` : `“${about}” ${words}`)

/** Why a version is high risk, by block, up to three. Null when it isn't. */
function highRiskOf(needs: Needs): string | null {
  if (needs?.level !== 'high') return null
  const said = needs.reasons.map(reasonWords)
  if (said.length === 0) return null
  const rest = said.length - 3
  return rest > 0 ? `${said.slice(0, 3).join(', ')}, and ${rest} more` : andList(said)
}

/** Beside Deploy to live, when nobody has to approve it because it only reads and reports (ADR 0070, section 4). */
export const READS_ONLY_WORDS = 'It only reads and reports, so it goes live without an Approver.'

/** Whether Deploy to live asks nobody: approval is off, or the version needs no Approver. */
export const goesAtOnce = (view: { readonly approval_off: boolean; readonly needs?: Needs }): boolean => view.approval_off || view.needs?.approvers === 0

/**
 * How many Approvers a version needs and why (ADR 0070, section 4): two when it deletes something or changes who has access, and under
 * Ask by risk also one, with the first thing that isn't a read, or none. Null where every version needs one, as there is nothing to
 * explain. With too few people who could approve it, the platform's reason says how many, so this says only why.
 */
export function needsWords(needs: Needs): string | null {
  const why = highRiskOf(needs)
  if (why !== null) {
    if (needs?.too_few) return `${why}.`
    return needs?.approvers === 0 ? highRiskWords(needs) : `It needs two Approvers, because ${why}.`
  }
  if (needs?.choice !== 'ask_by_risk') return null
  if (needs.approvers === 0) return READS_ONLY_WORDS
  const [first] = needs.reasons
  if (first === undefined) return null
  return needs.too_few ? `${reasonWords(first)}.` : `It needs an Approver, because ${reasonWords(first)}.`
}

/** What makes a version high risk, as the approval page leads its risks with. Null when nothing does. */
export function highRiskWords(needs: Needs): string | null {
  const why = highRiskOf(needs)
  return why === null ? null : `High risk: ${why}.`
}

/** What the Approver's button says: the first of two asks the second, and the last puts it live. */
export const approveWords = ({ approval }: Pick<DeployApprovalView, 'approval'>): string =>
  approval.approvers - approval.approved_by.length > 1 ? APPROVE_THEN_ANOTHER : APPROVE_AND_DEPLOY

/** What a deploy's lines need, which a drafted workflow, a deploy approval page and a Planner layout all have. A Planner layout has no approval of its own to name. */
type Facts = Pick<DraftedWorkflowView, 'deploy' | 'approval_off' | 'can_deploy' | 'why_not_deploy'> & { readonly approval?: DraftedWorkflowView['approval']; readonly needs?: Needs }

/** What each stage of a deploy says, as a function of the deploy and the card. Every stage of the deploy has a line, so a new one fails to compile. */
const BY_DEPLOY_STATE: Readonly<Record<DeployView['state'], (deploy: DeployView, view: Facts) => DeployLine>> = {
  pressed: (_deploy, view) => ({ tone: 'said', words: view.why_not_deploy ?? DEPLOYING }),
  approved: (_deploy, view) => ({ tone: 'said', words: view.why_not_deploy ?? DEPLOYING }),
  approval_off: (_deploy, view) => ({ tone: 'said', words: view.why_not_deploy ?? DEPLOYING }),
  approval_not_needed: (_deploy, view) => ({ tone: 'said', words: view.why_not_deploy ?? DEPLOYING }),
  moved: (_deploy, view) => ({ tone: 'said', words: view.why_not_deploy ?? DEPLOYING }),
  tested: (_deploy, view) => ({ tone: 'said', words: view.why_not_deploy ?? DEPLOYING }),
  // Why the person reading can't decide it, as the gate answers them (walk, 12 Dec 2026).
  waiting: (_deploy, view) => ({ tone: 'said', words: view.why_not_deploy ?? WAITING_FOR_APPROVER }),
  on: (deploy) => ({
    tone: 'ok',
    useCaseId: deploy.use_case_id,
    words:
      deploy.approval === 'off'
        ? `Deployed to live with approval off. ${TEST_PASSED}`
        : deploy.approval === 'not_needed'
          ? `${LIVE_UNASKED} ${TEST_PASSED}`
        : deploy.approved_by
          ? `Approved by ${deploy.approved_by}, and deployed to live. ${TEST_PASSED}`
          : `Deployed to live. ${TEST_PASSED}`,
  }),
  test_failed: (deploy) => ({ tone: 'said', words: endedWords(deploy.words ?? DID_NOT_FINISH) }),
  failed: (deploy) => ({ tone: 'said', words: endedWords(deploy.words ?? DID_NOT_FINISH) }),
  declined: (deploy, view) => ({ tone: 'said', words: declinedWords(view.approval ?? null, deploy.words) }),
  withdrawn: () => ({ tone: 'said', words: GONE_WORDS.withdrawn }),
  expired: () => ({ tone: 'said', words: GONE_WORDS.expired }),
}

/**
 * Where a deploy stands, in the words the card uses: nothing before the first press, the stage's line after it, and beside Deploy to
 * live the approval-off line while approval is off, and how many Approvers the version needs and why. A deploy n8n didn't take says why, and the button tries it again.
 */
export function deployLines(view: Facts): DeployLine[] {
  const { deploy } = view
  const lines: DeployLine[] = []
  if (deploy != null) {
    lines.push(deploy.stuck ? { tone: 'said', words: deploy.words ?? NOT_TAKEN } : BY_DEPLOY_STATE[deploy.state](deploy, view))
  }
  if (view.approval_off && view.can_deploy) lines.push({ tone: 'note', words: APPROVAL_OFF_WORDS })
  // Said before anyone presses. A deploy whose check stopped is checked again with the yes it has.
  const needs = (view.can_deploy || view.needs?.too_few) && deploy?.state !== 'test_failed' ? needsWords(view.needs) : null
  if (needs !== null) lines.push({ tone: 'note', words: needs })
  return lines.map((line) => ({ ...line, words: curly(line.words) }))
}

export const DEPLOY_AGAIN = 'Deploy to live again'
export const AGAIN_TITLE = 'Deploy to live again, after a system changed'
export const WHAT_CHANGED = 'What changed'
export const OPEN_THE_APPROVAL = 'Open the approval'
const NO_PLACE = 'no address'
const AGAIN_WAITING = 'Waiting for an Approver. You can’t approve your own deploy.'

type Moved = DeployAgainView['moved'][number]

const placeWords = (address: string | null, account: string | null): string => `${address ?? NO_PLACE}${account === null ? '' : ` as ${account}`}`

/** One system that moved, as the sketch draws it: where it was, and where the platform holds it now. */
export const movedLine = (moved: Moved): string =>
  moved.key_removed
    ? `${moved.system}: its key was removed${moved.address === null ? '' : `. It is ${placeWords(moved.address, moved.account)} now`}`
    : moved.less_access
      ? `${moved.system}: its sign-in can do less now than this workflow needs`
      : `${moved.system}: ${placeWords(moved.was_address, moved.was_account)}, now ${placeWords(moved.address, moved.account)}`

/**
 * Where Deploy to live again stands, in the card's own words: the stage's line, and for an Operator the platform's reason it can't be
 * pressed in its place. An Approver who isn't an Operator reads that it waits for their approval, and nothing about a press they can't make.
 */
export function againLines(view: Pick<DeployAgainView, 'deploy' | 'approval_off' | 'can_deploy' | 'why_not_deploy'> & { readonly needs?: Needs }, operator: boolean): DeployLine[] {
  const { deploy } = view
  const asked = deploy?.state === 'waiting' && !operator ? `${deploy.pressed_by} asked to deploy it to live again. It waits for your approval.` : null
  // These lines sit in the banner of a workflow turned off, so an earlier deploy that went on says nothing of where it stands now.
  const lines = deployLines({ ...view, deploy: deploy?.state === 'on' ? null : deploy, can_deploy: view.can_deploy && operator }).map((line) => ({ ...line, words: curly(line.words) }))
  const why = view.why_not_deploy === null ? null : curly(view.why_not_deploy)
  if (asked !== null) return [{ tone: 'said', words: asked }]
  if (deploy?.state === 'waiting') return [{ tone: 'said', words: why ?? AGAIN_WAITING }]
  if (operator && why !== null && !lines.some((line) => line.words === why)) lines.push({ tone: 'said', words: why })
  return lines
}

const plain = (words: string): string => words.replaceAll('’', "'")

/**
 * Everything a deploy says in one run of words: its lines, then why Deploy to live can't be pressed now when no line says it already.
 * The platform spells its apostrophes straight, so that is compared without them. Empty when there is nothing to say.
 */
export function deployWords(view: Facts): string {
  const lines = deployLines(view).map((line) => line.words)
  const why = view.why_not_deploy === null ? null : curly(view.why_not_deploy)
  return [...lines, why !== null && !lines.some((line) => plain(line) === plain(why)) ? why : null].filter(Boolean).join(' ')
}

/** The words above the box while a change is being asked for. */
export const changingWords = (name: string, revision: number): string => `Changing “${name}”, ${lowerFirst(revisionWords(revision))}`

/** A question asked here, as "Who would approve this?", is answered and changes nothing (C04). */
export const CHANGE_PLACEHOLDER = 'Say what to change, like “post at 9 instead”, or ask about it'
