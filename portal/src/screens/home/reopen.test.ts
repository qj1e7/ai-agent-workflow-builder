import { describe, expect, it } from 'vitest'
import { ApiError } from '../../api/client'
import { draftedStep, draftIsGone, draftVisit, type DraftedAddress } from './reopen'

const AT: DraftedAddress = { address: 'dw_1', newest: null, shown: false, loaded: false, error: null, otherInAddress: false }

/** Desktop review F15: only a 404 says a draft is gone. An outage keeps the address so Try again can read it. */
describe('a drafted workflow the platform could not read', () => {
  it('is gone only on a 404', () => {
    expect(draftIsGone(new ApiError(404, null))).toBe(true)
    expect(draftIsGone(new ApiError(503, null))).toBe(false)
    expect(draftIsGone(new TypeError('Failed to fetch'))).toBe(false)
  })

  it('says gone and clears the address on a 404', () => {
    expect(draftedStep({ ...AT, error: new ApiError(404, null) })).toEqual({ do: 'gone' })
  })

  it('keeps the address on a 503, so the draft can be read again', () => {
    expect(draftedStep({ ...AT, error: new ApiError(503, null) })).toEqual({ do: 'nothing' })
  })

  it('opens the draft once it is read', () => {
    expect(draftedStep({ ...AT, loaded: true })).toEqual({ do: 'open', id: 'dw_1' })
  })
})

/** Desktop review F33: a reopened draft keeps its address while its card is the newest, so a reload or a copied link opens it again. */
describe('the address of a drafted workflow’s card', () => {
  it('remembers a card through a reply that beats its address, until the address clears', () => {
    const pending = draftVisit(null, null, 'dw_1', false)
    expect(pending).toEqual({ id: 'dw_1', arrived: false })
    expect(draftVisit(pending, null, null, false)).toBe(pending)
    const shown = draftVisit(pending, 'dw_1', null, false)
    expect(shown).toEqual({ id: 'dw_1', arrived: true })
    expect(draftVisit(shown, 'dw_1', null, false)).toBe(shown)
    expect(draftVisit(shown, null, null, false)).toBeNull()
    expect(draftVisit(null, 'dw_1', null, false)).toBeNull()
  })

  it('holds a fresh link until its own card appears, including a different draft or a saved form', () => {
    expect(draftVisit(null, 'dw_2', 'dw_1', false)).toBeNull()
    const shown = draftVisit(null, 'dw_1', 'dw_1', false)
    expect(shown).toEqual({ id: 'dw_1', arrived: true })
    expect(draftVisit(shown, 'dw_2', 'dw_1', false)).toBeNull()
    expect(draftVisit(shown, null, 'dw_1', true)).toBeNull()
    expect(draftVisit(null, null, null, false)).toBeNull()
  })

  it('keeps the id while its card is the newest', () => {
    expect(draftedStep({ ...AT, newest: 'dw_1', shown: true, loaded: true })).toEqual({ do: 'nothing' })
  })

  it('writes the id when the newest card is a drafted workflow the address does not name', () => {
    expect(draftedStep({ ...AT, address: null, newest: 'dw_2' })).toEqual({ do: 'write', id: 'dw_2' })
  })

  it('leaves a saved draft or a change being opened alone', () => {
    expect(draftedStep({ ...AT, address: null, newest: 'dw_2', otherInAddress: true })).toEqual({ do: 'nothing' })
  })

  it('clears the id once a newer answer or New chat replaces its card', () => {
    expect(draftedStep({ ...AT, newest: null, shown: true, loaded: true })).toEqual({ do: 'clear' })
    expect(draftedStep({ ...AT, newest: 'dw_2', shown: true, loaded: true })).toEqual({ do: 'clear' })
  })
})
