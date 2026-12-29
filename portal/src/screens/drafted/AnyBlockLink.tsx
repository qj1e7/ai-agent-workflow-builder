import { useState } from 'react'
import { useErrorWords } from '../../api/context'
import { useStartDrafting } from '../../api/draftedQueries'
import type { DraftedWorkflowView } from '../../api/types'
import { newIdempotencyKey } from '../../api/idempotency'
import { pressOnce, useLatch } from '../../api/latch'
import { Button } from '../../ui/Button'
import { useMainButton } from '../home/primary'
import { useAsker } from '../home/asker'
import { usePlanner, useShowDraft } from '../home/ChatProvider'
import { useHandOver } from '../home/handOver'
import { ANY_BLOCK } from './drafted'
import styles from './Drafted.module.css'

/**
 * The quiet link on a card (ADR 0053, item 5): the Planner already picked how to build it, and this sends the same words to the
 * drafter, which may use any n8n block. For an Operator, and only when the platform sent words to draft. Nothing is drafted until it
 * is pressed, and the words go unchanged. The answer's set-up cards then give way, so the request leaves one draft.
 */
export function AnyBlockLink({ words, action }: { words: string | null; action?: string }) {
  const main = useMainButton()
  const operator = useAsker() === 'operator'
  const show = useShowDraft()
  const planner = usePlanner()
  const scope = useHandOver()
  const start = useStartDrafting()
  const latch = useLatch()
  const errorWords = useErrorWords()
  const [key] = useState(newIdempotencyKey)
  const [problem, setProblem] = useState<string | null>(null)
  if (!operator || words === null || show === null) return null
  if (planner) {
    if (main !== 'primary' || planner.plan || !words.trim()) return null
    return <Button onClick={() => planner.tell('general', words)}>Review this request</Button>
  }
  const prepare = () => {
    if (start.isPending) return
    const pressed = Date.now()
    pressOnce<DraftedWorkflowView>(latch, (outcome) => start.mutate({ words, idempotencyKey: key }, outcome), {
      onSuccess: (view) => {
        setProblem(null)
        scope?.handOver()
        show(view.drafted_id, pressed)
      },
      onError: (error) => setProblem(errorWords(error)),
    })
  }
  return (
    <div>
      {action ? (
        <Button variant={main} loading={start.isPending} onClick={prepare}>{start.isPending ? 'Preparing draft…' : action}</Button>
      ) : (
        <button type="button" className={styles['linkButton']} aria-busy={start.isPending || undefined} onClick={prepare}>
          {ANY_BLOCK}
        </button>
      )}
      {problem ? (
        <p className={styles['problem']} role="alert">
          {problem}
        </p>
      ) : null}
    </div>
  )
}
