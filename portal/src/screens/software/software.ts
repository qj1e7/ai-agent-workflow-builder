import { ApiError } from '../../api/client'
import { lowerStart } from '../../api/labels'
import type { AddSoftware, Day, ScheduleHold, ScheduleView, VersionSourceView, WatchedSoftwareView, WatchlistView } from '../../api/types'
import { sentence, type NextRun } from '../run/words'
import { dateAndClock, lineWhen, scheduleZoneName, timesZone } from '../workflows/times'

export const WATCHLIST_PATH = '/software'

/** A watched software's own page. Every link to one comes here, never through the old `?row=` address. */
export const softwarePath = (id: string): string => `${WATCHLIST_PATH}/${encodeURIComponent(id)}`

/** A watched software's page inside the watchlist's workflow page, which is where /software/{id} leads. */
export const softwareInWorkflow = (useCaseId: string, id: string): string => `/workflows/${useCaseId}?software=${encodeURIComponent(id)}`

/** The Software page and the side panel both refresh the watchlist this often. */
export const REFRESH_MS = 15_000

interface Checking {
  readonly scheduled: boolean
  readonly paused: boolean
}

function checkedAgain({ scheduled, paused }: Checking): string {
  if (paused) return 'It is checked again once the watchlist is resumed.'
  return scheduled ? 'It will try again at the next check.' : 'It is checked again when an Operator presses Run now.'
}

export function cantCheckWords(problem: string | null, checking: Checking): string {
  return `${problem ?? 'Can’t check right now.'} ${checkedAgain(checking)}`
}

/** GitHub told the check the saved repository has no home: the row says so, with no way to fix it by button. */
export function notFoundWords(row: Pick<WatchedSoftwareView, 'name' | 'source'>, { operator, scheduled, paused }: Checking & { readonly operator: boolean }): string {
  const skipped = `GitHub can’t find ${row.source.ref}, and doesn’t say where it moved.`
  if (!operator) return `${skipped} An Operator can fix this.`
  return `${skipped} Remove it and add it again at its new address. ${checkedAgain({ scheduled, paused })}`
}

/** What Ask the team starts with for software GitHub can't find. The person can change every word. */
export function askWhereWords(row: Pick<WatchedSoftwareView, 'name' | 'source'>): string {
  return `GitHub can’t find ${row.source.ref}, and doesn’t say where it moved. Where does ${row.name} live now?`
}

/** GitHub renamed the saved repository and passes the old name on to the new one. */
export function movedWords(row: Pick<WatchedSoftwareView, 'source' | 'moved_to'>): string {
  return `GitHub now calls this project ${row.moved_to}. We saved ${row.source.ref}, and checks still reach it through GitHub’s redirect.`
}

export function askNewAddressWords(row: Pick<WatchedSoftwareView, 'name' | 'moved_to'>): string {
  return `Read ${row.name} from ${row.moved_to} from now on? Only our list changes. Nothing is written to GitHub or Jira.`
}

export const NEW_ADDRESS_ASK = 'Use the new address'

export function movedHeadline(name: string, saved: string, movedTo: string): string {
  return `GitHub moved ${name} from ${saved} to ${movedTo}.`
}

export function notFoundHeadline(name: string, saved: string): string {
  return `GitHub can’t find ${saved}, the address saved for ${name}.`
}

export type StatusTone = 'bad' | 'wait' | 'good' | 'quiet'

export interface SoftwareState {
  /** The pill's words, the same on the Watchlist rows, the panel and the software page. */
  readonly words: string
  readonly tone: StatusTone
  /** Which part of the count line the row counts in. */
  readonly part: LinePart
}

type LinePart = 'newer' | 'gone' | 'cant' | 'current' | 'watching'

/**
 * The state of a watched software in the sketch's words: Can’t find, Newer out, Watching, Up to date. Everything that says a state reads this,
 * so a pill and a count never disagree. A row whose check just failed says Can’t check, because GitHub has not said the address is gone.
 * A row with no version to compare says Watching, never Up to date. The upgrade ticket is a fact on the software page, not a state.
 */
export function stateOf(row: Pick<WatchedSoftwareView, 'status' | 'our_version' | 'not_found'>): SoftwareState {
  switch (row.status) {
    case 'cant_check':
      return row.not_found ? { words: 'Can’t find', tone: 'bad', part: 'gone' } : { words: 'Can’t check', tone: 'bad', part: 'cant' }
    case 'behind':
    case 'awaiting_approval':
    case 'ticket_open':
      return { words: 'Newer out', tone: 'wait', part: 'newer' }
    case 'not_checked':
      return { words: 'Watching', tone: 'quiet', part: 'watching' }
    case 'up_to_date':
      return row.our_version === null ? { words: 'Watching', tone: 'quiet', part: 'watching' } : { words: 'Up to date', tone: 'good', part: 'current' }
  }
}

const RANK: Record<LinePart, number> = { gone: 0, cant: 0, newer: 1, watching: 2, current: 3 }

/** The Watchlist lists what needs a person first: Can’t find, Newer out, Watching, then Up to date. */
export const watchRank = (row: Pick<WatchedSoftwareView, 'status' | 'our_version' | 'not_found'>): number => RANK[stateOf(row).part]

/** The behind card's rows: every software whose pill says Newer out, so the card, its count and the Watchlist never disagree. */
export const hasNewer = (row: Pick<WatchedSoftwareView, 'status' | 'our_version' | 'not_found'>): boolean => stateOf(row).part === 'newer'

/**
 * The answer to "Which software is behind?": how many have a newer version, or plainly that none has. When some can't yet be told,
 * the Watchlist's own count line follows, so "nothing newer" never hides software whose version nobody knows.
 */
export function behindWords(rows: readonly WatchedSoftwareView[]): string {
  const behind = rows.filter(hasNewer).length
  if (behind > 0) return `${behind} ${behind === 1 ? 'has' : 'have'} a newer version.`
  if (rows.length === 0) return 'Nothing is on the Software watchlist yet.'
  if (rows.every((row) => stateOf(row).part === 'current')) return 'Everything is up to date.'
  return `Nothing has a newer version. ${countLine(rows) ?? ''}.`
}

const lineWords: Record<LinePart, (count: number) => string> = {
  newer: (count) => `${count} ${count === 1 ? 'has' : 'have'} a newer version`,
  gone: (count) => `${count} can’t be found`,
  cant: (count) => `${count} can’t be checked`,
  current: (count) => `${count} ${count === 1 ? 'is' : 'are'} up to date`,
  watching: (count) => `${count} watching`,
}

const LINE_ORDER: readonly LinePart[] = ['newer', 'gone', 'cant', 'current', 'watching']

/**
 * The line under the page's title, such as "3 have a newer version · 1 can’t be found · 2 are up to date", from every row on the list, so a
 * search never changes it. Null for an empty list. Every row counts once, in the part its pill names.
 */
export function countLine(rows: readonly WatchedSoftwareView[]): string | null {
  if (rows.length === 0) return null
  return LINE_ORDER.flatMap((part) => {
    const count = rows.filter((row) => stateOf(row).part === part).length
    return count > 0 ? [lineWords[part](count)] : []
  }).join(' · ')
}

/** "today", or the day's date such as "Thu 12 Nov". */
function dayOf(iso: string, now: Date): string {
  const when = lineWhen(iso, now)
  return when.startsWith('Today') ? 'today' : when
}

/**
 * A Watchlist row's second line, as the sketch has it: "1.2.14 → 1.2.16 · checked by Software watchlist". The sketch's "out 5 Nov" is left out,
 * because the platform doesn't keep a release's date. `checkedBy` is null while nothing checks the list: it is paused or has no schedule.
 */
export function softwareLine(row: WatchedSoftwareView, now: Date, checkedBy: string | null): string {
  const { part } = stateOf(row)
  const version =
    part === 'gone'
      ? 'GitHub can’t find it'
      : part === 'cant'
        ? 'Can’t check right now'
        : part === 'newer'
          ? row.our_version !== null && row.newest_version !== null
            ? `${row.our_version} → ${row.newest_version}`
            : `Newest is ${row.newest_version ?? 'not known'}`
          : part === 'current'
            ? `${row.our_version ?? ''}, the newest`
            : row.newest_version !== null
              ? `Newest is ${row.newest_version}`
              : `Added ${dayOf(row.added_at, now)}`
  return `${version} · ${checkedByWords(checkedBy)}`
}

/** "Added today" or "Added Thu 12 Nov", only for software nothing has been read for yet: a first check puts a version on the row. */
export function addedWords(row: WatchedSoftwareView, now: Date): string | null {
  return stateOf(row).part === 'watching' && row.newest_version === null ? `Added ${dayOf(row.added_at, now)}` : null
}

/** A row's small line: when it was added, if nothing is known yet, then what checks it. */
export const rowNote = (row: WatchedSoftwareView, now: Date, checkedBy: string | null): string => [addedWords(row, now), checkedByWords(checkedBy)].filter(Boolean).join(' · ')

/** What checks a row: "checked by Software watchlist", or "not checked automatically" while nothing checks the list. */
export const checkedByWords = (checkedBy: string | null): string => (checkedBy ? `checked by ${checkedBy}` : NOT_AUTOMATIC.toLowerCase())

/** The side panel's one sentence on where the software stands. Nothing here is guessed: a version nobody knows is said to be unknown. */
export function sentenceFor(row: WatchedSoftwareView): string {
  const { part } = stateOf(row)
  if (part === 'gone') return row.moved_to ? `GitHub now calls this project ${row.moved_to}.` : `GitHub can’t find ${row.source.ref}, and doesn’t say where it moved.`
  if (part === 'cant') return row.newest_version !== null ? `The last check stopped. The newest version it read was ${row.newest_version}.` : 'The last check stopped before it read the newest version.'
  if (row.newest_version === null) return 'Not checked yet. The first check reads the newest release.'
  if (row.our_version === null) return `Newest is ${row.newest_version}. The version you run isn’t known yet.`
  return part === 'current' ? `You run ${row.our_version}, the newest.` : `You run ${row.our_version}. Newest is ${row.newest_version}.`
}

/** The software page's Upgrade ticket fact. `declined` is the latest check's declined record, when an Approver said no to this row's ticket. */
export function ticketFact(row: Pick<WatchedSoftwareView, 'status' | 'open_ticket' | 'our_version' | 'not_found'>, declined: string | null): string {
  if (declined) return declined
  switch (row.status) {
    case 'awaiting_approval':
      return 'Waiting for approval'
    case 'ticket_open':
      return row.open_ticket ? `${row.open_ticket}, open in Jira` : 'Open in Jira'
    case 'cant_check':
      return 'None yet. The last check stopped before it could tell.'
    case 'up_to_date':
      return row.our_version === null ? 'None yet' : 'Not needed'
    case 'behind':
    case 'not_checked':
      return 'None yet'
  }
}

export const PAUSED_WORDS = 'Paused. No check runs until an Operator resumes it.'
export const TURNED_OFF_WORDS = 'Turned off. No check runs until it is turned back on.'

/** True when the schedule starts checks: it is set, and not held because its owner can no longer run it. */
export function scheduleRuns(schedule: ScheduleView | null | undefined): boolean {
  return schedule != null && !schedule.held
}

/** The workflow that checks the watchlist, as the rows, the side panel and a software's page name it. */
export const CHECKER = 'Software watchlist'

/** Whether the Software watchlist checks on its own: it has a schedule that runs, and it is not paused. */
export const checksOnItsOwn = (view: Pick<WatchlistView, 'schedule' | 'state'> | null | undefined): boolean => scheduleRuns(view?.schedule) && view?.state !== 'paused'

export const NOT_AUTOMATIC = 'Not checked automatically'

/** Why a held schedule starts nothing and how it runs again, in the platform's words, the one source the Software page and the workflow page show. Null while it is not held. */
export function heldWords(schedule: { readonly held?: ScheduleHold | null; readonly held_words?: string | null }): string | null {
  return schedule.held ? (schedule.held_words ?? 'Not running.') : null
}

/**
 * What the schedule does next. The view names no next check while the watchlist is paused or the schedule is held, and paused wins over held.
 * The next check is in the schedule's own zone, as on the Workflows list, and always names its zone, as this page always has.
 */
/** When the next check runs, while the schedule will start one. Null while the watchlist is paused, held or has no schedule. */
export function nextCheckOf(view: Pick<WatchlistView, 'state' | 'schedule'> | null): NextRun | null {
  const schedule = view?.schedule
  if (!schedule || view.state === 'paused' || schedule.held || schedule.next_at === null) return null
  return { at: schedule.next_at, zone: schedule.time_zone }
}

export function nextCheckWords(schedule: ScheduleView, paused: boolean, turnedOff = false): string {
  const held = heldWords(schedule)
  if (turnedOff) return TURNED_OFF_WORDS
  if (held && !paused) return held
  if (schedule.next_at === null) return PAUSED_WORDS
  return `Next check ${dateAndClock(schedule.next_at, schedule.time_zone)}, ${timesZone(schedule.time_zone)}.`
}

/** The schedule's note says this with or without a schedule. The side panel's When row leaves it out. */
export const ONE_APPROVAL = 'One approval covers all the upgrade tickets.'

export function noScheduleWords({ operator, paused, turnedOff = false }: { readonly operator: boolean; readonly paused: boolean; readonly turnedOff?: boolean }): string {
  if (turnedOff) return `No schedule. ${TURNED_OFF_WORDS}`
  if (paused) return `No schedule. ${PAUSED_WORDS}`
  return operator ? 'No schedule. Press Run now to check by hand.' : 'No schedule. An Operator can press Run now to check by hand.'
}

export function emptyWords({ operator, scheduled, paused }: { readonly operator: boolean } & Checking): string {
  if (!operator) return 'An Operator can add the tools your team runs.'
  if (paused) return 'Add the tools your team runs. They can be checked once an Operator resumes the watchlist.'
  return scheduled ? 'Add the tools your team runs. Each one is checked at the next check.' : 'Add the tools your team runs, then press Run now to check them.'
}

const dayLabel: Record<Day, string> = {
  every_day: 'every day',
  weekdays: 'every weekday',
  monday: 'every Monday',
  tuesday: 'every Tuesday',
  wednesday: 'every Wednesday',
  thursday: 'every Thursday',
  friday: 'every Friday',
  saturday: 'every Saturday',
  sunday: 'every Sunday',
}

export const DAYS: readonly Day[] = ['every_day', 'weekdays', 'monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday']

export const dayOption: Record<Day, string> = {
  every_day: 'Every day',
  weekdays: 'Every weekday',
  monday: 'Monday',
  tuesday: 'Tuesday',
  wednesday: 'Wednesday',
  thursday: 'Thursday',
  friday: 'Friday',
  saturday: 'Saturday',
  sunday: 'Sunday',
}

const REPO = /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})\/[A-Za-z0-9._-]{1,100}$/
const DOT_SEGMENT = /\/\.\.?$/
const VERSION = /^[vV]?\d+\.\d+\.\d+$/
/** A Maven or npm package's version (ADR 0025): three numbers and at most one qualifier that marks a final build. platform-api holds the same rule. */
const PACKAGE_VERSION = /^\d+\.\d+\.\d+(?:\.Final|\.RELEASE|\.GA|-jre|-android)?$/
const CLOCK = /^([01][0-9]|2[0-3]):[0-5][05]$/
const NAME_LIMIT = 80

export const NAME_HELP = 'I know common software, such as Kubernetes. If I don’t know yours, you can choose where it’s published.'

export const REPO_HELP = 'Paste the project’s GitHub link, or type owner/name.'
const REPO_BAD = 'That doesn’t look like a GitHub project. Paste its GitHub link, or type owner/name.'
const REPO_EMPTY = `Type its GitHub repository. ${REPO_HELP}`

/** Where a watched software is published (ADR 0025). The Version checker reads each one. */
export type SourceKind = 'github' | 'maven' | 'npm'
export const SOURCE_KINDS: readonly SourceKind[] = ['github', 'maven', 'npm']
export const SOURCE_NAMES: Readonly<Record<SourceKind, string>> = { github: 'GitHub', maven: 'Maven Central', npm: 'npm' }

/** A package's known vulnerabilities are looked up at each check. A GitHub project names no package to look up. */
export const isPackage = (kind: SourceKind): boolean => kind !== 'github'

/** The field that names the software at its source: its label, an example and the help under it. */
export const SOURCE_FIELDS: Readonly<Record<SourceKind, { readonly label: string; readonly placeholder: string; readonly help: string }>> = {
  github: { label: 'GitHub repository', placeholder: 'owner/name', help: REPO_HELP },
  maven: { label: 'Maven coordinates', placeholder: 'groupId:artifactId', help: 'Type groupId:artifactId, for example org.apache.logging.log4j:log4j-core.' },
  npm: { label: 'npm package', placeholder: 'package-name', help: 'Type the package name, for example express or @nestjs/core.' },
}

// The same shapes platform-api and the agent runtime accept (MAVEN_COORDINATE_PATTERN, NPM_PACKAGE_PATTERN).
const PACKAGE: Readonly<Record<Exclude<SourceKind, 'github'>, RegExp>> = {
  maven: /^[A-Za-z0-9_-]{1,60}(?:\.[A-Za-z0-9_-]{1,60}){0,10}:[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}$/,
  npm: /^(?:@[a-z0-9~-][a-z0-9._~-]{0,100}\/)?[a-z0-9~-][a-z0-9._~-]{0,113}$/,
}
const PACKAGE_BAD: Readonly<Record<Exclude<SourceKind, 'github'>, string>> = {
  maven: 'That doesn’t look like Maven coordinates. Type groupId:artifactId, for example org.apache.logging.log4j:log4j-core.',
  npm: 'That doesn’t look like an npm package name. Type it in small letters, for example express or @nestjs/core.',
}

/** The page that lists the versions the check reads. */
export function sourceUrl(kind: SourceKind, ref: string): string {
  if (kind === 'maven') {
    const [group = '', artifact = ''] = ref.split(':')
    return `https://central.sonatype.com/artifact/${group}/${artifact}/versions`
  }
  if (kind === 'npm') return `https://www.npmjs.com/package/${ref}?activeTab=versions`
  return `https://github.com/${ref}`
}

/** Where a watched software is read, as the software page's Source fact says it, as the sketch draws it (ADR 0025). */
export function sourceAt(kind: SourceKind, ref: string): string {
  if (kind === 'maven') return `central.sonatype.com/artifact/${ref.replace(':', '/')}`
  if (kind === 'npm') return `npmjs.com/package/${ref}`
  return `github.com/${ref}`
}

/** One watched source: what the list already holds, to refuse the same one twice. A change of case is the same source. */
export interface Watched {
  readonly kind: SourceKind
  readonly ref: string
}

const sameSource = (a: Watched, b: Watched) => a.kind === b.kind && a.ref.toLowerCase() === b.ref.toLowerCase()

/** The name of a software at its source, as the platform wants it, or what is wrong. */
export function checkSource(kind: SourceKind, text: string, watched: readonly Watched[] = []): Checked<string> {
  if (kind === 'github') return checkRepo(text, watched.filter((w) => w.kind === 'github').map((w) => w.ref))
  const ref = text.trim()
  if (ref === '') return { ok: false, words: `Type its ${kind === 'maven' ? 'Maven coordinates' : 'npm package name'}. ${SOURCE_FIELDS[kind].help}` }
  if (!PACKAGE[kind].test(ref)) return { ok: false, words: PACKAGE_BAD[kind] }
  if (watched.some((w) => sameSource(w, { kind, ref }))) return { ok: false, words: `${ref} is already on the list.` }
  return { ok: true, value: ref }
}

/** The add body: a GitHub project as repo, a package as package with its registry. */
export function addBody(name: string, kind: SourceKind, ref: string, version: string | null): AddSoftware {
  const where = kind === 'github' ? { repo: ref } : { package: { kind, ref } }
  return { name, ...where, ...(version === null ? {} : { our_version: version }) }
}

/**
 * What Home's card sends to add a match: a package with the version typed on the card, if any, which is the one its known
 * vulnerabilities are looked up in. A GitHub project sends no version, as before.
 */
export function homeAdd(name: string, kind: SourceKind, ref: string, typed: string): Checked<AddSoftware> {
  if (!isPackage(kind)) return { ok: true, value: addBody(name, kind, ref, null) }
  const version = checkVersion(typed, kind)
  return version.ok ? { ok: true, value: addBody(name, kind, ref, version.value) } : version
}

/** What Home's card says about known vulnerabilities once a package is on the watchlist. Nothing for a GitHub project. */
export function addedVulnerabilityWords(body: AddSoftware): string {
  if (!body.package) return ''
  return body.our_version ? `Each check also looks up known vulnerabilities in ${body.our_version}.` : 'Without your version, known vulnerabilities aren’t looked up.'
}

/**
 * The upgrade ticket a release check or the watchlist writes, and where: "an upgrade ticket in Jira project MOCK, after approval".
 * It says "after approval" only for a caller that knows an Ask an Approver step stands before the ticket, since a ticket with no such step is made with no one asked.
 */
export const upgradeTicketWords = (project: unknown, afterApproval: boolean): string =>
  `an upgrade ticket in Jira${typeof project === 'string' && project.trim() !== '' ? ` project ${project}` : ''}${afterApproval ? ', after approval' : ''}`

/** What Home's card says once software is added: where the watchlist's upgrade tickets go, so the project it writes in is never unseen. */
export const addedTicketWords = (view: Pick<WatchlistView, 'ticket_project'>): string => `If it falls behind, the watchlist creates ${upgradeTicketWords(view.ticket_project, true)}.`

/** The ref an add body names, for messages. */
export const refOf = (body: AddSoftware): string => body.package?.ref ?? body.repo ?? ''

type Checked<T> = { readonly ok: true; readonly value: T } | { readonly ok: false; readonly words: string }

/** A pasted GitHub link or owner/name, as the owner/name the platform wants. */
export function repoOf(text: string): string {
  const trimmed = text.trim()
  const link = /github\.com\/([^/\s]+\/[^/\s#?]+)/i.exec(trimmed)
  return (link?.[1] ?? trimmed).replace(/\.git$/i, '').replace(/\/$/, '')
}

export function checkRepo(text: string, watched: readonly string[] = []): Checked<string> {
  const repo = repoOf(text)
  if (repo === '') return { ok: false, words: REPO_EMPTY }
  if (!REPO.test(repo) || DOT_SEGMENT.test(repo)) return { ok: false, words: REPO_BAD }
  if (watched.some((ref) => ref.toLowerCase() === repo.toLowerCase())) return { ok: false, words: `${repo} is already on the list.` }
  return { ok: true, value: repo }
}

export function checkName(text: string, watched: readonly string[] = []): Checked<string> {
  const name = text.trim()
  if (name === '') return { ok: false, words: 'Give the software a name.' }
  if (name.length > NAME_LIMIT) return { ok: false, words: `Keep the name to ${NAME_LIMIT} letters or fewer.` }
  if (watched.some((known) => known.toLowerCase() === name.toLowerCase())) return { ok: false, words: `${name} is already on the list.` }
  return { ok: true, value: name }
}

export const VERSION_HELP = 'Leave it empty if you don’t know. It shows as Not known, and the check tells you about releases newer than the newest one it first reads.'
/** Where a package's known vulnerabilities show. The Software page keeps no copy of them (ADR 0025). */
export const VULNERABILITIES_WHERE = 'The last check’s run says how many there are and names the worst. An upgrade ticket lists each one, linked to NVD or OSV.'
export const PACKAGE_VERSION_HELP = `${VERSION_HELP} Give it, and each check also looks up known vulnerabilities in it. ${VULNERABILITIES_WHERE}`
/** The version help on Home's card for a package: the only place it can be given there (ADR 0025). */
export const HOME_PACKAGE_VERSION_HELP = 'Give it, and each check also looks up known vulnerabilities in it. Without it, they aren’t looked up.'

/**
 * What the Software page says about a package's known vulnerabilities, or null for a GitHub project, which names no package. They are
 * looked up only in a version someone gave or an upgrade ticket set when marked Done, never in one the first check read.
 */
export const VULNERABILITIES_NEXT = 'Not looked up yet. The next check looks them up in this version.'

/**
 * What a package's page says about its known vulnerabilities, and the run to open: only the last check, and only when that
 * check looked this version up, so the link never leads to a run without them (ADR 0025).
 */
export function vulnerabilityFact(
  row: WatchedSoftwareView,
  lastCheck: { readonly run_id: string; readonly started_at: string } | null,
): { readonly words: string; readonly run: string | null } | null {
  if (!isPackage(row.source.kind)) return null
  const given = row.our_version_source
  if (row.our_version === null || given?.kind === 'first_check') {
    return { words: 'Not looked up. They’re looked up only in a version someone gave, or one an upgrade ticket set when marked Done.', run: null }
  }
  const started = lastCheck ? Date.parse(lastCheck.started_at) : NaN
  const checked = row.checked_at ? Date.parse(row.checked_at) : NaN
  // A version kept from before versions had a source has no time, and was given before any check here.
  const givenAt = given ? Date.parse(given.at) : -Infinity
  const lookedUp = lastCheck !== null && givenAt <= started && checked >= started
  return lookedUp ? { words: VULNERABILITIES_WHERE, run: lastCheck.run_id } : { words: VULNERABILITIES_NEXT, run: null }
}

const VERSION_BAD = 'Type the version as three numbers, such as 1.2.14.'
const PACKAGE_VERSION_BAD = 'Type the version as three numbers, such as 1.2.14. A final build’s ending, such as .Final or -jre, can follow them.'

/** A package's version may end as its registry writes a final build, as 4.1.115.Final or 33.3.1-jre. A GitHub version may not. */
export function checkVersion(text: string, kind: SourceKind = 'github'): Checked<string | null> {
  const version = text.trim()
  if (version === '') return { ok: true, value: null }
  const pkg = isPackage(kind)
  if (!(pkg ? PACKAGE_VERSION : VERSION).test(version)) return { ok: false, words: pkg ? PACKAGE_VERSION_BAD : VERSION_BAD }
  return { ok: true, value: version }
}

export interface FormErrors {
  readonly name?: string
  readonly repo?: string
  readonly version?: string
  readonly form?: string
}

const REFUSED_FIELD: Record<string, keyof FormErrors> = { name: 'name', repo: 'repo', ref: 'repo', package: 'repo', our_version: 'version' }
const REFUSED_WORDS: Record<keyof FormErrors, string> = {
  name: `Give the software a name of ${NAME_LIMIT} letters or fewer.`,
  repo: REPO_BAD,
  version: VERSION_BAD,
  form: 'The list is full. Remove software you no longer run, then add this one.',
}

export function addProblems(error: unknown): FormErrors | null {
  if (!(error instanceof ApiError) || error.status !== 422) return null
  const detail = (error.body as { detail?: unknown } | null)?.detail
  if (!Array.isArray(detail)) return null
  const found: Partial<Record<keyof FormErrors, string>> = {}
  for (const problem of detail as { type?: unknown; loc?: unknown }[]) {
    const loc = Array.isArray(problem.loc) ? problem.loc : []
    const field = problem.type === 'watchlist_full' ? 'form' : REFUSED_FIELD[String(loc.at(-1))]
    if (field) found[field] = REFUSED_WORDS[field]
  }
  return Object.keys(found).length > 0 ? found : null
}

export function checkClock(text: string): Checked<string> {
  const at = text.trim()
  return CLOCK.test(at) ? { ok: true, value: at } : { ok: false, words: 'Pick a time on a 5-minute step, such as 9:00.' }
}

export function matches(count: number): string {
  if (count === 0) return 'No matches'
  return count === 1 ? '1 match' : `${count} matches`
}

function matchesQuery(row: WatchedSoftwareView, query: string): boolean {
  const q = query.trim().toLowerCase()
  return q === '' || `${row.name} ${row.source.ref}`.toLowerCase().includes(q)
}

/** Every row stays in Software we watch, so its count is the real number. Only the search narrows it. */
export function rowsMatching(rows: readonly WatchedSoftwareView[], query: string): WatchedSoftwareView[] {
  return rows.filter((row) => matchesQuery(row, query))
}

export function rowDomId(softwareId: string): string {
  return `software-${softwareId}`
}

export function versionSourceWords(source: VersionSourceView | null): string {
  if (source === null) return 'Not known until the first check'
  switch (source.kind) {
    case 'given':
      return 'Given when added'
    case 'first_check':
      return 'Compared from the first check'
    case 'ticket_done':
      return source.ticket ? `From ${source.ticket}, marked Done` : 'From a ticket marked Done'
  }
}

export const NOT_KNOWN = 'Not known'

interface Ours {
  readonly version: string
  readonly note: string
}

/** What the row says the team runs. When nobody knows, it says so, and never shows the newest release in its place. */
export function oursOf(row: WatchedSoftwareView): Ours {
  if (row.our_version !== null) return { version: row.our_version, note: versionSourceWords(row.our_version_source) }
  if (row.compared_from) return { version: NOT_KNOWN, note: `Telling you about releases newer than ${row.compared_from}, the newest the first check read` }
  return { version: NOT_KNOWN, note: 'The first check reads the newest release. Later checks tell you about newer ones' }
}

interface Newest {
  readonly version: string
  readonly note: string | null
}

export function newestOf(row: WatchedSoftwareView): Newest {
  if (row.newest_version === null) return { version: row.status === 'not_checked' ? 'Not checked yet' : 'Not known', note: null }
  const keptFrom = row.status === 'cant_check' ? row.newest_read_at : null
  return { version: row.newest_version, note: keptFrom ? `Last read ${dateAndClock(keptFrom)}` : null }
}

export function clockWords(at: string): string {
  return at.replace(/^0/, '')
}

/** "every Monday", "every weekday". */
export const everyWords = (day: Day): string => dayLabel[day]

export function repeatWords({ day, at }: { readonly day: Day; readonly at: string }): string {
  return `${dayLabel[day]} at ${clockWords(at)}`
}

/** "Checked every Monday at 9:00, set by Carol.", with the schedule's zone after the time when it is not the team's: "at 9:00 London time". */
export function scheduleWords(schedule: ScheduleView): string {
  const zone = scheduleZoneName(schedule.time_zone)
  return `Checked ${repeatWords(schedule)}${zone ? ` ${zone}` : ''}, set by ${schedule.owner_name}.`
}

/** Why the last check stopped, in the AI troubleshooter's sentence from the platform, as the run says it. */
export function stoppedWords(whyStopped: string | null): string {
  return whyStopped === null ? 'The last check stopped.' : `The last check stopped: ${sentence(lowerStart(whyStopped))}`
}

export function scheduleOwnerWords(schedule: ScheduleView): string {
  return `Scheduled checks count as ${schedule.owner_name}’s work, so ${schedule.owner_name} can’t approve them.`
}

/** The ticket keys one row holds: the open one, and the one our version came from. These are the only keys its words may link. */
export function ticketsOf(row: WatchedSoftwareView): string[] {
  return [row.open_ticket, row.our_version_source?.ticket].filter((key): key is string => typeof key === 'string' && key !== '')
}

interface HistoryLine {
  readonly when: string
  readonly words: string
}

/**
 * What the platform has kept about one row. It stores the latest facts, not every earlier check. `declined` is the declined record of the
 * check that found this row's newer version, with what happens next, in the words the row's note gives it.
 */
export function historyOf(row: WatchedSoftwareView, nameOf: (id: string) => string, declined: string | null): HistoryLine[] {
  const now: HistoryLine[] = []
  if (row.open_ticket) now.push({ when: 'Now', words: `${row.open_ticket} is open in Jira for the upgrade.` })
  else if (row.status === 'awaiting_approval') now.push({ when: 'Now', words: 'An upgrade ticket is waiting for approval.' })
  const dated: { readonly at: string; readonly words: string }[] = []
  const failed = row.status === 'cant_check'
  if (row.checked_at && failed) dated.push({ at: row.checked_at, words: row.problem ? `Couldn’t check. ${row.problem}` : 'Couldn’t check.' })
  const readAt = row.newest_read_at ?? (failed ? null : row.checked_at)
  if (readAt) dated.push({ at: readAt, words: declined && row.newest_version ? `Found ${row.newest_version}. ${declined}` : `Checked. The newest version is ${row.newest_version ?? 'unknown'}.` })
  if (!row.checked_at) now.push({ when: 'Not yet', words: 'Not checked yet.' })
  const source = row.our_version_source
  if (source && row.our_version === null && row.compared_from) {
    dated.push({ at: source.at, words: `Our version is not known. Later checks tell about releases newer than ${row.compared_from}, the newest the first check read.` })
  }
  if (source && row.our_version) {
    const words = source.kind === 'ticket_done' ? `Our version moved to ${row.our_version}. It came from ${source.ticket ?? 'a ticket'}, marked Done.` : `Our version is ${row.our_version}. ${versionSourceWords(source)}.`
    dated.push({ at: source.at, words })
  }
  for (const change of row.address_changes) {
    const who = nameOf(change.by)
    dated.push({ at: change.at, words: change.kind === 'use' ? `${who} used the new address ${change.to_repo}. It was ${change.from_repo}.` : `${who} put the address back to ${change.to_repo}. It was ${change.from_repo}.` })
  }
  dated.push({ at: row.added_at, words: `Added by ${nameOf(row.added_by)}.` })
  const newestFirst = [...dated].sort((a, b) => Date.parse(b.at) - Date.parse(a.at))
  return [...now, ...newestFirst.map(({ at, words }) => ({ when: dateAndClock(at), words }))]
}
