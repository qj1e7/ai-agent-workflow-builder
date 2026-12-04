import { useState, type ReactNode } from 'react'
import { useErrorWords } from '../../api/context'
import { newIdempotencyKey } from '../../api/idempotency'
import { pressOnce, useLatch } from '../../api/latch'
import { useStartRun } from '../../api/queries'
import { useDeployDrafted, useDeployPlanner, useDrafted, usePlannerDeploy } from '../../api/draftedQueries'
import type { UseCaseView } from '../../api/types'
import { Button } from '../../ui/Button'
import { useChatNavigate } from '../../ui/fromChat'
import { DEPLOY_TO_LIVE, deployWords } from '../drafted/drafted'
import { stageWords } from '../run/words'
import { controlsOf, stageOfLast, type Viewer } from './workflow'
import styles from './Workflows.module.css'

const DRAFT_WORDS = 'A draft. It runs only as a test, which writes nothing, until it goes live.'

interface Draft {
  /** The one sentence on where the draft stands: what it does until a test run passes, or how the last one went. */
  readonly words: string
  readonly buttons: ReactNode
  readonly problem: ReactNode
}

/**
 * A draft's own controls: Test run, which opens the run, and Deploy to live, the one way a draft goes live (ADR 0061). A Planner
 * layout's press and reason are its set-up card's, and a draft a drafted workflow set up, as one whose deploy's test run failed, has
 * its drafted workflow's, each from the same read as its card, so a draft that can't be deployed says why here in place of the button.
 * The workflow reads On only once the platform answers that it is on. A page puts the buttons in its title row and the words under the
 * sentence, and the panel puts all three together in DraftActions. Null while the person has no test to press.
 */
export function useDraft(useCase: UseCaseView, viewer: Viewer): Draft | null {
  const start = useStartRun()
  const draftedId = useCase.state === 'draft' && viewer.operator ? (useCase.drafted_id ?? '') : ''
  const drafted = useDrafted(draftedId).data
  const deployDrafted = useDeployDrafted(draftedId)
  const deployPlanner = useDeployPlanner(useCase.use_case_id)
  const planner = usePlannerDeploy(useCase.use_case_id, useCase.state === 'draft' && viewer.operator && !useCase.drafted_id).data
  const latch = useLatch()
  const navigate = useChatNavigate()
  const words = useErrorWords()
  const [problem, setProblem] = useState<string | null>(null)
  const controls = controlsOf(useCase, viewer)
  if (!controls.includes('test')) return null
  const passed = controls.includes('turn_on')
  const last = useCase.last_run
  const way = useCase.drafted_id ? drafted : planner
  const deployable = way?.can_deploy === true
  const said = way ? deployWords(way) : ''
  const deploying = deployDrafted.isPending || deployPlanner.isPending

  const test = () =>
    latch.run((settled) =>
      start.mutate(
        { useCaseId: useCase.use_case_id, idempotencyKey: newIdempotencyKey(), test: true },
        { onSuccess: (run) => navigate(`/runs/${run.run_id}`), onError: (error) => setProblem(`Could not start the test run. ${words(error)}`), onSettled: settled },
      ),
    )
  const answers = { onSuccess: () => setProblem(null), onError: (error: unknown) => setProblem(words(error)) }
  const goLive = () =>
    drafted && useCase.drafted_id
      ? pressOnce(latch, (outcome) => deployDrafted.mutate({ revision: drafted.revision, digest: useCase.digest ?? null }, outcome), answers)
      : pressOnce(latch, (outcome) => deployPlanner.mutate(useCase.digest ?? null, outcome), answers)

  return {
    words: said !== '' ? said : passed && last ? stageWords(stageOfLast(last), (id) => id) : DRAFT_WORDS,
    buttons: (
      <>
        <Button variant={deployable ? 'secondary' : 'primary'} loading={start.isPending} onClick={test}>
          Test run
        </Button>
        {deployable ? (
          <Button variant="primary" loading={deploying} onClick={goLive}>
            {DEPLOY_TO_LIVE}
          </Button>
        ) : null}
      </>
    ),
    problem: problem ? (
      <p className={styles['problem']} role="alert">
        {problem}
      </p>
    ) : null,
  }
}

/** A draft's words, buttons and problem in one block, as the side panel has them. */
export function DraftActions({ useCase, viewer }: { useCase: UseCaseView; viewer: Viewer }) {
  const draft = useDraft(useCase, viewer)
  if (!draft) return null
  return (
    <div className={styles['draft']}>
      <p className="muted">{draft.words}</p>
      <div className={styles['draftButtons']}>{draft.buttons}</div>
      {draft.problem}
    </div>
  )
}
