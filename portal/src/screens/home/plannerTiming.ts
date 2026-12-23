import type { DraftedWorkflowView, PlannerReply } from '../../api/types'

export function recordFeedback(pressed: number | null): void {
  measure('planner.feedback', pressed, 'waiting')
}

export function recordReply(pressed: number | null, reply: Pick<PlannerReply, 'answer'>): void {
  measure('planner.response', pressed, reply.answer)
  // Count the first visible result after loading. This measures
  // time to content. Whether it solved the task still needs a user check.
  if (!['draft_started', 'didnt_follow', 'offline'].includes(reply.answer)) {
    measure('planner.actionable', pressed, reply.answer)
  }
}

export function recordDraft(pressed: number | null, revision: number, view: Pick<DraftedWorkflowView, 'revision' | 'state'> | undefined): void {
  if (view?.revision === revision && (view.state === 'draft' || view.state === 'not_drafted')) {
    measure('planner.draft', pressed, view.state)
    if (view.state === 'draft') measure('planner.actionable', pressed, view.state)
  }
}

/** Local User Timing only. Never attach words, identifiers or a copy of an API response. */
function measure(name: 'planner.feedback' | 'planner.response' | 'planner.actionable' | 'planner.draft', pressed: number | null, route: string): void {
  const clock = globalThis.performance
  if (pressed === null || !clock?.measure || !clock.getEntriesByName || !clock.clearMeasures) return
  const start = pressed - clock.timeOrigin
  if (!Number.isFinite(start) || start < 0) return
  try {
    const recent = clock.getEntriesByName(name, 'measure')
    // Returning to Home remounts the whole conversation. Keep the first observation of each press.
    if (recent.some(entry => entry.startTime === start)) return
    if (recent.length >= 64) clock.clearMeasures(name)
    clock.measure(name, { start, detail: { route } })
  } catch {
    // Older browsers may only support named marks. The answer must still render.
  }
}
