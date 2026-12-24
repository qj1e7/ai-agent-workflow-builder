import type { DraftPress } from './plannerQueries'

const PREFIX = 'portal.planner.'
const uuid = (value: unknown): value is string => typeof value === 'string' && /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/.test(value)

export interface PlanReference {
  readonly chat: string
  readonly press: DraftPress | null
}

/** Persist only the opaque references required for an explicit refresh or receipt check. */
export function rememberPlan(scope: string, chat: string, press?: DraftPress) {
  if (!scope || !uuid(chat)) return
  if (press && (press.scope !== scope || press.body.chat !== chat || !uuid(press.key) || !uuid(press.body.plan_id) || !uuid(press.body.review_id))) return
  const reference = press ? {
    chat, key: press.key, plan_id: press.body.plan_id, revision: press.body.revision, review_id: press.body.review_id,
  } : { chat }
  try {
    window.sessionStorage.setItem(PREFIX + scope, JSON.stringify(reference))
  } catch {
    // Storage may be disabled. The in-memory chat still supports recovery.
  }
}

export function planReference(scope: string): PlanReference | null {
  if (!scope) return null
  try {
    const json = window.sessionStorage.getItem(PREFIX + scope)
    if (!json) return null
    const data: unknown = JSON.parse(json)
    if (!data || typeof data !== 'object' || !('chat' in data) || !uuid(data.chat)) return null
    const { chat } = data
    if (!('key' in data)) return { chat, press: null }
    if (!uuid(data.key) || !('plan_id' in data) || !uuid(data.plan_id) || !('review_id' in data) || !uuid(data.review_id)) return null
    if (!('revision' in data) || typeof data.revision !== 'number' || !Number.isSafeInteger(data.revision) || data.revision < 1) return null
    const body = { chat, plan_id: data.plan_id, revision: data.revision, review_id: data.review_id }
    return { chat, press: { key: data.key, scope, body } }
  } catch {
    return null
  }
}

/** A late answer can settle its own reference even when a different person now has the tab. */
export function settlePlan(scope: string, chat: string, result: 'active' | 'finished', key?: string) {
  const saved = planReference(scope)
  if (saved?.chat !== chat || saved.press?.key !== key) return
  if (result === 'finished') forgetPlan(scope)
  else rememberPlan(scope, chat)
}

export function forgetPlan(scope?: string) {
  try {
    const storage = window.sessionStorage
    if (scope !== undefined) {
      storage.removeItem(PREFIX + scope)
      return
    }
    for (let index = storage.length - 1; index >= 0; index--) {
      const key = storage.key(index)
      if (key?.startsWith(PREFIX)) storage.removeItem(key)
    }
  } catch {
    // A disabled storage area has no accessible references.
  }
}
