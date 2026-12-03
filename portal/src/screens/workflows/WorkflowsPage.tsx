import { useEffect, useId, useState, type CSSProperties } from 'react'
import { NavigationType, useLocation, useNavigate, useNavigationType, useSearchParams } from 'react-router'
import { Link } from '../../ui/Link'
import { useErrorWords } from '../../api/context'
import { useLatch } from '../../api/latch'
import { isOperator } from '../../api/me'
import { useHome } from '../../api/homeQueries'
import { useDraftedList } from '../../api/draftedQueries'
import { useDrafts } from '../../api/plannerQueries'
import { useDisplayName } from '../../api/people'
import { useMe, useUseCases } from '../../api/queries'
import type { DraftedItemView, Me, UseCaseView } from '../../api/types'
import { useMoveWorkflow, useRereadWorkflow } from '../../api/workflowQueries'
import { scheduleShort } from '../run/words'
import { OperatorsNote } from '../../shell/OperatorsNote'
import { PageHead, PageNote } from '../../shell/PageHead'
import { Button } from '../../ui/Button'
import { useFocusWhenReady } from '../../ui/focus'
import { FROM_LIST } from '../../ui/fromList'
import { IconSearch, IconX } from '../../ui/icons'
import { OpenLink } from '../../ui/OpenItem'
import { Toast, UNDO_ID, type ToastMessage } from '../../ui/Toast'
import { DRAFT, draftedPath, draftedPill, draftedRowWords, type PillWords } from '../drafted/drafted'
import { draftPath, savedLeft } from '../home/card'
import { draftWords } from '../home/home'
import { NeedRows } from '../home/NeedsSection'
import { NeedsMore } from '../home/panels/NeedsMore'
import { usePagedNeeds } from '../home/usePagedNeeds'
import { useArrivalScroll } from './arrival'
import { BuildInSandbox } from './BuildInSandbox'
import { StatusPills } from './Status'
import { RequestView } from './RequestView'
import { REQUEST_PARAM } from './requests'
import { draftItem, FollowingSection } from './Sections'
import { changeProblem, changeWords, FILTERS, isOff, lastRunParts, meansOutOfDate, NO_RUNS, nextRunWords, pressChange, REFRESH_MS, rowsOf, runsOnlyByHand, viewerOf, workflowPath, type Filter, type Row } from './workflow'
import styles from './Workflows.module.css'
import { Pill } from '../../ui/Pill'

export const rowLinkId = (useCaseId: string) => `workflow-${useCaseId}`

interface Deleted {
  readonly id: string
  readonly name: string
}

export function deletedIn(state: unknown): Deleted | null {
  if (typeof state !== 'object' || state === null || !('deleted' in state)) return null
  const { deleted } = state as { deleted: Partial<Deleted> | null }
  return typeof deleted?.id === 'string' && typeof deleted.name === 'string' ? { id: deleted.id, name: deleted.name } : null
}

type Note = { readonly kind: 'deleted'; readonly id: number; readonly row: Deleted } | { readonly kind: 'said'; readonly id: number; readonly text: string }

/** More rows than this and the list gets its search box and filters. */
export const SEARCH_AFTER = 10

interface RowProps {
  readonly row: Row
  readonly index: number
  /** Unused: a row is one link and carries no button. The chat's check card still passes it. */
  readonly primary?: boolean
  readonly arrive: boolean
  readonly now: Date
  readonly nameOf: (id: string) => string
}

/** The list's class. */
export const listClass = (_rows: readonly Row[], extra = ''): string => [styles['list'], extra].filter(Boolean).join(' ')

const COLUMNS = ['State', 'Workflow', 'Last run', 'When', 'Next run'] as const

/** The column names. Each row's link already names its facts, so the head is for the eye only. On a narrow screen each fact carries its own name instead. */
function TableHead() {
  return (
    <div className={styles['tableHead']} data-table-head aria-hidden="true">
      {COLUMNS.map((name) => (
        <span key={name}>{name}</span>
      ))}
    </div>
  )
}

/** A fact's name. It is read aloud on every screen, and drawn only where the table's head is not. */
const Label = ({ children }: { children: string }) => (
  <span className={styles['cellLabel']}>{children}</span>
)

/**
 * One workflow, as the sketch's table draws it: its state, its name, its last run, when it runs and its next run. The whole row is one
 * link of 44 px or more. In the chat the same workflow is a row of its own, which opens it in the side panel.
 */
export function WorkflowRow({ row, index, arrive, now, nameOf }: RowProps) {
  const { useCase } = row
  const path = workflowPath(useCase)
  const item = { kind: 'workflow', id: useCase.use_case_id } as const
  const ids = useId()
  const link = { 'aria-labelledby': `${ids}-name`, 'aria-describedby': `${ids}-pill ${ids}-last ${ids}-when ${ids}-next` }
  const last = lastRunParts(useCase, now, nameOf)
  const notes = [useCase.move_refused ? 'Not running' : null].filter(Boolean)
  return (
    <li
      className={[styles['row'], arrive ? styles['arrive'] : ''].filter(Boolean).join(' ')}
      style={{ '--i': index } as CSSProperties}
      data-workflow-id={useCase.use_case_id}
      data-paused={isOff(useCase.state) || undefined}
    >
      <OpenLink item={item} id={rowLinkId(useCase.use_case_id)} to={path} state={FROM_LIST} className={`${styles['rowLink']} ${styles['tableLink']}`} {...link}>
        <span id={`${ids}-pill`} className={styles['cState']}>
          <StatusPills useCase={useCase} />
        </span>
        <span className={styles['cName']}>
          <b id={`${ids}-name`}>{useCase.name}</b>
        </span>
        <span id={`${ids}-last`} className={styles['cFact']} data-tone={last?.stopped ? 'bad' : undefined}>
          <Label>Last run</Label>
          {last ? (
            <>
              <b>{last.when}</b>
              <span className={styles['sub']}>
                {last.stopped ? <IconX size={12} /> : null}
                {last.what}
              </span>
            </>
          ) : (
            <span className={styles['sub']}>{NO_RUNS}</span>
          )}
        </span>
        <span id={`${ids}-when`} className={styles['cFact']}>
          <Label>When</Label>
          <b>{useCase.schedule ? scheduleShort(useCase.schedule) : 'No schedule'}</b>
          {notes.map((note) => (
            <span key={note} className={styles['sub']}>
              {note}
            </span>
          ))}
        </span>
        <span id={`${ids}-next`} className={styles['cFact']}>
          <Label>Next run</Label>
          <b>{runsOnlyByHand(useCase) ? 'Not scheduled' : nextRunWords(useCase, now)}</b>
        </span>
      </OpenLink>
    </li>
  )
}

function FindBar({ query, filter, onQuery, onFilter }: { query: string; filter: Filter; onQuery: (query: string) => void; onFilter: (filter: Filter) => void }) {
  return (
    <div className={styles['findbar']} id="findbar-workflows">
      <span className={styles['findbox']}>
        <IconSearch size={18} />
        <label className="visually-hidden" htmlFor="find-workflows">
          Find a workflow
        </label>
        <input type="search" id="find-workflows" placeholder="Find a workflow" value={query} onChange={(event) => onQuery(event.target.value)} />
      </span>
      <div className={styles['filters']} role="group" aria-label="Show">
        {FILTERS.map(([key, label]) => (
          <button key={key} type="button" aria-pressed={filter === key} onClick={() => onFilter(key)}>
            {label}
          </button>
        ))}
      </div>
    </div>
  )
}

function Empty({ operator }: { operator: boolean }) {
  return (
    <p className={styles['quiet']}>
      <b>Nothing here yet</b>
      {operator ? 'Watch software on the Watchlist, or ask the Planner in the chat. Its checks show up here.' : 'Operators set up workflows, and you approve their changes.'}
    </p>
  )
}

function useDeletedHandedOverOnce(): Deleted | null {
  const location = useLocation()
  const navigate = useNavigate()
  const [deleted] = useState(() => deletedIn(location.state))
  useEffect(() => {
    if (deletedIn(location.state)) void navigate(`${location.pathname}${location.search}`, { replace: true, state: null })
  }, [location.state, location.pathname, location.search, navigate])
  return deleted
}

/**
 * Needs you, as the sketch draws it on Workflows: a heading, then Do now and Set up in the very rows Home and the strip read, so a row
 * says the same words in the same tone everywhere, and the strip's "N more" counts these rows, every one a page at a time. Nothing
 * shows while nothing needs the person.
 */
function NeedsYou({ now }: { now: Date }) {
  const { needs, pager } = usePagedNeeds(useHome().data)
  const headingId = useId()
  if (!needs || needs.shown.length === 0) return null
  return (
    <section className={styles['block']} aria-labelledby={headingId}>
      <h2 id={headingId}>Needs you</h2>
      <NeedRows needs={needs.shown} now={now} level={3} tiles more={<NeedsMore needs={needs} pager={pager} />} />
    </section>
  )
}

interface DraftRowProps {
  readonly to: string
  readonly words: { readonly name: string; readonly sub: string }
  readonly index: number
  readonly arrive: boolean
  /** The data attribute that names it, a saved card's or a drafted workflow's. */
  readonly mark: { readonly 'data-draft': string } | { readonly 'data-drafted': string }
  readonly pill: PillWords
}

/**
 * A draft under All workflows like any workflow: a saved card, with the pill Draft, or a drafted workflow not set up yet, with its
 * card's own pill. Its one link opens its card in the chat, where a saved card has Discard.
 */
function DraftRow({ to, words, index, arrive, mark, pill }: DraftRowProps) {
  const ids = useId()
  return (
    <li className={arrive ? `${styles['row']} ${styles['arrive']}` : styles['row']} style={{ '--i': index } as CSSProperties} {...mark}>
      <Link to={to} className={`${styles['rowLink']} ${styles['tableLink']}`} aria-labelledby={`${ids}-name`} aria-describedby={`${ids}-pill ${ids}-sub`}>
        <span id={`${ids}-pill`} className={`${styles['pills']} ${styles['cState']}`}>
          <Pill tone={pill.tone}>{pill.label}</Pill>
        </span>
        <span className={`${styles['cName']} ${styles['cDraft']}`}>
          <b id={`${ids}-name`}>{words.name}</b>
          <span id={`${ids}-sub`} className={styles['sub']}>
            {words.sub}
          </span>
        </span>
      </Link>
    </li>
  )
}

/** Whether a search or a filter keeps a draft, by its name: only All shows drafts, since a draft has not run and can't be paused. */
const draftShown = (name: string, filter: Filter, query: string): boolean => filter === 'all' && name.toLowerCase().includes(query.trim().toLowerCase())

interface LoadedProps {
  readonly handedOver: Deleted | null
  readonly now: Date
  readonly me: Me
  readonly useCases: readonly UseCaseView[]
}

function Loaded({ handedOver, now, me, useCases }: LoadedProps) {
  const back = useNavigationType() === NavigationType.Pop
  const [note, setNote] = useState<Note | null>(() => (handedOver ? { kind: 'deleted', id: 0, row: handedOver } : null))
  const [problem, setProblem] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<Filter>('all')
  const [restored, setRestored] = useState<string | null>(null)
  const nameOf = useDisplayName()
  const words = useErrorWords()
  const move = useMoveWorkflow()
  const reread = useRereadWorkflow()
  const changes = useLatch()
  const viewer = viewerOf(me)
  useArrivalScroll()

  const focusRestored = useFocusWhenReady(restored !== null && useCases.some((item) => item.use_case_id === restored), () =>
    document.getElementById(rowLinkId(restored ?? '')),
  )

  const saved = useDrafts(viewer.operator).data
  const drafts = viewer.operator ? (saved ?? []) : []
  const unsent = useDraftedList({ enabled: viewer.operator, poll: REFRESH_MS }).data
  const drafted: readonly DraftedItemView[] = viewer.operator ? (unsent ?? []) : []

  useEffect(() => {
    if (handedOver) document.getElementById(UNDO_ID)?.focus()
  }, [handedOver])

  const rows = rowsOf(useCases, viewer, filter, query)
  const draftedRows = drafted.map((item) => ({ item, words: draftedRowWords(item, now) })).filter(({ words }) => draftShown(words.name, filter, query))
  const draftRows = drafts.map((draft) => ({ draft, words: draftWords(draftItem(draft), now, savedLeft(draft)) })).filter(({ words }) => draftShown(words.name, filter, query))
  const listed = useCases.length + drafted.length + drafts.length
  const shown = rows.length + draftedRows.length + draftRows.length
  const searchable = useCases.length > SEARCH_AFTER

  function undo(row: Deleted) {
    pressChange(changes, (outcome) => move.mutate({ move: 'restore', useCaseId: row.id }, outcome), {
      onSuccess: (view: UseCaseView) => {
        setProblem(null)
        setRestored(row.id)
        focusRestored()
        setNote((before) => ({ kind: 'said', id: (before?.id ?? 0) + 1, text: changeWords('restore', view, now) }))
      },
      onError: (error) => {
        if (meansOutOfDate(error)) reread(row.id)
        setProblem(changeProblem('restore', row.name, error, words))
      },
    })
  }

  const message: ToastMessage | null =
    note?.kind === 'deleted'
      ? { id: note.id, text: `Deleted ${note.row.name}.`, undo: { busy: move.isPending, onPress: () => undo(note.row) } }
      : note
        ? { id: note.id, text: note.text }
        : null

  const searching = query.trim() !== '' || filter !== 'all'
  return (
    <>
      {problem ? (
        <p className={styles['problem']} role="alert">
          {problem}
        </p>
      ) : null}
      <NeedsYou now={now} />
      <section className={styles['block']} aria-labelledby="all-workflows-h">
        <h2 id="all-workflows-h">All workflows</h2>
        {searchable ? <FindBar query={query} filter={filter} onQuery={setQuery} onFilter={setFilter} /> : null}
        {listed === 0 ? <Empty operator={viewer.operator} /> : null}
        {listed > 0 && shown === 0 && searching ? (
          <div className={styles['quiet']}>
            <b>No workflows match</b>
            Try other words, or see them all.
            <div>
              <Button
                onClick={() => {
                  setQuery('')
                  setFilter('all')
                  document.getElementById('find-workflows')?.focus()
                }}
              >
                Show all workflows
              </Button>
            </div>
          </div>
        ) : null}
        {shown > 0 ? (
          <div className={styles['table']}>
            <TableHead />
            <ul className={listClass(rows)} aria-label="Workflows">
              {rows.map((row, index) => (
                <WorkflowRow key={row.useCase.use_case_id} row={row} index={index} arrive={!back} now={now} nameOf={nameOf} />
              ))}
              {draftedRows.map(({ item, words }, index) => (
                <DraftRow key={item.drafted_id} to={draftedPath(item.drafted_id)} words={words} index={rows.length + index} arrive={!back} mark={{ 'data-drafted': item.drafted_id }} pill={draftedPill(item.state, item.in_n8n)} />
              ))}
              {draftRows.map(({ draft, words }, index) => (
                <DraftRow key={draft.draft_id} to={draftPath(draft.draft_id)} words={words} index={rows.length + draftedRows.length + index} arrive={!back} mark={{ 'data-draft': draft.draft_id }} pill={DRAFT} />
              ))}
            </ul>
          </div>
        ) : null}
      </section>
      <BuildInSandbox me={me} />
      <FollowingSection now={now} meId={me.id} />
      <Toast message={message} onDismiss={() => setNote(null)} focusAfter={() => document.getElementById('find-workflows') ?? document.querySelector<HTMLElement>('main h1')} />
    </>
  )
}

function ReadOnlyNote() {
  const me = useMe().data
  const listed = useUseCases().data ?? []
  return me && !isOperator(me) && listed.length > 0 ? (
    <PageNote>
      <OperatorsNote what="workflows" />
    </PageNote>
  ) : null
}

export function WorkflowsPage({ heading, now }: { heading: string; now: Date }) {
  const handedOver = useDeletedHandedOverOnce()
  const requestId = useSearchParams()[0].get(REQUEST_PARAM)
  return (
    <>
      <PageHead heading={heading} lead="" movesFocus={handedOver !== null}>
        {requestId === null ? <ReadOnlyNote /> : null}
      </PageHead>
      {requestId !== null ? <RequestView key={requestId} requestId={requestId} now={now} /> : <WorkflowsBody handedOver={handedOver} now={now} />}
    </>
  )
}

function WorkflowsBody({ handedOver, now }: { handedOver: Deleted | null; now: Date }) {
  const me = useMe()
  const useCases = useUseCases({ poll: REFRESH_MS })
  if ((useCases.isError && !useCases.data) || me.isError) {
    return (
      <>
        <p>The workflows could not be loaded.</p>
        <Button onClick={() => void Promise.all([useCases.refetch(), me.refetch()])}>Try again</Button>
      </>
    )
  }
  if (!useCases.data || !me.data) {
    return (
      <p className="muted" role="status">
        Loading the workflows
      </p>
    )
  }
  return <Loaded handedOver={handedOver} now={now} me={me.data} useCases={useCases.data} />
}
