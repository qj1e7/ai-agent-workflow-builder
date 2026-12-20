import { describe, expect, it } from 'vitest'
import { teamAskBody } from './supportQueries'

describe('an Ask the team request', () => {
  it('is marked practice only when the person ticks it', () => {
    expect(teamAskBody({ capability: 'email.send', note: 'Please.', practice: true })).toEqual({ kind: 'ask_the_team', about: { capability: 'email.send' }, note: 'Please.', practice: true })
    expect(teamAskBody({ capability: 'email.send', note: 'Please.' }).practice).toBe(false)
  })
})
