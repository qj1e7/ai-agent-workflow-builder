import { useEffect, useId, useRef, type ReactNode } from 'react'
import { Link } from 'react-router'
import { useFollowingPages, useHome } from '../../api/homeQueries'
import { useTeamRequests } from '../../api/requestQueries'
import { Button } from '../../ui/Button'
import { IconTrash } from '../../ui/icons'
import { ProtoBook, ProtoRight } from '../../ui/protoIcons'
import { Tile } from '../../ui/Tile'
import { ShowMore } from '../../ui/ShowMore'
import pageList from '../../shell/PageList.module.css'
import { followingWords, requestPath, teamRequestWords, waitingOnTheTeam } from './requests'
import styles from './Workflows.module.css'

function Section({ id, title, count, children }: { id: string; title: string; count?: number; children: ReactNode }) {
  const headingId = useId()
  return (
    <section className={pageList['section']} aria-labelledby={headingId} data-section={id}>
      <h2 id={headingId}>
        {title}
        {count === undefined ? null : <span className={styles['counter']}>{count}</span>}
      </h2>
      {children}
    </section>
  )
}

interface DiscardDialogProps {
  readonly name: string
  readonly busy: boolean
  readonly problem: string | null
  readonly onClose: () => void
  readonly onConfirm: () => void
}

export function DiscardDialog({ name, busy, problem, onClose, onConfirm }: DiscardDialogProps) {
  const dialog = useRef<HTMLDialogElement>(null)
  const cancel = useRef<HTMLButtonElement>(null)
  const titleId = useId()
  const textId = useId()
  useEffect(() => {
    const element = dialog.current
    if (element && !element.open) element.showModal()
    cancel.current?.focus()
  }, [])
  return (
    <dialog ref={dialog} className={styles['dialog']} role="alertdialog" aria-labelledby={titleId} aria-describedby={textId} onClose={onClose}>
      <h2 id={titleId}>Discard {name}?</h2>
      <p id={textId}>The draft and everything you wrote in it are removed. Nothing has run, and nothing changes in Jira or Teams. You can put it back right after.</p>
      {problem ? (
        <p className={styles['problem']} role="alert">
          {problem}
        </p>
      ) : null}
      <div className={styles['btns']}>
        <Button ref={cancel} onClick={() => dialog.current?.close()}>
          Keep the draft
        </Button>
        <Button variant="danger-outline" icon={IconTrash} loading={busy} onClick={onConfirm}>
          Yes, discard it
        </Button>
      </div>
    </dialog>
  )
}

/** The person's own requests to the team, the newest first, every one a page at a time. */
export function FollowingSection({ now, meId }: { now: Date; meId: string | undefined }) {
  const { items, total, ...pager } = useFollowingPages(useHome().data)
  if (items.length === 0) return null
  return (
    <Section id="following" title="Following up" count={total}>
      <ul className={pageList['list']}>
        {items.map((item) => {
          const words = followingWords(item, now, meId)
          return (
            <li key={item.request_id} data-request={item.request_id}>
              <Link to={requestPath(item.request_id)} className={pageList['row']}>
                <Tile>
                  <ProtoBook size={21} />
                </Tile>
                <span className={pageList['main']}>
                  <b>{words.name}</b>
                  <span className={pageList['sub']}>{words.sub}</span>
                </span>
                <ProtoRight size={17} />
              </Link>
            </li>
          )
        })}
      </ul>
      <ShowMore shown={items.length} total={total} pager={pager} keys={items.map((item) => item.request_id)} rowAttr="data-request" />
    </Section>
  )
}

/**
 * Requests other people asked that still wait on the team, so whoever answers can find one without its Teams card. The person's
 * own requests stay under Following up. An unread inbox must not look like an empty one.
 */
export function TeamRequestsSection({ now, meId }: { now: Date; meId: string | undefined }) {
  const list = useTeamRequests()
  const waiting = waitingOnTheTeam(list.data ?? [], meId)
  if (!list.isError && waiting.length === 0) return null
  return (
    <Section id="team-requests" title="Team requests" {...(list.isError ? {} : { count: waiting.length })}>
      {list.isError ? (
        <div className={styles['unread']} role="alert">
          <p>{waiting.length > 0 ? 'Couldn’t refresh team requests. The list below may be out of date.' : 'Couldn’t load team requests.'}</p>
          <Button loading={list.isFetching} onClick={() => void list.refetch()}>Try again</Button>
        </div>
      ) : null}
      {waiting.length > 0 ? (
        <ul className={pageList['list']}>
          {waiting.map((request) => {
            const words = teamRequestWords(request, now)
            return (
              <li key={request.request_id} data-request={request.request_id}>
                <Link to={requestPath(request.request_id)} className={pageList['row']}>
                  <Tile>
                    <ProtoBook size={21} />
                  </Tile>
                  <span className={pageList['main']}>
                    <b>{words.name}</b>
                    <span className={pageList['sub']}>{words.sub}</span>
                  </span>
                  <ProtoRight size={17} />
                </Link>
              </li>
            )
          })}
        </ul>
      ) : null}
    </Section>
  )
}
