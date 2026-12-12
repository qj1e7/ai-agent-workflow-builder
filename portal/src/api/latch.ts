import { useState } from 'react'

export interface Latch {
  /** Calls start unless an earlier start has not called its settled yet. */
  run(this: void, start: (settled: () => void) => void): void
}

/**
 * Lets one press start a request and drops the others until it settles. A button that guards on render state lets
 * two presses in one tick through, because the pending state draws a tick later.
 */
export function createLatch(): Latch {
  let busy = false
  return {
    run(start) {
      if (busy) return
      busy = true
      start(() => {
        busy = false
      })
    },
  }
}

export function useLatch(): Latch {
  return useState(createLatch)[0]
}

/** What a mutation calls back with. One shape for every press that goes through a latch. */
export interface Outcome<T = void> {
  onSuccess?: (value: T) => void
  onError?: (error: unknown) => void
  onSettled?: () => void
}

/**
 * Calls the outcome from the request's own promise, as in `(outcome) => whenAnswered(mutation.mutateAsync(input), outcome)`. Use it
 * when the answer draws the pressed button away: TanStack Query skips mutate()'s own callbacks once the component that called it
 * unmounts, so a tab the press opened would stay blank, or a new revision would never join the chat.
 */
export function whenAnswered<T>(request: Promise<T>, outcome: Outcome<T>): void {
  void request
    .then(
      (value) => outcome.onSuccess?.(value),
      (error: unknown) => outcome.onError?.(error),
    )
    .finally(() => outcome.onSettled?.())
}

/** Sends one request for a press and drops the others until the platform answers. The caller's onSettled still runs. */
export function pressOnce<T>(latch: Latch, send: (outcome: Outcome<T>) => void, outcome: Outcome<T>): void {
  latch.run((settled) =>
    send({
      ...outcome,
      onSettled: () => {
        settled()
        outcome.onSettled?.()
      },
    }),
  )
}
