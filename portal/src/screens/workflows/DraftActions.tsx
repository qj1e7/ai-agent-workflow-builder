import { useState, type ReactNode } from 'react'
import { useErrorWords } from '../../api/context'
import { pressOnce, useLatch } from '../../api/latch'
import { useDeployDrafted, useDeployPlanner, useDrafted, usePlannerDeploy } from '../../api/draftedQueries'
import type { UseCaseView } from '../../api/types'
import { Button } from '../../ui/Button'
import { DEPLOY_TO_LIVE, deployWords } from '../drafted/drafted'
import type { Viewer } from './workflow'
import styles from './Workflows.module.css'

const DRAFT_WORDS = 'A draft. Deploy to live runs a test run first, which writes nothing.'
/** Only Deploy to live tests a draft (ADR 0061), so once its deploy's test run didn't pass the page says how to see why and test again (W16c). */
const AFTER_A_FAILED_TEST = 'Open the run to see why it stopped. Deploy to live runs a new test run, which writes nothing.'

interface Draft {
  /** The one sentence on where the draft stands: what Deploy to live does, or where its deploy stands. */
  readonly words: string
  readonly buttons: ReactNode
  readonly problem: ReactNode
}

/**
 * A draft's own control: Deploy to live, the one way a draft goes live, and the one test run a draft has (ADR 0061). A Planner
 * layout's press and reason are its set-up card's, and a draft a drafted workflow set up, as one whose deploy's test run failed, has
 * its drafted workflow's, each from the same read as its card, so a draft that can't be deployed says why here in place of the button.
 * The workflow reads On only once the platform answers that it is on. A page puts the buttons in its title row and the words under the
 * sentence, and the panel puts all three together in DraftActions. Null for anyone but an Operator, and for a draft nothing in n8n can start.
 */
export function useDraft(useCase: UseCaseView, viewer: Viewer): Draft | null {
  const draftedId = useCase.state === 'draft' && viewer.operator ? (useCase.drafted_id ?? '') : ''
  const drafted = useDrafted(draftedId).data
  const deployDrafted = useDeployDrafted(draftedId)
  const deployPlanner = useDeployPlanner(useCase.use_case_id)
  const planner = usePlannerDeploy(useCase.use_case_id, useCase.state === 'draft' && viewer.operator && !useCase.drafted_id).data
  const latch = useLatch()
  const words = useErrorWords()
  const [problem, setProblem] = useState<string | null>(null)
  if (useCase.state !== 'draft' || !viewer.operator || useCase.start_refused) return null
  const way = useCase.drafted_id ? drafted : planner
  const deployable = way?.can_deploy === true
  const failed = way?.deploy?.state === 'test_failed' && deployable
  const said = way ? deployWords(way) : ''
  const deploying = deployDrafted.isPending || deployPlanner.isPending

  const answers = { onSuccess: () => setProblem(null), onError: (error: unknown) => setProblem(words(error)) }
  const goLive = () =>
    drafted && useCase.drafted_id
      ? pressOnce(latch, (outcome) => deployDrafted.mutate({ revision: drafted.revision, digest: useCase.digest ?? null }, outcome), answers)
      : pressOnce(latch, (outcome) => deployPlanner.mutate(useCase.digest ?? null, outcome), answers)

  return {
    words: said === '' ? DRAFT_WORDS : failed ? `${said} ${AFTER_A_FAILED_TEST}` : said,
    buttons: deployable ? (
      <Button variant="primary" loading={deploying} onClick={goLive}>
        {DEPLOY_TO_LIVE}
      </Button>
    ) : null,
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
