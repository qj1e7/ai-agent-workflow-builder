import { ApiError } from '../../api/client'
import { canChangeSettings } from '../../api/me'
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
  Role,
  SettingsArea,
  SettingsChangeOut,
} from '../../api/types'
import { inTeamZone } from '../workflows/times'

/** Four tabs (ADR 0081, point 6). */
export type SettingsTab = 'connections' | 'people' | 'approval' | 'advanced'
/** What each tab holds, top to bottom. An old link's name picks one of these and the page scrolls to it. */
export type SettingsSection = 'systems' | 'people' | 'approval' | 'model' | 'defaults'

interface SettingsTabEntry {
  readonly id: SettingsTab
  readonly label: string
}

const SETTINGS_TAB_LIST: readonly SettingsTabEntry[] = [
  { id: 'connections', label: 'Connections' },
  { id: 'people', label: 'People' },
  { id: 'approval', label: 'Approval' },
  { id: 'advanced', label: 'Advanced' },
]

/**
 * The Approval tab hides only once the registry says the platform doesn't offer the approval control, so no tab leads nowhere. Null
 * means not known yet, because the registry is being read or its read failed, and the tab stays (review F02).
 */
export function settingsTabsFor(approvalReady: boolean | null): readonly SettingsTabEntry[] {
  return approvalReady !== false ? SETTINGS_TAB_LIST : SETTINGS_TAB_LIST.filter((entry) => entry.id !== 'approval')
}

const TAB_OF_ADDRESS: Readonly<Record<string, SettingsTab>> = {
  connections: 'connections',
  systems: 'connections',
  people: 'people',
  approval: 'approval',
  advanced: 'advanced',
  model: 'advanced',
  defaults: 'advanced',
}

/**
 * Each address opens one tab, and an old one still works: systems opens Connections, and model and defaults open Advanced.
 * Approval has its own tab now (ADR 0081, point 6). The old How it works address is What it can do now, which SettingsTabs
 * leads an Operator to. Any other address opens Connections. Where the platform doesn't offer the approval control, its address opens
 * People, as it did before the tab. While that isn't known yet (null), the address keeps the Approval tab, which waits or offers
 * Try again, and never switches to another tab on a failed read (review F02).
 */
export function tabFrom(param: string | null, approvalReady: boolean | null): SettingsTab {
  const tab = (param !== null && Object.hasOwn(TAB_OF_ADDRESS, param) ? TAB_OF_ADDRESS[param] : undefined) ?? 'connections'
  return tab === 'approval' && approvalReady === false ? 'people' : tab
}

export const APPROVAL_NOT_KNOWN_WORDS = 'Could not check the approval settings.'

/** The section an old address names, so the page lands on it. */
export function sectionFrom(param: string | null): SettingsSection | null {
  return param === 'approval' || param === 'model' || param === 'defaults' || param === 'people' ? param : null
}

export const WHAT_IT_CAN_DO_OPERATORS_ONLY = 'What it can do is for Operators, so this shows Connections.'
export const SETTINGS_LEAD = 'Systems, people, approval and the AI model.'
export const VIEWER_NOTE = 'You can look at these settings. An Admin can change them.'
export const ONLY_ADMINS_WORDS = 'Only Admins change settings.'
export const NOT_SIGNED_IN_WORDS = 'Hasn’t signed in yet'
export const NO_KEY_IN_HISTORY_WORDS = 'The history never holds a key, only its last 2 characters.'
export const SETTINGS_OFF_WORDS =
  'AI model settings are switched off on this platform. The team that runs the platform can switch them on.'
export const CHECK_WHAT_YOU_TYPED_WORDS = 'Check what you typed, then try again.'

export const N8N_OPERATORS_ONLY_WORDS = 'Only Operators can have n8n access, and Approvers never can.'

export const ROLE_RULES_TITLE = 'Rules for roles'
export const ROLE_RULES: readonly string[] = [
  'A new Approver or Admin, or a change to your own roles, needs a second Admin.',
  'At least 2 Approvers, 2 Admins and 1 Operator must stay.',
  'Only Operators can have n8n access. Becoming an Approver ends it.',
]

export const peopleRefusalWords: Record<PeopleRefusal, string> = {
  not_an_admin: 'Only Admins change people and roles.',
  bad_email: 'That doesn’t look like an email address. Type their work email.',
  already_on_the_list: 'Someone with this email is already on the list.',
  no_role: 'Everyone needs at least one role.',
  last_operator: 'At least 1 person must stay an Operator, so someone can still set up workflows.',
  two_approvers: 'At least 2 people must be Approvers, so nobody has to approve their own work.',
  two_admins: 'At least 2 people must stay Admins.',
  already_an_approver: 'This person is already an Approver.',
  already_an_admin: 'This person is already an Admin.',
  already_asked: 'This change is already waiting for a second Admin to confirm it.',
  confirmation_waiting: 'A change to this role is waiting for a second Admin. Ask them to say not now first.',
  yourself: 'You can’t take yourself off the list.',
  n8n_operators_only: N8N_OPERATORS_ONLY_WORDS,
}

export const decideRefusalWords: Record<DecideRefusal, string> = {
  not_an_admin: 'Only Admins can confirm this.',
  you_asked: 'You asked for this, so another Admin must confirm it.',
  already_decided: 'Someone already decided this. The page now shows where it stands.',
  digest_changed: 'This changed after you opened it. Look again before you decide.',
  person_removed: 'This person left the list after this was asked. An Admin can ask again.',
  asker_gone: 'The person who asked is no longer an Admin. Say not now, and an Admin can ask again.',
  ended: 'This request ended, because nobody confirmed it within 24 hours. An Admin can ask again.',
  breaks_a_rule: 'Confirming this would break one of the rules on the People page. Say not now.',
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

/** The rule a confirmation would break, named beside the refusal, so the words say which rule (ADR 0069, section 3). */
function brokenRuleOf(error: unknown): PeopleRefusal | null {
  if (!(error instanceof ApiError)) return null
  const rule = (error.body as { rule?: unknown } | null)?.rule
  return typeof rule === 'string' && PEOPLE_REFUSALS.has(rule) ? (rule as PeopleRefusal) : null
}

export function settingsErrorWords(error: unknown, signIn: SessionKind, missing: NotFound = 'person', who?: string): string {
  const decide = decideRefusalOf(error)
  // Not an Admin is both a refusal to change people and one to confirm, so a decision's words come first for a confirmation.
  const people = missing === 'confirmation' && decide ? null : peopleRefusalOf(error)
  if (people) return peopleRefusalWords[people]
  const rule = decide === 'breaks_a_rule' ? brokenRuleOf(error) : null
  if (rule) return `${peopleRefusalWords[rule]} Say not now to this request.`
  if (decide) return decideRefusalWords[decide]
  if (!(error instanceof ApiError) || error.status === 401) return errorWords(error, signIn)
  if (error.status === 404) return missing === 'person' && who ? leftTheListWords([who]) : NOT_FOUND_WORDS[missing]
  if (error.status === 422) return CHECK_WHAT_YOU_TYPED_WORDS
  if (error.status === 503 && missing === 'address') return SETTINGS_OFF_WORDS
  const detail = (error.body as { detail?: unknown } | null)?.detail
  if ([403, 409, 502].includes(error.status) && typeof detail === 'string') return detail
  return error.status >= 500 ? errorWords(error, signIn) : NOT_ACCEPTED_WORDS
}

export const ROLE_NAMES: Record<Role, string> = { operator: 'Operator', approver: 'Approver', admin: 'Admin' }

/** Each role's name starts with a vowel, so it always takes "an". */
function aRole(role: Role): string {
  return `an ${ROLE_NAMES[role]}`
}

/** Each person's roles in words, for someone who reads People and permissions but can't change it. */
export function rolesWords(person: Pick<PersonOut, 'operator' | 'approver' | 'admin' | 'n8n_access'>): string {
  const held = [person.operator ? 'Operator' : null, person.approver ? 'Approver' : null, person.admin ? 'Admin' : null].filter((role) => role !== null)
  const roles = held.length > 1 ? `${held.slice(0, -1).join(', ')} and ${held.at(-1) ?? ''}` : (held[0] ?? '')
  return person.n8n_access ? `${roles}, n8n access` : roles
}

/** A role that ends only after a question: an Approver's or an Admin's, and n8n access. Ending someone's Operator role has Undo instead. */
export const EMAIL_EXAMPLE_WORDS = 'For example, dave@company.com.'
export const BAD_EMAIL_WORDS = 'That doesn’t look like an email address. Type it as name@company.com.'

/** The platform's own rule for a work email, checked before it is sent, so a typo is named even when the platform is down (F27). */
export function emailLooksRight(email: string): boolean {
  const [local = '', domain = '', ...more] = email.split('@')
  return more.length === 0 && local !== '' && domain.includes('.') && !domain.startsWith('.') && !domain.endsWith('.') && !email.includes(' ') && email.length <= 254
}

export type Removal = 'operator' | 'approver' | 'admin' | 'n8n'

/**
 * The question before a role or n8n access ends. Ending someone else's role happens at once, and ending your own waits for
 * a second Admin (ADR 0069, section 3). Ending n8n access ends the person's sandbox account, if they have one.
 */
export function removalQuestion(person: Pick<PersonOut, 'display' | 'n8n_account'>, removal: Removal, own = false): { groupName: string; question: string; yes: string } {
  const name = person.display
  if (removal === 'n8n') {
    const account = person.n8n_account === 'none' ? '' : ' Their n8n account ends too.'
    return { groupName: `End ${name}’s n8n access`, question: `End ${name}’s n8n access?${account}`, yes: 'Yes, end n8n access' }
  }
  if (removal === 'operator' && !own) {
    // Ending the Operator role also ends n8n access, as only Operators may have it. Undo gives back the role only (F14).
    const account = person.n8n_account === 'none' ? '' : ' Their n8n account ends too.'
    return {
      groupName: `Remove ${name} as an Operator`,
      question: `Remove ${name} as an Operator? Their n8n access ends too.${account} Undo gives back the Operator role only, not n8n access.`,
      yes: 'Yes, remove Operator and n8n access',
    }
  }
  const role = ROLE_NAMES[removal]
  if (own) {
    return { groupName: `Give up your ${role} role`, question: `Ask to give up your ${role} role? A second Admin has to confirm it.`, yes: 'Yes, ask' }
  }
  return {
    groupName: `Remove ${name} as ${aRole(removal)}`,
    question: `Remove ${name} as ${aRole(removal)}? It ends now. Making them ${aRole(removal)} again needs a second Admin.`,
    yes: `Yes, remove ${role}`,
  }
}

export type PendingRole = PersonOut['pending_roles'][number]

/** The role change waiting for a second Admin, if one waits for this role. */
export function pendingRole(person: Pick<PersonOut, 'pending_roles'>, role: Role): PendingRole | null {
  return person.pending_roles.find((pending) => pending.role === role) ?? null
}

/** Ending it is always allowed. Only an Operator who is no Approver, and not waiting to become one, can be given it. */
export function canChangeN8nAccess(person: Pick<PersonOut, 'operator' | 'approver' | 'pending_roles' | 'n8n_access'>): boolean {
  if (person.n8n_access) return true
  return person.operator && !person.approver && !person.pending_roles.some((pending) => pending.role === 'approver' && pending.on)
}

/** Settings are an Admin's (ADR 0069, section 2). Operators and Approvers read them only. */
export { canChangeSettings }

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

export type PendingDecision =
  | { readonly can: 'decide' }
  | { readonly can: 'not_now_only'; readonly words: string }
  | { readonly can: 'nothing'; readonly words: string }

/**
 * What the viewer may do about a role change that waits. Any Admin but the asker decides it, the person it is about
 * included when someone else asked (ADR 0069, section 3).
 */
export function pendingDecisionFor(confirmation: ConfirmationOut | undefined, pending: PendingRole, me: Me | undefined, askedByName: string): PendingDecision {
  if (confirmation?.you_can_decide) return { can: 'decide' }
  const asked = `Asked by ${askedByName}.`
  if (me && pending.asked_by === me.id) return { can: 'nothing', words: 'Asked by you, so a second Admin must confirm it.' }
  if (!canChangeSettings(me)) return { can: 'nothing', words: `${asked} Waiting for a second Admin to confirm.` }
  const why = confirmation?.why_not
  if (why === 'asker_gone') return { can: 'not_now_only', words: decideRefusalWords.asker_gone }
  return { can: 'nothing', words: why ? `${asked} ${decideRefusalWords[why]}` : `${asked} Waiting for a second Admin to confirm.` }
}

/** The pill on a waiting role change. */
export function pendingRoleWords(pending: Pick<PendingRole, 'role' | 'on'>): string {
  const role = ROLE_NAMES[pending.role]
  return pending.on ? `${role}: waiting for a second Admin to confirm` : `Ending ${role}: waiting for a second Admin to confirm`
}

/** Each confirmation by its id, so a row finds the one behind each of its waiting role changes. */
export function confirmationsById(confirmations: readonly ConfirmationOut[] | undefined): Map<string, ConfirmationOut> {
  return new Map((confirmations ?? []).map((c) => [c.confirmation_id, c]))
}

export function needsYou(confirmations: readonly ConfirmationOut[] | undefined, kinds: readonly ConfirmationOut['kind'][]): boolean {
  return (confirmations ?? []).some((c) => kinds.includes(c.kind) && c.you_can_decide)
}

/** What a second Admin confirms on the People tab: a role change. */
export const PEOPLE_TAB_KINDS: readonly ConfirmationOut['kind'][] = ['approver', 'admin', 'operator']

/** What a second Admin confirms on the Approval tab: a move to Ask by risk or Off. */
export const APPROVAL_TAB_KINDS: readonly ConfirmationOut['kind'][] = ['approval']

export function modelNeedsYou(view: ModelSettingsView | undefined, me: Me | undefined): boolean {
  if (!view?.available) return false
  if (view.pending) return view.pending.you_can_decide
  return view.active === null && canChangeSettings(me)
}

export interface PeopleNotice {
  readonly personId: string
  readonly words: string
  readonly undo: { readonly name: string; readonly operator: boolean; readonly n8nEnded?: boolean } | null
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

/** Under Act as, on the chosen person's row: the link to set their n8n password shows only to them (ADR 0069, section 5). */
export const actedAsPasswordWords = (name: string): string => `Only ${name} sees the link to set it, when ${name} signs in. n8n’s sign-in stays ${name}’s under Act as.`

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

export function operatorChangeWords(name: string, operator: boolean, n8nEnded = false): string {
  if (operator) return `${name} is now an Operator.`
  return n8nEnded ? `${name} is no longer an Operator. Their n8n access ended too.` : `${name} is no longer an Operator.`
}

/** The undo after an Operator role ends. It gives back the role only, so when n8n access ended too it says so (F14). */
export function undoLabel(undo: NonNullable<PeopleNotice['undo']>): string {
  return undo.operator && undo.n8nEnded ? 'Restore Operator role only' : 'Undo'
}

export function n8nAccessWords(name: string, on: boolean): string {
  return on ? `${name} has n8n access.` : `${name}’s n8n access ended.`
}

export function undoneWords(name: string, operator: boolean, n8nEnded = false): string {
  if (!operator) return `Undone. ${name} is no longer an Operator.`
  return n8nEnded ? `${name} is an Operator again. Their n8n access is still off. Tick n8n access to give it back.` : `Undone. ${name} is an Operator again.`
}

/** What the page says once a role change is asked for and waits for a second Admin. `own` when it is the viewer's own role. */
export function askedRoleWords(name: string, role: Role, on: boolean, own: boolean): string {
  if (own) return on ? `A second Admin must confirm before you become ${aRole(role)}.` : `A second Admin must confirm before you give up the ${ROLE_NAMES[role]} role.`
  return on ? `A second Admin must confirm ${name} as ${aRole(role)}.` : `A second Admin must confirm the end of ${name}’s ${ROLE_NAMES[role]} role.`
}

export function roleRemovedWords(name: string, role: Role): string {
  return `${name} is no longer ${aRole(role)}.`
}

export function decidedRoleWords(name: string, role: Role, on: boolean, confirmed: boolean): string {
  if (on) return confirmed ? `${name} is now ${aRole(role)}.` : `You said not now, so ${name} is not ${aRole(role)}.`
  return confirmed ? `${name} is no longer ${aRole(role)}.` : `You said not now, so ${name} is still ${aRole(role)}.`
}

export function addedWords(name: string, asked: readonly Role[]): string {
  if (asked.length === 0) return `Added ${name}. They can sign in with their NCS account.`
  const roles = asked.map((role) => ROLE_NAMES[role]).join(' and ')
  return `Added ${name}. A second Admin must confirm the ${roles} role${asked.length > 1 ? 's' : ''}.`
}
