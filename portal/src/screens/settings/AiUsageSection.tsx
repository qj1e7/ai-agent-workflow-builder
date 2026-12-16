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

interface MonthProps {
  readonly usage: AiUsageCounted
  readonly picked: string
  /** The picked month is still on its way, and `usage` is the month shown before it. */
  readonly loading: boolean
  readonly onPick: (month: string) => void
}

export function MonthView({ usage, picked, loading, onPick }: MonthProps) {
  return (
    <>
      <div className={own['bar']}>
        <p className={styles['note']}>{USAGE_LEAD}</p>
        <label className={own['month']}>
          Month
          <select className={styles['select']} value={picked} onChange={(event) => onPick(event.target.value)}>
            {usage.months.map((month) => (
              <option key={month} value={month}>
                {month === usage.month && usage.so_far ? `${monthWords(month)}, so far` : monthWords(month)}
              </option>
            ))}
          </select>
        </label>
      </div>
      {loading ? (
        <p className="muted" role="status">
          Loading
        </p>
      ) : usage.total.calls === 0 ? (
        <p>{noCallsWords(usage)}</p>
      ) : (
        <MonthTable usage={usage} />
      )}
      <Rules title={LEFT_OUT_TITLE} rules={LEFT_OUT} />
    </>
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

function UsageBody({ usage, picked, loading, onPick, onRetry }: { usage: AiUsageOut; picked: string | null; loading: boolean; onPick: (month: string) => void; onRetry: () => void }) {
  if (usage.state === 'not_counted') return <p>{NOT_COUNTED_WORDS}</p>
  if (usage.state === 'not_read') {
    return (
      <>
        <p role="status">{NOT_READ_WORDS}</p>
        <div className={styles['buttons']}>
          <Button loading={loading} onClick={onRetry}>
            Try again
          </Button>
        </div>
      </>
    )
  }
  return <MonthView usage={usage} picked={picked ?? usage.month} loading={loading} onPick={onPick} />
}

/** What the AI costs, for an Admin, beside the model that is chosen here (#520). */
export function AiUsageSection() {
  const [picked, setPicked] = useState<string | null>(null)
  const usage = useAiUsage(picked)
  const words = useSettingsWords()
  return (
    <section className={styles['panel']} aria-labelledby="usage-heading">
      <h2 id="usage-heading" className={styles['sectionTitle']}>
        AI usage
      </h2>
      {usage.isPending ? (
        <p className="muted" role="status">
          Loading
        </p>
      ) : usage.isError ? (
        <>
          <p role="status">{words(usage.error)}</p>
          <div className={styles['buttons']}>
            <Button onClick={() => void usage.refetch()}>Try again</Button>
          </div>
        </>
      ) : (
        <UsageBody
          usage={usage.data}
          picked={picked}
          loading={usage.isPlaceholderData || (usage.data.state === 'not_read' && usage.isFetching)}
          onPick={setPicked}
          onRetry={() => void usage.refetch()}
        />
      )}
    </section>
  )
}
