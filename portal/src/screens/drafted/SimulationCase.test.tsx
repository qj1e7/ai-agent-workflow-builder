import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import type { SimulationView } from '../../api/types'
import { SimulationResult, NO_TRY_AGAIN } from './SimulationResult'
import { PASSED_BUT_UNPROVEN } from './simulation'

const PASSED = { kind: 'happy_path', verdict: 'passed', expected: 'It runs to the end.', happened: 'It ran to the end.', note: null } as const
const done = (not_tried: SimulationView['not_tried']): SimulationView => ({
  state: 'done',
  started_at: null,
  case_seconds: 60,
  tried: 1,
  passed: 1,
  cases: [PASSED],
  not_tried,
  said: null,
  can_try_again: false,
})

describe('a case that passed while a step never ran', () => {
  const html = (view: SimulationView) => renderToStaticMarkup(<SimulationResult simulation={view} tryAgain={NO_TRY_AGAIN} fold={false} closing="none" />)

  it('says its tick is no proof of that step, so an Approver never reads it as one', () => {
    expect(html(done([{ block: 'Create ticket', why: 'No case reached it.' }]))).toContain(PASSED_BUT_UNPROVEN)
  })

  it('says nothing more when every step ran', () => {
    expect(html(done([]))).not.toContain(PASSED_BUT_UNPROVEN)
  })
})
