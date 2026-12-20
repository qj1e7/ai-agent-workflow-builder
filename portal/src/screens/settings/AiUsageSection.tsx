import { useState, type ReactNode } from 'react'
import { useAiUsage } from '../../api/settingsQueries'
import type { AiUsageCounted, AiUsageOut, UsageOut } from '../../api/types'
import { Button } from '../../ui/Button'
import { Link } from '../../ui/Link'
import { workflowPath } from '../workflows/workflow'
import { Rules, useSettingsWords } from './SettingsParts'
import { costWords, countWords, LEFT_OUT, LEFT_OUT_TITLE, monthWords, noCallsWords, NOT_COUNTED_WORDS, NOT_READ_WORDS, tokenWords, USAGE_LEAD, usageNotes } from './aiUsage'
import styles from './Settings.module.css'
import own from './AiUsageSection.module.css'

function UsageCells({ usage }: { usage: UsageOut }) {
  const { cost, notKnown } = costWords(usage)
  return (
    <>
      <td>{countWords(usage.calls)}</td>
      <td>{tokenWords(usage.tokens_in)}</td>
      <td>{tokenWords(usage.tokens_out)}</td>
      <td>
        {cost}
        {notKnown ? <span className={styles['small']}> {notKnown}</span> : null}
      </td>
    </>
  )
}

function Line({ name, usage }: { name: ReactNode; usage: UsageOut }) {
  return (
    <tr>
      <th scope="row">{name}</th>
      <UsageCells usage={usage} />
    </tr>
  )
}

interface PickedMonth {
  readonly month: string
  /** The months there were to pick from. They stay when this month can't be read, so the reader can pick another. */
  readonly offered: readonly string[]
}

function MonthBar({ months, picked, onPick }: { months: readonly string[]; picked: string | undefined; onPick: (month: string) => void }) {
  return (
    <div className={own['bar']}>
      <p className={styles['note']}>{USAGE_LEAD}</p>
      <label className={own['month']}>
        Month
        <select className={styles['select']} value={picked} onChange={(event) => onPick(event.target.value)}>
          {months.map((month, at) => (
            <option key={month} value={month}>
              {at === 0 ? `${monthWords(month)}, so far` : monthWords(month)}
            </option>
          ))}
        </select>
      </label>
    </div>
  )
}

function MonthTable({ usage }: { usage: AiUsageCounted }) {
  return (
    <>
      <div className={own['scroll']}>
        <table className={own['table']}>
          <caption className="visually-hidden">{`AI usage in ${monthWords(usage.month)}`}</caption>
          <thead>
            <tr>
              <th scope="col">Workflow</th>
              <th scope="col">AI calls</th>
              <th scope="col">Tokens in</th>
              <th scope="col">Tokens out</th>
              <th scope="col">Estimated cost</th>
            </tr>
          </thead>
          <tbody>
            {usage.workflows.map((line) => (
              <Line
                key={line.use_case_id}
                name={
                  line.deleted ? (
                    <>
                      {line.name} <span className={styles['small']}>Deleted</span>
                    </>
                  ) : (
                    <Link to={workflowPath(line)}>{line.name}</Link>
                  )
                }
                usage={line.usage}
              />
            ))}
            {usage.planner_chat ? <Line name="Planner chat" usage={usage.planner_chat} /> : null}
            {usage.judge ? <Line name="Checking the Planner’s answers" usage={usage.judge} /> : null}
            {usage.untied ? <Line name="Not tied to a workflow" usage={usage.untied} /> : null}
          </tbody>
          <tfoot>
            <Line name="All AI calls counted" usage={usage.total} />
          </tfoot>
        </table>
      </div>
      {usageNotes(usage).map((note) => (
        <p key={note} className={styles['note']}>
          {note}
        </p>
      ))}
    </>
  )
}

interface UsageViewProps {
  /** Undefined while the month loads, and when asking for it went wrong. */
  readonly usage: AiUsageOut | undefined
  readonly problem: string | null
  readonly picked: PickedMonth | null
  readonly fetching: boolean
  readonly onPick: (picked: PickedMonth) => void
  readonly onRetry: () => void
}

export function UsageView({ usage, problem, picked, fetching, onPick, onRetry }: UsageViewProps) {
  if (usage?.state === 'not_counted') return <p>{NOT_COUNTED_WORDS}</p>
  const offered = usage?.state === 'counted' ? usage.months : (picked?.offered ?? [])
  const unread = usage?.state === 'not_read' ? NOT_READ_WORDS : problem
  return (
    <>
      {offered.length > 0 ? <MonthBar months={offered} picked={picked?.month ?? offered[0]} onPick={(month) => onPick({ month, offered })} /> : null}
      {unread !== null ? (
        <>
          <p role="status">{unread}</p>
          <div className={styles['buttons']}>
            <Button loading={fetching} onClick={onRetry}>
              Try again
            </Button>
          </div>
        </>
      ) : usage?.state === 'counted' ? (
        <>
          {usage.total.calls === 0 ? <p>{noCallsWords(usage)}</p> : <MonthTable usage={usage} />}
          <Rules title={LEFT_OUT_TITLE} rules={LEFT_OUT} />
        </>
      ) : (
        <p className="muted" role="status">
          Loading
        </p>
      )}
    </>
  )
}

/** What the AI costs, for an Admin, beside the model that is chosen here (#520). */
export function AiUsageSection() {
  const [picked, setPicked] = useState<PickedMonth | null>(null)
  const usage = useAiUsage(picked?.month ?? null)
  const words = useSettingsWords()
  return (
    <section className={`${styles['panel']} ${styles['cardPanel']}`} aria-labelledby="usage-heading">
      <h2 id="usage-heading" className={styles['sectionTitle']}>
        AI usage
      </h2>
      <UsageView
        usage={usage.data}
        problem={usage.isError ? words(usage.error) : null}
        picked={picked}
        fetching={usage.isFetching}
        onPick={setPicked}
        onRetry={() => void usage.refetch()}
      />
    </section>
  )
}
