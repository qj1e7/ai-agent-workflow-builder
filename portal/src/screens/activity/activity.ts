import type { RunState, RunView } from '../../api/types'
import { starterName } from '../../api/labels'
import { POLL_MS } from '../../api/queries'
import { runPill } from '../run/words'
import { runWhen } from '../workflows/times'
import { stageOfRun } from '../workflows/workflow'

/** How many runs Activity draws before Show more. */
export const ACTIVITY_PAGE = 50

/** How often Activity reads the runs again while none is moving. A run waiting for an Approver waits on a person, so it doesn't count as moving. */
export const RESTING_MS = 15_000

const MOVING: ReadonlySet<RunState> = new Set<RunState>(['pending', 'working', 'proposed', 'acting'])

/** Every POLL_MS while some run is still moving, so its steps show as they happen, and every RESTING_MS once none is, so an open Activity page doesn't read the whole history every few seconds. */
export function activityPoll(runs: readonly RunView[] | undefined): number {
  if (runs === undefined) return POLL_MS
  return runs.some((run) => MOVING.has(run.state)) ? POLL_MS : RESTING_MS
}

/** The newest page, which the poll keeps fresh, then the older pages Show more read, each run once. A run in both keeps the newest page's copy. */
export function olderJoined(newest: readonly RunView[], older: readonly RunView[]): readonly RunView[] {
  const seen = new Set(newest.map((run) => run.run_id))
  return [...newest, ...older.filter((run) => !seen.has(run.run_id))]
}

/** While older runs aren't loaded, what the list covers: the newest runs, and with a filter how many of them are in its state. */
export function loadedWords(shown: number, loaded: number, filter: string | null): string {
  if (filter === null) return `Showing the newest ${String(loaded)} runs.`
  return `${String(shown)} of the newest ${String(loaded)} runs ${shown === 1 ? 'is' : 'are'} ${filter.toLowerCase()}. Show more to look further back.`
}

export const ALL_STATES = 'all'

export interface ActivityRow {
  readonly runId: string
  readonly workflow: string
  readonly pill: ReturnType<typeof runPill>
  /** The pill's word as an address part: `waiting-for-approval`. */
  readonly state: string
  readonly startedAt: string
  readonly startedBy: string
  readonly trigger: RunView['trigger']
  /** Why a stopped run stopped, in the platform's words. Null for any other run. */
  readonly reason: string | null
}

const slug = (label: string): string => label.toLowerCase().replaceAll(/[^a-z0-9]+/g, '-')

/** Every run as a row, newest first, with the state word the Portal says everywhere else. */
export function activityRows(runs: readonly RunView[]): readonly ActivityRow[] {
  return [...runs]
    .sort((a, b) => b.started_at.localeCompare(a.started_at) || a.run_id.localeCompare(b.run_id))
    .map((run) => {
      const pill = runPill(stageOfRun(run))
      return {
        runId: run.run_id,
        workflow: run.use_case_name,
        pill,
        state: slug(pill.label),
        startedAt: run.started_at,
        startedBy: run.started_by,
        trigger: run.trigger,
        reason: run.state === 'failed' && run.what_happened.trim() !== '' ? run.what_happened : null,
      }
    })
}

export interface StateFilter {
  readonly state: string
  readonly label: string
}

/** One filter for each state some run is in, in the order a run first meets it, newest first. */
export function filtersOf(rows: readonly ActivityRow[]): readonly StateFilter[] {
  const seen = new Map<string, string>()
  for (const row of rows) if (!seen.has(row.state)) seen.set(row.state, row.pill.label)
  return [...seen].map(([state, label]) => ({ state, label }))
}

/** The rows a filter keeps. A state no run is in leaves every row, so an old link never shows an empty page. */
export function filtered(rows: readonly ActivityRow[], state: string | null): readonly ActivityRow[] {
  if (state === null || !rows.some((row) => row.state === state)) return rows
  return rows.filter((row) => row.state === state)
}

export const startedWords = (row: ActivityRow, now: Date, nameOf: (id: string) => string): string =>
  `Started ${runWhen(row.startedAt, now)} by ${starterName(nameOf(row.startedBy), row.trigger)}`
