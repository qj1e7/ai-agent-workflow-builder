import { describe, expect, it, vi } from 'vitest'
import simulated from '../../../../contracts/fixtures/builder/drafted.simulated.json'
import type { DraftedWorkflowView, SimulationView } from '../../api/types'
import { anywayWord, checkOf, needsPractice, NO_RESULT, sendWord, sentLine, STILL_RUNNING, stopButton, trySend, type SendDeps } from './send'

const SIM = (simulated as DraftedWorkflowView).simulation as SimulationView
const passedCases = SIM.cases.filter((one) => one.verdict === 'passed')
const CLEAR: SimulationView = { ...SIM, cases: passedCases, tried: passedCases.length, passed: passedCases.length, not_tried: [], can_try_again: false }
const NEVER_RAN: SimulationView = { ...CLEAR, not_tried: [{ block: 'Send to the HR API', why: 'It calls a real address.' }] }
const NONE: SimulationView = { ...CLEAR, state: 'unavailable', cases: [], tried: 0, passed: 0 }
const FAILED: SimulationView = { ...SIM, can_try_again: false }
const SILENT: SimulationView = { ...CLEAR, state: 'not_run', cases: [], tried: 0, passed: 0, said: 'No answer.', can_try_again: true }
const NEVER_TRIED: SimulationView = { ...CLEAR, state: 'not_started', cases: [], tried: 0, passed: 0, can_try_again: true }
const RUNNING: SimulationView = { ...CLEAR, state: 'running', cases: [], tried: 0, passed: 0 }

describe('the words of the one button', () => {
  it('is Send for approval when an Approver has to approve it, and Deploy to live when nobody does', () => {
    expect(sendWord(false)).toBe('Send for approval')
    expect(sendWord(true)).toBe('Deploy to live')
    expect(anywayWord(false)).toBe('Send anyway')
    expect(anywayWord(true)).toBe('Deploy anyway')
  })
})

describe('what practice showed', () => {
  it('claims a pass only when every case passed and every step ran', () => {
    expect(checkOf(CLEAR)).toMatchObject({ kind: 'ok', line: 'Worked on practice copies.', stops: false })
  })

  it('leads with a step that never ran, and earns no tick', () => {
    expect(checkOf(NEVER_RAN)).toMatchObject({ kind: 'untried', line: 'Not every step was tried: “Send to the HR API” never ran.', stops: false })
  })

  it('says practice isn’t set up, and still sends', () => {
    expect(checkOf(NONE)).toMatchObject({ kind: 'none', line: 'Practice copies aren’t set up here, so nothing was tried.', stops: false })
  })

  it('stops at a failed case and names it', () => {
    const check = checkOf(FAILED)
    expect(check).toMatchObject({ kind: 'failed', stops: true })
    expect(check?.line).toMatch(/^Check failed at .+\.$/)
  })

  it('stops when the copies gave no answer, or no case could be tried', () => {
    expect(checkOf(SILENT)).toMatchObject({ kind: 'silent', line: 'The practice copies didn’t answer, so nothing was tried.', stops: true })
    expect(checkOf({ ...CLEAR, cases: [], tried: 0, passed: 0 })?.kind).toBe('silent')
  })

  it('has nothing to say before it was tried, while it is tried, or while a setting is missing', () => {
    for (const state of ['not_started', 'running', 'waiting'] as const) expect(checkOf({ ...CLEAR, state })).toBeNull()
    expect(checkOf(null)).toBeNull()
  })
})

describe('the line once it was sent', () => {
  const ok = checkOf(CLEAR)
  it('says where it went, after what practice showed', () => {
    expect(sentLine(ok, { atOnce: false, anyway: false })).toBe('Worked on practice copies. Sent to Approvers.')
    expect(sentLine(checkOf(NEVER_RAN), { atOnce: false, anyway: false })).toBe('Not every step was tried: “Send to the HR API” never ran. Sent to Approvers.')
    expect(sentLine(checkOf(NONE), { atOnce: false, anyway: false })).toBe('Practice copies aren’t set up here, so nothing was tried. Sent to Approvers.')
  })

  it('says it was sent anyway after a failed check', () => {
    expect(sentLine(checkOf(FAILED), { atOnce: false, anyway: true })).toMatch(/^Check failed at .+\. Sent to Approvers anyway\.$/)
  })

  it('says it is live only once the platform says so, with approval off', () => {
    expect(sentLine(ok, { atOnce: true, anyway: false, live: true })).toBe('Worked on practice copies. It is live now.')
    expect(sentLine(ok, { atOnce: true, anyway: false })).toBe('Worked on practice copies. It goes live once its check passes.')
  })
})

describe('the button when nothing was sent', () => {
  it('is Fix it where a fix is offered, Try again when nothing was tried, else Change', () => {
    const failed = checkOf(FAILED)!
    const silent = checkOf(SILENT)!
    expect(stopButton(failed, { fixOffered: true, canTryAgain: false })).toBe('fix')
    expect(stopButton(failed, { fixOffered: false, canTryAgain: false })).toBe('change')
    expect(stopButton(silent, { fixOffered: true, canTryAgain: true })).toBe('again')
    expect(stopButton(silent, { fixOffered: false, canTryAgain: false }), 'no dead Try again').toBe('change')
  })
})

describe('whether a press tries practice first', () => {
  it('does when it was never tried, gave no answer, or is going, and not when it has a result', () => {
    expect(needsPractice(NEVER_TRIED)).toBe(true)
    expect(needsPractice(SILENT)).toBe(true)
    expect(needsPractice(RUNNING)).toBe(true)
    expect(needsPractice({ ...NEVER_TRIED, can_try_again: false })).toBe(false)
    for (const done of [CLEAR, NEVER_RAN, NONE, FAILED]) expect(needsPractice(done)).toBe(false)
    expect(needsPractice(undefined)).toBe(false)
  })
})

describe('one press', () => {
  const deps = (over: Partial<SendDeps>): SendDeps & { deploy: ReturnType<typeof vi.fn>; start: ReturnType<typeof vi.fn>; read: ReturnType<typeof vi.fn> } =>
    ({ simulation: CLEAR, start: vi.fn(() => Promise.resolve()), read: vi.fn(() => Promise.resolve(CLEAR)), deploy: vi.fn(() => Promise.resolve({ deploy: { state: 'waiting' } })), wait: () => Promise.resolve(), ...over }) as never

  it('deploys at once when this version already passed, without trying it again', async () => {
    const d = deps({})
    expect(await trySend(d)).toMatchObject({ check: { kind: 'ok' }, sent: true, live: false })
    expect(d.start).not.toHaveBeenCalled()
    expect(d.deploy).toHaveBeenCalledOnce()
  })

  it('tries it first when it never was, waits for the answer, and deploys on a pass', async () => {
    const running = RUNNING
    const read = vi.fn().mockResolvedValueOnce(running).mockResolvedValueOnce(running).mockResolvedValue(CLEAR)
    const checking = vi.fn()
    const d = deps({ simulation: NEVER_TRIED, read, onChecking: checking })
    const result = await trySend(d)
    expect(checking).toHaveBeenCalledOnce()
    expect(d.start).toHaveBeenCalledOnce()
    expect(read.mock.calls.length).toBeGreaterThanOrEqual(3)
    expect(result).toMatchObject({ sent: true, check: { kind: 'ok' } })
  })

  it('says whether anyone was asked from the platform’s answer, which can differ from the page', async () => {
    const answered = (approval?: string) => trySend(deps({ deploy: vi.fn().mockResolvedValue(approval === undefined ? {} : { deploy: { state: 'waiting', approval } }) }))
    expect((await answered('asked')).atOnce).toBe(false)
    expect((await answered('not_needed')).atOnce).toBe(true)
    expect((await answered('off')).atOnce).toBe(true)
    expect((await answered()).atOnce).toBeNull()
  })

  it('waits for a try already going, without starting a second', async () => {
    const d = deps({ simulation: RUNNING, read: vi.fn().mockResolvedValueOnce(RUNNING).mockResolvedValue(NEVER_RAN) })
    const result = await trySend(d)
    expect(d.start).not.toHaveBeenCalled()
    expect(result).toMatchObject({ sent: true, check: { kind: 'untried' } })
  })

  it('sends nothing when a case failed after the try, and says so', async () => {
    const d = deps({ simulation: NEVER_TRIED, read: vi.fn().mockResolvedValue(FAILED) })
    const result = await trySend(d)
    expect(result).toMatchObject({ sent: false, check: { kind: 'failed' } })
    expect(d.deploy).not.toHaveBeenCalled()
  })

  it('sends nothing when the practice copies still don’t answer', async () => {
    const d = deps({ simulation: SILENT, read: vi.fn().mockResolvedValue({ ...SILENT, state: 'not_finished' }) })
    const result = await trySend(d)
    expect(result).toMatchObject({ sent: false, check: { kind: 'silent' } })
    expect(d.deploy).not.toHaveBeenCalled()
  })

  it('F09: sends nothing when the practice result can’t be read, and the next press reads it again first', async () => {
    const d = deps({ simulation: NEVER_TRIED, read: vi.fn().mockResolvedValue(undefined) })
    const result = await trySend(d)
    expect(result).toMatchObject({ sent: false, check: { kind: 'unsettled', line: NO_RESULT, stops: true } })
    expect(d.deploy).not.toHaveBeenCalled()
    expect(stopButton(result.check!, { fixOffered: true, canTryAgain: false })).toBe('again')
    const again = deps({ simulation: undefined, settleFirst: true, read: vi.fn().mockResolvedValue(CLEAR) })
    expect(await trySend(again)).toMatchObject({ sent: true, check: { kind: 'ok' } })
    expect(again.read).toHaveBeenCalledOnce()
    expect(again.start).not.toHaveBeenCalled()
  })

  it('F09: sends nothing when practice is still running at the end of the wait', async () => {
    const d = deps({ simulation: NEVER_TRIED, read: vi.fn().mockResolvedValue(RUNNING) })
    const result = await trySend(d)
    expect(result).toMatchObject({ sent: false, check: { kind: 'unsettled', line: STILL_RUNNING } })
    expect(d.read.mock.calls.length).toBeGreaterThan(100)
    expect(d.deploy).not.toHaveBeenCalled()
  })

  it('F09: Send anyway still sends when the result isn’t known, as the person chose it', async () => {
    const d = deps({ simulation: RUNNING, anyway: true, settleFirst: true })
    expect(await trySend(d)).toMatchObject({ sent: true })
    expect(d.read).not.toHaveBeenCalled()
  })

  it('Send anyway deploys whatever practice showed, without trying it', async () => {
    const d = deps({ simulation: FAILED, anyway: true })
    expect(await trySend(d)).toMatchObject({ sent: true, check: { kind: 'failed' } })
    expect(d.start).not.toHaveBeenCalled()
    expect(d.deploy).toHaveBeenCalledOnce()
  })

  it('reports live when the deploy’s answer says it is on, as with approval off', async () => {
    const d = deps({ deploy: vi.fn(() => Promise.resolve({ deploy: { state: 'on' } })) })
    expect(await trySend(d)).toMatchObject({ sent: true, live: true })
  })

  it('lets a refused deploy through, for the card to say, and never claims it was sent', async () => {
    const d = deps({ deploy: vi.fn(() => Promise.reject(new Error('refused'))) })
    await expect(trySend(d)).rejects.toThrow('refused')
  })
})
