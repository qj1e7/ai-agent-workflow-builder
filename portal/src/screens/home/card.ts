import type {
  CardDefinition,
  CardView,
  CreateAgentUseCase,
  Day,
  DraftView,
  InputKind,
  PartReason,
  PartView,
  PlanOut,
  RowKind,
  RowState,
  ScheduleIn,
  SetupCardReply,
  ToolId,
  UseCaseCreated,
} from '../../api/types'
import { checkClock, checkRepo, clockWords, everyWords, repeatWords, repoOf } from '../software/software'

export type Step = 1 | 2 | 3 | 4

export const NAME_LIMIT = 80
const VALUE_LIMIT = 200
const DRAFT_NAME_LIMIT = 60

export type ChipState = RowState | 'edited' | 'checking' | 'unchecked'

export interface PlannerRow {
  readonly text: string
  readonly state: RowState
  readonly note: string | null
}

export interface Row {
  readonly kind: RowKind
  readonly text: string
  readonly state: ChipState
  readonly note: string | null
  readonly planner: PlannerRow | null
}

/** How often it runs. `manual` is no schedule: it runs only when someone presses Run now. */
export type Often = '' | 'every_day' | 'weekdays' | 'week' | 'manual'
export type Weekday = Exclude<Day, 'every_day' | 'weekdays'>

export interface When {
  readonly often: Often
  readonly day: Weekday | ''
  readonly at: string
  readonly filledFrom: string | null
}

export interface Form {
  readonly step: Step
  readonly text: string
  readonly rows: readonly Row[]
  readonly typed: Readonly<Record<string, string>>
  readonly when: When
  readonly name: string
  /** The Operator chose a new workflow over the Software watchlist, so each part is checked as a part, never sent to the watchlist. */
  readonly carriedOn: boolean
  /** Each part of their request the Planner marked with a cross or a question (spec 6.5). A tick needs no keeping, since the rows hold what it will do. */
  readonly marked: readonly PartView[]
  /** Stated restrictions travel with the saved plan. A Teams exception is never preselected. */
  readonly constraints?: SetupCardReply['constraints']
}

export const EMPTY_WHEN: When = { often: '', day: '', at: '', filledFrom: null }

export const EMPTY_FORM: Form = { step: 1, text: '', rows: [], typed: {}, when: EMPTY_WHEN, name: '', carriedOn: false, marked: [] }

export const ROW_LABEL: Record<RowKind, string> = { schedule: 'When', look_for: 'Looks for', do: 'Does', where: 'Where it goes' }

const SAY_IT: Record<RowKind, string> = {
  schedule: 'you say when it runs',
  look_for: 'you say what to look for',
  do: 'you say what it does',
  where: 'you say where it goes',
}
const CHANGE_IT = 'you change what I can’t do'
const CHECK_IT = 'I’ve checked your new words'
const NOT_CHECKED = 'I couldn’t check this field just now. Your words are still here.'
const CANT_YET = 'I can’t do this yet.'
const KINDS: readonly RowKind[] = ['schedule', 'look_for', 'do', 'where']

export function changeRow(form: Form, index: number, typed: string): Form {
  const rows = form.rows.map((row, at): Row => {
    if (at !== index) return row
    const planner = row.planner ?? { text: row.text, state: row.state as RowState, note: row.note }
    const text = typed.trim()
    if (text === planner.text) return { kind: row.kind, ...planner, planner: null }
    if (text === '') return { kind: row.kind, text: '', state: 'missing', note: null, planner }
    return { kind: row.kind, text, state: 'checking', note: null, planner }
  })
  // Her new words for the tickets replace the ones the Planner asked how many days about.
  const marked = form.rows[index]?.kind === 'look_for' ? form.marked.filter((part) => part.reason !== 'how_many_days') : form.marked
  return { ...form, rows, marked, typed: withoutOldSource(form, index) }
}

// A choice made for an earlier search must never go to the agent for a new search.
function withoutOldSource(form: Form, index: number): Form['typed'] {
  if (form.rows[index]?.kind !== 'look_for') return form.typed
  const kept = { ...form.typed }
  delete kept[REPO_CHOICE]
  delete kept[REPO_FOUND]
  for (const key of Object.keys(kept)) if (key.startsWith(READ_PROJECT)) delete kept[key]
  return kept
}

export function canDrop(rows: readonly Row[], index: number): boolean {
  const row = rows[index]
  return row !== undefined && rows.some((other, at) => at !== index && other.kind === row.kind)
}

export function dropRow(form: Form, index: number): Form {
  return canDrop(form.rows, index) ? { ...form, rows: form.rows.filter((_, at) => at !== index), typed: withoutOldSource(form, index) } : form
}

export interface Blocker {
  readonly index: number
  readonly words: string
}

function blockedBy(row: Row): string | null {
  if (row.state === 'missing') return SAY_IT[row.kind]
  if (row.state === 'cant_do') return CHANGE_IT
  return row.state === 'checking' || row.state === 'unchecked' ? CHECK_IT : null
}

export function rowBlockers(rows: readonly Row[]): Blocker[] {
  const out: Blocker[] = []
  rows.forEach((row, index) => {
    const words = blockedBy(row)
    if (words !== null && !out.some((blocker) => blocker.words === words)) out.push({ index, words })
  })
  return out
}

const withoutStop = (text: string) => text.trim().replace(/[.!?]+$/, '')
const NAMES = /^(Jira|Teams|GitHub|GitLab|Confluence|Slack|Outlook|Entra)\b/

export const lowerFirst = (text: string) => (/^[A-Z][a-z]/.test(text) && !NAMES.test(text) ? text.charAt(0).toLowerCase() + text.slice(1) : text)
export const upperFirst = (text: string) => text.charAt(0).toUpperCase() + text.slice(1)

export function textsOf(rows: readonly Row[], kind: RowKind): string[] {
  return rows.filter((row) => row.kind === kind && row.text !== '').map((row) => withoutStop(row.text))
}

/**
 * A summary with no destination is still a question. Building steps now can invent a
 * ticket in the team's default project. This stays true even while projects are loading.
 */
export function needsSummaryDestination(rows: readonly Row[]): boolean {
  return rows.length === 4 && rows.some(row => row.kind === 'where' && row.state === 'missing')
    && rows.some(row => row.kind === 'do' && row.state === 'understood' && row.text === 'Sum them up')
    && rows.some(row => row.kind === 'look_for' && /\btickets\b/i.test(row.text))
}

/** The search that can take one project choice. A plain report filter may have no key yet. */
export function summarySearch(rows: readonly Row[]): { readonly row: Row; readonly key: string | null } | null {
  if (!needsSummaryDestination(rows)) return null
  const row = rows.find(item => item.kind === 'look_for')
  if (row?.state !== 'understood') return null
  const match = /\btickets(?: in ([A-Z][A-Z0-9_]{1,9}))?$/.exec(row.text)
  if (!match || /\btickets in\b/.test(row.text.slice(0, match.index))) return null
  return { row, key: match[1] ?? null }
}

/** A single Jira agent can only read and create in one project. Keep this in sync with
 * render_search and composed.py, including the optional assignee and date filters. */
function ticketSearchProject(rows: readonly Row[]): string | null {
  if (rows.length !== 4 || !rows.some(row => row.kind === 'schedule')) return null
  if (!rows.some(row => row.kind === 'do' && row.state === 'understood'
    && (row.text === 'Create 1 Jira ticket' || row.text.startsWith('Create one ticket that ')))) return null
  const search = rows.find(row => row.kind === 'look_for' && (row.state === 'understood' || row.state === 'edited'))
  if (search?.text.match(/\btickets in /gi)?.length !== 1) return null
  return /\b[Tt]ickets in ([A-Z][A-Z0-9]{1,9})(?=$| assigned to | with no assignee|, (?:with|created|updated|finished) )/.exec(search.text)?.[1] ?? null
}

export function needsTicketProject(rows: readonly Row[]): boolean {
  return rows.some(row => row.kind === 'where' && row.state === 'missing') && ticketSearchProject(rows) !== null
}

export function conflictingReportProjects(rows: readonly Row[]): readonly [string, string] | null {
  const source = ticketSearchProject(rows)
  const place = rows.find(row => row.kind === 'where' && (row.state === 'understood' || row.state === 'edited'))
  if (!source || !place) return null
  const target = /^Jira project ([A-Z][A-Z0-9]{1,9})$/.exec(place.text)?.[1]
    ?? (place.state === 'edited' ? /^In the ([A-Z][A-Z0-9_]{1,254}) project$/.exec(place.text)?.[1] : undefined)
  return target && source !== target ? [source, target] : null
}

export function taskWithoutSchedule(rows: readonly Row[]): string {
  const looks = textsOf(rows, 'look_for').map(lowerFirst).join(' and ')
  const does = textsOf(rows, 'do').join(' and ')
  const where = textsOf(rows, 'where').join(' and ')
  return [looks ? `Find ${looks}.` : '', does ? `${upperFirst(does)}.` : '', where ? `Where it goes: ${where}.` : ''].filter(Boolean).join(' ')
}

export interface AgentInput {
  readonly name: string
  readonly kind: InputKind
  readonly what: string
}

export interface PlanAgent {
  readonly index: number
  readonly name: string
  readonly card: { readonly kind: 'saved'; readonly id: string } | { readonly kind: 'drafted'; readonly definition: CardDefinition }
  readonly inputs: readonly AgentInput[]
  readonly blocks: readonly { readonly say: string; readonly tool: ToolId | null }[]
  readonly found: Readonly<Record<string, string>>
}

export type PlanView =
  | { readonly kind: 'agents'; readonly agents: readonly PlanAgent[]; readonly problems: readonly string[]; readonly notIncluded: readonly string[] }
  | { readonly kind: 'cannot'; readonly reason: string; readonly missing: readonly string[] }
  | { readonly kind: 'trouble'; readonly message: string }

const INPUT_KINDS: readonly InputKind[] = ['github_repo', 'jira_project', 'confluence_page', 'text']
const PROJECT_IN = /\b(?:project|in)\s+([A-Z][A-Z0-9_]{1,9})\b/

function foundIn(rows: readonly Row[], kind: InputKind): string | null {
  const words = rows.filter((row) => row.kind !== 'schedule').map((row) => row.text).join(' \n ')
  if (kind === 'jira_project') return PROJECT_IN.exec(words)?.[1] ?? null
  if (kind === 'github_repo') return rows.filter((row) => row.kind === 'look_for').map((row) => repoFrom(RELEASES_OF.exec(row.text.trim())?.[1] ?? row.text)).find((repo) => repo !== null) ?? null
  return null
}

const toolOf = (tool: string | null | undefined): ToolId | null => (tool ? (tool as ToolId) : null)

export function planView(answer: PlanOut, rows: readonly Row[]): PlanView {
  const plan = proposedPlan(answer, rows)
  if (plan.kind !== 'agents' || plan.problems.length || plan.notIncluded.length) return plan
  const project = ticketSearchProject(rows)
  if (!project) return plan

  // A saved agent can be valid in its own right and still be wrong for this report.
  // Compare the actual tools and project, never the agent's name or explanation.
  const tools = plan.agents.flatMap(agent => agent.blocks.map(block => block.tool)).filter(tool => tool !== null)
  const searchesThenWrites = tools[0] === 'jira.search' && tools.at(-1) === 'jira.create_ticket'
    && tools.slice(1, -1).every(tool => tool === 'jira.read_ticket' || tool === 'jira.search')
  const sameProject = plan.agents.every(agent => {
    const input = agent.inputs.find(item => item.kind === 'jira_project')
    return input && (!agent.found[input.name] || agent.found[input.name] === project)
  })
  return searchesThenWrites && sameProject
    ? plan
    : { kind: 'trouble', message: `The proposed steps don’t match your Jira report. I need to search ${project} and create one ticket there.` }
}

function proposedPlan(answer: PlanOut, rows: readonly Row[]): PlanView {
  switch (answer.decision) {
    case 'use_one':
    case 'use_several':
      return {
        kind: 'agents',
        problems: [],
        notIncluded: [],
        agents: answer.agents.map((agent, index) => ({
          index,
          name: agent.card.name,
          card: { kind: 'saved', id: agent.card.card_id },
          inputs: agent.card.inputs.map(({ name, kind, what }) => ({ name, kind, what })),
          blocks: agent.card.blocks,
          found: agent.values,
        })),
      }
    case 'new_agent': {
      const inputs = (answer.draft.inputs ?? []).map(({ name, kind, what }) => ({
        name,
        kind: INPUT_KINDS.includes(kind as InputKind) ? (kind as InputKind) : 'text',
        what: what ?? '',
      }))
      // The builder reads the one Jira project their words name, so the two never disagree. An older reply has no project.
      const read = (kind: InputKind) => (kind === 'jira_project' && answer.project !== undefined ? answer.project : foundIn(rows, kind))
      const found = Object.fromEntries(inputs.flatMap((input) => {
        const value = read(input.kind)
        return value === null ? [] : [[input.name, value]]
      }))
      return {
        kind: 'agents',
        problems: answer.problems.map((problem) => problem.message),
        notIncluded: answer.missing_tools.map((tool) => tool.need),
        agents: [
          {
            index: 0,
            name: answer.draft.name,
            card: { kind: 'drafted', definition: answer.draft },
            inputs,
            blocks: (answer.draft.blocks ?? []).map((block) => ({ say: block.say, tool: toolOf(block.tool) })),
            found,
          },
        ],
      }
    }
    case 'cannot_do':
      return { kind: 'cannot', reason: answer.reason, missing: answer.missing_tools.map((tool) => tool.need) }
    case 'model_problem':
      return { kind: 'trouble', message: answer.message }
  }
}

export const valueKey = (agent: number, input: string) => `${agent}:${input}`

// A read choice belongs to this input. Replanning may put a writer at the very same index.
const READ_PROJECT = 'jira_read:'
const readKey = (agent: PlanAgent, input: string) => READ_PROJECT + valueKey(agent.index, input)

export function readsJiraOnly(agent: PlanAgent): boolean {
  return agent.blocks.some(({ tool }) => tool === 'jira.search' || tool === 'jira.read_ticket')
    && !agent.blocks.some(({ tool }) => tool === 'jira.create_ticket')
}

/** The Jira project picked for creating a ticket. */
export const JIRA_CHOICE = 'jira_project'
/** Where the picked project came from: the team's default, or a hand. Absent until something fills it. */
export const JIRA_SOURCE = 'jira_project_source'

export function valueOf(form: Form, agent: PlanAgent, input: string): string {
  const kind = agent.inputs.find((one) => one.name === input)?.kind
  if (kind === 'jira_project' && readsJiraOnly(agent)) return form.typed[readKey(agent, input)] ?? agent.found[input] ?? ''
  const own = form.typed[valueKey(agent.index, input)]
  if (own !== undefined) return own
  if (kind === 'github_repo') {
    // The Watch row's choice is the only source. Nothing the plan read for older words goes to the agent.
    const chosen = effectiveRepo(form)
    if (chosen !== null) return chosen
    return form.typed[REPO_CHOICE] !== undefined || softwareOf(form) !== null ? '' : (agent.found[input] ?? '')
  }
  if (kind === 'jira_project') {
    const picked = form.typed[JIRA_CHOICE]
    if (picked !== undefined && picked !== '') return picked
  }
  return agent.found[input] ?? ''
}

/** The repository picked on the card, or chosen for them by the finder's one clear match. An empty value means Change cleared it. */
export const REPO_CHOICE = 'github_repo'
/** The Operator removed the Approval step on the card. It is kept in `typed` so the draft, a resumed card and the built card all say the same. */
export const STEP_REMOVED = 'approval_step_removed'
/** '1' when the person pressed Remove the step, and 'words' when their own words asked for no approval. */
const BY_WORDS = 'words'
export const stepRemoved = (form: Form): boolean => form.typed[STEP_REMOVED] !== undefined
export const stepRemovedByWords = (form: Form): boolean => form.typed[STEP_REMOVED] === BY_WORDS
export function removeStep(form: Form, removed: boolean, byWords = false): Form {
  const typed = { ...form.typed }
  if (removed) typed[STEP_REMOVED] = byWords ? BY_WORDS : '1'
  else delete typed[STEP_REMOVED]
  return { ...form, typed }
}
/** '1' when the software finder filled the repository, so the row can say where it was found. */
export const REPO_FOUND = 'github_repo_found'

/** One project the finder offered for a software's name: where it lives, and what it is. */
export interface RepoChoice {
  readonly repo: string
  readonly what: string
  /** True for a match found by searching GitHub, which is never picked for the person, even alone. */
  readonly searched: boolean
  /** How many stars it has, for a search result. Null for a match from the reviewed list. */
  readonly stars: number | null
}

/** The one match the person need not choose: a single match from the reviewed list. */
export function clearRepo(matches: readonly RepoChoice[]): string | null {
  const [only, ...others] = matches
  return only !== undefined && others.length === 0 && !only.searched ? only.repo : null
}

/** What the finder has said about the card's software so far. A trouble says why in plain words, and is never the same as no match. */
export type RepoFind =
  | { readonly state: 'checking' }
  | { readonly state: 'none' }
  | { readonly state: 'trouble'; readonly words: string }
  | { readonly state: 'found'; readonly matches: readonly RepoChoice[] }

const RELEASES_OF = /^(?:new\s+)?(?:releases?|versions?)\s+(?:of|for)\s+(.+?)\s*$/i
/** Only a release check's inferred write needs this choice. An explicit ticket keeps its project and schedule. */
export function suggestsReleaseTicket(rows: readonly Pick<Row, 'kind' | 'state' | 'text'>[]): boolean {
  return rows.some(row => row.kind === 'do' && row.state === 'changed' && row.text === 'Create 1 Jira ticket')
    && rows.some(row => row.kind === 'look_for' && RELEASES_OF.test(row.text))
}

const ON_GITHUB = /\s+(?:on|from|in|at)\s+github$/i
const NOT_A_NAME = /\b(?:tickets?|issues?|bugs?|jira|every|each|closed|open|new)\b/i

const watchRow = (form: Form) => form.rows.find(row => row.kind === 'look_for' && row.state !== 'missing' && row.state !== 'cant_do' && row.state !== 'unchecked')

/** The software the card watches by its plain name, such as FastAPI, when its words hold no owner/name. Only the name goes to the finder. */
export function softwareOf(form: Form): string | null {
  const row = watchRow(form)
  const said = (row?.text ?? '').trim().replace(/[.!?]+$/, '')
  // Words the person typed in the Watch part may be a bare name, such as React.
  const typedName = row !== undefined && (row.state === 'edited' || row.state === 'checking') && !NOT_A_NAME.test(said) && said.split(/\s+/).length <= 3 ? said : undefined
  const name = (RELEASES_OF.exec(said)?.[1] ?? typedName)?.replace(ON_GITHUB, '').trim()
  return name === undefined || name === '' || name.includes('/') ? null : name
}

/** The shape of a GitHub repository: owner/name, or its address. Nothing else with a slash in it is one, such as opened/closed. */
const REPO_SHAPE = /^(?:https?:\/\/)?(?:www\.)?(?:github\.com\/)?([A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))\/([A-Za-z0-9._-]{1,100}?)(?:\.git)?\/?$/

/** The owner/name a phrase names whole, or null. */
function repoFrom(phrase: string): string | null {
  const match = REPO_SHAPE.exec(phrase.trim().replace(/[.!?]+$/, '').replace(ON_GITHUB, ''))
  return match === null ? null : `${match[1] ?? ''}/${match[2] ?? ''}`
}

/** The owner/name the Watch part names: as what the releases are of, as an address, or as the whole phrase. */
function repoIn(form: Form): string | null {
  const row = watchRow(form)
  if (row === undefined) return null
  const said = row.text.trim().replace(/[.!?]+$/, '')
  return repoFrom(RELEASES_OF.exec(said)?.[1] ?? said)
}

/** The repository the card holds: the one picked, else the one the Watch part names, else the finder's one clear match. Null while it is still to choose. */
export function effectiveRepo(form: Form, matches: readonly RepoChoice[] = []): string | null {
  const typed = form.typed[REPO_CHOICE]
  if (typed !== undefined) return typed === '' ? null : typed
  const named = repoIn(form)
  if (named !== null) return named
  if (softwareOf(form) === null) return null
  return clearRepo(matches)
}

/** Whether the card watches software by name and no repository is chosen yet. The finder's one clear match fills it as soon as it answers. */
export function repoMissing(form: Form): boolean {
  return softwareOf(form) !== null && effectiveRepo(form) === null
}

/** A repository picked, or found: it is the one the agent reads. */
export function chooseRepo(form: Form, repo: string, found = false): Form {
  const typed: Record<string, string> = { ...form.typed, [REPO_CHOICE]: repo }
  if (found) typed[REPO_FOUND] = '1'
  else delete typed[REPO_FOUND]
  return { ...form, typed }
}

// Jira's own shape (ADR 0035): a capital letter, then capital letters, digits or underscores.
const PROJECT = /^[A-Z][A-Z0-9_]{1,254}$/

export function normalised(kind: InputKind, value: string): string {
  const text = value.trim()
  if (kind === 'github_repo') return repoOf(text)
  return kind === 'jira_project' ? text.toUpperCase() : text
}

// A page is found by its id, the digits after /pages/ in its address (1 to 20, as the platform reads it).
const PAGE_ID = /^[0-9]{1,20}$/

export function valueProblem(kind: InputKind, value: string): string | null {
  const text = normalised(kind, value)
  if (text === '') return 'Fill this in.'
  if (kind === 'github_repo') return checkRepo(text).ok ? null : 'Write it as owner/name, such as langchain-ai/langgraph.'
  if (kind === 'jira_project') return PROJECT.test(text) ? null : 'Write the project key, such as MOCK.'
  if (kind === 'confluence_page') return PAGE_ID.test(text) ? null : 'Write the page id, the digits after /pages/ in its address, such as 123456.'
  return text.length <= VALUE_LIMIT && !/[\r\n]/.test(text) ? null : `Write one line of up to ${VALUE_LIMIT} characters.`
}

export interface NextBlockers {
  readonly rows: readonly Blocker[]
  readonly words: string
}

function opensWhen(parts: readonly string[]): string {
  return parts.length === 0 ? '' : `Next opens when ${parts.join(' and ')}.`
}

export function nextBlockers(form: Form, plan: PlanView | null): NextBlockers {
  const rows = rowBlockers(form.rows)
  if (rows.length > 0) return { rows, words: opensWhen(rows.map((blocker) => blocker.words)) }
  if (plan === null) return { rows, words: opensWhen(['the plan is ready']) }
  if (plan.kind === 'cannot') return { rows, words: opensWhen(['you change your words to something I can do']) }
  if (plan.kind === 'trouble') return { rows, words: opensWhen(['the Planner can read it']) }
  if (plan.problems.length > 0) return { rows, words: opensWhen(['you change your words so the new agent has no problems']) }
  if (plan.notIncluded.length > 0) return { rows, words: opensWhen(['you change your words so nothing is left out']) }
  const empty = plan.agents.flatMap((agent) => agent.inputs.filter((input) => valueProblem(input.kind, valueOf(form, agent, input.name)) !== null).map((input) => input.name))
  return { rows, words: empty.length > 0 ? opensWhen([`you fill in ${[...new Set(empty)].join(' and ')}`]) : '' }
}

const DAY_NAMES: readonly Weekday[] = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday']

function clockIn(text: string): string {
  const twelve = /\b(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm)\b/.exec(text)
  if (twelve && Number(twelve[1]) >= 1 && Number(twelve[1]) <= 12) {
    const hour = (Number(twelve[1]) % 12) + (twelve[3] === 'pm' ? 12 : 0)
    return `${String(hour).padStart(2, '0')}:${twelve[2] ?? '00'}`
  }
  const day = /\b([01]?\d|2[0-3])[:.]([0-5]\d)\b/.exec(text)
  if (day) return `${(day[1] ?? '').padStart(2, '0')}:${day[2] ?? ''}`
  // “at 17” can only mean 17:00. “at 9” could be 9:00 or 21:00, so it is asked (bareHour).
  const late = BARE_HOUR.exec(text)
  if (late && Number(late[1]) >= 13 && Number(late[1]) <= 23) return `${late[1] ?? ''}:00`
  return /\b(?:noon|midday)\b/.test(text) ? '12:00' : ''
}

const BARE_HOUR = /\bat\s+(\d{1,2})\b(?![:.]\d)(?!\s*(?:am|pm)\b)/i

/** The two times a bare hour could mean, morning first: 9 is 9:00 or 21:00, and 12 is 0:00 or 12:00. */
export const hourChoices = (hour: number): readonly [string, string] => [`${String(hour % 12).padStart(2, '0')}:00`, `${String((hour % 12) + 12)}:00`]

/** The hour of “at 9”, which could be morning or evening. Null when the words name no such hour. */
export function bareHour(said: string): number | null {
  const found = BARE_HOUR.exec(said)
  const hour = found ? Number(found[1]) : NaN
  return hour >= 1 && hour <= 12 ? hour : null
}

/**
 * Their words for no schedule, as the Planner reads them too. An allow-list, so any other words for when it runs are asked, and a
 * schedule is never guessed. "manually" counts only for running it, so "tickets we triaged manually" is not one.
 */
const BY_HAND = /\bonly\s+when\s+i\s+ask\b|\bwhen\s+i\s+run\s+it\b|\bon\s+demand\b|\b(?:only\s+)?run(?:\s+it)?\s+manually\b|\bonly\s+manually\b/
/** A no in the same clause turns the words round, as "so I don't have to run it manually". */
const NOT_BY_HAND = /\b(?:not|never|nobody|no\s+one|without)\b|n['’]t\b/
/** Another word for how often beside them, as "on demand or weekly": the card asks How often?, never picks one. */
const OTHER_OFTEN = /\b(?:every|each|daily|weekly|fortnightly|monthly|quarterly|yearly|annually|hourly|week|month|year|hour)\b/

/** Whether the words ask to run it only by hand, in a clause with no no, and with no other word for how often. */
function byHand(text: string): boolean {
  if (OTHER_OFTEN.test(text)) return false
  return text.split(/[,.;:!?]/).some((clause) => BY_HAND.test(clause) && !NOT_BY_HAND.test(clause))
}

/** A weekly report can get its time before its day. Keep a team zone alongside that time. */
function weeklyWithoutDay(text: string): boolean {
  const local = text.trim().replace(/\s+(?:(?:in )?(?:singapore|sg) time|sgt|\(sgt\)|(?:gmt|utc)\s*\+\s*0?8)$/, '')
  return /^(?:weekly|(?:every|each) week)(?: at (?:\d{1,2}(?:[:.]\d{2})? *(?:am|pm)?|noon|midday))?$/.test(local)
}

export function readWhen(said: string): When {
  const text = ` ${said.toLowerCase()} `
  const named = DAY_NAMES.find((day) => new RegExp(`\\b${day}s?\\b`).test(text))
  const at = clockIn(text)
  let often: Often = ''
  let day: Weekday | '' = ''
  if (/\b(?:every|each) ?week ?days?\b|\bweekdays\b|\bmonday to friday\b/.test(text)) often = 'weekdays'
  else if (named) {
    often = 'week'
    day = named
  } else if (/\b(?:every|each) (?:day|morning|evening)\b|\bdaily\b/.test(text)) often = 'every_day'
  else if (weeklyWithoutDay(text)) often = 'week'
  else if (at === '' && byHand(text)) often = 'manual'
  return { often, day, at, filledFrom: said }
}

export function enterWhen(form: Form): Form {
  const said = form.rows.find((row) => row.kind === 'schedule')?.text ?? ''
  if (form.when.filledFrom === said) return form
  return { ...form, when: readWhen(said) }
}

export type WhenField = 'often' | 'day' | 'at'

/** The answers to How often?, in the order the card offers them. */
export const OFTEN_NAMES: Readonly<Record<Exclude<Often, ''>, string>> = { every_day: 'Every day', weekdays: 'Every weekday', week: 'Every week', manual: 'Only when I run it' }
const DAY_WORD = (day: Weekday) => day.charAt(0).toUpperCase() + day.slice(1)
const CLASHES: readonly PartReason[] = ['one_frequency', 'one_day', 'one_time']

/** Two days, two times or two frequencies in one schedule. The card asks which one, and never picks the first (spec 6.6). */
export const isClash = (part: PartView): boolean => part.mark === 'cant' && part.reason !== null && CLASHES.includes(part.reason)

function oftenOf(words: string): Often {
  const text = words.toLowerCase()
  if (/\bweek ?days?\b|\bmonday to friday\b/.test(text)) return 'weekdays'
  if (/\b(?:day|daily|morning|evening)\b/.test(text)) return 'every_day'
  return /\bweek(?:ly)?\b/.test(text) ? 'week' : ''
}

const dayOf = (words: string): Weekday | '' => DAY_NAMES.find((day) => new RegExp(`^${day}s?$`).test(words.trim().toLowerCase())) ?? ''

/** What one of a clash’s choices sets on the schedule, or null when the choice can’t be read as one. */
function clashSet(reason: PartView['reason'], choice: string): Partial<When> | null {
  if (reason === 'one_frequency') {
    const often = oftenOf(choice)
    return often === '' ? null : { often }
  }
  if (reason === 'one_day') {
    const day = dayOf(choice)
    return day === '' ? null : { often: 'week', day }
  }
  if (reason === 'one_time') {
    const at = clockIn(` ${choice.toLowerCase()} `)
    return at === '' ? null : { at }
  }
  return null
}

/** The choice of a clash the schedule holds now, in their words, or null while it holds none of them. */
export function clashChosen(when: When, part: PartView): string | null {
  return part.choices.find((choice) => {
    const set = clashSet(part.reason, choice)
    return set !== null && (Object.keys(set) as (keyof When)[]).every((field) => when[field] === set[field])
  }) ?? null
}

/** Their words for each part with a cross. After they pick one of a clash’s choices, only the others are left out. */
export function leftOutOf(form: Form): string[] {
  return form.marked.flatMap((part) => {
    if (part.mark !== 'cant') return []
    const chosen = isClash(part) ? clashChosen(form.when, part) : null
    const others = chosen === null ? [] : part.choices.filter((choice) => choice !== chosen)
    return [others.length > 0 ? andList(others) : part.text]
  })
}

export interface WhenChoice {
  readonly label: string
  readonly set: Partial<When>
}

/** The one thing the card asks now (spec 6.6). A schedule part is answered with choice buttons, a part in words with its editor. */
export type Question =
  | { readonly kind: 'when'; readonly field: WhenField; readonly words: string; readonly choices: readonly WhenChoice[] }
  | { readonly kind: 'row'; readonly index: number; readonly words: string }
  | { readonly kind: 'days'; readonly words: string }
  | { readonly kind: 'input'; readonly agent: number; readonly input: string; readonly words: string; readonly choices?: readonly string[] }
  /** Which Jira project the ticket goes in, asked in place of where the result goes. One click on a project answers it. */
  | { readonly kind: 'project'; readonly index: number; readonly words: string; readonly choices: readonly string[] }
  /** Which repository to watch, asked in the Watch row from the start. `checking` while the software finder works. */
  | { readonly kind: 'repo'; readonly words: string; readonly choices: readonly RepoChoice[]; readonly checking: boolean; readonly note: string | null }

const OFTEN_CHOICES: readonly WhenChoice[] = (Object.entries(OFTEN_NAMES) as [Exclude<Often, ''>, string][]).map(([often, label]) => ({ label, set: { often } }))
const DAY_CHOICES: readonly WhenChoice[] = DAY_NAMES.map((day) => ({ label: DAY_WORD(day), set: { day } }))
export const TIMES = ['08:00', '09:00', '13:00', '17:00']
const ASK_ROW: Readonly<Record<RowKind, string>> = {
  schedule: 'How often?',
  look_for: 'Which tickets should it find?',
  do: 'What should it do with them?',
  where: 'Where should the result go?',
}
/** What the Then part says about a write: who has to say yes, and where. */
export const EACH_TICKET_WAITS = 'Each ticket needs an Approver’s approval in the Portal, after a notice in Teams.'
export const ASK_PROJECT = 'Create 1 Jira ticket in which project?'
/** The label of the box a key is typed in, after Another project. */
export const PROJECT_BOX = 'Which Jira project should the ticket go in?'
export const ASK_REPO = 'Which repository should I watch?'
export const PAGE_HINT = 'The page’s id, the digits after /pages/ in its address.'
export const REPO_HINT = 'The public repository to watch, as owner/name.'
export const ASK_DAYS = 'Your words don’t say how many days. Change which tickets it finds to say.'

function clashQuestion(form: Form, reason: PartReason, field: WhenField): Question | null {
  const part = form.marked.find((one) => one.mark === 'cant' && one.reason === reason)
  const choices = (part?.choices ?? []).flatMap((choice): WhenChoice[] => {
    const set = clashSet(reason, choice)
    if (set === null) return []
    const label = set.at !== undefined ? clockWords(set.at) : set.day ? DAY_WORD(set.day) : set.often ? OFTEN_NAMES[set.often] : choice
    return [{ label, set }]
  })
  return choices.length >= 2 ? { kind: 'when', field, words: `${orList(choices.map((choice) => choice.label))}?`, choices } : null
}

/** The sketch's time question, in the words of how often it runs: "Mondays, at what time?" or "Every day, at what time?". */
export function timeWords(when: When): string {
  const often = when.often === 'week' && when.day !== '' ? `${DAY_WORD(when.day)}s` : when.often === 'weekdays' ? 'Every weekday' : 'Every day'
  return `${often}, at what time?`
}

/** The requested time stays visible until the person chooses a valid time on the same day. */
function nearbyTimes(at: string): string[] {
  if (!/^(?:[01]\d|2[0-3]):[0-5]\d$/.test(at)) return []
  const minutes = Number(at.slice(0, 2)) * 60 + Number(at.slice(3))
  if (minutes % 5 === 0) return []
  const before = minutes - minutes % 5
  return [before, before + 5].filter(n => n < 24 * 60).map(n =>
    `${String(Math.floor(n / 60)).padStart(2, '0')}:${String(n % 60).padStart(2, '0')}`,
  )
}

function timeQuestion(form: Form): Question {
  const nearby = nearbyTimes(form.when.at)
  if (nearby.length) {
    return {
      kind: 'when', field: 'at',
      words: `${form.when.at} isn’t on a five-minute interval. Which time should I use?`,
      choices: nearby.map(at => ({ label: clockWords(at), set: { at } })),
    }
  }
  const hour = bareHour(form.rows.find((row) => row.kind === 'schedule')?.text || form.text)
  const times = hour === null ? TIMES : hourChoices(hour)
  const choices = times.map((at) => ({ label: clockWords(at), set: { at } }))
  return { kind: 'when', field: 'at', words: hour === null ? 'At what time?' : `At ${orList(choices.map((choice) => choice.label))}?`, choices }
}

export const READ_PROJECT_QUESTION = 'Which Jira project should I read from?'

const ASK_INPUT: Readonly<Partial<Record<InputKind, string>>> = {
  jira_project: ASK_PROJECT,
  github_repo: 'Which GitHub repository should it read?',
  confluence_page: 'Which Confluence page should it read?',
}

/** Every value an agent needs that no part of the card holds yet: a project or a repository is a button question, anything else a line. */
function inputQuestions(form: Form, plan: PlanView | null, projects: readonly string[], skip: { readonly jira: boolean; readonly repo: boolean }): Question[] {
  if (plan?.kind !== 'agents') return []
  return plan.agents.flatMap((agent) =>
    agent.inputs.flatMap((input): Question[] => {
      if (valueProblem(input.kind, valueOf(form, agent, input.name)) === null) return []
      const search = input.kind === 'jira_project' && readsJiraOnly(agent)
      if ((input.kind === 'jira_project' && skip.jira && !search) || (input.kind === 'github_repo' && skip.repo)) return []
      const words = search ? READ_PROJECT_QUESTION : ASK_INPUT[input.kind] ?? `What should the ${lowerFirst(input.name)} be?`
      return [{ kind: 'input', agent: agent.index, input: input.name, words, ...(input.kind === 'jira_project' ? { choices: projects } : {}) }]
    }),
  )
}

/** Whether the plan makes a Jira ticket. */
export function hasTicketWrite(plan: PlanView | null): boolean {
  return plan?.kind === 'agents' && plan.agents.some((agent) => agent.blocks.some((block) => block.tool === 'jira.create_ticket'))
}

function rowQuestion(form: Form, kind: RowKind, plan: PlanView | null, projects: readonly string[], planning: boolean): Question | null {
  const index = form.rows.findIndex((row) => row.kind === kind && row.state === 'missing')
  if (index < 0) return null
  if (kind === 'look_for' && form.rows.some(row => row.kind === 'do' && row.state === 'understood' && row.text === 'Create 1 Jira ticket')) {
    return { kind: 'row', index, words: 'This card needs a Jira search. Which tickets should it use?' }
  }
  if (kind !== 'where') return { kind: 'row', index, words: ASK_ROW[kind] }
  // Explicit Jira ticket reports need the project before they can be planned. For other tasks the plan tells us what to ask.
  if (planning) return null
  return hasTicketWrite(plan) || needsTicketProject(form.rows) ? { kind: 'project', index, words: ASK_PROJECT, choices: projects } : { kind: 'row', index, words: ASK_ROW[kind] }
}

/** The where part a picked project filled in, which is the project and not words the person typed. */
export const isChosenProject = (row: Row, form: Form): boolean => row.kind === 'where' && row.planner?.state === 'missing' && form.typed[JIRA_CHOICE] !== undefined

/** Change on a picked project: the part about where the result goes is asked again, and nothing is guessed. */
export function clearProject(form: Form): Form {
  form = { ...form, typed: { ...form.typed, [JIRA_SOURCE]: 'hand' } }
  const rows = form.rows.map((row): Row => (isChosenProject(row, form) ? { kind: 'where', text: '', state: 'missing', note: null, planner: null } : row))
  const typed = { ...form.typed }
  delete typed[JIRA_CHOICE]
  return { ...form, rows, typed }
}

/** A search project never fills the destination of a ticket. */
export function chooseReadProject(form: Form, agent: PlanAgent, input: string, key: string): Form {
  // Correct the Planner's own unambiguous search phrase, leaving other wording and the destination alone.
  const searches = form.rows.filter((row) => row.kind === 'look_for')
  const row = searches[0]
  const project = /\btickets in [A-Z][A-Z0-9_]{1,9}(?![\w-])/g
  if (row && searches.length === 1 && key !== '' && row.text.match(project)?.length === 1) {
    const text = row.text.replace(project, `tickets in ${key}`)
    if (row.text !== text) form = changeRow(form, form.rows.indexOf(row), text)
  }
  return { ...form, typed: { ...form.typed, [readKey(agent, input)]: key } }
}

/** A project picked for a ticket fills its destination and the agent's Jira input. */
export function chooseProject(form: Form, key: string): Form {
  const rows = form.rows.map((row): Row => {
    if (row.kind !== 'where' || row.state !== 'missing') return row
    return { kind: 'where', text: `In the ${key} project`, state: 'edited', note: null, planner: row.planner ?? { text: row.text, state: 'missing', note: row.note } }
  })
  return { ...form, rows, typed: { ...form.typed, [JIRA_CHOICE]: key, [JIRA_SOURCE]: 'hand' } }
}

export const FROM_TEAM_DEFAULT = 'From your team’s defaults.'
export const isDefaultProject = (form: Form): boolean => form.typed[JIRA_SOURCE] === 'default' && form.typed[JIRA_CHOICE] !== undefined

/**
 * The team's Jira project, as a guess the card shows and Change can undo. It fills once, when the plan writes a ticket and the
 * project is one the platform may use. A project picked or cleared by hand is never overwritten.
 */
export function fillProjectDefault(form: Form, plan: PlanView | null, projects: readonly string[], team: string | null): Form {
  if (team === null || !projects.includes(team) || form.typed[JIRA_SOURCE] !== undefined || !hasTicketWrite(plan)) return form
  // A default cannot override an explicit request, even if the builder rejected the project.
  if (form.rows.some((row) => row.kind === 'where' && (PROJECT_IN.test(row.text) || /\b[A-Z][A-Z0-9_]{1,9} project\b/.test(row.text)))) return form
  if (plan?.kind === 'agents' && plan.agents.some((agent) => !readsJiraOnly(agent)
    && agent.inputs.some((input) => input.kind === 'jira_project' && valueOf(form, agent, input.name) !== ''))) return form
  const chosen = chooseProject(form, team)
  return { ...chosen, typed: { ...chosen.typed, [JIRA_SOURCE]: 'default' } }
}

/**
 * Every open question, from the start, each for its own row (25 Nov): the repository, then how often, the day of a weekly run and
 * the time, then which tickets, the Jira project and what it does. Two days or two times from the runtime ask which one, a bare
 * hour asks morning or evening, and Only when I run it needs no time. A time is never guessed. Empty when nothing is left to ask.
 * What the footer counts still comes from setupLeft.
 */
export function questionsOf(form: Form, plan: PlanView | null, projects: readonly string[] = [], repos: RepoFind | null = null, planning = false): Question[] {
  const { often, day } = form.when
  const asks: Question[] = []
  const matches = repos?.state === 'found' ? repos.matches : []
  const named = softwareOf(form) !== null
  if (named && effectiveRepo(form, matches) === null && repos !== null) {
    asks.push({ kind: 'repo', words: ASK_REPO, choices: matches, checking: repos.state === 'checking', note: repos.state === 'trouble' ? repos.words : null })
  }
  if (often === '') {
    const clash = clashQuestion(form, 'one_frequency', 'often')
    asks.push(clash ?? { kind: 'when', field: 'often', words: 'How often?', choices: OFTEN_CHOICES })
  }
  if (often === 'week' && day === '') asks.push(clashQuestion(form, 'one_day', 'day') ?? { kind: 'when', field: 'day', words: 'Which day?', choices: DAY_CHOICES })
  if (whenProblems(form.when).at !== undefined) asks.push(clashQuestion(form, 'one_time', 'at') ?? timeQuestion(form))
  const where = rowQuestion(form, 'where', plan, projects, planning)
  const inputs = inputQuestions(form, plan, projects, { jira: where?.kind === 'project', repo: named })
  const rest = [
    rowQuestion(form, 'look_for', plan, projects, planning),
    form.marked.some((part) => part.reason === 'how_many_days') ? ({ kind: 'days', words: ASK_DAYS } as Question) : null,
    ...inputs,
    rowQuestion(form, 'do', plan, projects, planning),
    where,
  ]
  return [...asks, ...rest.filter((one): one is Question => one !== null)]
}

/** The first open question. */
export const nextQuestion = (form: Form, plan: PlanView | null, projects: readonly string[] = [], repos: RepoFind | null = null): Question | null => questionsOf(form, plan, projects, repos)[0] ?? null

/** How many parts of the card are open: what the lead line and the footer count. */
export const openParts = (form: Form, plan: PlanView | null = null): number => openPartsFor(form, plan, [])

/**
 * How many parts are open, for the lead above the card and the footer alike: the form, the plan and what the finder answered. The
 * finder's one clear match fills the repository, so it is not counted, whether or not the card has written it into the form yet.
 */
export function openPartsFor(form: Form, plan: PlanView | null, matches: readonly RepoChoice[]): number {
  const only = clearRepo(matches)
  const filled = only !== null && repoMissing(form) && form.typed[REPO_CHOICE] === undefined ? chooseRepo(form, only, true) : form
  return setupLeft(filled, plan).choices.filter(isQuestion).length
}

/** “Pick 2 more to finish”: the footer's words for a count. Null when nothing is left. */
export const pickWords = (open: number): string | null => (open === 0 ? null : `Pick ${String(open)} more to finish`)

export const answerWhen = (form: Form, set: Partial<When>): Form => ({ ...form, when: { ...form.when, ...set } })

export function whenProblems(when: When): Partial<Record<WhenField, string>> {
  const out: Partial<Record<WhenField, string>> = {}
  // No schedule has no day and no time to ask.
  if (when.often === 'manual') return out
  if (when.often === '') out.often = 'Choose how often it runs.'
  if (when.often === 'week' && when.day === '') out.day = 'Choose a day.'
  if (when.at === '') out.at = 'Choose a time.'
  else {
    const clock = checkClock(when.at)
    if (!clock.ok) out.at = clock.words
  }
  return out
}

/** The schedule Turn on sends. Null for Only when I run it, which the platform sets up to run only when someone presses Run now. */
export function scheduleOf(when: When): ScheduleIn | null {
  if (when.often === 'manual') return null
  const day: Day = when.often === 'week' ? (when.day === '' ? 'monday' : when.day) : when.often === '' ? 'every_day' : when.often
  return { day, at: when.at }
}

/** Send only a complete selection through the same checked path as a typed correction.
 * Leave the chat's existing time zone in place. */
export function scheduleCorrection(when: When): string | null {
  if (Object.keys(whenProblems(when)).length > 0) return null
  const schedule = scheduleOf(when)
  return schedule ? `${upperFirst(everyWords(schedule.day))} at ${schedule.at}.` : 'Only run it manually.'
}

export function whenWords(when: When): string {
  const schedule = scheduleOf(when)
  return schedule ? upperFirst(repeatWords(schedule)) : OFTEN_NAMES.manual
}

export function defaultName(plan: PlanView | null): string {
  if (plan?.kind !== 'agents') return ''
  return plan.agents.map((agent) => agent.name).join(' and ').slice(0, NAME_LIMIT)
}

export function nameProblem(name: string): string | null {
  if (name.trim() === '') return 'Give the workflow a name.'
  return name.trim().length > NAME_LIMIT ? `Keep the name to ${NAME_LIMIT} characters.` : null
}

export function nameOf(form: Form, plan: PlanView | null): string {
  return form.name.trim() || defaultName(plan)
}

export interface Checked {
  readonly ok: boolean
  readonly words: string
}

function sameWhen(a: When, b: When): boolean {
  return a.often === b.often && (a.often === 'manual' || ((a.often !== 'week' || a.day === b.day) && a.at === b.at))
}

export function checkedRows(form: Form): Checked[] {
  return form.rows.map((row) => {
    const label = ROW_LABEL[row.kind]
    if (row.kind === 'schedule') {
      const chosen = whenWords(form.when)
      const asked = row.text
      // A schedule the Planner filled in from their words is never as they asked. Its note says what it filled in.
      if (row.state === 'changed') return { ok: false, words: `${label}: ${chosen}. ${row.note ?? ''}`.trim() }
      if (asked !== '' && sameWhen(readWhen(asked), form.when)) return { ok: true, words: `${label}: ${chosen}, as you asked.` }
      return { ok: false, words: asked !== '' ? `${label}: ${chosen}. You asked for “${asked}”.` : `${label}: ${chosen}. You chose this.` }
    }
    if (row.state === 'edited') return { ok: false, words: `${label}: ${row.text}. You changed this.` }
    if (row.state === 'changed') return { ok: false, words: `${label}: ${row.text}. ${row.note ?? ''}`.trim() }
    return { ok: true, words: `${label}: ${row.text}, as you asked.` }
  })
}

/** `askBeforeWrites` false is the Operator removing the Approval step on the set-up card: the layout then has no Ask an Approver before its write. */
export function createBody(form: Form, plan: PlanView, savedDrafts: Readonly<Record<number, string>>, askBeforeWrites = true): CreateAgentUseCase {
  const agents = plan.kind === 'agents' ? plan.agents : []
  return {
    name: nameOf(form, plan),
    instruction: taskWithoutSchedule(form.rows),
    agents: agents.map((agent) => ({
      card_id: agent.card.kind === 'saved' ? agent.card.id : (savedDrafts[agent.index] ?? notSavedYet(agent)),
      values: Object.fromEntries(agent.inputs.map((input) => [input.name, normalised(input.kind, valueOf(form, agent, input.name))])),
    })),
    schedule: scheduleOf(form.when),
    left_out: leftOutOf(form),
    ask_before_writes: askBeforeWrites,
  }
}

function notSavedYet(agent: PlanAgent): never {
  throw new Error(`${agent.name} is a drafted agent that has not been saved yet.`)
}

const shapeOf = (card: CardDefinition | CardView) =>
  JSON.stringify([
    card.name,
    card.purpose,
    card.good_for ?? [],
    (card.inputs ?? []).map(({ name, kind, what, example }) => [name, kind, what, example]),
    (card.blocks ?? []).map(({ say, tool }) => [say, tool ?? null]),
  ])

export function savedCopyOf(cards: readonly CardView[], owner: string, card: CardDefinition): string | null {
  const shape = shapeOf(card)
  return cards.find((saved) => saved.owner === owner && !saved.starter && shapeOf(saved) === shape)?.card_id ?? null
}

/** The drafted agents the Operator already saved with the same shape, which Turn it on reuses rather than saving again. Null until the agent list and who is signed in are read. */
export function reusedAgents(plan: PlanView | null, cards: readonly CardView[] | undefined, owner: string | undefined): ReadonlySet<number> | null {
  if (cards === undefined || owner === undefined) return null
  if (plan?.kind !== 'agents') return new Set()
  return new Set(plan.agents.flatMap((agent) => (agent.card.kind === 'drafted' && savedCopyOf(cards, owner, agent.card.definition) !== null ? [agent.index] : [])))
}

export interface SetUpCalls {
  readonly savedCard: (card: CardDefinition) => Promise<string | null>
  readonly saveCard: (card: CardDefinition) => Promise<string>
  readonly create: (body: CreateAgentUseCase) => Promise<UseCaseCreated>
  readonly deleteDraft: (draftId: string) => Promise<unknown>
}

export interface SetUpDone {
  readonly useCaseId: string
  readonly draftKept: boolean
}

/**
 * Set up: saves each drafted agent once, then the workflow as a draft that isn't on yet (ADR 0044), then drops the card's saved
 * draft, since the workflow now holds what it said. A failure keeps the agents it saved, so the next press reuses them.
 */
export async function setUp(form: Form, plan: PlanView, draftId: string | null, cards: Map<string, string>, calls: SetUpCalls, askBeforeWrites = true): Promise<SetUpDone> {
  const task = taskWithoutSchedule(form.rows)
  const saved: Record<number, string> = {}
  for (const agent of plan.kind === 'agents' ? plan.agents : []) {
    if (agent.card.kind === 'saved') continue
    const key = `${task}#${String(agent.index)}`
    const id = cards.get(key) ?? (await calls.savedCard(agent.card.definition)) ?? (await calls.saveCard(agent.card.definition))
    cards.set(key, id)
    saved[agent.index] = id
  }
  const made = await calls.create(createBody(form, plan, saved, askBeforeWrites))
  const draftKept = draftId !== null && (await calls.deleteDraft(draftId).then(() => false, () => true))
  return { useCaseId: made.use_case_id, draftKept }
}

/**
 * One card's draft writes, in the order they were asked for. A delete waits for a save still on its way, or the save could
 * land after it and bring the draft back (#190).
 */
export function draftWrites() {
  let landed: Promise<unknown> = Promise.resolve()
  return {
    save<T>(write: () => Promise<T>): Promise<T> {
      const next = landed.then(write)
      landed = next.catch(() => undefined)
      return next
    },
    afterSaves<T>(write: () => Promise<T>): Promise<T> {
      return landed.then(write)
    },
  }
}

export interface Planned {
  readonly task: string
  readonly answer: PlanOut
}

function excerpt(text: string): string | null {
  const flat = text.trim().replace(/\s+/g, ' ')
  if (flat === '') return null
  return flat.length <= DRAFT_NAME_LIMIT ? flat : `${flat.slice(0, DRAFT_NAME_LIMIT).replace(/\s+\S*$/, '')}…`
}

const unchecked = (row: Row): Row => (row.state === 'checking' ? { ...row, state: 'unchecked', note: NOT_CHECKED } : row)

export function draftContent(form: Form, plan: Planned | null): DraftView['content'] {
  const name = form.name.trim() || (plan ? defaultName(planView(plan.answer, form.rows)) : '') || excerpt(form.text)
  return { name: name || null, form: { ...form, rows: form.rows.map(unchecked) }, plan }
}

const isRecord = (value: unknown): value is Record<string, unknown> => typeof value === 'object' && value !== null && !Array.isArray(value)
const isString = (value: unknown): value is string => typeof value === 'string'
const STEPS: readonly unknown[] = [1, 2, 3, 4]
const ROW_STATES: readonly unknown[] = ['understood', 'changed', 'missing', 'cant_do', 'edited', 'unchecked']
const OFTEN: readonly unknown[] = ['', ...Object.keys(OFTEN_NAMES)]
const MARKS: readonly unknown[] = ['will_do', 'cant', 'question']
/** Every reason a saved part may hold. The type keeps it complete, so a draft never drops a cross with a new reason. */
const REASONS: readonly unknown[] = Object.keys({
  not_followed: true,
  cant_do: true,
  ask_on_its_own: true,
  one_day: true,
  one_time: true,
  one_frequency: true,
  own_time: true,
  own_work: true,
  with_a_yes: true,
  needs_the_rest: true,
  how_many_days: true,
  operators: true,
  only_schedule: true,
  how_often: true,
  which_software: true,
} satisfies Record<PartReason, true>)

function isPart(value: unknown): value is PartView {
  return (
    isRecord(value) &&
    isString(value['text']) &&
    MARKS.includes(value['mark']) &&
    (value['reason'] === null || REASONS.includes(value['reason'])) &&
    (value['note'] === null || isString(value['note'])) &&
    Array.isArray(value['choices']) &&
    value['choices'].every(isString)
  )
}

/** The marked parts a saved draft kept. A draft saved before parts were kept has none. */
const markedIn = (form: Record<string, unknown>): PartView[] => (Array.isArray(form['marked']) ? form['marked'].filter(isPart) : [])

function isRow(value: unknown): value is Row {
  return isRecord(value) && KINDS.includes(value['kind'] as RowKind) && isString(value['text']) && ROW_STATES.includes(value['state'])
}

function validConstraints(value: unknown): boolean {
  return value === undefined || (Array.isArray(value) && value.length <= 8 && value.every((item: unknown) =>
    isRecord(item) && isString(item['text']) && item['text'].length <= 200 &&
    (item['blocks_delivery'] === undefined || typeof item['blocks_delivery'] === 'boolean') &&
    (item['note'] === undefined || item['note'] === null || (isString(item['note']) && item['note'].length <= 300))))
}

function isForm(value: unknown): value is Form {
  if (!isRecord(value) || !STEPS.includes(value['step']) || !isString(value['text']) || !isString(value['name'])) return false
  const when = value['when']
  return (
    Array.isArray(value['rows']) &&
    value['rows'].every(isRow) &&
    validConstraints(value['constraints']) &&
    isRecord(value['typed']) &&
    Object.values(value['typed']).every(isString) &&
    isRecord(when) &&
    OFTEN.includes(when['often']) &&
    isString(when['at'])
  )
}

function isPlanned(value: unknown): value is Planned {
  return isRecord(value) && isString(value['task']) && isRecord(value['answer']) && isString(value['answer']['decision'])
}

/** A part changed by you goes back to the Planner when a draft reopens, since a draft saved before every part was checked holds unchecked ones. Step 2 waits for the answer. */
function checkedAgain(form: Form): Form {
  const typed = (row: Row) => row.state === 'edited' && !isChosenProject(row, form)
  if (!form.rows.some(typed)) return form
  const rows = form.rows.map((row): Row => (typed(row) ? { ...row, state: 'checking', note: null } : row))
  return { ...form, rows, step: form.step > 2 ? 2 : form.step }
}

/** What still stops a saved card, from the draft as it was saved. Null when the draft holds no card. */
export function savedLeft(draft: DraftView): Left | null {
  const { form, plan } = restoreDraft(draft, false)
  if (form.rows.length === 0) return null
  return setupLeft(form, plan ? planView(plan.answer, form.rows) : null)
}

export function restoreDraft(draft: DraftView, recheck = true): { readonly form: Form; readonly plan: Planned | null } {
  const { form, plan, text, intent } = draft.content as Record<string, unknown>
  const carriedOn = isRecord(form) && form['carriedOn'] === true
  if (isForm(form)) {
    const kept = { ...form, carriedOn, marked: markedIn(form as unknown as Record<string, unknown>) }
    return { form: recheck ? checkedAgain(kept) : kept, plan: isPlanned(plan) ? plan : null }
  }
  const task = isString(text) ? text : isString(intent) ? intent : ''
  return { form: { ...EMPTY_FORM, text: task }, plan: null }
}

const LEFT_NAME: Record<RowKind, string> = {
  schedule: 'when it runs',
  look_for: 'what to look for',
  do: 'what it does',
  where: 'where it goes',
}
const LEFT_CANT = 'a part I can’t do yet'
const LEFT_CHECKING = 'my check of your new words'
const LEFT_UNCHECKED = 'a field check to retry'
const LEFT_WHEN = 'when it runs'
const LEFT_PLAN = 'the Planner to choose the agents'
const LEFT_DAYS = 'how many days'
const LEFT_REPO = 'the GitHub repository'

function leftOfRow(row: Row): string | null {
  if (row.state === 'missing') return LEFT_NAME[row.kind]
  if (row.state === 'cant_do') return LEFT_CANT
  if (row.state === 'unchecked') return LEFT_UNCHECKED
  return row.state === 'checking' ? LEFT_CHECKING : null
}

/** What stops the plan from being asked for. The schedule is not one of them: the When section holds it, and the plan does not depend on it. */
export const cardBlockers = (rows: readonly Row[]): Blocker[] => rowBlockers(rows.filter((row) => row.kind !== 'schedule'))

export interface Left {
  /** What still stops Turn it on, in plain words. */
  readonly choices: readonly string[]
  /** Her own words for each part with a cross, which the workflow is set up without. */
  readonly leftOut: readonly string[]
}

/**
 * What still stops Turn it on, and what it would be set up without. The card’s footer, its button, what Turn it on sends and
 * a draft’s line on Workflows all read this, so no two places count differently. A time is never guessed: no time is something left.
 */
export function setupLeft(form: Form, plan: PlanView | null): Left {
  return { choices: choicesLeft(form, plan), leftOut: leftOutOf(form) }
}

function choicesLeft(form: Form, plan: PlanView | null): string[] {
  const left: string[] = []
  const add = (words: string | null) => {
    if (words !== null && !left.includes(words)) left.push(words)
  }
  for (const row of form.rows) if (row.kind !== 'schedule') add(leftOfRow(row))
  if (repoMissing(form)) add(LEFT_REPO)
  if (Object.keys(whenProblems(form.when)).length > 0) add(LEFT_WHEN)
  if (form.marked.some((part) => part.reason === 'how_many_days')) add(LEFT_DAYS)
  if (cardBlockers(form.rows).length > 0) return left
  if (plan === null) add(LEFT_PLAN)
  else if (plan.kind === 'cannot') add(LEFT_REQUEST)
  else if (plan.kind === 'trouble') add('the Planner to answer')
  else {
    if (plan.problems.length > 0) add(LEFT_FIX)
    if (plan.notIncluded.length > 0) add(LEFT_TOOL)
    for (const agent of plan.agents)
      for (const input of agent.inputs) if (valueProblem(input.kind, valueOf(form, agent, input.name)) !== null) add(`the ${lowerFirst(input.name)}`)
  }
  return left
}

export const andList = (items: readonly string[]): string =>
  items.length <= 2 ? items.join(' and ') : `${items.slice(0, -1).join(', ')} and ${items[items.length - 1] ?? ''}`

export const orList = (items: readonly string[]): string =>
  items.length <= 2 ? items.join(' or ') : `${items.slice(0, -1).join(', ')} or ${items[items.length - 1] ?? ''}`

export const crossedWords = (count: number): string => (count === 1 ? 'The part with a cross is left out.' : `The ${count} parts with a cross are left out.`)

const LEFT_REQUEST = 'a request I can do'
const LEFT_FIX = 'a fix for the new agent’s problems'
const LEFT_TOOL = 'nothing left out for want of a tool'
const QUESTIONS: ReadonlySet<string> = new Set([...Object.values(LEFT_NAME), LEFT_WHEN, LEFT_DAYS])


/** What else holds Set up, in the words that say what to do about it. */
const NOT_QUESTIONS: Readonly<Record<string, string>> = {
  [LEFT_CANT]: 'Change the part I can’t do yet, or leave it out.',
  [LEFT_CHECKING]: 'Checking your new words…',
  [LEFT_UNCHECKED]: 'Retry the field check to continue.',
  [LEFT_PLAN]: 'Waiting for the Planner…',
  'the Planner to answer': 'Your choices are still on the card.',
  [LEFT_REQUEST]: 'Change your words to something I can do.',
  [LEFT_FIX]: 'The new agent has a problem. Change your words to fix it.',
  [LEFT_TOOL]: 'Part of it needs a tool I don’t have. Change your words to leave it out.',
}

/** What the card asks them as a question, one at a time: a part not said, when it runs, how many days, or a value an agent needs ("the Jira project"). */
export const isQuestion = (choice: string): boolean => QUESTIONS.has(choice) || (/^the /.test(choice) && NOT_QUESTIONS[choice] === undefined)

/**
 * The footer’s line, in the sketch’s words: how many questions are left for them, else what else holds Set up. The rows show which,
 * one question at a time, and a cross is on the card, so nothing left says nothing: the button says what it sets up.
 */
export function leftWords({ choices }: Left): string {
  const asks = choices.filter(isQuestion).length
  if (asks > 0) return asks === 1 ? '1 question to answer' : `${String(asks)} questions to answer`
  const other = choices[0]
  return other === undefined ? '' : (NOT_QUESTIONS[other] ?? '')
}

/** The one main button: Set it up, which lays the workflow out as a Draft. Deploy to live comes after. A part it can't do is crossed on the card, so the button needn't change its name. */
export const setUpWords = (): string => 'Set it up'

/** “Pick 1 more to finish”, shown in place of the main button while a question is open. Null when none is. */
export function answerFirst({ choices }: Left): string | null {
  return pickWords(choices.filter(isQuestion).length)
}

/** Resume reopens the card on Home, where the draft's id sits in the address. */
export const draftPath = (draftId: string) => `/?draft=${encodeURIComponent(draftId)}`

export const CARD_STEP: Step = 2

/** The clause of the typed request that holds the words, cut at a comma or a full stop. */
function clauseOf(text: string, words: string): string {
  const at = text.toLowerCase().indexOf(words.toLowerCase())
  if (at < 0 || words === '') return ''
  const start = text.slice(0, at).search(/[^,.;!?]*$/)
  const end = text.slice(at).search(/[,.;!?]/)
  return text.slice(start, end < 0 ? text.length : at + end)
}

const UNSET: Readonly<Partial<Record<PartReason, Partial<When>>>> = { one_frequency: { often: '', day: '' }, one_day: { often: 'week', day: '' }, one_time: { at: '' } }

/**
 * The schedule from their words. A clash leaves its schedule row empty, so the rest of that clause is read instead, with the
 * clashing day, time or frequency left for them to choose. Nothing is ever picked for them.
 */
function whenFrom(said: string, typed: string, marked: readonly PartView[]): When {
  const clashes = marked.filter(isClash)
  const first = clashes[0]
  if (first === undefined) return readWhen(said)
  const read = readWhen(clauseOf(typed, first.text))
  return clashes.reduce<When>((when, part) => ({ ...when, ...(part.reason ? UNSET[part.reason] : {}) }), { ...read, filledFrom: said })
}

/** A set-up card’s starting state from the Planner’s rows and parts. The schedule is read from their words only, so a time is never guessed. */
export function cardFrom(
  name: string,
  rows: readonly { readonly kind: RowKind; readonly text: string; readonly state: RowState; readonly note: string | null }[],
  typed: string,
  parts: readonly PartView[] = [],
): Form {
  const kept = rows.filter((row) => row.state !== 'cant_do')
  const said = kept.find((row) => row.kind === 'schedule')?.text ?? ''
  const marked = parts.filter((part) => part.mark !== 'will_do')
  return {
    ...EMPTY_FORM,
    step: CARD_STEP,
    text: typed,
    name: name.trim(),
    rows: kept.map((row) => ({ kind: row.kind, text: row.text, state: row.state, note: row.note, planner: null })),
    when: whenFrom(said, typed, marked),
    marked,
  }
}

export interface PartResult {
  readonly state: 'fits' | 'cant_do'
  readonly note?: string
}

/** An edit replaces its row, even when the same words are entered again. Only that row owns its check. */
export function afterPartCheck(form: Form, part: Row, result: PartResult | null): Form {
  if (part.state !== 'checking' || !form.rows.includes(part)) return form
  const rows = form.rows.map((row): Row => {
    if (row !== part) return row
    if (result === null) return unchecked(row)
    if (result.state === 'fits') return { ...row, state: 'edited', note: null }
    return { ...row, state: 'cant_do', note: result.note ?? CANT_YET }
  })
  return { ...form, rows }
}

/** The person’s own words for a time, shown in the sentence and in When. Empty until the three fields hold a real time. */
export function whenSaid(when: When): string | null {
  return Object.keys(whenProblems(when)).length === 0 ? whenWords(when) : null
}

export const DEST_WORDS = 'one new Jira ticket'

/** Where a set-up card is: open to change, being set up, built as a draft that builds and tests, or dropped. */
export type CardPhase =
  /** `refused` holds the platform's words when a press of Set up was refused. */
  | { readonly kind: 'open'; readonly refused?: readonly string[] }
  /** `key` names the press, so a card drawn again before the answer finds what it came to. */
  | { readonly kind: 'creating'; readonly key: string }
  | { readonly kind: 'built'; readonly useCaseId: string; readonly draftKept: boolean; readonly newAgents: readonly string[] }
  | { readonly kind: 'dropped' }

export type CardPress =
  | { readonly type: 'set_up'; readonly key: string }
  | { readonly type: 'built'; readonly useCaseId: string; readonly draftKept: boolean; readonly newAgents: readonly string[] }
  | { readonly type: 'refused'; readonly said?: readonly string[] }
  | { readonly type: 'never_mind' }
  | { readonly type: 'undo' }

/** What a press does to the card. Only an open card sets up or drops, and only a card being set up is built or opened again. */
export function cardPhase(phase: CardPhase, press: CardPress): CardPhase {
  switch (press.type) {
    case 'set_up':
      return phase.kind === 'open' ? { kind: 'creating', key: press.key } : phase
    case 'built':
      return phase.kind === 'creating' ? { kind: 'built', useCaseId: press.useCaseId, draftKept: press.draftKept, newAgents: press.newAgents } : phase
    case 'refused':
      if (phase.kind !== 'creating') return phase
      return press.said ? { kind: 'open', refused: press.said } : { kind: 'open' }
    case 'never_mind':
      return phase.kind === 'open' ? { kind: 'dropped' } : phase
    case 'undo':
      return phase.kind === 'dropped' ? { kind: 'open' } : phase
  }
}
