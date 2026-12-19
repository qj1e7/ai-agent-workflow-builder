import type { PageId } from '../shell/routes'

/** A part of the app that a tour step points at, or the decision buttons its card keeps clear of. It marks itself with `tourMark`, where it is drawn. */
export type MarkedPlace = `rail-${PageId}` | 'home' | 'planner-box' | 'needs-you' | 'teams' | 'help' | 'menu' | 'person-menu' | 'what-it-can-do' | 'workflows' | 'workflow-row' | 'workflow-history' | 'decision'

export const tourMark = <P extends MarkedPlace>(place: P): { readonly 'data-tour': P } => ({ 'data-tour': place })
