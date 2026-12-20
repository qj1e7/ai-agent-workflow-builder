import { useId, useMemo } from 'react'
import { useErrorWords } from '../../api/context'
import { useDraftedList } from '../../api/draftedQueries'
import { useHome, useNeedsPages, useWaitingPages } from '../../api/homeQueries'
import { useMe } from '../../api/queries'
import { PageHead } from '../../shell/PageHead'
import { Button } from '../../ui/Button'
import { fromPage } from '../../ui/fromList'
import { IconCheckCircle, IconChevronRight, IconSend, IconShield } from '../../ui/icons'
import { Link } from '../../ui/Link'
import { Pill } from '../../ui/Pill'
import { ShowMore } from '../../ui/ShowMore'
import { WAITING } from '../run/approvalWords'
import { approvalNeedsOf, drawnKeys } from '../home/home'
import { NeedRows } from '../home/NeedsSection'
import { viewerOf } from '../workflows/workflow'
import { askedSection, DRAFTS_NOT_READ } from './approvals'
import styles from '../../shell/PageList.module.css'

const OPENED_FROM_APPROVALS = fromPage('approvals')

export const WAITING_FOR_YOU = 'Waiting for you'
export const YOU_ASKED = 'You asked'
export const NOTHING_WAITING = 'Nothing is waiting for your decision.'
export const APPROVALS_NOT_READ = 'Could not load your approvals.'
export const NOTHING_ASKED = 'Nothing you asked is waiting for another Approver.'

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  const headingId = useId()
  return (
    <section className={styles['section']} aria-labelledby={headingId}>
      <h2 id={headingId}>{title}</h2>
      {children}
    </section>
  )
}

/** Approvals (ADR 0081): what waits for the person's decision, from Needs you's own rows, and what they asked and still waits. */
export function ApprovalsPage({ heading, lead, now }: { heading: string; lead: string; now: Date }) {
  const home = useHome()
  const meRead = useMe()
  const me = meRead.data
  const words = useErrorWords()
  const { home: paged, ...needsPager } = useNeedsPages(home.data)
  const waiting = useWaitingPages(home.data)
  const viewer = me ? viewerOf(me) : null
  // An Approver's list holds the drafts waiting for their approval, so it is asked for too.
  const draftsAsked = viewer !== null && (viewer.operator || viewer.approver)
  const drafted = useDraftedList({ enabled: draftsAsked })
  const needs = useMemo(() => (paged ? approvalNeedsOf(paged) : null), [paged])
  // Until the person is read it isn't known whether they have drafts, so You asked waits for that too.
  const draftsRead = draftsAsked || meRead.isPending
  const asked = useMemo(
    () => askedSection(waiting.items, { asked: draftsRead, data: drafted.data, failed: drafted.isError }, now),
    [waiting.items, draftsRead, drafted.data, drafted.isError, now],
  )
  const { total: waitingTotal, items: waitingItems, ...waitingPager } = waiting

  let body
  if (home.isPending) {
    body = (
      <p className="muted" role="status">
        Loading
      </p>
    )
  } else if (home.isError || needs === null) {
    body = (
      <p className={styles['empty']} role="alert">
        {APPROVALS_NOT_READ} {words(home.error)} <Button onClick={() => void home.refetch()}>Try again</Button>
      </p>
    )
  } else {
    body = (
      <>
        <Section title={WAITING_FOR_YOU}>
          {needs.shown.length === 0 ? (
            <div className={styles['list']}>
              <p className={styles['quiet']}>
                <IconCheckCircle size={16} aria-hidden="true" />
                {NOTHING_WAITING}
              </p>
            </div>
          ) : (
            <NeedRows
              needs={needs.shown}
              now={now}
              plain
              label={WAITING_FOR_YOU}
              state={OPENED_FROM_APPROVALS}
              more={<ShowMore shown={needs.shown.length} total={needs.total} pager={needsPager} keys={drawnKeys(needs.shown)} rowAttr="data-home-item" />}
            />
          )}
        </Section>
        <Section title={YOU_ASKED}>
          {asked.rows.length > 0 ? (
            <>
              <ul className={styles['list']} aria-label={YOU_ASKED}>
                {asked.rows.map((row) => (
                  <li key={row.key} data-asked={row.key}>
                    <Link to={row.to} state={OPENED_FROM_APPROVALS} className={styles['row']}>
                      <span className={styles['tile']} data-tone="wait" aria-hidden="true">
                        {row.key.startsWith('draft:') ? <IconSend size={18} /> : <IconShield size={18} />}
                      </span>
                      <span className={styles['main']}>
                        <b>{row.name}</b>
                        <span className={styles['sub']}>{row.sub}</span>
                      </span>
                      <Pill tone={WAITING.tone}>{WAITING.label}</Pill>
                      <IconChevronRight size={16} aria-hidden="true" />
                    </Link>
                  </li>
                ))}
              </ul>
              <ShowMore shown={waitingItems.length} total={waitingTotal} pager={waitingPager} keys={waitingItems.map((item) => `run:${item.run_id}`)} rowAttr="data-asked" />
            </>
          ) : null}
          {asked.reading ? (
            <p className="muted" role="status">
              Loading
            </p>
          ) : asked.failed ? (
            <p className={styles['empty']} role="alert">
              {DRAFTS_NOT_READ} {words(drafted.error)} <Button onClick={() => void drafted.refetch()}>Try again</Button>
            </p>
          ) : asked.rows.length === 0 ? (
            <div className={styles['list']}>
              <p className={styles['quiet']}>
                <IconCheckCircle size={16} aria-hidden="true" />
                {NOTHING_ASKED}
              </p>
            </div>
          ) : null}
        </Section>
      </>
    )
  }

  return (
    <>
      <PageHead heading={heading} lead={lead} narrow />
      {body}
    </>
  )
}
