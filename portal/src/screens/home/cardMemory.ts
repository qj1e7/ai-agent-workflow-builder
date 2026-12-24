import { createContext } from 'react'
import type { draftWrites, Form, When } from './card'
import type { Phase as EditPhase, Picks } from './edit'
import type { Phase } from './SetupCard'
import type { ChangeFeedback } from '../software/removal'

/**
 * Whether a set-up card keeps itself as a draft once it leaves the chat. The card they asked for does, and one offered instead once
 * they changed something on it. A card whose request Build it with any n8n block handed to the drafter never does, since the drafted
 * workflow carries the request.
 */
export type Keeping = 'keeps' | 'unpicked' | 'handed_over' | 'updated'

/** An id is allocated before the request. Only the latest response confirms a save. */
export type DraftSave = { kind: 'saving' } | { kind: 'saved'; retry?: boolean } | { kind: 'failed'; full: boolean; reason: string }

/** Where a set-up card is when its page is left: what is on it, the draft it keeps, and whether it is still open. */
export interface CardKept {
  readonly form: Form
  readonly draft: string | null
  readonly phase: Phase
  readonly keeping: Keeping
  readonly edited?: boolean
  /** An unfinished choice belongs to this chat. Its checked replacement continues the same draft in save order. */
  readonly schedule?: { readonly pending: When | null; readonly writes: ReturnType<typeof draftWrites> } | null
  /** A read project kept on this card. Never a permission or a write destination. */
  readonly keptSource?: string | null
}

/** Where an edit card is when its page is left: what they picked, and whether they saved, undid or backed out. */
export interface EditKept {
  readonly picks: Picks
  readonly phase: EditPhase
}

interface Slot<T> {
  readonly kept: () => T | undefined
  readonly keep: (kept: T) => void
}

/** A value that can be watched: the card sets it as it changes, and the lead above it follows. */
export interface Watched<T> {
  readonly get: () => T | undefined
  readonly set: (next: T) => void
  readonly subscribe: (listen: () => void) => () => void
}

function watched<T>(): Watched<T> {
  let value: T | undefined
  const listeners = new Set<() => void>()
  return {
    get: () => value,
    set: (next) => {
      if (next === value) return
      value = next
      for (const listen of [...listeners]) listen()
    },
    subscribe: (listen) => {
      listeners.add(listen)
      return () => listeners.delete(listen)
    },
  }
}

const unwatched = <T,>(): Watched<T> => ({ get: () => undefined, set: () => undefined, subscribe: () => () => undefined })

function slot<T>(): Slot<T> {
  let kept: T | undefined
  return {
    kept: () => kept,
    keep: (next) => {
      kept = next
    },
  }
}

/**
 * The chat keeps its conversation across pages, but a card is drawn again when Home comes back. This hands the card what it
 * had, so it carries on with the same draft and never turns on twice, and an edit card keeps its Undo. One message keeps the
 * same memory for as long as the chat does.
 */
export interface CardMemory extends Slot<CardKept | undefined> {
  readonly edit: Slot<EditKept>
  /** Whether this answer has already shown its item beside the chat, so coming back to the chat never opens it again. */
  readonly beside: Slot<true>
  /** The run a run card follows, so it keeps following it after a retry takes the run off the stopped list. */
  readonly run: Slot<string>
  /** The requests approval cards follow, so each keeps its record after a decision takes it off the waiting list. */
  readonly approvals: Slot<readonly RequestRef[]>
  /** What each row of a remove card last said, by software id, so its Undo is still there when Home comes back. */
  readonly removals: Slot<Readonly<Record<string, ChangeFeedback['notice']>>>
  /** The workflow “explain it” meant when the answer arrived, or null for none, so the card doesn't change as the side panel does. */
  readonly focus: Slot<string | null>
  /** Saves an open set-up card as a draft now. New chat waits for it, and keeps the chat when it rejects. */
  readonly flush: Slot<() => Promise<void>>
  readonly save: Watched<DraftSave>
  /** How many parts of the set-up card are open, which the lead above the card reads, so the line and the footer never disagree. */
  readonly open: Watched<number>
}

/** One request a card follows: the run it opens as, and its approval, or null until the run names it. */
export interface RequestRef {
  readonly approvalId: string | null
  readonly runId: string
}

export function newCardMemory(): CardMemory {
  return { ...slot<CardKept | undefined>(), edit: slot<EditKept>(), beside: slot<true>(), run: slot<string>(), approvals: slot<readonly RequestRef[]>(), removals: slot<Readonly<Record<string, ChangeFeedback['notice']>>>(), focus: slot<string | null>(), flush: slot<() => Promise<void>>(), save: watched<DraftSave>(), open: watched<number>() }
}

const forgets = <T,>(): Slot<T> => ({ kept: () => undefined, keep: () => undefined })

export const NO_MEMORY: CardMemory = { ...forgets<CardKept | undefined>(), edit: forgets<EditKept>(), beside: forgets<true>(), run: forgets<string>(), approvals: forgets<readonly RequestRef[]>(), removals: forgets<Readonly<Record<string, ChangeFeedback['notice']>>>(), focus: forgets<string | null>(), flush: forgets<() => Promise<void>>(), save: unwatched<DraftSave>(), open: unwatched<number>() }

/** Only a correction of the same plan can inherit a confirmed search or a schedule draft. */
export const PriorPlan = createContext<CardKept | undefined>(undefined)

export const CardMemoryContext = createContext<CardMemory>(NO_MEMORY)
