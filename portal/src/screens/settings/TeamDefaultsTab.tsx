import { useState } from 'react'
import { useSetTeamDefault, useTeamDefaults } from '../../api/settingsQueries'
import { isChangeableDefault, type ChangeableDefault, type TeamDefaultKey, type TeamDefaultOut, type TeamDefaultsOut } from '../../api/types'
import { Button } from '../../ui/Button'
import { useSettingsWords } from './SettingsParts'
import { whenWords } from './settings'
import styles from './Settings.module.css'
import own from './TeamDefaultsTab.module.css'

export const DEFAULTS_LEAD = 'The Planner fills these in when it drafts a workflow. Each one shows on the draft as a guess you can change. It never guesses a time to run.'
export const OPERATORS_CHANGE_WORDS = 'Operators change these.'
export const ASK_EACH_TIME = 'Ask each time'
export const DEFAULTS_HISTORY_TITLE = 'Changes to these defaults'
export const NO_DEFAULT_CHANGES = 'No changes yet.'

interface PanelProps {
  readonly view: TeamDefaultsOut
  /** The row whose picks are open. */
  readonly open: TeamDefaultKey | null
  readonly busy: boolean
  readonly problem: string | undefined
  readonly onOpen: (key: TeamDefaultKey) => void
  readonly onSet: (key: ChangeableDefault, value: string | null) => void
}

function DefaultRow({ row, open, busy, onOpen, onSet }: { row: TeamDefaultOut; open: boolean } & Pick<PanelProps, 'busy' | 'onOpen' | 'onSet'>) {
  const key = row.key
  const mayChange = row.can_change && isChangeableDefault(key)
  return (
    <li className={own['row']}>
      <span className={own['what']}>
        <b>{row.label}</b>
        <span className={styles['small']}>{row.words}</span>
        {row.why_short ? <span className={styles['small']}>{row.why_short}</span> : null}
      </span>
      <span className={row.value === null ? `${own['chip']} ${own['ask']}` : own['chip']}>{row.value ?? ASK_EACH_TIME}</span>
      {mayChange ? (
        <button type="button" className={own['link']} aria-expanded={open} aria-label={`Change ${row.label}`} onClick={() => onOpen(row.key)}>
          Change
        </button>
      ) : (
        <span />
      )}
      {mayChange && open ? (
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

/** The rows, what can be changed on them and the changes made, newest first. Only an Operator sees Change, and only on a row the platform lets change. */
export function TeamDefaultsPanel({ view, open, busy, problem, onOpen, onSet }: PanelProps) {
  const can = view.you_can_change
  const rows = can ? view.rows : view.rows.map((row) => ({ ...row, can_change: false }))
  const changes = [...view.changes].sort((a, b) => b.at.localeCompare(a.at))
  return (
    <>
      <p>{DEFAULTS_LEAD}</p>
      {can ? null : <p className={styles['small']}>{OPERATORS_CHANGE_WORDS}</p>}
      <ul className={own['rows']} aria-label="Team defaults">
        {rows.map((row) => (
          <DefaultRow key={row.key} row={row} open={open === row.key} busy={busy} onOpen={onOpen} onSet={onSet} />
        ))}
      </ul>
      {problem ? (
        <p className={styles['small']} role="alert">
          {problem}
        </p>
      ) : null}
      <details className={styles['history']}>
        <summary>{`${DEFAULTS_HISTORY_TITLE} (${String(changes.length)})`}</summary>
        {changes.length > 0 ? (
          <ol className={styles['timeline']}>
            {changes.map((change) => (
              <li key={`${change.at}-${change.summary}`}>
                <b>{whenWords(change.at)}</b>
                <span>{change.summary}</span>
              </li>
            ))}
          </ol>
        ) : (
          <p className={styles['small']}>{NO_DEFAULT_CHANGES}</p>
        )}
      </details>
    </>
  )
}

export function TeamDefaultsTab() {
  const view = useTeamDefaults()
  const set = useSetTeamDefault()
  const words = useSettingsWords()
  const [open, setOpen] = useState<TeamDefaultKey | null>(null)
  const [problem, setProblem] = useState<string | undefined>()
  return (
    <section className={styles['panel']} aria-labelledby="defaults-heading">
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
          onOpen={(key) => setOpen((was) => (was === key ? null : key))}
          onSet={(key, value) => {
            setProblem(undefined)
            set.mutate({ key, value }, { onSuccess: () => setOpen(null), onError: (error) => setProblem(words(error)) })
          }}
        />
      )}
    </section>
  )
}
