import { ApiError } from '../../api/client'
import { errorWords } from '../../api/errors'
import type { SessionKind } from '../../api/session'
import type {
  ConfirmationOut,
  DecideRefusal,
  KnownProviderOut,
  Me,
  ModelOut,
  ModelSettingsView,
  PeopleRefusal,
  PersonOut,
  ProblemReason,
  SettingsArea,
  SettingsChangeOut,
} from '../../api/types'
import { inTeamZone } from '../workflows/times'

/** Three tabs (ADR 0066, point 6). How it works is reached by a link from Advanced, so it is a view and not a tab. */
export type SettingsTab = 'connections' | 'people' | 'advanced' | 'how'
/** What each tab holds, top to bottom. An old link's name picks one of these and the page scrolls to it. */
export type SettingsSection = 'systems' | 'people' | 'approval' | 'model' | 'defaults'

interface SettingsTabEntry {
  readonly id: Exclude<SettingsTab, 'how'>
  readonly label: string
}

const SETTINGS_TAB_LIST: readonly SettingsTabEntry[] = [
  { id: 'connections', label: 'Connections' },
  { id: 'people', label: 'People' },
  { id: 'advanced', label: 'Advanced' },
]

export function settingsTabsFor(): readonly SettingsTabEntry[] {
  return SETTINGS_TAB_LIST
}

/**
 * Each old tab's address still works: systems and connections open Connections, people and approval open People, and model and
 * defaults open Advanced. How it works is for Operators, and says so to anyone else.
 */
export function tabFrom(param: string | null, operator: boolean): SettingsTab {
  if (param === 'people' || param === 'approval') return 'people'
  if (param === 'advanced' || param === 'model' || param === 'defaults') return 'advanced'
  return param === 'how' && operator ? 'how' : 'connections'
}

/** The section an old address names, so the page lands on it. */
export function sectionFrom(param: string | null): SettingsSection | null {
  return param === 'approval' || param === 'model' || param === 'defaults' || param === 'people' ? param : null
}

export const HOW_IT_WORKS_OPERATORS_ONLY = 'How it works is for Operators, so this shows Connections.'
export const ONLY_OPERATORS_WORDS = 'Only Operators change settings.'
export const NOT_SIGNED_IN_WORDS = 'Hasn’t signed in yet'
export const NO_KEY_IN_HISTORY_WORDS = 'The history never holds a key, only its last 2 characters.'
export const SETTINGS_OFF_WORDS =
  'AI model settings are switched off on this platform. The team that runs the platform can switch them on.'
export const CHECK_WHAT_YOU_TYPED_WORDS = 'Check what you typed, then try again.'

export const N8N_OPERATORS_ONLY_WORDS = 'Only Operators can have n8n access, and Approvers never can.'

export const ROLE_RULES: readonly string[] = [
  'Making someone an Approver needs another Approver to confirm it.',
  'At least 2 people are Approvers, so nobody has to approve their own work.',
  'At least 1 person is an Operator, so someone can always change settings.',
  'Only Operators can have n8n access. Gaining the Approver role ends it.',
]

export const peopleRefusalWords: Record<PeopleRefusal, string> = {
  not_an_operator: 'Only Operators change people and roles.',
  bad_email: 'That doesn’t look like an email address. Type their work email.',
  already_on_the_list: 'Someone with this email is already on the list.',
  no_role: 'Everyone needs at least one role.',
  own_operator_role: 'You can’t take away your own Operator role. Ask another Operator.',
  last_operator: 'At least 1 person must stay an Operator, so someone can still change settings.',
  two_approvers: 'At least 2 people must be Approvers, so nobody has to approve their own work.',
  two_admins: 'At least 2 people must stay Admins.',
  already_an_approver: 'This person is already an Approver.',
  already_asked: 'An Approver has already been asked to confirm this person.',
  confirmation_waiting: 'An Approver is still deciding on this person’s Approver role. Ask them to say not now first.',
  yourself: 'You can’t take yourself off the list.',
  n8n_operators_only: N8N_OPERATORS_ONLY_WORDS,
}

export const decideRefusalWords: Record<DecideRefusal, string> = {
  not_an_approver: 'Only Approvers can confirm this.',
  you_asked: 'You asked for this, so another Approver must confirm it.',
  about_you: 'This is about you, so another Approver must confirm it.',
  already_decided: 'Someone already decided this. The page now shows where it stands.',
  digest_changed: 'This changed after you opened it. Look again before you decide.',
  person_removed: 'This person left the list after this was asked. An Operator can ask again.',
  asker_gone: 'The person who asked is no longer an Operator. Say not now, and an Operator can ask again.',
}

const PEOPLE_REFUSALS = new Set<string>(Object.keys(peopleRefusalWords))
const DECIDE_REFUSALS = new Set<string>(Object.keys(decideRefusalWords))

function refusalIn<T extends string>(error: unknown, known: ReadonlySet<string>): T | null {
  if (!(error instanceof ApiError)) return null
  const refusal = (error.body as { refusal?: unknown } | null)?.refusal
  return typeof refusal === 'string' && known.has(refusal) ? (refusal as T) : null
}

export function peopleRefusalOf(error: unknown): PeopleRefusal | null {
  return refusalIn<PeopleRefusal>(error, PEOPLE_REFUSALS)
}

export function decideRefusalOf(error: unknown): DecideRefusal | null {
  return refusalIn<DecideRefusal>(error, DECIDE_REFUSALS)
}

export type NotFound = 'person' | 'confirmation' | 'address'

const NOT_FOUND_WORDS: Record<NotFound, string> = {
  person: 'That person is no longer on the list. The list now shows who is on it.',
  confirmation: 'This request is no longer waiting. The page now shows where it stands.',
  address: 'No address is waiting any more. The page now shows where it stands.',
}

export const NOT_ACCEPTED_WORDS = 'The platform did not accept this. Reload the page, then try again.'

export function settingsErrorWords(error: unknown, signIn: SessionKind, missing: NotFound = 'person', who?: string): string {
  const people = peopleRefusalOf(error)
  if (people) return peopleRefusalWords[people]
  const decide = decideRefusalOf(error)
  if (decide) return decideRefusalWords[decide]
  if (!(error instanceof ApiError) || error.status === 401) return errorWords(error, signIn)
  if (error.status === 404) return missing === 'person' && who ? leftTheListWords([who]) : NOT_FOUND_WORDS[missing]
  if (error.status === 422) return CHECK_WHAT_YOU_TYPED_WORDS
  if (error.status === 503 && missing === 'address') return SETTINGS_OFF_WORDS
  const detail = (error.body as { detail?: unknown } | null)?.detail
  if ([403, 409, 502].includes(error.status) && typeof detail === 'string') return detail
  return error.status >= 500 ? errorWords(error, signIn) : NOT_ACCEPTED_WORDS
}

/** Each person's roles in words, for someone who reads People and permissions but can't change it. */
export function rolesWords(person: Pick<PersonOut, 'operator' | 'approver' | 'n8n_access'>): string {
  const roles = [person.operator ? 'Operator' : null, person.approver ? 'Approver' : null].filter((role) => role !== null).join(' and ')
  return person.n8n_access ? `${roles}, n8n access` : roles
}

export type Removal = 'approver' | 'n8n'

/** The question before a role or n8n access ends. Ending n8n access ends the person's sandbox account, if they have one. */
export function removalQuestion(person: Pick<PersonOut, 'display' | 'n8n_account'>, removal: Removal): { groupName: string; question: string; yes: string } {
  const name = person.display
  if (removal === 'approver') {
    return {
      groupName: `Remove ${name} as an Approver`,
      question: `Remove ${name} as an Approver? Another Approver has to confirm before they can approve again.`,
      yes: 'Yes, remove Approver',
    }
  }
  const account = person.n8n_account === 'none' ? '' : ' Their n8n account ends too.'
  return { groupName: `End ${name}’s n8n access`, question: `End ${name}’s n8n access?${account}`, yes: 'Yes, end n8n access' }
}

/** Ending it is always allowed. Only an Operator who is no Approver, and not waiting to become one, can be given it. */
export function canChangeN8nAccess(person: Pick<PersonOut, 'operator' | 'approver' | 'pending_approver' | 'n8n_access'>): boolean {
  if (person.n8n_access) return true
  return person.operator && !person.approver && person.pending_approver === null
}

export function canChangeSettings(me: Me | undefined): boolean {
  return me?.roles.includes('operator') ?? false
}

export function keyHint(hint: string): string {
  return hint.slice(-2)
}

export function keyEndingWords(hint: string): string {
  return `API key ending ${keyHint(hint)}`
}

const shortDateTime = inTeamZone({ weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })

const shortDate = inTeamZone({ weekday: 'short', day: 'numeric', month: 'short' })

export function whenWords(at: string): string {
  return shortDateTime().format(new Date(at))
}

/** The saved model's key and who saved it, and the test it passed then. While its calls fail, that test claims nothing about now, so it is left out (#476). */
export function activeModelWords(active: ModelOut, failing = false): string {
  const saved = `${keyEndingWords(active.key_hint)}. Saved by ${active.by_name} on ${shortDate().format(new Date(active.at))}.`
  return failing ? saved : `${saved} It answered the test in ${secondsWords(active.test_seconds)}.`
}

export function secondsWords(seconds: number): string {
  return `${seconds.toFixed(1)} s`
}

export interface HistoryLine {
  readonly key: string
  readonly when: string
  readonly summary: string
  readonly who: string | null
}

export function historyOf(changes: readonly SettingsChangeOut[], area: SettingsArea): HistoryLine[] {
  return changes
    .filter((change) => change.area === area)
    .map((change, index) => ({
      key: `${change.at}-${index}`,
      when: whenWords(change.at),
      summary: change.summary,
      who: change.by_name && change.confirmed_by_name ? `Asked by ${change.by_name}, decided by ${change.confirmed_by_name}.` : null,
    }))
}

export type PendingApprover =
  | { readonly can: 'decide' }
  | { readonly can: 'not_now_only'; readonly words: string }
  | { readonly can: 'nothing'; readonly words: string }

export function pendingApproverFor(confirmation: ConfirmationOut | undefined, person: PersonOut, me: Me | undefined, askedByName: string): PendingApprover {
  if (confirmation?.you_can_decide) return { can: 'decide' }
  const asked = `Asked by ${askedByName}.`
  if (me && person.pending_approver?.asked_by === me.id) return { can: 'nothing', words: `Asked by you, so another Approver must confirm it.` }
  if (me && person.id === me.id) return { can: 'nothing', words: `${asked} It’s about you, so another Approver must confirm it.` }
  if (!me?.roles.includes('approver')) return { can: 'nothing', words: `${asked} Waiting for an Approver to confirm.` }
  const why = confirmation?.why_not
  if (why === 'asker_gone') return { can: 'not_now_only', words: decideRefusalWords.asker_gone }
  return { can: 'nothing', words: why ? `${asked} ${decideRefusalWords[why]}` : `${asked} Waiting for an Approver to confirm.` }
}

export function approverConfirmationsByPerson(confirmations: readonly ConfirmationOut[] | undefined): Map<string, ConfirmationOut> {
  return new Map((confirmations ?? []).filter((c) => c.kind === 'approver' && c.about).map((c) => [c.about?.id ?? '', c]))
}

export function needsYou(confirmations: readonly ConfirmationOut[] | undefined, kind: ConfirmationOut['kind']): boolean {
  return (confirmations ?? []).some((c) => c.kind === kind && c.you_can_decide)
}

export function modelNeedsYou(view: ModelSettingsView | undefined, me: Me | undefined): boolean {
  if (!view?.available) return false
  if (view.pending) return view.pending.you_can_decide
  return view.active === null && canChangeSettings(me)
}

export interface PeopleNotice {
  readonly personId: string
  readonly words: string
  readonly undo: { readonly name: string; readonly operator: boolean } | null
}

export interface PeopleProblem {
  readonly personId: string
  readonly words: string
}

export interface PeopleSaid {
  readonly notice: PeopleNotice | null
  readonly problem: PeopleProblem | null
  /** Who someone else took off the list, said beside the notice or the problem. */
  readonly left: { readonly personIds: readonly string[]; readonly words: string } | null
}

export function leftTheListWords(names: readonly string[]): string {
  const last = names.at(-1) ?? 'That person'
  const who = names.length > 1 ? `${names.slice(0, -1).join(', ')} and ${last} are` : `${last} is`
  return `${who} no longer on the list. The list now shows who is on it.`
}

/**
 * A refusal or a fresh notice about someone still on the list stays, and the page says who left as well. What was said
 * on a row that left goes with that row: its Undo can't work, and the left-the-list line names them instead.
 */
export function saidAfterListChange(before: readonly Pick<PersonOut, 'id' | 'display'>[], after: readonly Pick<PersonOut, 'id'>[], said: PeopleSaid): PeopleSaid {
  const still = new Set(after.map((person) => person.id))
  const left = before.filter((person) => !still.has(person.id))
  if (left.length === 0) return said
  const leftIds = new Set(left.map((person) => person.id))
  const onLeftRow = (what: { readonly personId: string } | null) => what !== null && leftIds.has(what.personId)
  return {
    notice: onLeftRow(said.notice) ? null : said.notice,
    problem: onLeftRow(said.problem) ? null : said.problem,
    left: { personIds: left.map((person) => person.id), words: leftTheListWords(left.map((person) => person.display)) },
  }
}

/**
 * A refusal replaces the notice. When the list was read again before the refusal came, a refusal about someone the
 * left line already names would only say the same thing twice, so the left line says it alone.
 */
export function saidAfterRefusal(said: PeopleSaid, problem: PeopleProblem): PeopleSaid {
  const named = said.left?.personIds.includes(problem.personId) === true
  return { notice: null, problem: named ? null : problem, left: said.left }
}

const N8N_ACCOUNT_WORDS: Record<'invited' | 'none', string> = {
  invited: 'n8n: waiting for them to set a password',
  none: 'n8n: no account yet',
}
const MY_N8N_ACCOUNT_WORDS: Record<'invited' | 'none', string> = { ...N8N_ACCOUNT_WORDS, invited: 'n8n: waiting for you to set a password' }

/** `own` when the row is the viewer's, so it speaks to them. */
export function personStatusWords(person: PersonOut, own: boolean): string | null {
  const words = own ? MY_N8N_ACCOUNT_WORDS : N8N_ACCOUNT_WORDS
  const n8n = person.n8n_access && person.n8n_account !== 'ready' ? words[person.n8n_account] : null
  const said = [person.signed_in ? null : NOT_SIGNED_IN_WORDS, n8n].filter((part) => part !== null)
  return said.length > 0 ? said.join('. ') : null
}

export const OTHER_ADDRESS = 'other'
export type ProviderChoice = KnownProviderOut['id'] | typeof OTHER_ADDRESS

export function hostOf(url: string): string | null {
  try {
    return new URL(url.trim()).host.toLowerCase() || null
  } catch {
    return null
  }
}

export function savedKeyFits(active: ModelOut | null, address: string): boolean {
  return active !== null && hostOf(address) !== null && hostOf(address) === hostOf(active.base_url)
}

export function startingProvider(providers: readonly KnownProviderOut[], active: ModelOut | null): ProviderChoice {
  const known = providers.find((provider) => active !== null && provider.base_url === active.base_url)
  if (known) return known.id
  if (active) return OTHER_ADDRESS
  return providers[0]?.id ?? OTHER_ADDRESS
}

export type ModelField = 'address' | 'key' | 'model' | 'form'

export function fieldOfProblem(reason: ProblemReason, step: 'key' | 'pick', other: boolean): ModelField {
  if (step === 'pick') return 'model'
  if (reason === 'key_refused') return 'key'
  if (other && (reason === 'address_not_allowed' || reason === 'unreachable' || reason === 'not_a_model_api')) return 'address'
  return 'form'
}

export function operatorChangeWords(name: string, operator: boolean): string {
  return operator ? `${name} is now an Operator.` : `${name} is no longer an Operator.`
}

export function n8nAccessWords(name: string, on: boolean): string {
  return on ? `${name} has n8n access.` : `${name}’s n8n access ended.`
}

export function undoneWords(name: string, operator: boolean): string {
  return operator ? `Undone. ${name} is an Operator again.` : `Undone. ${name} is no longer an Operator.`
}

export function askedApproverWords(name: string): string {
  return `Another Approver must confirm ${name} as an Approver.`
}

export function approverRemovedWords(name: string): string {
  return `${name} is no longer an Approver.`
}

export function decidedApproverWords(name: string, confirmed: boolean): string {
  return confirmed ? `${name} is now an Approver.` : `You said not now, so ${name} is not an Approver.`
}

export function addedWords(name: string, approver: boolean): string {
  return approver ? `Added ${name}. Another Approver must confirm the Approver role.` : `Added ${name}. They can sign in with their NCS account.`
}
