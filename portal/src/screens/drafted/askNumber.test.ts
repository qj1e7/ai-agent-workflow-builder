import { describe, expect, it } from 'vitest'
import { ASK_BAD, ASK_RECORDS_LABEL, askNumberOf, FIX_THE_NUMBER } from './askNumber'

describe('the number an Ask an Approver step asks above (ADR 0070, section 5)', () => {
  it.each(['1', '20', '100', ' 50 '])('takes %j', (typed) => {
    expect(askNumberOf(typed)).toEqual({ ok: true, number: Number(typed.trim()) })
  })

  it.each(['', '0', '101', '150', '-5', '2.5', '1e1', 'twenty', '20 records', '٢٠'])('refuses %j in the same words', (typed) => {
    expect(askNumberOf(typed)).toEqual({ ok: false })
  })

  it('has the sketch’s words', () => {
    expect(ASK_BAD).toBe('Use a whole number from 1 to 100.')
    expect(FIX_THE_NUMBER).toBe('Fix the number first')
    expect(ASK_RECORDS_LABEL).toBe('Records, 1 to 100')
  })
})
