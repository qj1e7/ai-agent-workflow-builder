import { useState } from 'react'
import { useNobodyAnswers, usePeopleList, useSetBackup, useSetRemindAfter } from '../../api/settingsQueries'
import type { NobodyAnswersView, RemindAfter } from '../../api/types'
import { andList } from '../run/words'
import { FieldError, useSettingsWords } from './SettingsParts'
import tab from './NobodyAnswers.module.css'
import styles from './Settings.module.css'

/** The waits in the order a person reads them, the shortest first (ADR 0076, section 7). */
export const WAITS: readonly { readonly id: RemindAfter; readonly name: string }[] = [
  { id: '2_hours', name: '2 working hours' },
  { id: '4_hours', name: '4 working hours' },
  { id: '1_day', name: '1 working day' },
]
export const NOBODY_TITLE = 'When nobody answers'
export const REMIND_AFTER = 'Remind after'
export const BACKUPS = 'Backup Approvers'
export const SAVED = { wait: 'Saved. It counts from the next request.', backup: 'Saved.', backupTold: 'Saved. The other Admins are told.' } as const

/** The platform tells every Admin but the one who saves. */
export const backupSaved = (people: readonly { readonly admin: boolean }[] | undefined): string =>
  (people ?? []).filter((person) => person.admin).length > 1 ? SAVED.backupTold : SAVED.backup

/** What is set, in one sentence an Admin and anyone else read alike. */
export function nobodyWords(view: Pick<NobodyAnswersView, 'remind_after' | 'approvers'>): string {
  const wait = WAITS.find((one) => one.id === view.remind_after)?.name ?? ''
  const backups = view.approvers.filter((one) => one.backup).map((one) => one.display)
  const asks = backups.length > 0 ? ` and asks ${andList(backups)} too` : ''
  return `After ${wait} with no answer, the platform reminds the Approvers${asks}. It reminds them once more 4 working hours before the request ends. An unanswered request is never approved.`
}

interface PanelProps {
  readonly view: NobodyAnswersView
  readonly busy: boolean
  readonly said: string
  readonly problem: string | undefined
  readonly onWait: (to: RemindAfter) => void
  readonly onBackup: (id: string, on: boolean) => void
}

export function NobodyAnswersPanel({ view, busy, said, problem, onWait, onBackup }: PanelProps) {
  return (
    <section className={tab['set']} aria-labelledby="nobody-heading">
      <h3 id="nobody-heading" className={tab['title']}>
        {NOBODY_TITLE}
      </h3>
      {view.you_can_change ? (
        <>
          <fieldset className={tab['choices']}>
            <legend>{REMIND_AFTER}</legend>
            {WAITS.map((wait) => (
              <label key={wait.id}>
                <input type="radio" name="remind-after" value={wait.id} checked={wait.id === view.remind_after} aria-disabled={busy} onChange={() => (busy ? undefined : onWait(wait.id))} />
                {wait.name}
              </label>
            ))}
          </fieldset>
          <fieldset className={tab['choices']}>
            <legend>{BACKUPS}</legend>
            {view.approvers.map((person) => (
              <label key={person.id}>
                <input type="checkbox" checked={person.backup} aria-disabled={busy} onChange={() => (busy ? undefined : onBackup(person.id, !person.backup))} />
                {person.display}
              </label>
            ))}
          </fieldset>
        </>
      ) : null}
      <p className={styles['small']}>{nobodyWords(view)}</p>
      {view.you_can_change ? (
        <p className={styles['small']} role="status">
          {said}
        </p>
      ) : null}
      <FieldError id="nobody-problem" words={problem} />
    </section>
  )
}

/** Beside the approval choices. Each press saves at once, as it changes nothing about who may decide (ADR 0076). */
export function NobodyAnswers() {
  const view = useNobodyAnswers()
  const wait = useSetRemindAfter()
  const backup = useSetBackup()
  const people = usePeopleList()
  const words = useSettingsWords()
  const [said, setSaid] = useState('')
  const [problem, setProblem] = useState<string | undefined>()
  if (view.isPending) return null
  if (view.isError) return <FieldError id="nobody-problem" words={words(view.error)} />

  const saving = (done: string) => {
    setSaid('')
    setProblem(undefined)
    return { onSuccess: () => setSaid(done), onError: (error: unknown) => setProblem(words(error)) }
  }
  return (
    <NobodyAnswersPanel
      view={view.data}
      busy={wait.isPending || backup.isPending}
      said={said}
      problem={problem}
      onWait={(to) => wait.mutate(to, saving(SAVED.wait))}
      onBackup={(personId, on) => backup.mutate({ personId, on }, saving(backupSaved(people.data)))}
    />
  )
}
