import { useId, useState, type ReactNode } from 'react'
import { useDeployDrafted, useDeployPlanner, useDrafted, usePlannerDeploy, useRefine, useSimulateAgain } from '../../api/draftedQueries'
import type { UseCaseView } from '../../api/types'
import { useUseCaseSimulateAgain, useUseCaseSimulation } from '../../api/workflowQueries'
import type { MenuItem } from '../../ui/ActionMenu'
import { ButtonLink } from '../../ui/Button'
import { CheckLines, failingChecks } from '../drafted/ChecksBeforeDeploy'
import { EditInN8n, InN8nActions } from '../drafted/DraftedCard'
import { deployWords, draftedPath, goesAtOnce, IN_N8N_WORDS, inN8nWords, newerRevisionWords, OPEN_THE_DRAFT } from '../drafted/drafted'
import { useSend } from '../drafted/SendDraft'
import { ASK_N8N_ACCESS, CHECK_AGAIN, PLATFORM_TEAM_FIXES } from '../drafted/send'
import { TestAgainButton } from '../home/HomeItem'
import type { Viewer } from './workflow'
import styles from './Workflows.module.css'
import { SetN8nPasswordAfter } from './N8nLoginHint'

/**
 * Once its deploy's check on the real systems didn't pass, an Operator may check the draft again for a while (ADR 0061, amended 6
 * Dec 2026), and the page says so. When the platform says Check again would make no run, its words say why, and sending checks it again.
 */
export const AFTER_A_FAILED_TEST = 'Open the run to see why. Check again tries it again and writes nothing.'

interface Draft {
  /** The one sentence on where the draft stands: the check's line, what sending does, or where its deploy stands. */
  readonly words: string
  /** The id the words' paragraph carries, so the button is described by them. */
  readonly wordsId: string
  /** The checks that failed, while the words say to fix them first. */
  readonly checks: ReactNode
  readonly buttons: ReactNode
  readonly problem: ReactNode
  /** Send anyway, or Deploy anyway, for the page's More menu, while a practice result stopped the press. */
  readonly anyway: MenuItem | null
  /** Whether the one button is Change, so More doesn't list it again. */
  readonly changeIsButton: boolean
}

/**
 * A draft's one button (ADR 0066, point 2): Send for approval, or Deploy to live while approval is off. A press tries the version on
 * practice copies first when it hasn't been tried, then asks for the deploy approval or deploys, by the calls Deploy to live made
 * before. The one line says what practice showed and nothing more. When a case failed, or nothing was tried, nothing is sent, and the
 * button is Fix it (where a fix is offered), Try again or Change, with Send anyway in More. Once the deploy's check on the real
 * systems didn't pass, the button is Check again, which runs it again with no new approval while the platform says it would (ADR 0061,
 * amended 6 Dec 2026), and after that the draft is sent again. A Planner layout's press and reason are its set-up card's, and a draft a
 * drafted workflow set up has its drafted workflow's, each from the same read as its card, so a draft that can't be sent says why here
 * in place of the button. The workflow reads Live only once the platform answers that it is. A page puts the buttons in its title row
 * and the words under the sentence, and the panel puts all three together in DraftActions. Null for anyone but an Operator, and for a
 * draft nothing in n8n can start.
 *
 * W16h A1: an Operator with n8n access changes such a draft in n8n from here, with the card's own Edit and Done buttons. Done makes
 * the draft's next revision, which this page doesn't draw, so the page then sends them to its card.
 */
export function useDraft(useCase: UseCaseView, viewer: Viewer): Draft | null {
  const isDraft = useCase.state === 'draft' && viewer.operator
  const draftedId = isDraft ? (useCase.drafted_id ?? '') : ''
  const draftedQuery = useDrafted(draftedId)
  const drafted = draftedQuery.data
  const deployDrafted = useDeployDrafted(draftedId)
  const deployPlanner = useDeployPlanner(useCase.use_case_id)
  const refine = useRefine(draftedId)
  const simulateDrafted = useSimulateAgain(draftedId)
  const simulateLayout = useUseCaseSimulateAgain(useCase.use_case_id)
  const planner = usePlannerDeploy(useCase.use_case_id, isDraft && !useCase.drafted_id).data
  const layoutPractice = useUseCaseSimulation(isDraft && !useCase.drafted_id ? useCase.use_case_id : '')
  const [problem, setProblem] = useState<string | null>(null)
  const wordsId = useId()
  const viaDrafted = Boolean(useCase.drafted_id)
  const way = viaDrafted ? drafted : planner
  const simulation = viaDrafted ? drafted?.simulation : layoutPractice.data?.simulation
  const refinement = drafted?.refinement
  const offered = viaDrafted && refinement?.state === 'offered' && refinement.can_start
  const send = useSend({
    simulation,
    atOnce: way ? goesAtOnce(way) : false,
    start: !simulation?.can_try_again
      ? null
      : viaDrafted && drafted
        ? () => simulateDrafted.mutateAsync(drafted.revision)
        : layoutPractice.data
          ? () => simulateLayout.mutateAsync(layoutPractice.data.version)
          : null,
    read: viaDrafted ? () => draftedQuery.refetch().then((read) => read.data?.simulation) : () => layoutPractice.refetch().then((read) => read.data?.simulation),
    deploy: () =>
      viaDrafted && drafted ? deployDrafted.mutateAsync({ revision: drafted.revision, digest: useCase.digest ?? null }) : deployPlanner.mutateAsync(useCase.digest ?? null),
    fix: offered && drafted ? () => refine.mutateAsync(drafted.revision) : null,
    // A failed check here is fixed in n8n where this person may open the copy, else by whoever can (ADR 0066, amended 13 Dec 2026, point 1).
    // The page's Change only changes the schedule, so it is no way to fix a step.
    change: null,
    noFix: { button: null, words: !viaDrafted ? PLATFORM_TEAM_FIXES : drafted?.can_edit_in_n8n ? '' : ASK_N8N_ACCESS },
    describedBy: wordsId,
  })
  if (useCase.state !== 'draft' || !viewer.operator || useCase.start_refused) return null
  const deployable = way?.can_deploy === true
  const failed = way?.deploy?.state === 'test_failed' && deployable
  const said = way ? deployWords(way) : ''

  const refused = useCase.test_run_refused ?? null
  const passed = failed ? (useCase.test_run_passed ?? null) : null
  // A pass puts nothing live: the draft stays a Draft and its button is Send for approval again (ADR 0066, amended 13 Dec 2026, point 2).
  const checkAgain = failed && refused === null && passed === null
  const wrong = problem || send.problem ? (problem ?? send.problem) : null
  const problems = wrong ? (
    <p className={styles['problem']} role="alert">
      {wrong}
      <SetN8nPasswordAfter problem={wrong} />
    </p>
  ) : null
  if (drafted && viaDrafted && drafted.state === 'draft' && drafted.in_n8n) {
    return { words: inN8nWords(drafted) ?? IN_N8N_WORDS, wordsId, checks: null, buttons: <InN8nActions view={drafted} onProblem={setProblem} />, problem: problems, anyway: null, changeIsButton: false }
  }
  const moved = drafted && viaDrafted ? (drafted.moved_revision ?? null) : null
  if (drafted && moved !== null && drafted.revision !== moved) {
    return {
      words: newerRevisionWords(drafted.revision),
      wordsId,
      checks: null,
      buttons: (
        <ButtonLink variant="primary" to={draftedPath(drafted.drafted_id)}>
          {OPEN_THE_DRAFT}
        </ButtonLink>
      ),
      problem: problems,
      anyway: null,
      changeIsButton: false,
    }
  }
  const edit = drafted && viaDrafted && drafted.can_edit_in_n8n ? <EditInN8n view={drafted} onProblem={setProblem} /> : null
  const failing = way && !deployable && (!drafted || drafted.state === 'draft') ? failingChecks(way.checks ?? []) : []
  const delivered = passed !== null && refused === null ? passed : failed ? `${said} ${refused ?? AFTER_A_FAILED_TEST}` : said
  return {
    words: failed ? delivered : send.sent ? [send.line, said].filter(Boolean).join(' ') : (send.line ?? said),
    wordsId,
    checks: failing.length > 0 ? <CheckLines checks={failing} /> : null,
    buttons:
      deployable || edit ? (
        <>
          {edit}
          {deployable ? checkAgain ? <TestAgainButton useCaseId={useCase.use_case_id} label={CHECK_AGAIN} primary describedBy={wordsId} /> : send.button : null}
        </>
      ) : null,
    problem: problems,
    anyway: deployable && !checkAgain ? send.anyway : null,
    changeIsButton: deployable && !checkAgain && send.changeIsButton,
  }
}

/** A draft's words, buttons and problem in one block, as the side panel has them. */
export function DraftActions({ useCase, viewer }: { useCase: UseCaseView; viewer: Viewer }) {
  const draft = useDraft(useCase, viewer)
  if (!draft) return null
  return (
    <div className={styles['draft']}>
      <p className="muted" id={draft.wordsId} hidden={draft.words === ''}>
        {draft.words}
      </p>
      {draft.checks}
      <div className={styles['draftButtons']}>{draft.buttons}</div>
      {draft.problem}
    </div>
  )
}
