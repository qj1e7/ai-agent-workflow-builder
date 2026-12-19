import type { RunView } from '../../api/types'
import { starterName } from '../../api/labels'
import { runPill } from '../run/words'
import { runWhen } from '../workflows/times'
import { stageOfRun } from '../workflows/workflow'

/** How many runs Activity draws before Show more. */
export const ACTIVITY_PAGE = 50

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
