import { useMemo, useState } from 'react'
import { useSearchParams } from 'react-router'
import { useDisplayName } from '../../api/people'
import { fetchRunsPage, useNewestRuns } from '../../api/queries'
import { useApiClient, useErrorWords } from '../../api/context'
import type { RunView } from '../../api/types'
import { PageHead } from '../../shell/PageHead'
import { Button } from '../../ui/Button'
import { fromPage } from '../../ui/fromList'
import { IconAlert, IconCheckCircle, IconChevronRight, IconClock, IconPlay, IconShield } from '../../ui/icons'
import { Link } from '../../ui/Link'
import { Pill } from '../../ui/Pill'
import styles from '../../shell/PageList.module.css'
import type { StageTone } from '../run/words'
import { ACTIVITY_PAGE, ALL_STATES, activityPoll, activityRows, filtered, filtersOf, olderJoined, loadedWords, startedWords, type ActivityRow } from './activity'

const OPENED_FROM_ACTIVITY = fromPage('activity')

function StateTile({ tone }: { tone: StageTone }) {
  const Icon = tone === 'wait' ? IconShield : tone === 'bad' ? IconAlert : tone === 'ok' ? IconCheckCircle : tone === 'new' ? IconPlay : IconClock
  return (
    <span className={styles['tile']} data-tone={tone} aria-hidden="true">
      <Icon size={18} />
    </span>
  )
}

function Row({ row, now, nameOf }: { row: ActivityRow; now: Date; nameOf: (id: string) => string }) {
  return (
    <li data-run-id={row.runId} data-state={row.state}>
      <Link to={`/runs/${row.runId}`} state={OPENED_FROM_ACTIVITY} className={styles['row']}>
        <StateTile tone={row.pill.tone} />
        <span className={styles['main']}>
          <b>{row.workflow}</b>
          <span className={styles['sub']}>{row.reason ? `${startedWords(row, now, nameOf)} · ${row.reason}` : startedWords(row, now, nameOf)}</span>
        </span>
        <Pill tone={row.pill.tone}>{row.pill.label}</Pill>
        <IconChevronRight size={16} aria-hidden="true" />
      </Link>
    </li>
  )
}

/** Activity (ADR 0081): the runs of every workflow, newest first, with a filter by the states some run is in. */
export function ActivityPage({ heading, lead, now }: { heading: string; lead: string; now: Date }) {
  // The newest page is read again while the page is open. Show more reads each older page from the platform once.
  const runs = useNewestRuns(ACTIVITY_PAGE, activityPoll)
  const client = useApiClient()
  const nameOf = useDisplayName()
  const words = useErrorWords()
  const [params, setParams] = useSearchParams()
  const [older, setOlder] = useState<{ runs: readonly RunView[]; next: string | null } | null>(null)
  const [more, setMore] = useState<{ loading: boolean; error: unknown }>({ loading: false, error: null })
  const rows = useMemo(() => activityRows(olderJoined(runs.data?.runs ?? [], older?.runs ?? [])), [runs.data, older])
  const filters = useMemo(() => filtersOf(rows), [rows])
  const state = params.get('state')
  const kept = filtered(rows, state)
  const chosen = kept === rows ? ALL_STATES : (state ?? ALL_STATES)
  const nextPage = older === null ? (runs.data?.next ?? null) : older.next

  function showMore() {
    if (nextPage === null || more.loading) return
    setMore({ loading: true, error: null })
    fetchRunsPage(client, ACTIVITY_PAGE, nextPage).then(
      (page) => {
        setOlder((had) => ({ runs: [...(had?.runs ?? []), ...page.runs], next: page.next }))
        setMore({ loading: false, error: null })
      },
      (error: unknown) => setMore({ loading: false, error }),
    )
  }

  function choose(next: string) {
    setParams(next === ALL_STATES ? {} : { state: next }, { replace: true })
  }

  let body
  if (runs.isPending) {
    body = (
      <p className="muted" role="status">
        Loading the runs
      </p>
    )
  } else if (runs.isError) {
    body = (
      <div className={styles['empty']} role="alert">
        <p>Could not load the runs. {words(runs.error)}</p>
        <Button onClick={() => void runs.refetch()}>Try again</Button>
      </div>
    )
  } else if (rows.length === 0) {
    body = <p className={styles['empty']}>No runs yet. A run shows here once a workflow has run.</p>
  } else {
    body = (
      <>
        <div className={styles['seg']} role="group" aria-label={nextPage === null ? 'Filter by state' : `Filter the newest ${String(rows.length)} runs by state`}>
          {[{ state: ALL_STATES, label: 'All' }, ...filters].map((filter) => (
            <button key={filter.state} type="button" aria-pressed={chosen === filter.state} onClick={() => choose(filter.state)}>
              {filter.label}
            </button>
          ))}
        </div>
        <ul className={styles['list']} aria-label="Runs">
          {kept.map((row) => (
            <Row key={row.runId} row={row} now={now} nameOf={nameOf} />
          ))}
        </ul>
        {nextPage !== null ? (
          <div className={styles['more']}>
            <p className="muted" role="status">
              {more.error === null ? loadedWords(kept.length, rows.length, chosen === ALL_STATES ? null : (filters.find((f) => f.state === chosen)?.label ?? null)) : `Could not load more runs. ${words(more.error)}`}
            </p>
            <Button loading={more.loading} onClick={showMore}>
              {more.error === null ? 'Show more' : 'Try again'}
            </Button>
          </div>
        ) : null}
      </>
    )
  }

  return (
    <>
      <PageHead heading={heading} lead={lead} />
      {body}
    </>
  )
}
