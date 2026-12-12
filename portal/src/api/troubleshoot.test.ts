import troubleshooting from '@contracts/fixtures/troubleshooting/failure.json'
import { describe, expect, it } from 'vitest'
import { askAgainWhileN8nRuns } from './queries'
import type { TroubleshootingOut } from './types'

const ADVICE = troubleshooting as TroubleshootingOut
const withNext = (next: TroubleshootingOut['answers']['next']): TroubleshootingOut => ({ ...ADVICE, answers: { ...ADVICE.answers, next } })

describe('when the answers to a stop are read again', () => {
  it('reads again while n8n still runs the run, so Retry shows once n8n ends it', () => {
    expect(askAgainWhileN8nRuns(withNext('wait'))).toBeGreaterThan(0)
  })

  it('stands still for every other answer', () => {
    for (const next of ['retry', 'report', 'test_again', 'change'] as const) expect(askAgainWhileN8nRuns(withNext(next))).toBe(false)
    expect(askAgainWhileN8nRuns(undefined)).toBe(false)
  })
})
