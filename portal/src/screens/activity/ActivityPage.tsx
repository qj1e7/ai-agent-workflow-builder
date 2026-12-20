import { useMemo, useState } from 'react'
import { useSearchParams } from 'react-router'
import { useDisplayName } from '../../api/people'
import { useRuns } from '../../api/queries'
import { useErrorWords } from '../../api/context'
import { PageHead } from '../../shell/PageHead'
import { Button } from '../../ui/Button'
import { fromPage } from '../../ui/fromList'
import { IconAlert, IconCheckCircle, IconChevronRight, IconClock, IconPlay, IconShield } from '../../ui/icons'
import { Link } from '../../ui/Link'
import { Pill } from '../../ui/Pill'
import styles from '../../shell/PageList.module.css'
import type { StageTone } from '../run/words'
import { ACTIVITY_PAGE, ALL_STATES, activityPoll, activityRows, filtered, filtersOf, startedWords, type ActivityRow } from './activity'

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
  const runs = useRuns({ poll: activityPoll })
  const nameOf = useDisplayName()
  const words = useErrorWords()
  const [params, setParams] = useSearchParams()
  const [shownCount, setShownCount] = useState(ACTIVITY_PAGE)
  const rows = useMemo(() => activityRows(runs.data ?? []), [runs.data])
  const filters = useMemo(() => filtersOf(rows), [rows])
  const state = params.get('state')
  const kept = filtered(rows, state)
  const chosen = kept === rows ? ALL_STATES : (state ?? ALL_STATES)
  const shown = kept.slice(0, shownCount)

  function choose(next: string) {
    setShownCount(ACTIVITY_PAGE)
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
        <div className={styles['seg']} role="group" aria-label="Filter by state">
          {[{ state: ALL_STATES, label: 'All' }, ...filters].map((filter) => (
            <button key={filter.state} type="button" aria-pressed={chosen === filter.state} onClick={() => choose(filter.state)}>
              {filter.label}
            </button>
          ))}
        </div>
        <ul className={styles['list']} aria-label="Runs">
          {shown.map((row) => (
            <Row key={row.runId} row={row} now={now} nameOf={nameOf} />
          ))}
        </ul>
        {shown.length < kept.length ? (
          <div className={styles['more']}>
            <p className="muted" role="status">{`Showing ${String(shown.length)} of ${String(kept.length)}.`}</p>
            <Button onClick={() => setShownCount((count) => count + ACTIVITY_PAGE)}>Show more</Button>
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
