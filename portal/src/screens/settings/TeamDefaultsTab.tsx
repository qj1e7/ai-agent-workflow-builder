import { useId, useState, type FormEvent } from 'react'
import { useSetTeamDefault, useTeamDefaults } from '../../api/settingsQueries'
import { isChangeableDefault, type ChangeableDefault, type TeamDefaultKey, type TeamDefaultOut, type TeamDefaultsOut } from '../../api/types'
import { Button } from '../../ui/Button'
import { useSettingsWords } from './SettingsParts'
import { askNumberOf, ASK_BAD, ASK_RECORDS_LABEL } from '../drafted/askNumber'
import { whenWords } from './settings'
import styles from './Settings.module.css'
import own from './TeamDefaultsTab.module.css'

export const DEFAULTS_LEAD = 'The Planner fills these in when it drafts a workflow. Each one shows on the draft as a guess you can change. It never guesses a time to run.'
export const OPERATORS_CHANGE_WORDS = 'Admins change these.'
export const ASK_EACH_TIME = 'Ask each time'
export const DEFAULTS_HISTORY_TITLE = 'Changes'
export const NO_DEFAULT_CHANGES = 'No changes yet.'

interface PanelProps {
  readonly view: TeamDefaultsOut
  /** The row whose picks are open. */
  readonly open: TeamDefaultKey | null
  readonly busy: boolean
  readonly problem: string | undefined
  /** What the number box holds, for the row of records before an Approver is asked. */
  readonly typed: string
  readonly onType: (text: string) => void
  readonly onOpen: (key: TeamDefaultKey) => void
  readonly onSet: (key: ChangeableDefault, value: string | null) => void
}

const recordsWords = (value: string): string => `${value} ${value === '1' ? 'record' : 'records'}`

/** The usual number of records, typed and never picked (ADR 0070, section 5): a box, Save, and the platform's words for a number it won't take. */
function NumberBox({ label, typed, onType, busy, problem, onSave }: { label: string; typed: string; onType: (text: string) => void; busy: boolean; problem: string | undefined; onSave: () => void }) {
  const errorId = useId()
  const submit = (event: FormEvent) => {
    event.preventDefault()
    onSave()
  }
  return (
    <form className={own['numberForm']} onSubmit={submit} aria-label={label}>
      <span className={own['numberBox']}>
        <input
          // The box opened on a press for it, so focus goes to it.
          ref={(node) => node?.focus()}
          type="text"
          inputMode="numeric"
          autoComplete="off"
          spellCheck={false}
          className={own['input']}
          aria-label={ASK_RECORDS_LABEL}
          aria-invalid={problem ? true : undefined}
          aria-describedby={problem ? errorId : undefined}
          value={typed}
          onChange={(event) => onType(event.target.value)}
        />
        <span aria-hidden="true">records</span>
        <Button type="submit" loading={busy}>
          Save
        </Button>
      </span>
      {problem ? (
        <span id={errorId} className={own['bad']} role="alert">
          {problem}
        </span>
      ) : null}
    </form>
  )
}

function DefaultRow({ row, open, busy, problem, typed, onType, onOpen, onSet }: { row: TeamDefaultOut; open: boolean } & Pick<PanelProps, 'busy' | 'problem' | 'typed' | 'onType' | 'onOpen' | 'onSet'>) {
  const key = row.key
  const mayChange = row.can_change && isChangeableDefault(key)
  const counted = key === 'ask_above'
  return (
    <li className={own['row']}>
      <span className={own['what']}>
        <b>{row.label}</b>
        <span className={styles['small']}>{row.words}</span>
        {row.why_short ? <span className={styles['small']}>{row.why_short}</span> : null}
      </span>
      <span className={row.value === null ? `${own['chip']} ${own['ask']}` : own['chip']}>{row.value === null ? ASK_EACH_TIME : counted ? recordsWords(row.value) : row.value}</span>
      {mayChange ? (
        <button type="button" className={own['link']} aria-expanded={open} aria-label={`Change ${row.label}`} onClick={() => onOpen(row.key)}>
          Change
        </button>
      ) : (
        <span />
      )}
      {mayChange && open && counted ? <NumberBox label={row.label} typed={typed} onType={onType} busy={busy} problem={problem} onSave={() => onSet('ask_above', typed)} /> : null}
      {mayChange && open && !counted ? (
        <span className={own['picks']} role="group" aria-label={row.label}>
          {row.choices.map((choice) => (
            <Button key={choice.value} aria-pressed={row.value === choice.value} loading={busy} onClick={() => isChangeableDefault(key) && onSet(key, choice.value)}>
              {choice.label}
            </Button>
          ))}
          <Button aria-pressed={row.value === null} loading={busy} onClick={() => isChangeableDefault(key) && onSet(key, null)}>
            {ASK_EACH_TIME}
          </Button>
        </span>
      ) : null}
    </li>
  )
}

/** The rows, what can be changed on them and the changes made, newest first. Only an Admin sees Change, and only on a row the platform lets change. */
export function TeamDefaultsPanel({ view, open, busy, problem, typed, onType, onOpen, onSet }: PanelProps) {
  const can = view.you_can_change
  const rows = can ? view.rows : view.rows.map((row) => ({ ...row, can_change: false }))
  const changes = [...view.changes].sort((a, b) => b.at.localeCompare(a.at))
  // The number a default had before anyone changed it, which the platform sends where it keeps one: the first line of its history.
  const firsts = view.rows.filter((row) => row.key === 'ask_above' && row.first_value !== null && row.first_value !== undefined)
  return (
    <>
      <p>{DEFAULTS_LEAD}</p>
      {can ? null : <p className={styles['small']}>{OPERATORS_CHANGE_WORDS}</p>}
      <ul className={own['rows']} aria-label="Team defaults">
        {rows.map((row) => (
          <DefaultRow key={row.key} row={row} open={open === row.key} busy={busy} problem={open === row.key ? problem : undefined} typed={typed} onType={onType} onOpen={onOpen} onSet={onSet} />
        ))}
      </ul>
      {problem && open !== 'ask_above' ? (
        <p className={styles['small']} role="alert">
          {problem}
        </p>
      ) : null}
      <section aria-labelledby="defaults-changes">
        <h3 id="defaults-changes" className={styles['sectionTitle']}>
          {DEFAULTS_HISTORY_TITLE}
        </h3>
        {changes.length > 0 || firsts.length > 0 ? (
          <ol className={styles['timeline']}>
            {changes.map((change) => (
              <li key={`${change.at}-${change.summary}`}>
                <b>{whenWords(change.at)}</b>
                <span>{change.summary}</span>
              </li>
            ))}
            {firsts.map((row) => (
              <li key={`first-${row.key}`}>
                <b>{row.label}</b>
                <span>{`${recordsWords(row.first_value ?? '')}, since the platform was set up.`}</span>
              </li>
            ))}
          </ol>
        ) : (
          <p className={styles['small']}>{NO_DEFAULT_CHANGES}</p>
        )}
      </section>
    </>
  )
}

export function TeamDefaultsTab() {
  const view = useTeamDefaults()
  const set = useSetTeamDefault()
  const words = useSettingsWords()
  const [open, setOpen] = useState<TeamDefaultKey | null>(null)
  const [problem, setProblem] = useState<string | undefined>()
  const [typed, setTyped] = useState('')
  return (
    <section className={`${styles['panel']} ${styles['cardPanel']}`} aria-labelledby="defaults-heading">
      <h2 id="defaults-heading" className={styles['sectionTitle']}>
        Team defaults
      </h2>
      {view.isPending ? (
        <p className="muted" role="status">
          Loading
        </p>
      ) : view.isError ? (
        <>
          <p role="status">{words(view.error)}</p>
          <div className={styles['buttons']}>
            <Button onClick={() => void view.refetch()}>Try again</Button>
          </div>
        </>
      ) : (
        <TeamDefaultsPanel
          view={view.data}
          open={open}
          busy={set.isPending}
          problem={problem}
          typed={typed}
          onType={(text) => {
            setTyped(text)
            setProblem(undefined)
          }}
          onOpen={(key) => {
            setProblem(undefined)
            // The box of a number opens with the number now in it.
            if (key === 'ask_above') setTyped(view.data.rows.find((row) => row.key === key)?.value ?? '')
            setOpen((was) => (was === key ? null : key))
          }}
          onSet={(key, value) => {
            if (key === 'ask_above' && (value === null || !askNumberOf(value).ok)) return setProblem(ASK_BAD)
            setProblem(undefined)
            set.mutate({ key, value }, { onSuccess: () => setOpen(null), onError: (error) => setProblem(words(error)) })
          }}
        />
      )}
    </section>
  )
}
