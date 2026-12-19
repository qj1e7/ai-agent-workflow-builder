import { useId, useState } from 'react'
import { Link } from 'react-router'
import type { RunView } from '../../api/types'
import { Button } from '../../ui/Button'
import { FROM_LIST } from '../../ui/fromList'
import { stageWords } from '../run/words'
import { RunPill } from './Status'
import { Tile, type TileTone } from '../../ui/Tile'
import { ProtoDone, ProtoPulse, ProtoRight, ProtoShield, ProtoStop } from '../../ui/protoIcons'
import type { Icon } from '../../ui/icons'
import { runPill } from '../run/words'
import { runAt, runWhen, stageOfRun } from './workflow'
import styles from './Workflows.module.css'
import pageList from '../../shell/PageList.module.css'

export const RECENT_LIMIT = 10

/** A run's tile, as Direction B tints it: a cross when it stopped, a tick when it is done, a shield while it waits, a pulse otherwise. */
const RUN_TILE: Readonly<Record<string, { readonly Mark: Icon; readonly tone: TileTone }>> = {
  bad: { Mark: ProtoStop, tone: 'stop' },
  ok: { Mark: ProtoDone, tone: 'done' },
  wait: { Mark: ProtoShield, tone: 'wait' },
}
const RUNNING_TILE = { Mark: ProtoPulse, tone: 'blue' } as const

interface RecentRunsProps {
  /** The workflow's runs, newest first. */
  readonly runs: readonly RunView[]
  readonly now: Date
  readonly nameOf: (id: string) => string
  readonly firstRun: string | null
}

/** Recent runs, as the sketch draws them: the day and time, where the run stands, and its pill. Each row is one link of 44 px or more, so it has no Open button. */
export function RecentRuns({ runs, now, nameOf, firstRun }: RecentRunsProps) {
  const [all, setAll] = useState(false)
  const headingId = useId()
  const shown = all ? runs : runs.slice(0, RECENT_LIMIT)
  const older = runs.length - shown.length
  return (
    <section className={styles['section']} aria-labelledby={headingId}>
      <h2 id={headingId}>Recent runs</h2>
      <ul className={pageList['list']}>
        {runs.length === 0 ? (
          <li className={pageList['row']}>
            <span className={pageList['main']}>
              <b>No runs yet</b>
              {firstRun ? <span className={pageList['sub']}>First run {firstRun}.</span> : null}
            </span>
          </li>
        ) : (
          shown.map((run) => {
            const stage = stageOfRun(run)
            const { Mark, tone } = RUN_TILE[runPill(stage).tone] ?? RUNNING_TILE
            return (
              <li key={run.run_id} data-run-id={run.run_id} data-state={run.state}>
                <Link to={`/runs/${run.run_id}`} state={FROM_LIST} className={pageList['row']}>
                  <Tile tone={tone}>
                    <Mark size={21} />
                  </Tile>
                  <span className={pageList['main']}>
                    <b>{runWhen(runAt(run), now)}</b>
                    <span className={pageList['sub']}>{stageWords(stage, nameOf)}</span>
                  </span>
                  <RunPill facts={stage} />
                  <ProtoRight size={17} />
                </Link>
              </li>
            )
          })
        )}
      </ul>
      {older > 0 ? (
        <div>
          <Button onClick={() => setAll(true)}>Show {older} older {older === 1 ? 'run' : 'runs'}</Button>
        </div>
      ) : null}
    </section>
  )
}
