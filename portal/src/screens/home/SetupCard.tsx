import { useQueryClient } from '@tanstack/react-query'
import { useContext, useEffect, useId, useMemo, useReducer, useRef, useState, useSyncExternalStore, type KeyboardEvent, type ReactNode } from 'react'
import { useSearchParams } from 'react-router'
import { ApiError } from '../../api/client'
import { useErrorWords, useSession } from '../../api/context'
import { newIdempotencyKey } from '../../api/idempotency'
import { useLatch } from '../../api/latch'
import { refusedWords, useCheckPart, useDeleteDraft, usePlanFor, useReadAgentCards, useSaveDraft } from '../../api/plannerQueries'
import { isOperator } from '../../api/me'
import { useTeamDefaults } from '../../api/settingsQueries'
import { useAgentCards, useJiraProjects, useMe, usePlaceChoices, useSaveCard, useSoftwareFind, useTools, useWatchlist } from '../../api/queries'
import { useMadeBySetUp, useSetUpOff } from '../../api/workflowQueries'
import type { DraftView, InputKind, SimilarWorkflow, ToolId, ToolView } from '../../api/types'
import { Button, buttonClassName } from '../../ui/Button'
import { Card } from '../../ui/Card'
import { OpenButton } from '../../ui/OpenItem'
import { askTheTeamOfCant } from './AskTheTeam'
import { AlreadyHave } from './AlreadyHave'
import { Pill } from '../../ui/Pill'
import { Building, DraftPill } from './Building'
import {
  afterPartCheck,
  EMPTY_WHEN,
  scheduleCorrection,
  cardPhase,
  ASK_DAYS,
  canDrop,
  changeRow,
  draftContent,
  draftWrites,
  dropRow,
  leftWords,
  lowerFirst,
  nameProblem,
  normalised,
  nameOf,
  OFTEN_NAMES,
  planView,
  reusedAgents,
  cardBlockers,
  chooseProject,
  chooseReadProject,
  readsJiraOnly,
  hasTicketWrite,
  fillProjectDefault,
  FROM_TEAM_DEFAULT,
  isDefaultProject,
  chooseRepo,
  clearRepo,
  clearProject,
  effectiveRepo,
  suggestsReleaseTicket,
  EACH_TICKET_WAITS,
  removeStep,
  stepRemoved,
  stepRemovedByWords,
  isChosenProject,
  needsSummaryDestination,
  needsTicketProject,
  summarySearch,
  conflictingReportProjects,
  READ_PROJECT_QUESTION,
  JIRA_CHOICE,
  PROJECT_BOX,
  REPO_CHOICE,
  REPO_FOUND,
  PAGE_HINT,
  REPO_HINT,
  repoMissing,
  softwareOf,
  questionsOf,
  type RepoChoice,
  type RepoFind,
  savedCopyOf,
  setUp,
  setUpWords,
  openPartsFor,
  pickWords,
  setupLeft,
  taskWithoutSchedule,
  valueKey,
  valueOf,
  valueProblem,
  whenProblems,
  whenSaid,
  type Often,
  type Planned,
  type PlanAgent,
  type PlanView,
  type Question,
  type Row,
  type Weekday,
  type When,
  type WhenField,
  type Form,
  type CardPhase,
} from './card'
import { DiscardDialog } from '../workflows/Sections'
import { CardMemoryContext, PriorPlan, type Keeping } from './cardMemory'
import { useHandOver } from './handOver'
import { ASKED_NEXT, partMark, type Mark } from './parts'
import { approvalStepParts, PUT_IT_BACK, REMOVE_THE_STEP, stepWords } from './approvalStep'
import { crossParts, PartsList, type Part } from './PartsList'
import { CardLive, CardUpdated, NewestAnswer, useMainButton } from './primary'
import { usePlanner } from './ChatProvider'
import { DraftSaveProblem, SAVED_DRAFTS } from './SavedDrafts'
import styles from './SetupCard.module.css'
import { teamPlace, teamTime, timesZone } from '../workflows/times'
import { checksOnItsOwn, clockWords, repeatWords, softwarePath } from '../software/software'

/** Where a set-up card starts: the Planner's rows, or a saved draft. */
export interface CardStart {
  readonly form: Form
  readonly plan: Planned | null
  readonly draftId: string | null
  /** The saved draft this card was reopened from, so Never mind can ask and Undo can put it back. */
  readonly resumed?: DraftView
  readonly similar: SimilarWorkflow | null
  /** Offered under What I can do instead, so nobody chose it yet: it is saved as a draft only once they change something on it. */
  readonly offered?: boolean
}

const SAVE_PAUSE_MS = 800

/** A change on the card picks it, unless its request went to the drafter. */
const picked = (before: Keeping): Keeping => (before === 'handed_over' ? before : 'keeps')

/** What a card says once a newer answer replaced it, by what it kept. */
export const SETTLED_KEEPS = `Saved as a draft. Open it from ${SAVED_DRAFTS} on Home to carry on.`
const SETTLED: Readonly<Record<Keeping, string>> = {
  keeps: SETTLED_KEEPS,
  updated: 'The updated plan is below.',
  unpicked: 'You didn’t pick this, so it wasn’t saved.',
  handed_over: 'Building it with any n8n block instead, so this card isn’t saved.',
}

const OFTEN = Object.entries(OFTEN_NAMES) as [Exclude<Often, ''>, string][]
const DAYS: readonly (readonly [Weekday, string])[] = [
  ['monday', 'Monday'],
  ['tuesday', 'Tuesday'],
  ['wednesday', 'Wednesday'],
  ['thursday', 'Thursday'],
  ['friday', 'Friday'],
  ['saturday', 'Saturday'],
  ['sunday', 'Sunday'],
]

const HINT: Record<Row['state'], string> = {
  understood: 'your words',
  changed: 'filled in by me',
  edited: 'changed by you',
  missing: 'please choose',
  cant_do: 'can’t do this yet',
  checking: 'checking your new words',
  unchecked: 'check unavailable',
}
const NOT_SAID: Record<Row['kind'], string> = { schedule: 'when it runs', look_for: 'what to look for', do: 'what it does', where: 'where it goes' }

/** The sketch's three parts of a request: what it watches, when, and what it does then. Where the result goes is part of Then. */
export type PartKey = 'Watch' | 'When' | 'Then'
const PART_OF: Readonly<Record<Row['kind'], PartKey>> = { schedule: 'When', look_for: 'Watch', do: 'Then', where: 'Then' }
const fieldLabel = (row: Row) => row.kind === 'where' ? 'Destination' : PART_OF[row.kind]
/** A value an agent needs belongs to the part it serves: the Jira project to Then, anything it reads to Watch. */
const inputPart = (kind: InputKind, agent: PlanAgent): PartKey => (kind === 'jira_project' && !readsJiraOnly(agent) ? 'Then' : 'Watch')

type ToolKinds = ReadonlyMap<ToolId, ToolView['kind']>

function writesOf(plan: PlanView | null, kinds: ToolKinds): boolean | null {
  if (plan?.kind !== 'agents' || kinds.size === 0) return null
  return plan.agents.some((agent) => agent.blocks.some((block) => block.tool !== null && kinds.get(block.tool) !== 'read'))
}

/** A part reads inside a sentence, so its first letter drops to lower case, except for a name. */
export const soften = (text: string): string => lowerFirst(text)

const upperFirst = (text: string): string => text.charAt(0).toUpperCase() + text.slice(1)

function Chip({ row, index, open, editorId, onOpen }: { row: Row; index: number; open: boolean; editorId: string; onOpen: (index: number) => void }) {
  const shown = row.text === '' ? NOT_SAID[row.kind] : upperFirst(row.text)
  return (
    <button
      type="button"
      id={`${editorId}-chip-${index}`}
      className={styles['chip']}
      data-state={row.state}
      data-kind={row.kind}
      aria-expanded={open}
      aria-controls={open ? `${editorId}-editor` : undefined}
      title={upperFirst(HINT[row.state])}
      onClick={() => onOpen(index)}
    >
      {row.state === 'checking' ? <span className={styles['spin']} aria-hidden="true" /> : null}
      {shown}
      <span className="visually-hidden">
        . {fieldLabel(row)}, {HINT[row.state]}. Change
      </span>
    </button>
  )
}

function Editor({ id, label, row, onSave, onCancel, children }: { id: string; label: string; row: Row; onSave: (text: string) => void; onCancel: () => void; children?: ReactNode }) {
  const [typed, setTyped] = useState(row.text)
  const field = useRef<HTMLInputElement>(null)
  const group = useRef<HTMLDivElement>(null)
  useEffect(() => {
    group.current?.scrollIntoView({ block: 'nearest' })
    field.current?.focus()
  }, [])
  const save = () => {
    if (typed.trim() === row.text && row.state !== 'unchecked' && row.state !== 'cant_do') onCancel()
    else onSave(typed)
  }
  const keys = (event: KeyboardEvent<HTMLElement>) => {
    if (event.key === 'Enter' && event.target === field.current) {
      event.preventDefault()
      save()
    } else if (event.key === 'Escape') {
      event.preventDefault()
      onCancel()
    }
  }
  return (
    <div ref={group} className={styles['editor']} id={id} role="group" aria-label={`Change ${label}`} onKeyDownCapture={keys}>
      <label htmlFor={`${id}-text`}>{label}</label>
      <input ref={field} id={`${id}-text`} type="text" value={typed} maxLength={200} onChange={(event) => setTyped(event.target.value)} aria-describedby={children ? `${id}-choices` : undefined} />
      {children ? <div id={`${id}-choices`}>{children}</div> : null}
      <div className={styles['btns']}>
        <Button variant="primary" onClick={save}>
          Save
        </Button>
        <Button onClick={onCancel}>Cancel</Button>
      </div>
    </div>
  )
}

/** One answer a key question offers as a button, with a few words about it when there are some. */
interface KeyPick {
  readonly key: string
  readonly label: string
}

/**
 * A question whose answers are buttons, with a quiet link to type another (25 Nov): which Jira project the ticket goes in, or
 * which repository to watch. The box opens only from the link, or at once when nothing is offered, and a key is checked the way
 * the card checks one. Nothing here is ever a free-text sentence.
 */
function KeyAsk({ labelId, kind, picks, other, boxLabel, hint, onChoose }: { labelId: string; kind: 'jira_project' | 'github_repo' | 'confluence_page'; picks: readonly KeyPick[]; other: string; boxLabel: string; hint?: string; onChoose: (key: string) => void }) {
  const [typing, setTyping] = useState(picks.length === 0)
  const [typed, setTyped] = useState('')
  const [tried, setTried] = useState(false)
  const field = useRef<HTMLInputElement>(null)
  const opener = useRef<HTMLButtonElement>(null)
  const opened = useRef(false)
  const id = useId()
  // The box takes the keyboard when the link opens it, never on its own at the start.
  useEffect(() => {
    if (typing && opened.current) field.current?.focus()
  }, [typing])
  const problem = tried ? valueProblem(kind, typed) : null
  const submit = () => {
    if (valueProblem(kind, typed) !== null) {
      setTried(true)
      field.current?.focus()
      return
    }
    onChoose(normalised(kind, typed))
  }
  const keys = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'Enter') {
      event.preventDefault()
      submit()
    } else if (event.key === 'Escape' && picks.length > 0) {
      event.preventDefault()
      setTyping(false)
      // The box is gone, so the keyboard goes back to the link that opened it.
      opener.current?.focus()
    }
  }
  return (
    <>
      <span className={styles['pick']} role="group" aria-labelledby={labelId}>
        {picks.map((pick) => (
          <button key={pick.key} type="button" className={styles['choice']} onClick={() => onChoose(pick.key)}>
            {pick.label}
          </button>
        ))}
        {picks.length > 0 ? (
          <button
            ref={opener}
            type="button"
            className={styles['link']}
            aria-expanded={typing}
            onClick={() => {
              opened.current = true
              setTyping(!typing)
              setTried(false)
            }}
          >
            {other}
          </button>
        ) : null}
      </span>
      {typing ? (
        <span className={styles['editor']} role="group" aria-label={other}>
          <label className={styles['valueLabel']} htmlFor={`${id}-key`}>
            {boxLabel}
          </label>
          <input
            ref={field}
            id={`${id}-key`}
            className={styles['value']}
            type="text"
            value={typed}
            maxLength={255}
            aria-invalid={problem ? true : undefined}
            aria-describedby={`${id}-hint${problem ? ` ${id}-error` : ''}`}
            onChange={(event) => setTyped(event.target.value)}
            onKeyDown={keys}
          />
          <Button onClick={submit}>Use it</Button>
          {hint ? (
            <span className={styles['help']} id={`${id}-hint`}>
              {hint}
            </span>
          ) : (
            <span id={`${id}-hint`} />
          )}
          {problem ? (
            <span className={styles['problem']} id={`${id}-error`}>
              {problem}
            </span>
          ) : null}
        </span>
      ) : null}
    </>
  )
}

function WhenPicker({ when: initial, problems: errors, focus, onWhen, onDone, onSubmit }: { when: When; problems: Partial<Record<WhenField, string>>; focus: boolean; onWhen: (when: When) => void; onDone: () => void; onSubmit?: ((next: When) => void) | undefined }) {
  const [typed, setTyped] = useState<When | null>(null)
  const when = typed ?? initial
  const problems = typed ? whenProblems(typed) : errors
  const problem = Object.values(problems)[0]
  const change = onSubmit ? setTyped : onWhen
  const id = useId()
  const first = useRef<HTMLSelectElement>(null)
  useEffect(() => {
    if (focus) first.current?.focus()
  }, [focus])
  const leave = (event: KeyboardEvent<HTMLElement>) => {
    if (event.key !== 'Escape') return
    event.preventDefault()
    onDone()
  }
  return (
    <div className={styles['editor']} role="group" aria-label="Change when it runs">
      <div className={styles['fields']}>
        <div className={styles['field']}>
          <label htmlFor={`${id}-often`}>How often</label>
          <select ref={first} id={`${id}-often`} value={when.often} onKeyDown={leave} onChange={(event) => change({ ...when, often: event.target.value as Often })}>
            <option value="">Choose…</option>
            {OFTEN.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </div>
        {when.often === 'week' ? (
          <div className={styles['field']}>
            <label htmlFor={`${id}-day`}>Day</label>
            <select id={`${id}-day`} value={when.day} onKeyDown={leave} onChange={(event) => change({ ...when, day: event.target.value as Weekday | '' })}>
              <option value="">Choose…</option>
              {DAYS.map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </div>
        ) : null}
        {when.often === 'manual' ? null : (
          <div className={styles['field']}>
            <label htmlFor={`${id}-at`}>Time, {teamPlace()}</label>
            <input id={`${id}-at`} type="time" step={300} value={when.at} aria-invalid={problems.at ? true : undefined} onKeyDown={leave} onChange={(event) => change({ ...when, at: event.target.value })} />
          </div>
        )}
      </div>
      {problem ? <p className={styles['problem']} role="status">{problem}</p> : null}
      <div className={styles['btns']}>
        <Button disabled={typed !== null && !!problem} onClick={() => {
          if (onSubmit && typed) onSubmit(typed)
          onDone()
        }}>Done</Button>
      </div>
    </div>
  )
}

const PLACE_WORDS = {
  github_repo: { other: 'Another repository', box: 'Repository, as owner/name', hint: REPO_HINT, looking: 'Looking for the repositories on GitHub…', done: 'Repository', change: ' the repository' },
  confluence_page: { other: 'Another page', box: 'Page id', hint: PAGE_HINT, looking: 'Looking for the pages in Confluence…', done: 'Confluence page', change: ' the Confluence page' },
} as const

/**
 * A question about a place the key can reach: its picks are what the key reads from the real system and the team's own, never a guess.
 * When the system can't list them, the platform's short reason shows beside the team's own. The box stays for a place the list left
 * out, as the platform takes a typed one.
 */
function PlaceAsk({ kind, labelId, onChoose }: { kind: 'github_repo' | 'confluence_page'; labelId: string; onChoose: (value: string) => void }) {
  const operator = isOperator(useMe().data)
  const places = usePlaceChoices(kind, operator)
  const words = PLACE_WORDS[kind]
  const why = places.data?.why_short ?? null
  const picks = (places.data?.choices ?? []).map((choice) => ({ key: choice.value, label: choice.label }))
  return (
    <>
      {places.isLoading ? <span className={styles['pnote']}>{words.looking}</span> : null}
      {why ? <span className={styles['pnote']}>{why}</span> : null}
      <KeyAsk key={`${String(places.isLoading)}-${String(picks.length)}`} labelId={labelId} kind={kind} picks={picks} other={words.other} boxLabel={words.box} hint={words.hint} onChoose={onChoose} />
    </>
  )
}

/** A Confluence page already chosen, said by its title when the key's list has it, with Change. */
function PageDone({ value, onChange }: { value: string; onChange: () => void }) {
  const operator = isOperator(useMe().data)
  const label = usePlaceChoices('confluence_page', operator).data?.choices.find((choice) => choice.value === value)?.label ?? value
  return (
    <>
      <span>{`${PLACE_WORDS.confluence_page.done}: ${label}`}</span>
      <button type="button" className={styles['link']} onClick={onChange}>
        Change<span className="visually-hidden">{PLACE_WORDS.confluence_page.change}</span>
      </button>
    </>
  )
}

/** One of the card's three parts, from the pieces that belong to it. A part with nothing in it is left off. */
function keyed(key: PartKey, pieces: readonly { readonly mark: Mark; readonly body: ReactNode }[], label: string = key): Part[] {
  if (pieces.length === 0) return []
  return [{ key, mark: partMark(pieces.map((piece) => piece.mark)), label, body: pieces.map((piece, at) => <span key={at} className={styles['piece']}>{piece.body}</span>) }]
}

/**
 * The parts once Set up is pressed, as the sketch's card rows (ADR 0066): When, Does and Changes, as words, each a tick. A value already in the
 * words isn't said again. Approves is the card's fourth row, from the platform's deploy facts, so it is added by the card.
 */
export function frozenParts(form: Form, plan: PlanView | null, youRun: string | null): Part[] {
  const project = plan?.kind === 'agents' && plan.agents.some((agent) => !readsJiraOnly(agent) && agent.inputs.some((input) => input.kind === 'jira_project'))
  // Where it goes is said once: by the Jira project it was set up with, when an agent has one.
  const shown = (row: Row) => row.kind !== 'schedule' && row.text !== '' && !(row.kind === 'where' && project)
  const texts = (part: PartKey) => form.rows.filter((row) => shown(row) && PART_OF[row.kind] === part).map((row) => upperFirst(row.text))
  const said = (part: PartKey, value: string) => texts(part).some((text) => text.toLowerCase().includes(value.toLowerCase()))
  const values = (part: PartKey) =>
    plan?.kind === 'agents'
      ? plan.agents.flatMap((agent) =>
          agent.inputs.filter((input) => inputPart(input.kind, agent) === part && !said(part, valueOf(form, agent, input.name))).map((input) => `${input.name}: ${valueOf(form, agent, input.name)}`),
        )
      : []
  const line = (part: PartKey, extra: readonly string[] = []) => [...texts(part), ...values(part), ...extra].map((text) => ({ mark: 'ok' as const, body: text }))
  return [
    ...keyed('When', [{ mark: 'ok', body: whenSaid(form.when) ?? '' }]),
    ...keyed('Watch', line('Watch', youRun ? [`You run ${youRun}`] : []), 'Does'),
    ...keyed('Then', line('Then'), 'Changes'),
  ]
}

export type Phase = CardPhase

/**
 * The set-up card, in the sketch's shape: what it understood as Watch, When and Then, a cross for each part it can't do, and one
 * question at a time. Every change is saved as a draft after a short pause, so its row under Saved drafts on Home reopens it. Set up makes the
 * workflow as a draft, and the card goes on to build, test and turn it on.
 */
/** `anyBlock` sits under the card while it is open, and goes with it once it is set up, dropped or no longer the live card. */
const NO_PROJECTS: readonly string[] = []
const NOT_SAID_NOTE = 'I couldn’t tell from your words.'
const EXPLAIN_PLAN = 'Show me what would happen. Don’t run it.'
/** Put restrictions ahead of the card, including on a reopened draft. */
function KeptAsSaid({ constraints }: Pick<Form, 'constraints'>) {
  if (!constraints?.length) return null
  return (
    <div className={styles['instructions']}>
      <p>Your instructions</p>
      <ul>
        {constraints.map((constraint, index) => (
          <li key={`${String(index)}-${constraint.text}`}>
            {constraint.text}
            {constraint.note ? <p className="muted">{constraint.note}</p> : null}
          </li>
        ))}
      </ul>
    </div>
  )
}

interface SetupProps {
  start: CardStart
  anyBlock?: ReactNode
  /** Corrections are chat turns only while the card matches the server's plan. */
  correctPlan?: ((text: string) => void) | null
}

export function SetupCard({ start, anyBlock = null, correctPlan = null }: SetupProps) {
  const live = useContext(CardLive)
  const planner = usePlanner()
  if (planner && !start.draftId && !start.resumed) return <p className="muted">{start.form.name}</p>
  const card = !start.draftId && suggestsReleaseTicket(start.form.rows)
    ? <ReleaseIntent start={start} anyBlock={anyBlock} correctPlan={correctPlan} />
    : <SettingUp start={start} anyBlock={anyBlock} correctPlan={correctPlan} />
  return (
    <>
      {live ? <KeptAsSaid constraints={start.form.constraints} /> : null}
      {start.similar ? <AlreadyHave similar={start.similar} card={card} /> : card}
    </>
  )
}

const LOOK_LIMIT_MS = 15_000

/** A match as a button: where it is, what it is, how many stars it has and, for a search result, that it was found by searching. */
const repoLabel = (one: RepoChoice): string =>
  [one.what === '' ? one.repo : `${one.repo} ${one.what}`, one.stars === null ? null : `${one.stars.toLocaleString('en-US')} stars`, one.searched ? 'found by searching GitHub' : null].filter((part) => part !== null).join(', ')
const ONLY_OPERATOR = 'Only an Operator can look a repository up.'
const COULD_NOT_REACH = 'I couldn’t reach GitHub just now.'

/** What the finder said, as a state the card draws. A refusal, a stopped check and a network error each say their own reason, never “no match”. */
function repoFind(software: string | null, notAllowed: boolean, found: ReturnType<typeof useSoftwareFind>): RepoFind | null {
  if (software === null) return null
  if (notAllowed) return { state: 'trouble', words: ONLY_OPERATOR }
  if (found.isError) return { state: 'trouble', words: found.error instanceof ApiError && found.error.status === 403 ? ONLY_OPERATOR : COULD_NOT_REACH }
  const answer = found.data
  if (answer === undefined) return { state: 'checking' }
  if (answer.status === 'not_checked') return { state: 'trouble', words: answer.message }
  if (answer.status === 'not_known') return { state: 'none' }
  return { state: 'found', matches: answer.matches.map((match) => ({ repo: match.repo, what: match.what, searched: match.found_by === 'github_search', stars: match.stars ?? null })) }
}

/** Keep planning, project defaults and draft autosave unmounted until the person chooses Jira.
 * A watch is related only when the selected repository agrees, never on its display name alone. */
function ReleaseIntent({ start, anyBlock, correctPlan = null }: SetupProps) {
  const { form } = start
  const memory = useContext(CardMemoryContext)
  const main = useMainButton()
  const prior = useContext(PriorPlan)
  const live = useContext(CardLive)
  const [choice, choose] = useState<'ask' | 'jira' | 'declined'>(() => {
    const kept = memory.kept()
    if (kept) return kept.keeping === 'unpicked' && kept.phase.kind === 'dropped' ? 'declined' : 'jira'
    // Only a checked correction to the same release plan inherits the decision.
    if (!prior?.form.carriedOn || prior.edited || prior.phase.kind !== 'open') return 'ask'
    const watch = (value: Form) => value.rows.find(row => row.kind === 'look_for')?.text
    return watch(prior.form) === watch(form) ? 'jira' : 'ask'
  })
  // A declined proposal must not be the target of the next chat edit. No draft exists to delete.
  const decline = () => {
    memory.keep({ form, draft: null, phase: { kind: 'dropped' }, keeping: 'unpicked' })
    choose('declined')
  }
  const back = () => {
    memory.keep(undefined)
    choose('ask')
  }
  const operator = useMe().data?.roles.includes('operator') ?? false
  const software = repoMissing(form) ? softwareOf(form) : null
  const found = useSoftwareFind(software, operator && choice === 'ask')
  const result = repoFind(software, false, found)
  const repo = effectiveRepo(form, result?.state === 'found' ? result.matches : [])
  const watched = useWatchlist({ enabled: operator && choice === 'ask' })
  const view = watched.isError ? undefined : watched.data
  const item = view?.software.find(row => row.source.kind === 'github' && row.source.ref.toLowerCase() === repo?.toLowerCase())
  if (choice === 'jira') {
    const rows = form.rows.map(row => row.kind === 'do' && row.state === 'changed' && row.text === 'Create 1 Jira ticket'
      ? { ...row, state: 'understood' as const, note: 'You chose to include a Jira ticket.' }
      : row)
    return <SettingUp start={{ ...start, form: { ...form, rows, carriedOn: true } }} anyBlock={anyBlock} correctPlan={correctPlan} />
  }
  if (!live) return <p className="muted">No separate check was set up.</p>
  const checking = operator && (watched.isPending || result?.state === 'checking')
  const failed = watched.isError || result?.state === 'trouble'
  const crosses = crossParts(form.marked.filter(part => part.mark === 'cant'), { when: form.when, short: true }, askTheTeamOfCant(form.text))
  const declined = choice === 'declined'
  const details = () => {
    if (declined) return 'This separate check needs Jira. I haven’t set it up. You can review the Software watchlist instead.'
    if (item && view) {
      if (view.state === 'paused') return `${item.name} is on the watchlist, which is paused.`
      if (view.schedule && checksOnItsOwn(view) && !item.not_found && !item.moved_to && item.status !== 'cant_check') {
        return `Your watchlist already checks ${item.name} ${repeatWords(view.schedule)} ${timesZone(view.schedule.time_zone)}.`
      }
      return `${item.name} is on the watchlist. Open it to check its status.`
    }
    if (checking) return 'Checking your watchlist…'
    if (failed) return 'I couldn’t check for an existing watch. Open the watchlist to check before continuing.'
    return null
  }
  return (
    <Card
      title={form.name}
      actions={<>
        {item ? (
          <OpenButton item={{ kind: 'software', id: item.id }} to={softwarePath(item.id)} variant={main}>View existing check</OpenButton>
        ) : declined || failed ? (
          <OpenButton item={{ kind: 'watchlist' }} to="/software" variant={declined ? main : 'secondary'}>Open the Software watchlist</OpenButton>
        ) : null}
        {declined ? <Button onClick={back}>Go back</Button> : <>
          <Button onClick={decline}>No ticket</Button>
          <Button variant={item ? 'secondary' : main} onClick={() => choose('jira')}>Continue with Jira</Button>
        </>}
      </>}
    >
      <div role="status">{details()}</div>
      {!declined ? <p>Do you want a separate check that creates a Jira ticket when it finds a new release?</p> : null}
      {crosses.length ? <PartsList parts={crosses} /> : null}
    </Card>
  )
}

function SettingUp({ start, anyBlock, correctPlan }: SetupProps) {
  const main = useMainButton()
  const live = useContext(CardLive)
  const newest = useContext(NewestAnswer)
  const memory = useContext(CardMemoryContext)
  const session = useSession()
  // The person the card was drawn for. Its draft is theirs, so nothing is saved once someone else has signed in.
  const [owner] = useState(session.cacheScope)
  const [kept] = useState(memory.kept)
  const [form, setForm] = useState(kept?.form ?? start.form)
  const prior = useContext(PriorPlan)
  // A checked reply takes over an autosaved schedule, never a reopened draft or a manual edit.
  const [continuing] = useState(() => {
    if (kept || start.draftId || !prior?.schedule || !prior.draft || prior.edited) return null
    if (prior.phase.kind !== 'open' || prior.keeping !== 'keeps') return null
    return { draft: prior.draft, writes: prior.schedule.writes }
  })
  const [draftOrder] = useState(() => kept?.schedule?.writes ?? continuing?.writes ?? draftWrites())
  const [schedule, setSchedule] = useState(() => kept?.schedule ?? (continuing ? { pending: null, writes: draftOrder } : null))
  const updated = useContext(CardUpdated)
  const [dirty, setDirty] = useState(false)
  const edited = dirty || kept?.edited === true
  const followsPlan = !edited && !start.draftId && (!kept?.draft || !!schedule)
  const correct = followsPlan ? correctPlan : null
  const pendingWhen = schedule?.pending
  const choices = useMemo(() => pendingWhen ? { ...form, when: pendingWhen } : form, [form, pendingWhen])
  const [saving, setKeeping] = useState<Keeping>(kept?.keeping ?? (start.offered === true ? 'unpicked' : 'keeps'))
  // A correction needs one draft, but a manual edit or a previously saved draft belongs to the person.
  const keeping = updated && followsPlan && saving === 'keeps' ? 'updated' : saving
  const handOver = useHandOver()
  // A save names the draft before React draws the card again, so Set up and Never mind read the id here, not from the last drawing (#190).
  const draft = useRef(kept ? kept.draft : continuing?.draft ?? start.draftId)
  const [held, act] = useReducer(cardPhase, kept?.phase ?? { kind: 'open' })
  // A press of Set up keeps what it came to under its own key, so a card drawn again while the platform answered settles from it.
  const press = useMadeBySetUp(held.kind === 'creating' ? held.key : null)
  const phase: Phase = held.kind === 'creating' && press.made ? (press.made.kind === 'built' ? { kind: 'built', useCaseId: press.made.useCaseId, draftKept: press.made.draftKept, newAgents: press.made.newAgents } : { kind: 'open', refused: press.made.said }) : held
  const [editing, setEditing] = useState<number | 'when' | null>(null)
  const [shown, setShown] = useState(false)
  const [refused, setRefused] = useState<readonly string[]>([])
  const savedState = useSyncExternalStore(memory.save.subscribe, memory.save.get, memory.save.get)
  const [asking, setAsking] = useState(false)
  const [discardProblem, setDiscardProblem] = useState<string | null>(null)
  const [undoProblem, setUndoProblem] = useState<string | null>(null)
  const [params, setParams] = useSearchParams()
  const id = useId()
  const check = useCheckPart()
  const saveDraft = useSaveDraft()
  const deleteDraft = useDeleteDraft()
  const saveCard = useSaveCard()
  const readCards = useReadAgentCards()
  const create = useSetUpOff()
  const library = useAgentCards()
  const me = useMe()
  const tools = useTools()
  const projectList = useJiraProjects()
  const availableProjects = projectList.data
  const projects = availableProjects ?? NO_PROJECTS
  const teamProject = useTeamDefaults().data?.rows.find((row) => row.key === 'jira_project')?.value ?? null
  const latch = useLatch()
  const words = useErrorWords()
  const queryClient = useQueryClient()
  const cards = useRef(new Map<string, string>())
  const back = useRef<string | null>(null)

  // A project picked on the card is not part of the request the plan answers, so picking it never asks the Planner again.
  const planRows = form.rows.filter((row) => !isChosenProject(row, form))
  // An empty task also keeps a cached failure for an unfinished summary out of this card.
  const conflict = conflictingReportProjects(form.rows)
  const pendingTicket = needsTicketProject(form.rows)
  const summaryReport = needsSummaryDestination(start.form.rows)
  const previewOnly = form.constraints?.some(item => item.blocks_delivery) === true &&
    form.rows.some(row => row.kind === 'where' && row.state === 'missing')
  const task = previewOnly || conflict || pendingTicket || needsSummaryDestination(planRows) ? '' : taskWithoutSchedule(planRows)
  // The list names write destinations. A read can use another project that Jira can see.
  const summary = summarySearch(planRows)
  const source = summary?.key ?? null
  const [keptSource, setKeptSource] = useState(() => {
    const confirmed = kept ? kept.keptSource : prior?.keptSource
    return source && confirmed === source ? source : null
  })
  const checkSource = !!summary && !projectList.isError && projects.length > 0 && (!source || (source !== keptSource && !projects.includes(source)))
  const rowsReady = task !== '' && cardBlockers(planRows.filter((row) => !(row.kind === 'where' && row.state === 'missing'))).length === 0
  const planned = start.plan?.task === task ? start.plan.answer : undefined
  const planQuery = usePlanFor(task, rowsReady && phase.kind === 'open', planned)
  // A disabled query can still return a cached plan. Do not offer or save its steps until the current fields have passed.
  const planData = rowsReady ? planQuery.data : undefined
  const planError = rowsReady && planQuery.isError ? words(planQuery.error) : null
  const plan = useMemo<PlanView | null>(() => {
    if (planError !== null) return { kind: 'trouble', message: planError }
    return planData ? planView(planData, form.rows) : null
  }, [planError, planData, form.rows])
  const kinds: ToolKinds = useMemo(() => new Map((tools.data ?? []).map((tool) => [tool.id, tool.kind])), [tools.data])
  const reused = reusedAgents(plan, library.data, me.data?.id)
  const left = setupLeft(choices, plan)
  const software = softwareOf(form)
  const operator = me.data?.roles.includes('operator') ?? false
  const found = useSoftwareFind(repoMissing(form) ? software : null, operator)
  const matches: readonly RepoChoice[] = found.data?.status === 'found' ? found.data.matches.map((match) => ({ repo: match.repo, what: match.what, searched: match.found_by === 'github_search', stars: match.stars ?? null })) : []
  const repos: RepoFind | null = repoFind(software, me.data !== undefined && !operator, found)
  const [waited, setWaited] = useState<string | null>(null)
  const looking = repos?.state === 'checking'
  useEffect(() => {
    if (!looking || software === null) return
    const timer = setTimeout(() => setWaited(software), LOOK_LIMIT_MS)
    return () => clearTimeout(timer)
  }, [looking, software])
  const lookedTooLong = looking && waited === software
  // On a failed HTTP request there is no data. A model problem comes back as data.
  // Keep the same button while either retries, so a second press never replaces the first.
  const retryPlan = plan?.kind === 'trouble' || (rowsReady && planQuery.isPending && planQuery.isFetched)
  const retryingPlan = retryPlan && planQuery.isFetching
  const planning = rowsReady && phase.kind === 'open' && (planQuery.isPending || retryingPlan)
  const questions = questionsOf(choices, plan, projects, repos, planning)
  // One count for the lead above the card and the footer: the form, the plan and what the finder said.
  const writes = writesOf(plan, kinds)
  const hasStep = plan?.kind === 'agents' && writes !== false
  const removed = hasStep && stepRemoved(form)
  const conflictingNotice = form.constraints?.some(item => item.note) === true
  const notice = hasStep && !removed && conflictingNotice
  // Only the person's explicit choice here can make an exception. It never approves a run,
  // removes the step, or travels to another card or a reopened draft.
  const [allowsNotice, allowNotice] = useState(false)
  const needsNotice = notice && !allowsNotice
  // A report explicitly kept here has no destination to fill in.
  const openCount = openPartsFor(choices, plan, matches) + (needsNotice ? 1 : 0) + (checkSource || conflict ? 1 : 0) - (previewOnly ? 1 : 0)
  useEffect(() => {
    memory.open.set(openCount)
  }, [memory, openCount])
  const problems = whenProblems(choices.when)
  const timeText = whenSaid(choices.when)
  const repo = plan?.kind === 'agents' ? plan.agents.flatMap((agent) => agent.inputs.filter((input) => input.kind === 'github_repo').map((input) => valueOf(form, agent, input.name)))[0] : undefined
  const watched = useWatchlist({ enabled: repo !== undefined })
  const youRun = (repo && watched.data?.software.find((row) => row.source.ref.toLowerCase() === repo.toLowerCase())?.our_version) ?? null

  const settingUp = useRef(false)
  const alive = useRef(true)
  // The finder's one clear match fills the repository, so the agent reads it and nobody looks it up. Change clears it, and it stays cleared.
  const onlyMatch = clearRepo(matches)
  useEffect(() => {
    if (onlyMatch !== null && form.typed[REPO_CHOICE] === undefined && softwareOf(form) !== null) {
      // The finder answers after the card is drawn, so its match comes in as a change to the form.
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setForm((before) => (before.typed[REPO_CHOICE] === undefined ? chooseRepo(before, onlyMatch, true) : before))
    }
  }, [onlyMatch, form])
  // The team's Jira project is filled in as a guess once the plan says a ticket is written. Change asks again and it stays asked.
  useEffect(() => {
    if (phase.kind !== 'open') return
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setForm((before) => fillProjectDefault(before, plan, projects, teamProject))
  }, [phase.kind, plan, projects, teamProject])
  const snapshot = { form, choices, schedule, edited, keptSource, plan: planData ? { task, answer: planData } : null, phase, live, newest, keeping }
  const latest = useRef(snapshot)
  useEffect(() => {
    latest.current = snapshot
  })

  // The debounce, leaving Home and New chat can all reach the same save. Share its result until the card changes.
  const lastSave = useRef<{ form: Form; plan: Planned | null; request: Promise<string> } | null>(null)
  const flushing = useRef(false)
  /** Saves the card as a draft, or null when it keeps nothing. It rejects when the save fails, after the card says why. */
  const save = (reason: 'auto' | 'leave' | 'flush' | 'retry'): Promise<string> | null => {
    const now = latest.current
    if (now.phase.kind !== 'open' || settingUp.current || now.keeping !== 'keeps' || session.cacheScope() !== owner) return null
    const previous = lastSave.current
    if (previous?.form === now.choices && previous.plan?.answer === now.plan?.answer) {
      if (memory.save.get()?.kind === 'saving' || reason === 'auto' || reason === 'leave') return previous.request
    }
    const saved = draft.current ?? newIdempotencyKey()
    draft.current = saved
    memory.keep({ form: now.form, draft: saved, phase: now.phase, keeping: 'keeps', edited: now.edited, keptSource: now.keptSource, schedule: now.schedule })
    const pending = { kind: 'saving' } as const
    memory.save.set(pending)
    const request = draftOrder.save(() => {
      // A previous save may have been in flight when the person signed out.
      if (session.cacheScope() !== owner) throw new Error('The signed-in person changed before the draft could be saved.')
      return saveDraft.mutateAsync({ draftId: saved, draft: { content: draftContent(now.choices, now.plan) } })
    }).then(
      () => {
        if (memory.save.get() === pending) {
          memory.save.set({ kind: 'saved', retry: reason === 'retry' })
          // A late answer must not navigate back to a card the person already left.
          const current = latest.current
          if ((reason === 'auto' || reason === 'retry') && alive.current && !flushing.current && current.live && current.newest &&
            current.phase.kind === 'open' && current.keeping === 'keeps' && session.cacheScope() === owner && params.get('draft') !== saved) {
            setParams({ draft: saved }, { replace: true })
          }
        }
        return saved
      },
      (error: unknown) => {
        if (memory.save.get() === pending) {
          lastSave.current = null
          memory.save.set({ kind: 'failed', full: error instanceof ApiError && error.status === 409, reason: words(error) })
        }
        throw error
      },
    )
    lastSave.current = { form: now.choices, plan: now.plan, request }
    return request
  }
  const persist = (reason: 'auto' | 'leave' | 'retry') => void save(reason)?.catch(() => undefined)
  // New chat waits for this save before it clears the chat, so it never says a draft is saved when the save failed.
  useEffect(() => {
    memory.flush.keep(async () => {
      // A folded card cannot change. Never recreate one the person discarded to make room.
      if (!latest.current.live && memory.save.get()?.kind === 'saved') return
      flushing.current = true
      try {
        await save('flush')
      } finally {
        flushing.current = false
      }
    })
  })

  useEffect(() => {
    memory.keep({ form, draft: draft.current, phase, keeping, edited, keptSource, schedule })
  })

  const made = held.kind === 'creating' ? press.made : undefined
  useEffect(() => {
    if (!made) return
    settingUp.current = made.kind === 'built'
    act(made.kind === 'built' ? { type: 'built', useCaseId: made.useCaseId, draftKept: made.draftKept, newAgents: made.newAgents } : { type: 'refused', said: made.said })
  }, [made])

  useEffect(() => {
    const changedSchedule = schedule && schedule !== kept?.schedule
    if (!live || phase.kind !== 'open' || (!dirty && !changedSchedule)) return
    const timer = setTimeout(() => persist('auto'), SAVE_PAUSE_MS)
    return () => clearTimeout(timer)
    // The pause restarts on every change to the card or its plan.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [choices, planData, dirty, schedule, live])

  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
      setTimeout(() => {
        const now = latest.current
        if (!alive.current && now.live && now.phase.kind === 'open') persist('leave')
      }, 0)
    }
    // Leaving the page keeps what is on the card as a draft. A card a newer answer replaced was kept when it was replaced.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // Build it with any n8n block handed this request to the drafter: the card keeps nothing, and a save it made already goes, so the
  // request leaves one draft, the drafted workflow.
  const deleteSaved = deleteDraft.mutateAsync
  useEffect(
    () =>
      handOver?.join(() => {
        latest.current = { ...latest.current, keeping: 'handed_over' }
        setKeeping('handed_over')
        const saved = draft.current
        draft.current = null
        if (saved !== null) void draftOrder.afterSaves(() => deleteSaved(saved)).catch(() => undefined)
      }),
    [handOver, draftOrder, deleteSaved],
  )

  const wasLive = useRef(live)
  useEffect(() => {
    if (wasLive.current && !live) persist('leave')
    wasLive.current = live
    // A newer answer replaces this card, which is kept as a draft. Drawn again after that, it has nothing new to keep.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [live])

  useEffect(() => {
    if (editing === null && back.current !== null) {
      document.getElementById(back.current)?.focus()
      back.current = null
    }
  }, [editing])

  const edit = (next: (before: Form) => Form) => {
    allowNotice(false)
    setDirty(true)
    setKeeping(picked)
    setForm(before => next(pendingWhen ? { ...before, when: pendingWhen } : before))
    setSchedule(null)
  }

  // After a choice, focus moves on to the next question, or to the button once nothing is left to ask.
  const focusNext = useRef(false)
  useEffect(() => {
    if (!focusNext.current) return
    focusNext.current = false
    const next = document.querySelector<HTMLElement>(`[data-card="${id}"] [data-mark="ask"] :is(button, input)`) ?? document.getElementById(`${id}-set-up`)
    next?.focus()
  })

  // Remove the step and Put it back swap for each other, so focus follows to the button that took its place.
  const focusStep = useRef(false)
  useEffect(() => {
    if (!focusStep.current) return
    focusStep.current = false
    document.querySelector<HTMLElement>(`[data-card="${id}"] [data-step-button]`)?.focus()
  })

  const leaveOut = (index: number) => edit((before) => dropRow(before, index))

  const chooseWhen = (when: When) => {
    if (correct) {
      const words = scheduleCorrection(when)
      if (words) {
        setEditing(null)
        correct(words)
        return
      }
      // Save their progress without telling the Planner a partial schedule is confirmed.
      setSchedule({ pending: when, writes: draftOrder })
    } else edit(before => ({ ...before, when }))
    focusNext.current = true
  }

  const checkPart = (part: Row) => {
    check.mutateAsync({ kind: part.kind, text: part.text }).then(
      (result) => setForm((before) => afterPartCheck(before, part, result)),
      () => setForm((before) => afterPartCheck(before, part, null)),
    )
  }

  const reopened = useRef(false)
  useEffect(() => {
    if (reopened.current) return
    reopened.current = true
    for (const row of form.rows) if (row.state === 'checking') checkPart(row)
    // Only the parts a reopened draft sends back are checked here, once.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const changePart = (index: number, text: string) => {
    const next = changeRow(choices, index, text)
    setSchedule(null)
    allowNotice(false)
    setDirty(true)
    setKeeping(picked)
    setForm(next)
    const chip = `${id}-chip-${index}`
    if (editing === null) document.getElementById(chip)?.focus()
    else back.current = chip
    setEditing(null)
    const part = next.rows[index]
    if (part?.state === 'checking') checkPart(part)
  }

  const open = (target: number | 'when') => setEditing((now) => (now === target ? null : target))

  const pressSetUp = () => {
    if (plan?.kind !== 'agents' || needsNotice || previewOnly || !rowsReady || pendingWhen) return
    const problem = nameProblem(nameOf(form, plan))
    if (problem) {
      setRefused([problem])
      return
    }
    setRefused([])
    settingUp.current = true
    const key = newIdempotencyKey()
    act({ type: 'set_up', key })
    latch.run((settled) => {
      setUp(
        form,
        plan,
        draft.current,
        cards.current,
        {
          savedCard: async (card) => (me.data ? savedCopyOf(await readCards(), me.data.id, card) : null),
          saveCard: async (card) => (await saveCard.mutateAsync({ cardId: null, card })).card_id,
          create: (body) => create.mutateAsync(body),
          deleteDraft: (draftId) => draftOrder.afterSaves(() => deleteDraft.mutateAsync(draftId)),
        },
        !removed,
      )
        .then(({ useCaseId, draftKept }) => {
          void queryClient.invalidateQueries({ queryKey: ['home'] })
          void queryClient.invalidateQueries({ queryKey: ['agent-cards'] })
          const newAgents = plan.agents.filter((agent) => agent.card.kind === 'drafted' && !(reused?.has(agent.index) ?? false)).map((agent) => agent.name)
          memory.keep({ form, draft: null, phase: { kind: 'built', useCaseId, draftKept, newAgents }, keeping })
          press.keep(key, { kind: 'built', useCaseId, draftKept, newAgents })
          if (params.get('draft') !== null) setParams({}, { replace: true })
        })
        .catch((error: unknown) => {
          const said = refusedWords(error)
          settingUp.current = false
          press.keep(key, { kind: 'refused', said: said.length > 0 ? said : [words(error)] })
        })
        .finally(settled)
    })
  }

  const leave = () => {
    act({ type: 'never_mind' })
    if (params.get('draft') !== null) setParams({}, { replace: true })
  }

  const neverMind = () => {
    const saved = draft.current
    if (start.resumed !== undefined && saved !== null) {
      setDiscardProblem(null)
      setAsking(true)
      return
    }
    if (saved !== null) void draftOrder.afterSaves(() => deleteDraft.mutateAsync(saved)).catch(() => undefined)
    leave()
  }

  const confirmDiscard = () => {
    const saved = draft.current
    if (saved === null) return
    latch.run((settled) => {
      void draftOrder
        .afterSaves(() => deleteDraft.mutateAsync(saved))
        .then(
          () => {
            setAsking(false)
            leave()
          },
          (error: unknown) => setDiscardProblem(`Could not discard it. ${words(error)}`),
        )
        .finally(settled)
    })
  }

  const undoNeverMind = () => {
    const before = start.resumed
    if (before === undefined) return
    latch.run((settled) =>
      saveDraft.mutate(
        { draftId: before.draft_id, draft: { step: before.step, content: before.content, put_back: { created_at: before.created_at, saved_at: before.saved_at } } },
        {
          onSuccess: () => {
            setUndoProblem(null)
            act({ type: 'undo' })
            setParams({ draft: before.draft_id }, { replace: true })
          },
          onError: (error) => setUndoProblem(`Could not put it back. ${words(error)}`),
          onSettled: settled,
        },
      ),
    )
  }

  // A question first, since the footer counts questions. Else the part they must change.
  const pointAtWhatIsLeft = () => {
    setShown(true)
    const asked = document.querySelector<HTMLElement>(`[data-card="${id}"] [data-mark="ask"] :is(button, input)`)
    const row = form.rows.findIndex((r) => r.kind !== 'schedule' && (r.state === 'cant_do' || r.state === 'checking'))
    ;(asked ?? (row >= 0 ? document.getElementById(`${id}-chip-${row}`) : null))?.focus()
  }

  const title = nameOf(form, plan) || 'New workflow'
  const crosses = crossParts(
    form.marked.filter((part) => part.mark === 'cant'),
    { when: form.when, short: true },
    askTheTeamOfCant(form.text),
  )

  if (phase.kind === 'dropped')
    return (
      <div data-card={id}>
        <Card title={title} pill={<DraftPill label="Dropped" tone="quiet" />} status={<span role="status">Nothing was set up.</span>} actions={start.resumed !== undefined ? <Button loading={saveDraft.isPending} onClick={undoNeverMind}>Undo</Button> : undefined}>
          {undoProblem ? (
            <p className={styles['problem']} role="alert">
              {undoProblem}
            </p>
          ) : null}
        </Card>
      </div>
    )
  if (phase.kind === 'built')
    return (
      <div data-card={id}>
        <Building useCaseId={phase.useCaseId} title={title} parts={[...frozenParts(form, plan, youRun), ...crosses]} newAgents={phase.newAgents} draftKept={phase.draftKept} />
      </div>
    )
  const failure = savedState?.kind === 'failed' ? <DraftSaveProblem full={savedState.full} reason={savedState.reason} retry={() => persist('retry')} /> : null
  if (!live) {
    if (keeping !== 'keeps') return <p className="muted">{SETTLED[keeping]}</p>
    if (failure) return <div><p>{title}</p>{failure}</div>
    if (savedState?.kind === 'saved') return <p className="muted">{SETTLED_KEEPS}</p>
    return <p className="muted" role="status">Saving draft…</p>
  }

  const creating = phase.kind === 'creating'
  const asked = (words: string, body: ReactNode, qid = 'q') => (
    <>
      <span className={styles['pq']} id={`${id}-${qid}`}>
        {words}
      </span>
      {body}
    </>
  )
  const chipOf = (row: Row, index: number) => <Chip row={row} index={index} open={editing === index} editorId={id} onOpen={open} />
  const explainHere = correct && !pendingWhen ? (
    <button type="button" className={styles['link']} onClick={() => { setEditing(null); correct(EXPLAIN_PLAN) }}>Explain the plan here</button>
  ) : null
  const editorOf = (index: number) => {
    const row = form.rows[index]
    if (editing !== index || row === undefined) return null
    const close = () => {
      back.current = `${id}-chip-${index}`
      setEditing(null)
    }
    const destinations = row.kind === 'where' && summaryReport && operator && tools.isSuccess &&
      tools.data.some(tool => tool.id === 'jira.create_ticket' && tool.kind === 'write' && tool.in_cards)
      ? projects.filter(project => /^[A-Z][A-Z0-9]{1,9}$/.test(project))
      : []
    const ticket = (project: string) => {
      if (correct && !pendingWhen) {
        close()
        correct(`Put the summary in a new Jira ticket in ${project}.`)
      } else changePart(index, `Create a Jira ticket in ${project}`)
    }
    return (
      <Editor key={index} id={`${id}-editor`} label={fieldLabel(row)} row={row} onSave={(text) => changePart(index, text)} onCancel={close}>
        {row.kind === 'where' && summaryReport ? (
          <>
            <span className={styles['pnote']}>
              {destinations.length > 0 ? 'This report can go in a new Jira ticket. ' : ''}
              Scheduled delivery to this chat or a Teams channel isn’t available on this card.
            </span>
            <span className={styles['pick']}>
              {destinations.map(project => <button type="button" key={project} className={styles['choice']} onClick={() => ticket(project)}>New Jira ticket in {project}</button>)}
              {explainHere}
            </span>
          </>
        ) : null}
      </Editor>
    )
  }
  const noteOf = (row: Row): string | null => (row.state === 'edited' && row.planner?.text ? `Your request said: “${row.planner.text}”.` : row.state === 'changed' || row.state === 'cant_do' ? row.note : null)
  const askedRow = (index: number) => questions.find((q): q is Extract<Question, { kind: 'row' }> => q.kind === 'row' && q.index === index)

  const picker =
    editing === 'when' ? (
      <WhenPicker
        when={choices.when}
        problems={shown || choices.when.often !== '' || choices.when.at !== '' ? problems : {}}
        focus
        onWhen={(when) => edit((before) => ({ ...before, when }))}
        onSubmit={correct ? chooseWhen : undefined}
        onDone={() => {
          back.current = `${id}-time-opener`
          setEditing(null)
        }}
      />
    ) : null
  const whenQs = questions.filter((q): q is Extract<Question, { kind: 'when' }> => q.kind === 'when')
  const { often, day, at } = choices.when
  const repeat = often === 'week' && day ? `Every ${upperFirst(day)}` : often && often !== 'manual' ? OFTEN_NAMES[often] : ''
  const conflictingTimes = whenQs.some(q => q.field === 'at') && form.marked.some(part => part.mark === 'cant' && part.reason === 'one_time')
  const partialWhen = at && !problems.at && !conflictingTimes
    ? `${repeat ? `${repeat} at` : 'At'} ${clockWords(at)}, ${teamTime()}`
    : repeat && !conflictingTimes ? `${repeat}, ${teamTime()}` : repeat
  const whenPiece =
    whenQs.length > 0
      ? {
          mark: 'ask' as const,
          body: (
            <>
              {partialWhen ? <span>{partialWhen}</span> : null}
              {whenQs.map((q) => (
                <span key={q.field} className={styles['piece']}>
                  {asked(
                    q.words,
                    <>
                      <span className={styles['pick']} role="group" aria-labelledby={`${id}-q-${q.field}`}>
                        {q.choices.map((choice) => (
                          <button key={choice.label} type="button" className={styles['choice']} onClick={() => chooseWhen({ ...choices.when, ...choice.set })}>
                            {choice.label}
                          </button>
                        ))}
                        {q.field === 'at' ? (
                          <button type="button" id={`${id}-time-opener`} className={styles['link']} aria-expanded={editing === 'when'} onClick={() => open('when')}>
                            Another time
                          </button>
                        ) : null}
                      </span>
                      {q.field === 'at' ? picker : null}
                    </>,
                    `q-${q.field}`,
                  )}
                </span>
              ))}
              {pendingWhen && correct ? (
                <span className={styles['pnote']}>
                  Finish choosing the schedule to update the plan.{' '}
                  <button type="button" className={styles['link']} onClick={() => {
                    focusNext.current = true
                    setSchedule(draft.current ? { pending: null, writes: draftOrder } : null)
                    setEditing(null)
                  }}>Cancel</button>
                </span>
              ) : null}
            </>
          ),
        }
      : {
          mark: 'ok' as const,
          body: (
            <>
              <span>{form.when.often === 'manual' ? timeText : `${timeText ?? ''}, ${teamTime()}`}</span>
              <button type="button" id={`${id}-time-opener`} className={styles['link']} onClick={reopenWhen}>
                Change<span className="visually-hidden"> when it runs</span>
              </button>
              {picker}
            </>
          ),
        }

  const chooseJira = (key: string) => {
    focusNext.current = true
    edit((before) => chooseProject(before, key))
  }
  // Change puts the row's buttons back, with nothing guessed: the schedule, the project and the repository are asked again.
  function reopenWhen() {
    setEditing(null)
    chooseWhen(EMPTY_WHEN)
  }
  const reopenProject = () => {
    focusNext.current = true
    edit((before) => clearProject(before))
  }
  const reopenRepo = () => {
    focusNext.current = true
    edit((before) => chooseRepo(before, ''))
  }
  const changeStep = () => {
    focusStep.current = true
    edit((before) => removeStep(before, !stepRemoved(before)))
  }
  const chooseGithub = (repo: string) => {
    focusNext.current = true
    edit((before) => chooseRepo(before, repo))
  }
  const projectPicks = (choices: readonly string[]): readonly KeyPick[] => choices.map((key) => ({ key, label: key }))

  const readInstead = (index: number, row: Row, key: string) => {
    if (row !== summary?.row) return
    if (correct && !pendingWhen && /^[A-Z][A-Z0-9]{1,9}$/.test(key)) {
      correct(source ? `Read from ${key} instead.` : `Read from ${key}.`)
      return
    }
    // Local edits, saved drafts and cards outside this chat use the normal row check.
    changePart(index, source ? row.text.slice(0, -source.length) + key : `${row.text} in ${key}`)
  }

  const chooseForBoth = (key: string) => {
    if (!conflict || !conflict.includes(key) || !projects.includes(key)) return
    // A card with local edits must keep them. A chat correction would rebuild it from the previous turn.
    const pickedHere = form.rows.some(row => isChosenProject(row, form))
    if (correct && !pendingWhen && !pickedHere) {
      correct(`Use ${key} for both.`)
      return
    }
    if (key === conflict[1]) {
      const index = form.rows.findIndex(row => row.kind === 'look_for')
      const search = form.rows[index]
      if (search) changePart(index, search.text.replace(` in ${conflict[0]}`, ` in ${key}`))
    } else if (pickedHere) {
      focusNext.current = true
      edit(before => chooseProject(clearProject(before), key))
    } else {
      changePart(form.rows.findIndex(row => row.kind === 'where'), `Jira project ${key}`)
    }
  }

  const projectStatus = projectList.isPending ? <span className={styles['pnote']} role="status">Checking the team’s Jira projects…</span> : projectList.isError ? (
    <span className={styles['pnote']} role="alert">
      I couldn’t check the team’s projects. <button type="button" className={styles['link']} disabled={projectList.isFetching} onClick={() => void projectList.refetch()}>Try again</button>
    </span>
  ) : null

  const rowPiece = (row: Row, index: number): { readonly mark: Mark; readonly body: ReactNode } => {
    const project = questions.find((q): q is Extract<Question, { kind: 'project' }> => q.kind === 'project' && q.index === index)
    if (row.kind === 'where' && previewOnly) {
      return {
        mark: 'later',
        body: <><span>{row.note && row.note !== NOT_SAID_NOTE ? row.note : 'You asked to keep this report here. Nothing has been sent.'}</span>{explainHere}</>,
      }
    }
    if (row.state === 'missing' && project) {
      if (pendingTicket && projectStatus) return { mark: 'ask', body: projectStatus }
      return { mark: 'ask', body: asked(project.words, <KeyAsk labelId={`${id}-q-project`} kind="jira_project" picks={projectPicks(project.choices)} other="Another project" boxLabel={PROJECT_BOX} onChoose={chooseJira} />, 'q-project') }
    }
    const chosen = isChosenProject(row, form) ? (
      <>
        <span>{`Create 1 Jira ticket in ${form.typed[JIRA_CHOICE] ?? ''}`}</span>
        <button type="button" className={styles['link']} onClick={reopenProject}>
          Change<span className="visually-hidden"> the Jira project</span>
        </button>
        {isDefaultProject(form) ? <span className={styles['pnote']}>{FROM_TEAM_DEFAULT}</span> : null}
      </>
    ) : null
    if (chosen && !conflict) return { mark: 'ok', body: chosen }
    if (row.state === 'missing') {
      const row_ = askedRow(index)
      return row_ ? { mark: 'ask', body: asked(row_.words, <>
        {chipOf(row, index)}
        {row.kind === 'where' && row.note && row.note !== NOT_SAID_NOTE ? <span className={styles['pnote']}>{row.note}</span> : null}
        {editorOf(index)}
      </>, `q-row-${String(index)}`) } : { mark: 'later', body: <span className="muted">{ASKED_NEXT}</span> }
    }
    const note = noteOf(row)
    const search = row === summary?.row
    const both = row.kind === 'where' && conflict ? conflict.filter(key => projects.includes(key)) : null
    const choosing = (search && checkSource) || !!both
    return {
      mark: row.state === 'cant_do' ? 'no' : row.state === 'checking' || row.state === 'unchecked' ? 'later' : choosing ? 'ask' : 'ok',
      body: (
        <>
          {chosen ?? chipOf(row, index)}
          {row.state === 'changed' ? <Pill tone="quiet">I guessed</Pill> : null}
          {note ? <span className={styles['pnote']}>{note}</span> : null}
          {row.state === 'unchecked' ? (
            <>
              <span className={styles['pnote']} role="alert">{row.note}</span>
              {editing !== index ? <button type="button" className={styles['link']} onClick={() => changePart(index, row.text)}>Retry check</button> : null}
            </>
          ) : null}
          {!plan && stepRemovedByWords(form) && row.kind === 'do' && row.state === 'understood' && row.text === 'Create 1 Jira ticket' ? (
            <span className={styles['pnote']}>Each run would create a ticket without asking an Approver. Your team’s rules for going live still apply.</span>
          ) : null}
          {row.state === 'cant_do' && canDrop(form.rows, index) ? (
            <button type="button" className={styles['link']} onClick={() => leaveOut(index)}>
              Leave it out
            </button>
          ) : null}
          {editorOf(index)}
          {search || both ? projectStatus : null}
          {search && availableProjects?.length === 0 ? <span className={styles['pnote']}>No Jira projects are listed. You can change the search above.</span> : null}
          {both && projectList.isSuccess && editing !== index ? (
            <>
              <span className={styles['pnote']}>
                This agent needs one Jira project for the search and the new ticket.
                {both.length === 1 ? ` Of these two, only ${both[0]} is on the team’s list for new tickets.` : ''}
              </span>
              {both.length > 0 ? asked(
                'Which project should I use for both steps?',
                <span className={styles['pick']} role="group" aria-labelledby={`${id}-q-both`}>
                  {both.map(key => <button type="button" key={key} className={styles['choice']} onClick={() => chooseForBoth(key)}>Use {key} for both</button>)}
                </span>,
                'q-both',
              ) : <span className={styles['pnote']}>Neither project is on the team’s list. Change the search or the ticket project.</span>}
            </>
          ) : null}
          {search && checkSource && editing !== index ? (
            <>
              {source ? <span className={styles['pnote']}>{source} isn’t on the team’s list. You can keep it if Jira can read it.</span> : null}
              {asked(
                READ_PROJECT_QUESTION,
                <span className={styles['pick']} role="group" aria-labelledby={`${id}-q-source`}>
                  {projects.map(key => <button type="button" key={key} className={styles['choice']} onClick={() => readInstead(index, row, key)}>{key}</button>)}
                  {source ? <button type="button" className={styles['choice']} onClick={() => { focusNext.current = true; setKeptSource(source) }}>Keep {source}</button> : null}
                </span>,
                'q-source',
              )}
            </>
          ) : null}
        </>
      ),
    }
  }

  const rowPieces = (part: PartKey) => form.rows.flatMap((row, index) => (row.kind !== 'schedule' && PART_OF[row.kind] === part ? [rowPiece(row, index)] : []))

  const firstLook = form.rows.findIndex((row) => row.kind === 'look_for')
  const dayPieces = form.marked
    .filter((part) => part.reason === 'how_many_days')
    .map((part) => ({
      mark: questions.some((q) => q.kind === 'days') ? ('ask' as const) : ('later' as const),
      body:
        questions.some((q) => q.kind === 'days') ? (
          asked(
            ASK_DAYS,
            <>
              <span className={styles['pnote']}>{`“${part.text}”`}</span>
              {firstLook >= 0 ? (
              <button type="button" className={styles['choice']} onClick={() => open(firstLook)}>
                Change which tickets
              </button>
            ) : null}
            </>,
          )
        ) : (
          <span className="muted">{`“${part.text}”: ${ASKED_NEXT.toLowerCase()}`}</span>
        ),
    }))

  const inputPiece = (agent: PlanAgent, input: PlanAgent['inputs'][number]): { readonly mark: Mark; readonly body: ReactNode } | null => {
    const now = questions.find((q): q is Extract<Question, { kind: 'input' }> => q.kind === 'input' && q.agent === agent.index && q.input === input.name) ?? null
    if (input.kind === 'jira_project' && readsJiraOnly(agent)) {
      const chooseSearch = (key: string) => {
        const next = chooseReadProject(form, agent, input.name, key)
        focusNext.current = true
        edit(() => next)
        const changed = next.rows.find((row, index) => row !== form.rows[index] && row.state === 'checking')
        if (changed) checkPart(changed)
      }
      const qid = `q-read-${String(agent.index)}`
      if (now) return {
        mark: 'ask',
        body: asked(now.words, <KeyAsk labelId={`${id}-${qid}`} kind="jira_project" picks={projectPicks(now.choices ?? [])} other="Another project" boxLabel={PROJECT_BOX} onChoose={chooseSearch} />, qid),
      }
      const key = valueOf(form, agent, input.name)
      if (form.rows.some((row) => row.kind === 'look_for' && row.text.split(/\W+/).includes(key))) return null
      return {
        mark: 'ok',
        body: (
          <>
            <span>{`Read from Jira project ${key}`}</span>
            <button type="button" className={styles['link']} onClick={() => chooseSearch('')}>
              Change<span className="visually-hidden"> the Jira project to read from</span>
            </button>
          </>
        ),
      }
    }
    // A project or a repository has no box of its own: the Then and Watch rows hold the choice, and it feeds the agent.
    if (input.kind === 'jira_project' || input.kind === 'github_repo') {
      if (now === null) return null
      return {
        mark: 'ask',
        body: asked(
          now.words,
          input.kind === 'jira_project' ? (
            <KeyAsk labelId={`${id}-q-input`} kind="jira_project" picks={projectPicks(now.choices ?? [])} other="Another project" boxLabel={PROJECT_BOX} onChoose={chooseJira} />
          ) : (
            <PlaceAsk kind="github_repo" labelId={`${id}-q-input`} onChoose={chooseGithub} />
          ),
          'q-input',
        ),
      }
    }
    if (input.kind === 'confluence_page') {
      const own = valueKey(agent.index, input.name)
      if (now !== null) return { mark: 'ask', body: asked(now.words, <PlaceAsk kind="confluence_page" labelId={`${id}-q-input`} onChoose={(page) => edit((before) => ({ ...before, typed: { ...before.typed, [own]: page } }))} />, 'q-input') }
      const page = valueOf(form, agent, input.name)
      if (valueProblem(input.kind, page) !== null) return { mark: 'later', body: <span className="muted">{`${input.name}: ${ASKED_NEXT.toLowerCase()}`}</span> }
      return { mark: 'ok', body: <PageDone value={page} onChange={() => edit((before) => ({ ...before, typed: { ...before.typed, [own]: '' } }))} /> }
    }
    const fieldId = `${id}-value-${String(agent.index)}-${input.name.toLowerCase().replace(/[^a-z0-9]+/g, '-')}`
    const key = valueKey(agent.index, input.name)
    const value = valueOf(form, agent, input.name)
    const problem = valueProblem(input.kind, value)
    const said = shown || value !== '' ? problem : null
    if (problem !== null && now === null) return { mark: 'later', body: <span className="muted">{`${input.name}: ${ASKED_NEXT.toLowerCase()}`}</span> }
    const field = (
      <>
        <label className={styles['valueLabel']} htmlFor={fieldId}>
          {input.name}
        </label>
        <input
          id={fieldId}
          className={styles['value']}
          type="text"
          value={value}
          aria-invalid={said ? true : undefined}
          aria-describedby={`${fieldId}-help${said ? ` ${fieldId}-error` : ''}`}
          onChange={(event) => edit((before) => ({ ...before, typed: { ...before.typed, [key]: event.target.value } }))}
        />
        <span className={styles['help']} id={`${fieldId}-help`}>
          {input.what}
        </span>
        {said ? (
          <span className={styles['problem']} id={`${fieldId}-error`}>
            {said}
          </span>
        ) : null}
      </>
    )
    return { mark: now ? 'ask' : 'ok', body: now ? asked(now.words, field) : field }
  }

  const inputPieces = (part: PartKey) =>
    plan?.kind === 'agents'
      ? plan.agents.flatMap((agent) =>
          agent.inputs
            .filter((input) => inputPart(input.kind, agent) === part)
            .flatMap((input) => {
              const piece = inputPiece(agent, input)
              return piece === null ? [] : [piece]
            }),
        )
      : []

  const repoQuestion = questions.find((q): q is Extract<Question, { kind: 'repo' }> => q.kind === 'repo')
  const chosenRepo = effectiveRepo(form, matches)
  const repoDone = (repo: string): { readonly mark: Mark; readonly body: ReactNode } => ({
    mark: 'ok',
    body: (
      <>
        <span>{repo}</span>
        {form.typed[REPO_FOUND] === '1' || (form.typed[REPO_CHOICE] === undefined && clearRepo(matches) !== null) ? <span className={styles['pnote']}>Found on GitHub</span> : null}
        <button type="button" className={styles['link']} onClick={reopenRepo}>
          Change<span className="visually-hidden"> the repository</span>
        </button>
      </>
    ),
  })
  // A repository picked when the words name no software has no software row to show it, so it shows here, with Change.
  const pickedRepo = form.typed[REPO_CHOICE] ?? ''
  const repoPiece: { readonly mark: Mark; readonly body: ReactNode }[] =
    software === null
      ? pickedRepo !== ''
        ? [repoDone(pickedRepo)]
        : []
      : repoQuestion
        ? [
            {
              mark: 'ask',
              body: asked(
                repoQuestion.words,
                <>
                  {repoQuestion.checking ? <span className={styles['pnote']}>{lookedTooLong ? 'That is taking a while. Type the repository instead.' : 'Looking for the repository on GitHub…'}</span> : null}
                  {repoQuestion.note ? <span className={styles['pnote']}>{repoQuestion.note}</span> : null}
                  <KeyAsk
                    key={`${String(repoQuestion.checking)}-${String(repoQuestion.choices.length)}-${repoQuestion.note ?? ''}`}
                    labelId={`${id}-q-repo`}
                    kind="github_repo"
                    picks={repoQuestion.choices.map((one) => ({ key: one.repo, label: repoLabel(one) }))}
                    other="Another repository"
                    boxLabel="Repository, as owner/name"
                    {...(repoQuestion.checking || repoQuestion.note ? {} : { hint: REPO_HINT })}
                    onChoose={chooseGithub}
                  />
                </>,
                'q-repo',
              ),
            },
          ]
        : chosenRepo !== null
          ? [repoDone(chosenRepo)]
          : []
  // A project picked while the Where part already said something has no chosen row to show it, so it shows here, with Change.
  const pickedProject = form.typed[JIRA_CHOICE] ?? ''
  const projectPiece: { readonly mark: Mark; readonly body: ReactNode }[] =
    pickedProject !== '' && !(plan?.kind === 'agents' && plan.agents.every(readsJiraOnly)) && !form.rows.some((row) => isChosenProject(row, form))
      ? [
          {
            mark: 'ok',
            body: (
              <>
                <span>{`Create 1 Jira ticket in ${pickedProject}`}</span>
                <button type="button" className={styles['link']} onClick={reopenProject}>
                  Change<span className="visually-hidden"> the Jira project</span>
                </button>
                {isDefaultProject(form) ? <span className={styles['pnote']}>{FROM_TEAM_DEFAULT}</span> : null}
              </>
            ),
          },
        ]
      : []
  const stepRows =
    hasStep
      ? approvalStepParts([
          {
            key: '0',
            kept: !removed,
            words: stepWords(form),
            action: (
              <button type="button" className={styles['link']} data-step-button onClick={changeStep}>
                {removed ? PUT_IT_BACK : REMOVE_THE_STEP}
              </button>
            ),
          },
        ])
      : []
  const parts: Part[] = [
    ...keyed('Watch', [...rowPieces('Watch'), ...repoPiece, ...dayPieces, ...inputPieces('Watch'), ...(youRun ? [{ mark: 'ok' as const, body: <span className={styles['pnote']}>You run {youRun}</span> }] : [])]),
    ...keyed('When', [whenPiece]),
    ...keyed('Then', [...rowPieces('Then'), ...projectPiece, ...inputPieces('Then'), ...(!hasTicketWrite(plan) || writes === false || stepRemoved(form) ? [] : [{ mark: 'ok' as const, body: <span className={styles['after']}>{EACH_TICKET_WAITS}</span> }])]),
    ...stepRows,
    ...(notice ? [{
      key: 'teams-notice',
      label: 'Teams',
      mark: needsNotice ? 'ask' as const : 'ok' as const,
      body: <label className={styles['notice']}>
        <input type="checkbox" checked={allowsNotice} onChange={event => allowNotice(event.target.checked)} />
        Allow only the approval notice in Teams for this step
      </label>,
    }] : []),
    ...crosses,
  ]
  const asks = left.choices.length > 0
  const needsCheck = form.rows.some(row => row.state === 'unchecked' || row.state === 'checking')
  const rejectedDestination = form.rows.findIndex(row => row.kind === 'where' && row.state === 'cant_do')

  return (
    <div data-card={id}>
      <Card
        title={title}
        pill={<DraftPill label={creating ? 'Building' : 'Draft'} tone={creating ? 'new' : 'quiet'} />}
        status={
          <span id={`${id}-left`} role="status">
            {creating ? 'Starting…' : retryingPlan ? 'Checking the plan again…' : (pickWords(openCount) ?? (previewOnly ? 'No delivery is scheduled.' : leftWords(left)))}
          </span>
        }
        actions={
          creating ? undefined : (
            <>
              <Button onClick={neverMind}>Never mind</Button>
              {needsCheck || previewOnly ? null : rejectedDestination >= 0 ? (
                editing !== rejectedDestination ? <Button variant={main} onClick={() => open(rejectedDestination)}>Change destination</Button> : null
              ) : retryPlan ? (
                <Button variant={main} loading={retryingPlan} onClick={() => void planQuery.refetch({ cancelRefetch: false })}>Try again</Button>
              ) : pickWords(openCount) === null ? (
                <button type="button" id={`${id}-set-up`} disabled={planning} className={buttonClassName(main)} aria-describedby={`${id}-left`} onClick={asks ? pointAtWhatIsLeft : pressSetUp}>
                  {setUpWords()}
                </button>
              ) : null}
            </>
          )
        }
      >
        <PartsList parts={parts} short />
        {plan?.kind === 'cannot' || (plan?.kind === 'trouble' && !retryingPlan) ? (
          <div className={styles['trouble']}>
            {plan.kind === 'cannot' ? (
              <p className={styles['problem']}>I can’t set this up. {plan.reason}</p>
            ) : (
              <p className={styles['problem']} role="alert">{plan.message}</p>
            )}
          </div>
        ) : null}
        {plan?.kind === 'agents' && (plan.problems.length > 0 || plan.notIncluded.length > 0) ? (
          <ul className={styles['refused']}>
            {plan.problems.map((problem) => (
              <li key={problem}>{problem}</li>
            ))}
            {plan.notIncluded.length > 0 ? <li>Left out, because no tool does it yet: {plan.notIncluded.join(', ')}.</li> : null}
          </ul>
        ) : null}
        {[...(phase.kind === 'open' ? (phase.refused ?? []) : []), ...refused].length > 0 ? (
          <ul className={styles['refused']} role="alert">
            {[...(phase.kind === 'open' ? (phase.refused ?? []) : []), ...refused].map((said) => (
              <li key={said}>{said}</li>
            ))}
          </ul>
        ) : null}
        {failure}
        {savedState?.kind === 'saved' && savedState.retry ? <p role="status">Your draft is saved.</p> : null}
      </Card>
      {/* The alternate drafter sees the original words only. It cannot see this card's decision. */}
      {creating || previewOnly || conflictingNotice || needsCheck || rejectedDestination >= 0 ? null : anyBlock}
      {asking ? <DiscardDialog name={title} busy={deleteDraft.isPending} problem={discardProblem} onClose={() => setAsking(false)} onConfirm={confirmDiscard} /> : null}
    </div>
  )
}
