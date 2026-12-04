import { describe, expect, it } from 'vitest'
import { KEEP_THE_CHANGE, KEEP_THE_DRAFT, YES_DISCARD } from './drafted'
import { KEEP_THE_FIX, YES_DISCARD_FIX } from '../run/fixCard'

describe('the Discard confirms of a draft, a change and a fix', () => {
  it('share one shape: Yes, discard it, and Keep the thing', () => {
    expect([YES_DISCARD, YES_DISCARD_FIX]).toEqual(['Yes, discard it', 'Yes, discard it'])
    expect([KEEP_THE_DRAFT, KEEP_THE_CHANGE, KEEP_THE_FIX]).toEqual(['Keep the draft', 'Keep the change', 'Keep the fix'])
  })
})
