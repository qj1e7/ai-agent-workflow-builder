import { useState } from 'react'
import { ApiError } from '../../api/client'
import { useErrorWords } from '../../api/context'
import { useLatch } from '../../api/latch'
import { isOperator } from '../../api/me'
import { useDisplayName } from '../../api/people'
import { useMe, useModelOff, useTroubleshoot, useUseCase } from '../../api/queries'
import type { FailureReason, Me, UseCaseView } from '../../api/types'
import { useMoveWorkflow, useRereadWorkflow } from '../../api/workflowQueries'
import { Button } from '../../ui/Button'
import { IconPause, IconPlay } from '../../ui/icons'
import { useAfterPanelAction } from '../../ui/sidePanel'
import { Troubleshooting } from '../run/Outcome'
import { useWorkflowChange } from '../../api/changeQueries'
import { useDeployAgain } from '../../api/draftedQueries'
import { StatusBanner } from './Banner'
import { sandboxOf } from './sandboxChange'
import { StatusPills } from './Status'
import { bannerOf, changeProblem, changeWords, controlsOf, keysRenewed, lastRunWords, leftOutWords, missedRunsWords, movedBanner, NO_RUNS, nextRunWords, pressChange, REFRESH_MS, repositoriesMoved, rereadWhenOutOfDate, runsOnlyByHand, sentenceOf, viewerOf, type Banner, type LastRun } from './workflow'
import styles from './Workflows.module.css'
import { DraftActions } from './DraftActions'

/** A workflow in the side panel (spec 3.3): its status, its sentence, a stop's three answers with Retry, its last and next run, Open the run, and Pause or Resume. */
export function WorkflowPanel({ id, now }: { id: string; now: Date }) {
  const useCase = useUseCase(id, true, { poll: REFRESH_MS })
  const me = useMe()
  if (useCase.isError) {
    if (useCase.error instanceof ApiError && useCase.error.status === 404) return <p className="muted">That workflow isn’t here any more.</p>
    return (
      <p role="alert">
        The workflow could not be loaded. <Button onClick={() => void useCase.refetch()}>Try again</Button>
      </p>
    )
  }
  if (!useCase.data || !me.data) {
    return (
      <p className="muted" role="status">
        Loading the workflow
      </p>
    )
  }
  return <Summary useCase={useCase.data} me={me.data} now={now} />
}

/** The banner decides whether the workflow is stopped, so a paused one offers Resume here, never Retry, as on its page and row. */
function stopOf(useCase: UseCaseView, banner: Banner): (LastRun & { readonly reason: FailureReason }) | null {
  const last = useCase.last_run
  if (banner.tone !== 'bad' || last?.state !== 'failed' || last.reason === null) return null
  return { ...last, reason: last.reason }
}

function Summary({ useCase, me, now }: { useCase: UseCaseView; me: Me; now: Date }) {
  const nameOf = useDisplayName()
  const modelOff = useModelOff()
  const outside = useCase.state === 'changed_outside'
  // Only the drift mark's words depend on whether a sandbox n8n is linked.
  const sandbox = sandboxOf(useWorkflowChange(useCase.use_case_id, { enabled: outside }))
  const again = useDeployAgain(useCase.use_case_id, outside)
  const viewer = viewerOf(me)
  const page = bannerOf({ useCase, viewer, now, nameOf, sandbox: sandbox.kind === 'offered' })
  // A system that moved gets the page's own banner, so the panel names the same next step.
  const whole = outside && !again.isError ? movedBanner(page, again.data ?? null, useCase.changed_outside ?? [], viewer) : page
  const stopped = stopOf(useCase, whole)
  const troubleshoot = useTroubleshoot(stopped?.run_id ?? '', stopped !== null, 0)
  // Resume is beside Pause, so the banner leaves it out. One primary action for the state.
  // Undo, Save the schedule again, Put back and Deploy to live again are on the workflow's page, so the panel shows none that it can't run.
  const kind = whole.action?.kind
  const quiet = kind === 'resume' || kind === 'undo' || kind === 'resave' || kind === 'putback' || kind === 'deployagain' ? { ...whole, action: null } : whole
  // A write that no longer fits leads here as on the page, and its fix is on the page, so the panel says only what no longer fits (principle 7).
  const banner = useCase.live_check && useCase.state === 'on' ? { tone: useCase.live_check.stopped_run_id ? ('bad' as const) : ('wait' as const), text: useCase.live_check.words, action: null } : quiet
  return (
    <>
      <div>
        <StatusPills useCase={useCase} />
      </div>
      <p>{sentenceOf(useCase)}</p>
      {leftOutWords(useCase) ? <p className="muted">{leftOutWords(useCase)}</p> : null}
      {repositoriesMoved(useCase).map((moved) => (
        <p key={moved} className="muted">
          {moved}
        </p>
      ))}
      {missedRunsWords(useCase) ? <p className="muted">{missedRunsWords(useCase)}</p> : null}
      <StatusBanner banner={banner} resuming={false} onResume={() => undefined} />
      {stopped ? (
        <Troubleshooting
          runId={stopped.run_id}
          useCaseId={useCase.use_case_id}
          failure={{ state: 'failed', stage: 'working', reason: stopped.reason, retryable: stopped.retryable, message: '' }}
          advice={troubleshoot.data}
          loading={troubleshoot.isPending}
          me={{ id: me.id, name: me.display, operator: isOperator(me) }}
          reports={[]}
          nameOf={nameOf}
          modelOff={modelOff}
        />
      ) : null}
      <dl className={styles['factrows']}>
        <div>
          <dt>Last run</dt>
          <dd>{lastRunWords(useCase, now, nameOf) ?? NO_RUNS}</dd>
        </div>
        {/* A workflow that runs only on Run now has no next run, as its page's When says. */}
        {runsOnlyByHand(useCase) ? null : (
          <div>
            <dt>Next run</dt>
            <dd>{nextRunWords(useCase, now)}</dd>
          </div>
        )}
        {keysRenewed(useCase, now).map((key) => (
          <div key={key.system}>
            <dt>{key.system}</dt>
            <dd>{key.words}</dd>
          </div>
        ))}
      </dl>
      <div className={styles['panelBtns']}>
        <PauseOrResume useCase={useCase} me={me} now={now} />
        <DraftActions useCase={useCase} viewer={viewerOf(me)} />
      </div>
    </>
  )
}

/** Only an Operator pauses or resumes, and the Software watchlist is paused on its own page. Nobody else sees a button. */
function PauseOrResume({ useCase, me, now }: { useCase: UseCaseView; me: Me; now: Date }) {
  const move = useMoveWorkflow()
  const reread = useRereadWorkflow()
  const changes = useLatch()
  const words = useErrorWords()
  const backToTop = useAfterPanelAction()
  const [said, setSaid] = useState<string | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const controls = controlsOf(useCase, viewerOf(me))
  const what = controls.includes('pause') ? 'pause' : controls.includes('resume') ? 'resume' : null
  if (what === null) return null

  const press = () =>
    pressChange(changes, (outcome) => move.mutate({ move: what, useCaseId: useCase.use_case_id }, outcome), {
      onSuccess: (view: UseCaseView) => {
        setProblem(null)
        setSaid(changeWords(what, view, now))
        backToTop?.()
      },
      onError: (error) => {
        rereadWhenOutOfDate(useCase.use_case_id, () => undefined, reread)(what)(error)
        setSaid(null)
        setProblem(changeProblem(what, useCase.name, error, words))
      },
    })

  return (
    <>
      <Button icon={what === 'pause' ? IconPause : IconPlay} loading={move.isPending} onClick={press}>
        {what === 'pause' ? 'Pause' : 'Resume'}
      </Button>
      <p className="visually-hidden" role="status">
        {said ?? ''}
      </p>
      {problem ? (
        <p className={styles['problem']} role="alert">
          {problem}
        </p>
      ) : null}
    </>
  )
}
