import { useState, type FormEvent } from 'react'
import { useDownloadDecisions, type Days } from '../../api/settingsQueries'
import { Button } from '../../ui/Button'
import { teamZone } from '../workflows/times'
import { FieldError, useSettingsWords } from './SettingsParts'
import styles from './Settings.module.css'
import own from './WhoApprovedWhat.module.css'

export const WHO_APPROVED_WHAT = 'Who approved what'
export const WHAT_IT_IS = 'One file for an auditor, which opens in Excel. It says who asked, who decided, and when nobody had to.'
export const NOT_A_RANGE = 'Pick a From date that is on or before the To date.'

const MONTHS = 3
const iso = (year: number, month: number, day: number) => new Date(Date.UTC(year, month, day)).toISOString().slice(0, 10)

/** The same day of the month three months ago, or that month's last day when it is shorter, up to today in the team's time zone. */
export function lastThreeMonths(now: Date): Days {
  const to = new Intl.DateTimeFormat('en-CA', { timeZone: teamZone(), year: 'numeric', month: '2-digit', day: '2-digit' }).format(now)
  const [year = 0, month = 1, day = 1] = to.split('-').map(Number)
  const lastDay = new Date(Date.UTC(year, month - MONTHS, 0)).getUTCDate()
  return { from: iso(year, month - 1 - MONTHS, Math.min(day, lastDay)), to }
}

/** A date input gives an empty string until it holds a whole date, and ISO dates compare as text. */
export function rangeProblem({ from, to }: Days): string | undefined {
  return from && to && from <= to ? undefined : NOT_A_RANGE
}

/** Only an Admin sees it, as only an Admin may take the file (ADR 0070, building order 5). */
export function WhoApprovedWhat({ now }: { now: Date }) {
  const download = useDownloadDecisions()
  const words = useSettingsWords()
  const [days, setDays] = useState<Days>(() => lastThreeMonths(now))
  const [wrong, setWrong] = useState<string | undefined>()
  const problem = wrong ?? (download.isError ? words(download.error) : undefined)

  function pick(changed: Partial<Days>) {
    setDays({ ...days, ...changed })
    setWrong(undefined)
    download.reset()
  }

  function onSubmit(event: FormEvent) {
    event.preventDefault()
    const found = rangeProblem(days)
    setWrong(found)
    if (found === undefined) download.mutate(days)
    else download.reset()
  }

  const day = (name: 'from' | 'to', label: string) => (
    <div className={styles['field']}>
      <label htmlFor={`records-${name}`}>{label}</label>
      <input
        type="date"
        id={`records-${name}`}
        className={styles['input']}
        value={days[name]}
        required
        aria-invalid={wrong !== undefined}
        aria-describedby={wrong === undefined ? undefined : 'records-problem'}
        onChange={(event) => pick({ [name]: event.target.value })}
      />
    </div>
  )

  return (
    <form className={own['records']} onSubmit={onSubmit} noValidate aria-labelledby="records-heading">
      <h3 id="records-heading">{WHO_APPROVED_WHAT}</h3>
      <p className={styles['small']}>{WHAT_IT_IS}</p>
      <div className={own['days']}>
        {day('from', 'From')}
        {day('to', 'To')}
        <Button type="submit" loading={download.isPending}>
          Download
        </Button>
      </div>
      <div role="status">
        <FieldError id="records-problem" words={problem} />
        {download.isSuccess ? <p className={styles['small']}>Downloaded {download.data}.</p> : null}
      </div>
    </form>
  )
}
