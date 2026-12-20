import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router'
import { ApiError } from '../../api/client'
import { useErrorWords } from '../../api/context'
import { useLatch } from '../../api/latch'
import { useMarkDone, useMe, useMockJiraTickets } from '../../api/queries'
import type { MockJiraTicket } from '../../api/types'
import { Button } from '../../ui/Button'
import { Empty } from '../../ui/Empty'
import { IconChevronRight } from '../../ui/icons'
import { Pill } from '../../ui/Pill'
import { Tile } from '../../ui/Tile'
import { ToolMark } from '../settings/marks'
import { useFocusWhenReady } from '../../ui/focus'
import { createdOn, createdWords, detailsId, EMPTY_WORDS, LOAD_WORDS, groupTickets, missingWords, PRACTICE_OFF_WORDS, pressMarkDone, showMarkDone } from './tickets'
import styles from './Jira.module.css'

const STATUS_ID = 'jira-status'

interface RowProps {
  readonly ticket: MockJiraTicket
  readonly open: boolean
  readonly operator: boolean
  readonly marking: boolean
  readonly onToggle: () => void
  readonly onMarkDone: () => void
}

function TicketRow({ ticket, open, operator, marking, onToggle, onMarkDone }: RowProps) {
  const done = ticket.status === 'Done'
  const bodyId = `ticket-body-${ticket.key}`
  return (
    <li className={styles['row']} data-ticket={ticket.key} data-open={open || undefined}>
      <div className={styles['head']}>
        <Tile tone="jira">
          <ToolMark kind="jira" />
        </Tile>
        <span className={styles['copy']}>
          <span className={styles['line']}>
            <span className={styles['key']}>{ticket.key}</span>
            <h3 className={styles['title']} data-done={done || undefined}>
              {/* The button's ::after covers the row, so a click anywhere opens the details. The link and Mark done sit above it. */}
              <button type="button" id={detailsId(ticket.key)} className={styles['toggle']} aria-expanded={open} aria-controls={open ? bodyId : undefined} onClick={onToggle}>
                {ticket.title}
              </button>
            </h3>
          </span>
          <span className={styles['date']}>{createdOn(ticket.created_at)}</span>
        </span>
        {ticket.run_id ? (
          <Link className={styles['run']} to={`/runs/${ticket.run_id}`}>
            from a run
            <span className="visually-hidden"> that created {ticket.key}</span>
          </Link>
        ) : null}
        {showMarkDone(ticket, operator) ? (
          <span className={styles['mark']}>
            <Button loading={marking} onClick={onMarkDone}>
              Mark done<span className="visually-hidden"> {ticket.key}</span>
            </Button>
          </span>
        ) : null}
        <Pill tone={done ? 'ok' : 'off'} className={styles['state']}>
          {ticket.status}
        </Pill>
        <span className={styles['arrow']} aria-hidden="true">
          <IconChevronRight size={16} />
        </span>
      </div>
      {open ? (
        <div className={styles['body']} id={bodyId}>
          {ticket.body ? <p>{ticket.body}</p> : null}
          <p className={styles['made']}>{createdWords(ticket.created_at)}</p>
        </div>
      ) : null}
    </li>
  )
}

interface LoadedProps {
  readonly tickets: readonly MockJiraTicket[]
  readonly operator: boolean
  readonly openKey: string | undefined
}

function Loaded({ tickets, operator, openKey }: LoadedProps) {
  const [opened, setOpened] = useState<ReadonlySet<string>>(() => new Set(openKey ? [openKey] : []))
  const [said, setSaid] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  const [marking, setMarking] = useState<string | null>(null)
  const [marked, setMarked] = useState<string | null>(null)
  const mark = useMarkDone()
  const latch = useLatch()
  const words = useErrorWords()
  const groups = groupTickets(tickets)
  const missing = openKey !== undefined && !tickets.some((ticket) => ticket.key === openKey)

  // After Mark done the button is gone, so focus moves to the same ticket's title once it reads Done.
  const focusAfter = useFocusWhenReady(marked !== null && tickets.some((ticket) => ticket.key === marked && ticket.status === 'Done'), () =>
    document.getElementById(detailsId(marked ?? '')),
  )

  useEffect(() => {
    if (openKey) document.querySelector(`[data-ticket="${CSS.escape(openKey)}"]`)?.scrollIntoView({ block: 'nearest' })
  }, [openKey])

  function press(key: string) {
    pressMarkDone(
      latch,
      (ticketKey, outcome) => mark.mutate(ticketKey, outcome),
      key,
      {
        start: () => {
          setProblem(null)
          setSaid('')
          setMarking(key)
        },
        armFocus: () => {
          setMarked(key)
          focusAfter()
        },
        done: setSaid,
        fail: setProblem,
        settled: () => setMarking(null),
      },
      words,
    )
  }

  return (
    <>
      <p className={styles['status']} id={STATUS_ID} role="status">
        {said || (missing && openKey ? missingWords(openKey) : '')}
      </p>
      {problem ? (
        <p className={styles['error']} role="alert">
          {problem}
        </p>
      ) : null}
      {groups.length === 0 ? (
        <Empty>
          <b>No tickets</b>
          <span>{EMPTY_WORDS}</span>
        </Empty>
      ) : (
        groups.map((group) => (
          <section key={group.status} className={styles['group']} aria-labelledby={`jira-group-${group.status.replace(/\W+/g, '-')}`}>
            <div className={styles['groupHead']}>
              <h2 id={`jira-group-${group.status.replace(/\W+/g, '-')}`}>
                {group.name} <span>{group.tickets.length}</span>
              </h2>
            </div>
            <ul className={styles['list']}>
              {group.tickets.map((ticket) => (
                <TicketRow
                  key={ticket.key}
                  ticket={ticket}
                  open={opened.has(ticket.key)}
                  operator={operator}
                  marking={marking === ticket.key}
                  onToggle={() =>
                    setOpened((before) => {
                      const next = new Set(before)
                      if (!next.delete(ticket.key)) next.add(ticket.key)
                      return next
                    })
                  }
                  onMarkDone={() => press(ticket.key)}
                />
              ))}
            </ul>
          </section>
        ))
      )}
    </>
  )
}

/** The practice Jira's tickets. /jira/:key opens that ticket. */
export function JiraRoute() {
  const { key } = useParams()
  const me = useMe()
  const off = me.data?.practice_jira === false
  const tickets = useMockJiraTickets({ poll: 10_000, enabled: !off })
  // An old link, or a bookmark, after the platform moved to a real Jira: Try again can't bring the practice Jira back.
  if (off || (tickets.error instanceof ApiError && tickets.error.status === 404)) {
    return (
      <>
        <p>{PRACTICE_OFF_WORDS}</p>
        <Link to="/workflows">Go to Workflows</Link>
      </>
    )
  }
  if ((tickets.isError && !tickets.data) || me.isError) {
    return (
      <>
        <p className={styles['error']}>{LOAD_WORDS}</p>
        <Button onClick={() => void Promise.all([tickets.refetch(), me.refetch()])}>Try again</Button>
      </>
    )
  }
  if (!tickets.data || !me.data) {
    return (
      <>
        <p className="muted" role="status">
          Loading the tickets
        </p>
      </>
    )
  }
  return (
    <>
      <Loaded tickets={tickets.data} operator={me.data.roles.includes('operator')} openKey={key} />
    </>
  )
}
