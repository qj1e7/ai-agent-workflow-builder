import { useId, useState, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useCacheScope, useErrorWords } from '../../api/context'
import { pressOnce, useLatch } from '../../api/latch'
import { useDeployDrafted, useDeployPlanner, useDrafted, usePlannerDeploy, useSimulateAgain } from '../../api/draftedQueries'
import { keys } from '../../api/queries'
import type { DraftedWorkflowView, UseCaseView } from '../../api/types'
import { useUseCaseSimulateAgain, useUseCaseSimulation } from '../../api/workflowQueries'
import { Button, ButtonLink } from '../../ui/Button'
import { EditInN8n, InN8nActions } from '../drafted/DraftedCard'
import { DEPLOY_TO_LIVE, deployWords, draftedPath, IN_N8N_WORDS, newerRevisionWords, OPEN_THE_DRAFT } from '../drafted/drafted'
import { TestAgainButton } from '../home/HomeItem'
import type { Viewer } from './workflow'
import styles from './Workflows.module.css'

const DRAFT_WORDS = 'A draft. Deploy to live runs a test run first, which writes nothing.'
/**
 * Once its deploy's test run didn't pass, an Operator may test-run the draft again for a while (ADR 0061, amended 6 Dec 2026), and the
 * page says so. When the platform says Test run would make no run, its words say why, and Deploy to live tests it again.
 */
export const AFTER_A_FAILED_TEST = 'Open the run to see why. Test run tries it again and writes nothing.'
export const TEST_RUN = 'Test run'

/**
 * I6 (ADR 0061, amended 9 Dec 2026): Test run on a draft no deploy has moved tries it on practice systems again, in the sandbox n8n
 * only, once its last try finished and the platform says an Operator may start one. The result shows where the practice result
 * already is. Nothing when the platform says no try can start now, so the button is never shown dead (principle 9).
 */
function PracticeTestRun({ useCase, drafted, describedBy, onProblem }: { useCase: UseCaseView; drafted: DraftedWorkflowView | undefined; describedBy: string; onProblem: (problem: string | null) => void }) {
  const planner = useUseCaseSimulation(drafted ? '' : useCase.use_case_id).data
  const againPlanner = useUseCaseSimulateAgain(useCase.use_case_id)
  const againDrafted = useSimulateAgain(drafted?.drafted_id ?? '')
  const queryClient = useQueryClient()
  const scope = useCacheScope()
  const latch = useLatch()
  const words = useErrorWords()
  const simulation = drafted ? drafted.simulation : planner?.simulation
  if (!simulation || simulation.state !== 'done' || !simulation.can_try_again) return null
  const answers = {
    onSuccess: () => {
      onProblem(null)
      void queryClient.invalidateQueries({ queryKey: keys.useCaseSimulation(scope, useCase.use_case_id) })
    },
    onError: (error: unknown) => onProblem(words(error)),
  }
  const press = () =>
    drafted
      ? pressOnce(latch, (outcome) => againDrafted.mutate(drafted.revision, outcome), answers)
      : planner
        ? pressOnce(latch, (outcome) => againPlanner.mutate(planner.version, outcome), answers)
        : undefined
  return (
    <Button loading={againPlanner.isPending || againDrafted.isPending} onClick={press} aria-describedby={describedBy}>
      {TEST_RUN}
    </Button>
  )
}

interface Draft {
  /** The one sentence on where the draft stands: what Deploy to live does, or where its deploy stands. */
  readonly words: string
  /** The id the words' paragraph carries, so Test run is described by them. */
  readonly wordsId: string
  readonly buttons: ReactNode
  readonly problem: ReactNode
}

/**
 * A draft's own control: Deploy to live, the one way a draft goes live, and its test run, which Deploy to live runs first. Once that test
 * run didn't pass, Test run beside it tries the draft again while the platform says the press would start a run (`test_run_refused`),
 * and Deploy to live stays the main button. Once such a test run passed, the platform's words say a pass puts nothing live
 * (`test_run_passed`) in place of the failed deploy's (ADR 0061, amended 6 Dec 2026). A Planner
 * layout's press and reason are its set-up card's, and a draft a drafted workflow set up, as one whose deploy's test run failed, has
 * its drafted workflow's, each from the same read as its card, so a draft that can't be deployed says why here in place of the button.
 * The workflow reads On only once the platform answers that it is on. A page puts the buttons in its title row and the words under the
 * sentence, and the panel puts all three together in DraftActions. Null for anyone but an Operator, and for a draft nothing in n8n can start.
 *
 * W16h A1: an Operator with n8n access changes such a draft in the sandbox from here, with the card's own Edit in the sandbox, Done in
 * the sandbox and Stop editing. Done makes the draft's next revision, which this page doesn't draw, so the page then sends them to its
 * card, whose Deploy to live puts it into the same workflow.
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
  const wordsId = useId()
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

  const refused = useCase.test_run_refused ?? null
  const passed = failed ? (useCase.test_run_passed ?? null) : null
  const testAgain = failed && refused === null
  const problems = (
    problem ? (
      <p className={styles['problem']} role="alert">
        {problem}
      </p>
    ) : null
  )
  if (drafted && useCase.drafted_id && drafted.state === 'draft' && drafted.in_n8n) {
    return { words: IN_N8N_WORDS, wordsId, buttons: <InN8nActions view={drafted} onProblem={setProblem} />, problem: problems }
  }
  const moved = drafted && useCase.drafted_id ? (drafted.moved_revision ?? null) : null
  if (drafted && moved !== null && drafted.revision !== moved) {
    return {
      words: newerRevisionWords(drafted.revision),
      wordsId,
      buttons: (
        <ButtonLink variant="primary" to={draftedPath(drafted.drafted_id)}>
          {OPEN_THE_DRAFT}
        </ButtonLink>
      ),
      problem: problems,
    }
  }
  const edit = drafted && useCase.drafted_id && drafted.can_edit_in_n8n ? <EditInN8n view={drafted} onProblem={setProblem} /> : null
  return {
    words: said === '' ? DRAFT_WORDS : passed !== null && refused === null ? passed : failed ? `${said} ${refused ?? AFTER_A_FAILED_TEST}` : said,
    wordsId,
    buttons:
      deployable || edit ? (
        <>
          {deployable && testAgain ? <TestAgainButton useCaseId={useCase.use_case_id} label={TEST_RUN} primary={false} describedBy={wordsId} /> : null}
          {deployable && !failed ? <PracticeTestRun useCase={useCase} drafted={useCase.drafted_id ? drafted : undefined} describedBy={wordsId} onProblem={setProblem} /> : null}
          {edit}
          {deployable ? (
            <Button variant="primary" loading={deploying} onClick={goLive}>
              {DEPLOY_TO_LIVE}
            </Button>
          ) : null}
        </>
      ) : null,
    problem: problems,
  }
}

/** A draft's words, buttons and problem in one block, as the side panel has them. */
export function DraftActions({ useCase, viewer }: { useCase: UseCaseView; viewer: Viewer }) {
  const draft = useDraft(useCase, viewer)
  if (!draft) return null
  return (
    <div className={styles['draft']}>
      <p className="muted" id={draft.wordsId}>
        {draft.words}
      </p>
      <div className={styles['draftButtons']}>{draft.buttons}</div>
      {draft.problem}
    </div>
  )
}
