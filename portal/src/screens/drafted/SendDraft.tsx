import { useRef, useState, type ReactNode } from 'react'
import { useErrorWords } from '../../api/context'
import type { SimulationView } from '../../api/types'
import { Button } from '../../ui/Button'
import type { MenuItem } from '../../ui/ActionMenu'
import { anywayWord, CHANGE, checkOf, CHECKING, FIX_IT, sendWord, sentLine, stopButton, trySend, TRY_AGAIN, type Check } from './send'

export interface SendWay {
  readonly simulation: SimulationView | null | undefined
  /** Nobody has to approve this version, so the one button deploys, and the line says it went live (ADR 0070, section 4). */
  readonly atOnce: boolean
  readonly start: (() => Promise<unknown>) | null
  readonly read: () => Promise<SimulationView | null | undefined>
  /** Asks for the deploy approval, or deploys when nobody has to approve it, by the calls Deploy to live makes. */
  readonly deploy: () => Promise<unknown>
  /** A fix this draft is offered, or null: Fix it for me on a change, Refine it on a drafted workflow. Null shows Change instead. */
  readonly fix: (() => Promise<unknown>) | null
  /** Null where nothing can be changed from here, so no dead button is drawn. */
  readonly change: (() => void) | null
  /**
   * Where a failed check has no fix and no Change that does anything (a live workflow's page, a Planner layout): the button to open the
   * copy in n8n, or null for none, and the words on who can help (ADR 0066, amended 13 Dec 2026, point 1). Ignored where `change` is set.
   */
  readonly noFix?: { readonly button: ReactNode; readonly words: string }
  readonly variant?: 'primary' | 'secondary'
  /** The one button waits, as the set-up card does until it knows the version it drew. */
  readonly disabled?: boolean
  /** A number the platform wouldn't take: the one button says so, in place of its word, and waits (ADR 0070, section 5). */
  readonly fixFirst?: string
  readonly describedBy?: string
}

export interface Send {
  /** The one line: Checking..., what practice showed once sent, or why nothing was sent. Null when there is nothing to say. */
  readonly line: string | null
  readonly working: boolean
  /** The press sent it, so the platform's own words about where it stands follow the line. */
  readonly sent: boolean
  readonly button: ReactNode
  /** Send anyway, or Deploy anyway, for a menu. Only while a practice result stopped the press. */
  readonly anyway: MenuItem | null
  readonly problem: string | null
  /** True while the one button is Change, so a page's More doesn't list it twice. */
  readonly changeIsButton: boolean
  /** True while the one button is Fix it, so the draft's own Fix it section doesn't draw a second. */
  readonly fixIsButton: boolean
}

/**
 * A draft's one button and its one line (ADR 0066, point 2). Send for approval, or Deploy to live when nobody has to approve it, tries the
 * version on practice copies first when it hasn't been tried. A failed case, or practice that gave no answer, sends nothing: the
 * button is then Fix it where a fix is offered, Try again when nothing was tried, else Change, and Send anyway sits in More.
 */
export function useSend(way: SendWay): Send {
  const words = useErrorWords()
  const [phase, setPhase] = useState<'idle' | 'checking' | 'sending' | 'fixing'>('idle')
  const [sent, setSent] = useState<string | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  // A press that had no practice result to go on. The page's own read may not show why, so the press's answer is kept.
  const [unsettled, setUnsettled] = useState<Check | null>(null)
  // One press at a time, even two in one tick, before the phase draws.
  const busy = useRef(false)
  const check = unsettled ?? checkOf(way.simulation)

  const run = (task: () => Promise<void>, next: 'sending' | 'fixing') => {
    if (busy.current) return
    busy.current = true
    setProblem(null)
    setPhase(next)
    task()
      .catch((error: unknown) => setProblem(words(error)))
      .finally(() => {
        busy.current = false
        setPhase('idle')
      })
  }
  const press = (anyway: boolean) =>
    way.disabled === true || way.fixFirst !== undefined
      ? undefined
      : run(async () => {
          const settleFirst = unsettled !== null
          setUnsettled(null)
          const result = await trySend({ simulation: way.simulation, start: way.start, read: way.read, deploy: way.deploy, anyway, settleFirst, onChecking: () => setPhase('checking') })
          setUnsettled(!result.sent && result.check?.kind === 'unsettled' ? result.check : null)
          setSent(result.sent ? sentLine(result.check, { atOnce: result.atOnce ?? way.atOnce, anyway, live: result.live }) : null)
        }, 'sending')

  const stopped = check?.stops === true && sent === null
  const kind = check && stopped ? stopButton(check, { fixOffered: way.fix !== null, canTryAgain: way.start !== null || way.simulation?.can_try_again === true }) : null
  const variant = way.variant ?? 'primary'
  const common = { variant, ...(way.describedBy ? { 'aria-describedby': way.describedBy } : {}) }

  let button: ReactNode = null
  if (sent === null) {
    if (kind === 'fix' && way.fix) {
      const fix = way.fix
      button = (
        <Button {...common} loading={phase === 'fixing'} onClick={() => run(async () => void (await fix()), 'fixing')}>
          {FIX_IT}
        </Button>
      )
    } else if (kind === 'change') {
      const change = way.change
      button = change ? (
        <Button {...common} onClick={change}>
          {CHANGE}
        </Button>
      ) : (
        (way.noFix?.button ?? null)
      )
    } else if (kind === 'again') {
      button = (
        <Button {...common} loading={phase !== 'idle'} onClick={() => press(false)}>
          {TRY_AGAIN}
        </Button>
      )
    } else {
      button = (
        <Button {...common} loading={phase !== 'idle'} disabled={way.disabled === true || way.fixFirst !== undefined} onClick={() => press(false)}>
          {way.fixFirst ?? sendWord(way.atOnce)}
        </Button>
      )
    }
  }
  const why = stopped && kind === 'change' && way.change === null ? (way.noFix?.words ?? '') : ''
  const line = phase === 'checking' ? CHECKING : sent !== null ? sent : stopped ? [check.line, why].filter(Boolean).join(' ') : null
  return {
    line,
    working: phase !== 'idle',
    sent: sent !== null,
    button,
    anyway: stopped ? { key: 'anyway', label: anywayWord(way.atOnce), onSelect: () => press(true) } : null,
    problem,
    changeIsButton: kind === 'change' && way.change !== null,
    fixIsButton: kind === 'fix',
  }
}
