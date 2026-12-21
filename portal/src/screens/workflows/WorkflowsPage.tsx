import { useEffect, useId, useRef, useState, type CSSProperties } from 'react'
import { NavigationType, useLocation, useNavigate, useNavigationType, useSearchParams } from 'react-router'
import { Link } from '../../ui/Link'
import { useErrorWords } from '../../api/context'
import { useLatch } from '../../api/latch'
import { isOperator } from '../../api/me'
import { useDraftedList } from '../../api/draftedQueries'
import { useDisplayName } from '../../api/people'
import { useMe, useUseCases } from '../../api/queries'
import type { DraftedItemView, Me, UseCaseView } from '../../api/types'
import { useMoveWorkflow, useRereadWorkflow } from '../../api/workflowQueries'
import { scheduleShort } from '../run/words'
import { OperatorsNote } from '../../shell/OperatorsNote'
import { PageHead, PageNote } from '../../shell/PageHead'
import { Button, ButtonLink } from '../../ui/Button'
import { tourMark } from '../../tour/mark'
import { useFocusWhenReady } from '../../ui/focus'
import { FROM_LIST } from '../../ui/fromList'
import { Empty } from '../../ui/Empty'
import { Segmented } from '../../ui/Segmented'
import { IconX } from '../../ui/icons'
import { ButtonPlus, ProtoRight } from '../../ui/protoIcons'
import { OpenLink } from '../../ui/OpenItem'
import { Toast, UNDO_ID, type ToastMessage } from '../../ui/Toast'
import { draftedPill, draftedRowPath, draftedRowWords, type PillWords } from '../drafted/drafted'
import { useArrivalScroll } from './arrival'
import { StatusPills } from './Status'
import { ToolTile, toolOf } from './ToolTile'
import { STATE_LABEL } from './stateWords'
import { RequestView } from './RequestView'
import { useNewWorkflow } from '../home/ChatProvider'
import { REQUEST_PARAM } from './requests'
import { FollowingSection, TeamRequestsSection } from './Sections'
import { changeProblem, changeWords, FILTER_PARAM, FILTERS, filterFrom, isOff, lastRunParts, meansOutOfDate, missedRunsShort, NO_RUNS, pressChange, QUERY_PARAM, REFRESH_MS, rowsOf, viewerOf, workflowPath, type Filter, type Row } from './workflow'
import styles from './Workflows.module.css'
import pageList from '../../shell/PageList.module.css'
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
export const listClass = (_rows: readonly Row[], extra = ''): string => [pageList['list'], extra].filter(Boolean).join(' ')

/** A fact's name. It is read aloud on every screen, and drawn only where the row has room for it. */
const Label = ({ children }: { children: string }) => (
  <span className={styles['cellLabel']}>{children}</span>
)

/** A fact the row has none of, said in quiet words as the prototype does ("No runs yet"). */
const Dash = ({ words }: { words: string }) => <span className={styles['dash']}>{words}</span>

/** Said under Runs on a row the platform turned off, since its Paused pill no longer says it (ADR 0066, point 3). */
const TURNED_OFF_NOTE = 'Turned off by the platform'

const NOT_SCHEDULED = 'Not scheduled'

/**
 * One workflow, as the prototype's list draws it: a tool tile, its name with its schedule under it, its last run, its state and a chevron. The whole
 * row is one link of 44 px or more. In the chat the same workflow is a row of its own, which opens it in the side panel.
 */
export function WorkflowRow({ row, index, arrive, now, nameOf }: RowProps) {
  const { useCase } = row
  const path = workflowPath(useCase)
  const item = { kind: 'workflow', id: useCase.use_case_id } as const
  const ids = useId()
  const link = { 'aria-labelledby': `${ids}-name`, 'aria-describedby': `${ids}-pill ${ids}-when ${ids}-last` }
  const last = lastRunParts(useCase, now, nameOf)
  const missed = missedRunsShort(useCase)
  const notes = [useCase.move_refused ? 'Not running' : null, useCase.state === 'changed_outside' ? TURNED_OFF_NOTE : null].filter(Boolean)
  return (
    <li
      className={arrive ? styles['arrive'] : undefined}
      style={{ '--i': index } as CSSProperties}
      data-workflow-id={useCase.use_case_id}
      {...tourMark('workflow-row')}
      data-paused={isOff(useCase.state) || undefined}
    >
      <OpenLink item={item} id={rowLinkId(useCase.use_case_id)} to={path} state={FROM_LIST} className={pageList['row']} {...link}>
        <ToolTile tool={toolOf(useCase)} />
        <span className={pageList['main']}>
          <b id={`${ids}-name`}>{useCase.name}</b>
          <span id={`${ids}-when`} className={pageList['sub']}>
            <Label>Runs</Label>
            {useCase.schedule ? scheduleShort(useCase.schedule) : NOT_SCHEDULED}
          </span>
          {notes.map((note) => (
            <span key={note} className={pageList['sub']}>
              {note}
            </span>
          ))}
        </span>
        <span id={`${ids}-last`} className={styles['cLast']} data-tone={last?.stopped ? 'bad' : undefined}>
          <Label>Last run</Label>
          {last ? (
            <span className={styles['lastRun']}>
              {last.stopped ? <IconX size={12} /> : null}
              {last.line}
            </span>
          ) : (
            <Dash words={NO_RUNS} />
          )}
          {missed ? <span>{missed}</span> : null}
        </span>
        <span id={`${ids}-pill`} className={styles['cState']}>
          <StatusPills useCase={useCase} />
        </span>
        <ProtoRight size={17} />
      </OpenLink>
    </li>
  )
}

function FindBar({ query, filter, onQuery, onFilter }: { query: string; filter: Filter; onQuery: (query: string) => void; onFilter: (filter: Filter) => void }) {
  return (
    <div className={styles['findbar']} id="findbar-workflows">
      <label className="visually-hidden" htmlFor="find-workflows">
        Find a workflow
      </label>
      <input type="search" id="find-workflows" className={styles['find']} placeholder="Find a workflow" value={query} onChange={(event) => onQuery(event.target.value)} />
      <Segmented label="Show" options={FILTERS.map(([value, label]) => ({ value, label }))} value={filter} onChange={onFilter} />
    </div>
  )
}

function NothingYet({ operator }: { operator: boolean }) {
  return (
    <Empty>
      <b>Nothing here yet</b>
      {operator ? 'Watch software on the Watchlist, or ask the Planner in the chat. Its checks show up here.' : 'Operators set up workflows, and you approve their changes.'}
    </Empty>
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

interface DraftRowProps {
  readonly to: string
  readonly words: { readonly name: string; readonly sub: string }
  readonly index: number
  readonly arrive: boolean
  /** The data attribute that names the drafted workflow. */
  readonly mark: { readonly 'data-drafted': string }
  readonly pill: PillWords
}

/**
 * A drafted workflow not set up yet, under All workflows like any workflow, with its card's own pill. Its one link opens its card in
 * the chat. A Planner card that is not set up is never a row here: it stays in the Home chat (I5).
 */
function DraftRow({ to, words, index, arrive, mark, pill }: DraftRowProps) {
  const ids = useId()
  return (
    <li className={arrive ? styles['arrive'] : undefined} style={{ '--i': index } as CSSProperties} {...mark}>
      <Link to={to} className={pageList['row']} aria-labelledby={`${ids}-name`} aria-describedby={`${ids}-pill ${ids}-sub`}>
        <ToolTile tool={null} />
        <span className={pageList['main']}>
          <b id={`${ids}-name`}>{words.name}</b>
          <span id={`${ids}-sub`} className={pageList['sub']}>
            {words.sub}
          </span>
        </span>
        <span className={styles['cLast']} aria-hidden="true" />
        <span id={`${ids}-pill`} className={`${styles['pills']} ${styles['cState']}`}>
          <Pill tone={pill.tone}>{pill.label}</Pill>
        </span>
        <ProtoRight size={17} />
      </Link>
    </li>
  )
}

/** Whether a search or a filter keeps a drafted workflow: by its name, and by its pill's one word, which is the filter's own. */
const draftShown = (name: string, pill: string | undefined, filter: Filter, query: string): boolean =>
  (filter === 'all' || pill === STATE_LABEL[filter]) && name.toLowerCase().includes(query.trim().toLowerCase())

interface LoadedProps {
  readonly handedOver: Deleted | null
  readonly now: Date
  readonly me: Me
  readonly useCases: readonly UseCaseView[]
  /** The last read failed, so the list is the one read before. */
  readonly stale?: boolean
  readonly onRetry?: () => void
}

/** Said over the list when part of it couldn't be read, so a missing row never looks like no row (desktop review F15). */
export const LIST_STALE = 'Couldn’t refresh the workflows. This is the list as it was last read.'
export const DRAFTS_UNREAD = 'Couldn’t load the drafted workflows, so they aren’t listed here.'

/** The row the person last opened from the list, so Back puts focus on it again (desktop review F24). */
let openedRow: { entry: string; id: string } | null = null

function Loaded({ handedOver, now, me, useCases, stale = false, onRetry }: LoadedProps) {
  const back = useNavigationType() === NavigationType.Pop
  const [note, setNote] = useState<Note | null>(() => (handedOver ? { kind: 'deleted', id: 0, row: handedOver } : null))
  const [problem, setProblem] = useState<string | null>(null)
  // Search and filter live in the address, so Back from a workflow finds the list as it was left (desktop review F24).
  const [params, setParams] = useSearchParams()
  const query = params.get(QUERY_PARAM) ?? ''
  const filter = filterFrom(params.get(FILTER_PARAM))
  const findBy = (next: { readonly query?: string; readonly filter?: Filter }) =>
    setParams(
      (before) => {
        const after = new URLSearchParams(before)
        const q = next.query ?? query
        const show = next.filter ?? filter
        if (q === '') after.delete(QUERY_PARAM)
        else after.set(QUERY_PARAM, q)
        if (show === 'all') after.delete(FILTER_PARAM)
        else after.set(FILTER_PARAM, show)
        return after
      },
      { replace: true },
    )
  const setQuery = (next: string) => findBy({ query: next })
  const setFilter = (next: Filter) => findBy({ filter: next })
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

  // An Approver's list holds the drafts waiting for their approval, so it is asked for too.
  const drafting = viewer.operator || viewer.approver
  const draftedList = useDraftedList({ enabled: drafting, poll: REFRESH_MS })
  const unsent = draftedList.data
  const drafted: readonly DraftedItemView[] = drafting ? (unsent ?? []) : []
  const draftsUnread = drafting && unsent === undefined && draftedList.isError

  // The row a click opens is remembered, and Back from a workflow puts focus on it again once the list draws it.
  const entry = useLocation().key
  const list = useRef<HTMLUListElement>(null)
  useEffect(() => {
    const element = list.current
    if (!element) return
    const remember = (event: MouseEvent) => {
      const row = event.target instanceof Element ? event.target.closest('[data-workflow-id], [data-drafted]') : null
      const id = row?.getAttribute('data-workflow-id') ?? row?.getAttribute('data-drafted')
      openedRow = id ? { entry, id } : null
    }
    element.addEventListener('click', remember)
    return () => element.removeEventListener('click', remember)
  })
  useEffect(() => {
    if (!back || openedRow?.entry !== entry || handedOver) return
    const { id } = openedRow
    const link = document.getElementById(rowLinkId(id)) ?? document.querySelector<HTMLElement>(`[data-drafted="${CSS.escape(id)}"] a`)
    if (!link) return
    // Let the shell focus the new page heading first. Leave the person alone if they already moved elsewhere.
    const frame = requestAnimationFrame(() => {
      if (document.activeElement === document.body || document.activeElement?.matches('main h1')) link.focus({ preventScroll: true })
    })
    return () => cancelAnimationFrame(frame)
  }, [back, entry, handedOver])

  useEffect(() => {
    if (handedOver) document.getElementById(UNDO_ID)?.focus()
  }, [handedOver])

  const rows = rowsOf(useCases, viewer, filter, query)
  const draftedRows = drafted.map((item) => ({ item, words: draftedRowWords(item, now) })).filter(({ item, words }) => draftShown(words.name, draftedPill(item.state)?.label, filter, query))
  const listed = useCases.length + drafted.length
  const shown = rows.length + draftedRows.length
  const searchable = listed > 0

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
      {stale || draftsUnread ? (
        <div className={styles['unread']} role="alert">
          <p>{[stale ? LIST_STALE : null, draftsUnread ? DRAFTS_UNREAD : null].filter(Boolean).join(' ')}</p>
          <Button
            onClick={() => {
              if (stale) onRetry?.()
              if (draftsUnread) void draftedList.refetch()
            }}
          >
            Try again
          </Button>
        </div>
      ) : null}
      <section className={styles['block']} aria-label="All workflows" {...tourMark('workflows')}>
        {searchable ? <FindBar query={query} filter={filter} onQuery={setQuery} onFilter={setFilter} /> : null}
        {listed === 0 ? <NothingYet operator={viewer.operator} /> : null}
        {listed > 0 && shown === 0 && searching ? (
          <Empty>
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
          </Empty>
        ) : null}
        {shown > 0 ? (
          <div className={styles['table']}>
            <ul ref={list} className={listClass(rows)} aria-label="Workflows">
              {rows.map((row, index) => (
                <WorkflowRow key={row.useCase.use_case_id} row={row} index={index} arrive={!back} now={now} nameOf={nameOf} />
              ))}
              {draftedRows.map(({ item, words }, index) => (
                <DraftRow key={item.drafted_id} to={draftedRowPath(item)} words={words} index={rows.length + index} arrive={!back} mark={{ 'data-drafted': item.drafted_id }} pill={draftedPill(item.state)} />
              ))}
            </ul>
          </div>
        ) : null}
      </section>
      <FollowingSection now={now} meId={me.id} />
      <TeamRequestsSection now={now} meId={me.id} />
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

function NewWorkflow() {
  const me = useMe().data
  // A new workflow starts a new chat, so the box never stays on a drafted workflow they were changing (review F05).
  const startNew = useNewWorkflow()
  return me && isOperator(me) ? (
    <ButtonLink to="/" variant="primary" icon={ButtonPlus} onClick={startNew ?? undefined}>
      New workflow
    </ButtonLink>
  ) : null
}

export function WorkflowsPage({ heading, now }: { heading: string; now: Date }) {
  const handedOver = useDeletedHandedOverOnce()
  const requestId = useSearchParams()[0].get(REQUEST_PARAM)
  return (
    <>
      <PageHead heading={heading} lead="" movesFocus={handedOver !== null} action={requestId === null ? <NewWorkflow /> : null}>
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
  return <Loaded handedOver={handedOver} now={now} me={me.data} useCases={useCases.data} stale={useCases.isError} onRetry={() => void useCases.refetch()} />
}
