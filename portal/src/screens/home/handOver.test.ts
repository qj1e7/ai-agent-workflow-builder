import { describe, expect, it } from 'vitest'
import { handOverScope } from './handOver'

describe('an answer’s request handed to the drafter', () => {
  it('makes every card the answer drew give way, once each, and none that left', () => {
    const scope = handOverScope()
    const gave: string[] = []
    scope.join(() => gave.push('asked for'))
    const leave = scope.join(() => gave.push('offered instead'))
    leave()

    scope.handOver()

    expect(gave).toEqual(['asked for'])
  })
})
