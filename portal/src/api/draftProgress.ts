import type { QueryClient } from '@tanstack/react-query'
import { sseFrames, type SseFrame } from './sse'
import type { Session, SignedFetch } from './session'
import type { DraftedWorkflowView } from './types'

type Progress = NonNullable<DraftedWorkflowView['progress']>
type DraftKey = readonly ['drafted', string, string]

const STAGES: Record<Progress['stage'], string> = {
  preparing: 'Preparing the draft',
  reading_request: 'Reading your request',
  searching_catalogue: 'Looking for available steps',
  checking_plan: 'Checking the plan',
  validating: 'Checking the workflow',
}

function progressOf(view: DraftedWorkflowView | undefined) {
  const progress = view?.progress
  return view?.state === 'drafting' && progress?.revision === view.revision && Number.isSafeInteger(progress.sequence) && Object.hasOwn(STAGES, progress.stage) ? progress : null
}

export function draftStage(view: DraftedWorkflowView): string | undefined {
  const progress = progressOf(view)
  return progress ? STAGES[progress.stage] : undefined
}

/** An in-flight status read can predate a stage that has already reached the card. */
export function draftSnapshot(previous: DraftedWorkflowView | undefined, next: DraftedWorkflowView): DraftedWorkflowView {
  const progress = progressOf(previous)
  return next.state === 'drafting' && previous?.drafted_id === next.drafted_id && progress?.revision === next.revision && progress.sequence >= (progressOf(next)?.sequence ?? -1)
    ? { ...next, progress } : next
}

function eventOf(frame: SseFrame, revision: number): Progress | 'complete' | null {
  if (frame.event !== 'stage' && frame.event !== 'complete') return null
  let data: Partial<Progress> | null
  try {
    data = JSON.parse(frame.data) as Partial<Progress> | null
  } catch {
    return null
  }
  if (data?.revision !== revision) return null
  if (frame.event === 'complete') return 'complete'
  const { sequence, stage } = data
  if (typeof sequence !== 'number' || !Number.isSafeInteger(sequence) || typeof stage !== 'string' || !Object.hasOwn(STAGES, stage)) return null
  return { revision, sequence, stage }
}

/** One connection per observed revision. React Query aborts it when its last reader goes away. */
export function draftProgressOptions(client: QueryClient, session: Session, fetch: SignedFetch, key: DraftKey, view: DraftedWorkflowView | undefined) {
  const [, user, id] = key
  const revision = view?.drafted_id === id ? progressOf(view)?.revision : undefined
  return {
    queryKey: ['draft-progress', user, id, revision] as const,
    enabled: revision !== undefined && id !== '',
    retry: false,
    staleTime: Infinity,
    gcTime: 0,
    queryFn: async ({ signal }: { signal: AbortSignal }) => {
      if (revision === undefined || session.cacheScope() !== user) return null
      try {
        const response = await fetch(`/api/v1/drafted-workflows/${encodeURIComponent(id)}/progress?revision=${revision}`, { signal, headers: { Accept: 'text/event-stream' } })
        if (!response.ok || !response.body || !response.headers.get('Content-Type')?.startsWith('text/event-stream')) return null
        for await (const frame of sseFrames(response.body, signal)) {
          const current = client.getQueryData<DraftedWorkflowView>(key)
          const progress = progressOf(current)
          if (signal.aborted || session.cacheScope() !== user || current?.drafted_id !== id || progress?.revision !== revision) break
          const event = eventOf(frame, revision)
          if (event === 'complete') {
            await client.invalidateQueries({ queryKey: key, exact: true })
            break
          }
          if (event && event.sequence > progress.sequence) client.setQueryData(key, { ...current, progress: event })
        }
      } catch {
        // The status query keeps polling the same draft if this server can't stream it.
      }
      return null
    },
  }
}
