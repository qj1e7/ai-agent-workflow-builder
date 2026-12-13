import { useEffect, useId, useState, type FormEvent } from 'react'
import { ApiError } from '../../api/client'
import { useErrorWords } from '../../api/context'
import { useDisconnectTeamsPost, useSaveTeamsPost, useTeamsPosts } from '../../api/teamsQueries'
import type { PostsKind, TeamsPostOut, TeamsPostsView } from '../../api/types'
import { Button } from '../../ui/Button'
import { ConfirmLine } from '../../ui/ConfirmLine'
import { AlertMark, SystemMark } from './marks'
import { FieldError } from './SettingsParts'
import {
  CANT_KEEP,
  DISCONNECT_THEN,
  emailsLine,
  KEEP_SAVED,
  needsPaste,
  NO_HOSTS,
  PASTE_IT,
  REQUESTS_EMPTY,
  rowLine,
  savedWords,
  TEAMS_POSTS,
  TEAMS_POSTS_LEAD,
  TEAMS_POSTS_OPERATORS,
  TEAMS_POSTS_READ_ONLY,
  TEAMS_POSTS_TITLE,
  TEST_AND_SAVE,
} from './teamsPostWords'
import styles from './Settings.module.css'
import own from './TeamsPosts.module.css'

/** The platform's own answers name what went wrong in our words, never an address. Anything else reads as any other failure. */
function refusedWords(error: unknown, fallback: (error: unknown) => string): string {
  return error instanceof ApiError && [403, 409, 422, 429, 503].includes(error.status) ? error.message : fallback(error)
}

interface FormProps {
  readonly row: TeamsPostOut
  readonly label: string
  readonly onDone: (said: string) => void
  readonly onCancel: () => void
}

/**
 * One row's form. The address is write-only: it starts empty and is never filled back, so a renewal pastes it again (ADR 0063,
 * section 4). What the person typed stays while a refusal says why. A save that would pause workflows, or leave approvals waiting in
 * the old channel, says so first and posts nothing until the person goes on.
 */
function TeamsPostForm({ row, label, onDone, onCancel }: FormProps) {
  const id = useId()
  const save = useSaveTeamsPost(row.kind)
  const words = useErrorWords()
  const [address, setAddress] = useState('')
  const [channel, setChannel] = useState(row.channel ?? '')
  const [emails, setEmails] = useState(row.email_to.join('\n'))
  const [asked, setAsked] = useState<string | null>(null)
  const [problem, setProblem] = useState<string | undefined>(undefined)
  const kept = row.state === 'connected' && !row.from_settings
  const send = (confirm: boolean) => {
    setProblem(undefined)
    save.mutate(
      {
        address: address.trim() ? address : null,
        channel: row.kind === 'requests' ? null : channel.trim() || null,
        email_to: row.kind === 'tell' ? emails.split('\n').map((line) => line.trim()).filter(Boolean) : null,
        confirm,
      },
      {
        onSuccess: (out) => {
          if (out.ask_first) {
            setAsked(out.said)
            return
          }
          setAsked(null)
          setAddress('')
          onDone(savedWords(out.said, out.paused))
        },
        onError: (error) => {
          setAsked(null)
          setProblem(refusedWords(error, words))
        },
      },
    )
  }
  const submit = (event: FormEvent) => {
    event.preventDefault()
    send(false)
  }
  return (
    <form className={own['form']} aria-label={label} onSubmit={submit}>
      <div className={styles['field']}>
        <label htmlFor={`teams-address-${row.kind}`}>Flow address</label>
        <input
          id={`teams-address-${row.kind}`}
          className={styles['input']}
          type="password"
          autoComplete="new-password"
          spellCheck={false}
          placeholder={kept ? KEEP_SAVED : undefined}
          aria-describedby={`${id}-hint`}
          value={address}
          onChange={(event) => setAddress(event.target.value)}
        />
        <span id={`${id}-hint`} className={styles['help']}>
          {row.kind === 'requests' && !kept ? `${PASTE_IT} ${REQUESTS_EMPTY}` : PASTE_IT}
        </span>
      </div>
      {row.kind === 'requests' ? null : (
        <div className={styles['field']}>
          <label htmlFor={`teams-channel-${row.kind}`}>Channel name</label>
          <input id={`teams-channel-${row.kind}`} className={styles['input']} type="text" autoComplete="off" maxLength={80} value={channel} onChange={(event) => setChannel(event.target.value)} />
        </div>
      )}
      {row.kind === 'tell' ? (
        <div className={styles['field']}>
          <label htmlFor="teams-emails">Emails, one a line</label>
          <textarea id="teams-emails" className={`${styles['input']} ${own['emails']}`} spellCheck={false} value={emails} onChange={(event) => setEmails(event.target.value)} />
        </div>
      ) : null}
      <FieldError id={`${id}-problem`} words={problem} />
      {asked ? (
        <ConfirmLine
          groupName={`Save ${label.toLowerCase()}?`}
          question={<b>{asked}</b>}
          keep={row.kind === 'tell' ? 'Keep the old flow' : 'Cancel'}
          yes={row.kind === 'tell' ? 'Save and pause them' : 'Save anyway'}
          busy={save.isPending}
          onKeep={() => setAsked(null)}
          onYes={() => send(true)}
        />
      ) : (
        <div className={styles['buttons']}>
          <Button small variant="primary" type="submit" loading={save.isPending}>
            {TEST_AND_SAVE}
          </Button>
          <Button small onClick={onCancel}>
            Cancel
          </Button>
        </div>
      )}
    </form>
  )
}

interface RowProps {
  readonly row: TeamsPostOut
  readonly label: string
  readonly view: TeamsPostsView
  readonly now: Date
  readonly open: boolean
  readonly said: string | null
  readonly onOpen: () => void
  readonly onClose: (said: string | null) => void
}

function TeamsPostRow({ row, label, view, now, open, said, onOpen, onClose }: RowProps) {
  const disconnect = useDisconnectTeamsPost(row.kind)
  const words = useErrorWords()
  const [asking, setAsking] = useState(false)
  const name = label.toLowerCase()
  const canSave = view.can_change && view.hosts_named && view.can_keep
  const connected = row.state !== 'not_connected'
  const paste = needsPaste(row)
  const emails = emailsLine(row)
  const line = rowLine(row, now)
  const press = () =>
    disconnect.mutate(undefined, {
      onSuccess: () => {
        setAsking(false)
        onClose('Disconnected. Nothing paused.')
      },
    })
  return (
    <li className={own['row']} data-kind={row.kind} data-state={row.state}>
      <div className={own['words']}>
        <b>{label}</b>
        {paste ? (
          <p className={styles['callout']}>
            <AlertMark />
            <span>{line}</span>
          </p>
        ) : (
          <span className={own['line']}>{line}</span>
        )}
        {emails ? <span className={own['line']}>{emails}</span> : null}
        {said ? (
          <span className={own['said']} role="status">
            {said}
          </span>
        ) : null}
      </div>
      {open || asking ? null : (
        <span className={own['acts']}>
          {canSave ? (
            <Button small onClick={onOpen}>
              {paste ? 'Paste it again' : connected ? 'Change' : 'Connect'}
              <span className="visually-hidden">{paste ? ` for ${name}` : ` ${name}`}</span>
            </Button>
          ) : null}
          {view.can_change && connected ? (
            <Button small onClick={() => setAsking(true)}>
              Disconnect
              <span className="visually-hidden"> {name}</span>
            </Button>
          ) : null}
        </span>
      )}
      {asking ? (
        <div className={own['wide']}>
          <ConfirmLine
            groupName={`Disconnect ${name}?`}
            question={
              <>
                <b>Disconnect {name}?</b> Nothing pauses. {DISCONNECT_THEN[row.kind]}
              </>
            }
            keep="Keep it"
            yes="Disconnect"
            busy={disconnect.isPending}
            onKeep={() => setAsking(false)}
            onYes={press}
          />
          {disconnect.isError ? <FieldError id={`teams-off-${row.kind}`} words={refusedWords(disconnect.error, words)} /> : null}
        </div>
      ) : null}
      {open ? (
        <div className={own['wide']}>
          <TeamsPostForm row={row} label={label} onDone={(done) => onClose(done)} onCancel={() => onClose(null)} />
        </div>
      ) : null}
    </li>
  )
}

/**
 * Teams posts, on Settings, Systems (ADR 0063): where the platform's own cards go. Any Operator connects each with no approval, and
 * every save sends a test post first. An Approver who isn't an Operator reads it with no button (principle 9). No address is ever on it.
 */
export function TeamsPostsCard({ view, now, opened = null, onFormOpen }: { view: TeamsPostsView; now: Date; opened?: PostsKind | null; onFormOpen?: ((open: boolean) => void) | undefined }) {
  const [open, setOpen] = useState<PostsKind | null>(opened)
  // The page keeps one primary button, so it needs to know while a form here holds it.
  useEffect(() => onFormOpen?.(open !== null), [open, onFormOpen])
  const [said, setSaid] = useState<{ kind: PostsKind; words: string } | null>(null)
  const rows = new Map(view.rows.map((row) => [row.kind, row]))
  return (
    <article className={`${styles['connection']} ${own['card']}`} aria-label={TEAMS_POSTS_TITLE}>
      <div className={styles['connectionTop']}>
        <span className={styles['sys']} aria-hidden="true">
          <SystemMark kind="msg" />
        </span>
        <div className={styles['connectionName']}>
          <h3>{TEAMS_POSTS_TITLE}</h3>
          <p className={styles['when']}>{TEAMS_POSTS_LEAD}</p>
        </div>
      </div>
      {view.can_change && !view.hosts_named ? (
        <p className={styles['callout']}>
          <AlertMark />
          <span>{NO_HOSTS}</span>
        </p>
      ) : view.can_change && !view.can_keep ? (
        <p className={styles['callout']}>
          <AlertMark />
          <span>{CANT_KEEP}</span>
        </p>
      ) : null}
      <ul className={own['rows']}>
        {TEAMS_POSTS.map(([kind, label]) => {
          const row = rows.get(kind)
          if (!row) return null
          return (
            <TeamsPostRow
              key={kind}
              row={row}
              label={label}
              view={view}
              now={now}
              open={open === kind}
              said={said?.kind === kind ? said.words : null}
              onOpen={() => {
                setSaid(null)
                setOpen(kind)
              }}
              onClose={(words) => {
                setOpen(null)
                setSaid(words ? { kind, words } : null)
              }}
            />
          )
        })}
      </ul>
      <p className={styles['small']}>{view.can_change ? TEAMS_POSTS_OPERATORS : TEAMS_POSTS_READ_ONLY}</p>
    </article>
  )
}

export function TeamsPosts({ now, onFormOpen }: { now: Date; onFormOpen?: ((open: boolean) => void) | undefined }) {
  const posts = useTeamsPosts()
  const words = useErrorWords()
  if (posts.isPending) return null
  if (posts.isError) {
    return (
      <p className={styles['small']} role="alert">
        Teams posts are not available right now. {words(posts.error)}
      </p>
    )
  }
  return <TeamsPostsCard view={posts.data} now={now} onFormOpen={onFormOpen} />
}
