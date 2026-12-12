import { useState } from 'react'
import type { UseCaseView } from '../../api/types'
import { Pill, type PillTone } from '../../ui/Pill'
import { runPill, type StageFacts } from '../run/words'
import { statusOf } from './workflow'
import styles from './Workflows.module.css'

export function useChanges(value: string): number {
  const [seen, setSeen] = useState(value)
  const [times, setTimes] = useState(0)
  if (seen !== value) {
    setSeen(value)
    setTimes(times + 1)
  }
  return times
}

type Statused = Pick<UseCaseView, 'state' | 'last_run'> & Partial<Pick<UseCaseView, 'needs_you' | 'deploy_waiting'>>

/** A workflow's one status as its pill draws it: its words and its tone. The pill and the slim list's mark both come from here. */
export function statusPill(useCase: Statused): { readonly label: string; readonly tone: PillTone } {
  const { four, label, tone } = statusOf(useCase)
  return { label, tone: tone === 'wait' ? 'wait' : four === 'needs' || tone === 'bad' ? 'bad' : four === 'on' ? 'on' : 'off' }
}

/**
 * One status, in the four words ADR 0053 allows: On, Paused, Draft or Needs you, and nothing beside it. A test run is said in the last
 * run's words, as on the Workflows page, since a mark beside the status reads as a step to take.
 */
export function StatusPills({ useCase, large = false }: { useCase: Statused; large?: boolean }) {
  const { label, tone } = statusPill(useCase)
  const changes = useChanges(label)
  return (
    <span className={styles['pills']}>
      <Pill key={changes} large={large} tone={tone} className={changes > 0 ? styles['changed'] : undefined} data-life={useCase.state}>
        {label}
      </Pill>
    </span>
  )
}

/** A run's one pill: Stopped, Running, Waiting for approval, Done, Test run passed or Declined. */
export function RunPill({ facts }: { facts: StageFacts }) {
  const { label, tone } = runPill(facts)
  return (
    <Pill tone={tone}>{label}</Pill>
  )
}
