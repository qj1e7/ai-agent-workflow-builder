import { displayName, usePeople } from '../../api/people'
import { useApproval, useMe, useModelOff, useTroubleshoot, useUseCase } from '../../api/queries'
import { isOperator } from '../../api/me'
import type { ApprovalView, Me, RunBlocksView, RunView, UseCaseView } from '../../api/types'
import { declineReasons, foundOf } from './decision'
import type { LiveRun } from './liveRun'
import { useRunBlocks } from '../../api/workflowQueries'
import { isFinished, planOf, stationsOf, type BlocksRan, type RunModel, type Station } from './runModel'
import { stageAnswers, type Answer } from './stageAnswers'
import { settledOf, stageFactsOf, triggerWords, type NameOf, type Settled, type StageFacts } from './words'
import type { TroubleshootingProps } from './Outcome'

export function approvalIdOf(run: RunView, model: RunModel): string | null {
  if (model.approvalId) return model.approvalId
  return 'approval' in run ? (run.approval?.approval_id ?? null) : null
}

export function useNameOf(model: RunModel): NameOf {
  const people = usePeople()
  return (id) => model.people[id] ?? displayName(people, id)
}

export { planOf }

export interface RunStory {
  readonly model: RunModel
  readonly me: Me | undefined
  readonly nameOf: NameOf
  readonly useCase: { readonly data: UseCaseView | undefined; readonly isLoading: boolean }
  readonly approvalId: string | null
  readonly approval: ApprovalView | undefined
  /** Where the run stands, for its pill and every word about its state. */
  readonly facts: StageFacts
  readonly stations: readonly Station[]
  readonly settled: Settled | null
  readonly arrivedLive: string | null
  readonly quick: readonly string[]
  /** The rows beside the troubleshooter's face while the run is not stopped. */
  readonly answers: readonly Answer[]
  readonly stopped: Pick<TroubleshootingProps, 'advice' | 'loading' | 'me' | 'reports' | 'nameOf' | 'modelOff'>
}

export interface StoryInputs {
  readonly run: Pick<RunView, 'run_id' | 'started_at'> & Partial<Pick<RunView, 'test'>>
  readonly live: Pick<LiveRun, 'shown' | 'head' | 'loadedUpTo'>
  readonly me: Me | undefined
  readonly nameOf: NameOf
  readonly useCase: UseCaseView | undefined
  readonly approval: ApprovalView | undefined
  readonly advice: TroubleshootingProps['advice']
  readonly adviceLoading: boolean
  readonly modelOff: boolean
  readonly now: Date
  /**
   * For a workflow of n8n blocks: the steps of the version the run ran, drawn once read, and which of its blocks ran, which colours
   * them only once the run shown has ended.
   */
  readonly ran?: (BlocksRan & Partial<Pick<RunBlocksView, 'plan' | 'blocks'>>) | null
}

/** The run's story from what was read: the pure part of useRunStory, so a card can be drawn from fixture events. */
export function storyOf({ run, live, me, nameOf, useCase, approval, advice, adviceLoading, modelOff, now, ran = null }: StoryInputs): Omit<RunStory, 'useCase' | 'approvalId'> {
  const { shown, head, loadedUpTo } = live
  const quick = declineReasons(useCase?.template)
  const steps = ran?.plan ? { plan: ran.plan, blocks: ran.blocks ?? [] } : useCase
  const stations = stationsOf(shown, planOf(steps), triggerWords(shown, useCase?.schedule ?? null, nameOf, run.started_at), isFinished(shown.phase) ? ran : null)
  const found = foundOf(head.found, approval?.found)
  return {
    model: shown,
    me,
    nameOf,
    approval,
    facts: { ...stageFactsOf(shown), test: run.test === true },
    stations,
    settled: settledOf(shown, nameOf, now, quick),
    arrivedLive: shown.spotSeq > loadedUpTo ? (stations.findLast((station) => station.state !== 'todo')?.key ?? null) : null,
    quick,
    answers: stageAnswers(shown, found, nameOf),
    stopped: {
      advice,
      loading: adviceLoading,
      me: me ? { id: me.id, name: me.display, operator: isOperator(me) } : undefined,
      reports: shown.reports,
      nameOf,
      modelOff,
    },
  }
}

/**
 * Everything the card, the panel and the page say about one run, read once from the run's own events and its workflow, so the
 * three never disagree (principle 7). The stage is the run's state in the words every screen shares.
 */
export function useRunStory(run: RunView, live: LiveRun): RunStory {
  const me = useMe().data
  const modelOff = useModelOff()
  const nameOf = useNameOf(live.head)
  const useCase = useUseCase(run.use_case_id)
  const approvalId = approvalIdOf(run, live.head)
  const waiting = live.shown.phase.state === 'awaiting_approval'
  const approval = useApproval(approvalId ?? '', { poll: waiting, enabled: approvalId !== null })
  const attempt = live.head.chat.filter((item) => item.kind === 'retried').length
  const troubleshoot = useTroubleshoot(run.run_id, live.shown.phase.state === 'failed' && live.head.phase.state === 'failed', attempt)
  const blocks = (useCase.data?.blocks?.length ?? 0) > 0
  const ran = useRunBlocks(blocks ? { runId: run.run_id, seq: run.last_seq, ended: isFinished(run) } : null).data ?? null
  const story = storyOf({ run, live, me, nameOf, useCase: useCase.data, approval: approval.data, advice: troubleshoot.data, adviceLoading: troubleshoot.isPending, modelOff, now: new Date(), ran })
  return { ...story, useCase, approvalId }
}
