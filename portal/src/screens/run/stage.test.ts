import { describe, expect, it } from 'vitest'
import type { StepState } from '../../ui/StepLine'
import type { Station } from './runModel'
import { carriedBy, geometryOf, lightAfter, linkInto, MAX_STAGE_STEPS, plannerFaceOf, playsOf, reached, runIsOver, stageOf, stoppedAt, toneOf, TRAVEL } from './stage'

const agent = { id: 'version_checker', display: 'Version checker' }

function station(key: string, state: StepState, kind: 'started' | 'agent' | 'gate' | 'write', who: Station['agent'] = null): Station {
  const spot = kind === 'agent' ? ({ at: 'agent', index: 0 } as const) : ({ at: kind } as const)
  const icon = kind === 'gate' ? 'gate' : kind === 'write' ? 'write' : kind === 'agent' ? 'read' : 'schedule'
  return { key, spot, label: key, icon, agent: who, state, face: 'idle', under: null }
}

const line = (...states: StepState[]): Station[] => [
  station('trigger', states[0] ?? 'todo', 'started'),
  station('agent:0', states[1] ?? 'todo', 'agent', agent),
  station('gate', states[2] ?? 'todo', 'gate'),
  station('write', states[3] ?? 'todo', 'write'),
]

const statesOf = (stations: readonly Station[]) => Object.fromEntries(stations.map((s) => [s.key, s.state]))

describe('the stage from the run line', () => {
  it('puts a face on an agent step and the step icon on every other step', () => {
    const stage = stageOf(line('done', 'now', 'todo', 'todo'))
    expect(stage?.nodes.map((node) => node.picture)).toEqual(['icon', 'face', 'icon', 'icon'])
  })

  it('shows the icon for an agent step that has no agent yet', () => {
    const open = [station('trigger', 'done', 'started'), station('agent:0', 'todo', 'agent', null)]
    expect(stageOf(open)?.nodes[1]?.picture).toBe('icon')
  })

  it('joins each reached step to the one before it, and leaves the rest dashed', () => {
    const wires = stageOf(line('done', 'done', 'now'))?.wires.filter((wire) => wire.from !== 'planner')
    expect(wires?.map((wire) => `${wire.id}:${wire.kind}`)).toEqual(['track:1:track', 'track:2:track', 'track:3:todo'])
  })

  it('hands off from the Planner to each agent step in violet, and to the gate in amber', () => {
    const wires = stageOf(line('done', 'done', 'wait'))?.wires.filter((wire) => wire.from === 'planner' && wire.kind !== 'todo')
    expect(wires?.map((wire) => `${wire.to}:${wire.kind}`)).toEqual(['1:ai', '2:gate'])
  })

  it('draws the Planner a dashed wire to a step it has not briefed yet, which nothing rides, and none to a skipped step', () => {
    const planned = (...states: Parameters<typeof line>) => stageOf(line(...states))?.wires.filter((wire) => wire.from === 'planner').map((wire) => `${wire.to}:${wire.kind}`)
    expect(planned('done', 'now', 'todo')).toEqual(['1:ai', '2:todo'])
    expect(planned('done', 'done', 'skip')).toEqual(['1:ai'])
    expect(hands(play(line('done', 'now', 'todo')))).toEqual(['trigger:', 'agent:0:track:1+plan:1'])
  })

  it('draws no wire from a Planner that took no part in the run', () => {
    const stage = stageOf(line('done', 'done', 'wait'), false)
    expect(stage?.wires.map((wire) => wire.id)).toEqual(['track:1', 'track:2', 'track:3'])
  })

  it('keeps the Planner wire to a step that stopped violet, and does not wire the Planner to its own face', () => {
    const stopped = stageOf(line('done', 'err'))
    expect(stopped?.wires.find((wire) => wire.id === 'plan:1')?.kind).toBe('ai')
    const picking = [station('trigger', 'done', 'started'), station('agent:0', 'now', 'agent', { id: 'planner', display: 'Planner' })]
    expect(stageOf(picking)?.wires.some((wire) => wire.from === 'planner')).toBe(false)
  })

  it('falls back to the plain step line over six steps', () => {
    const six = Array.from({ length: MAX_STAGE_STEPS }, (_, index) => station(`s${index}`, 'todo', 'started'))
    expect(stageOf(six)).not.toBeNull()
    expect(stageOf([...six, station('more', 'todo', 'started')])).toBeNull()
    expect(stageOf([])).toBeNull()
  })
})

describe('the Planner face follows the run, not the steps, once the Planner took part', () => {
  it('works while the run goes, waits at the gate, smiles only when it succeeded, and frowns on a stop', () => {
    for (const state of ['pending', 'working', 'proposed', 'acting'] as const) expect(plannerFaceOf(state, true)).toBe('thinking')
    expect(plannerFaceOf('awaiting_approval', true)).toBe('waiting')
    expect(plannerFaceOf('succeeded', true)).toBe('success')
    expect(plannerFaceOf('failed', true)).toBe('error')
  })

  it('does not smile or frown on a run that was declined, expired, lost or skipped', () => {
    for (const state of ['rejected', 'expired', 'lost', 'skipped'] as const) expect(plannerFaceOf(state, true)).toBe('idle')
  })
})

const play = (stations: readonly Station[], before: readonly Station[] | null = null) => playsOf(stageOf(stations)!, before === null ? null : statesOf(before), 1)
const hands = (plays: ReturnType<typeof playsOf>) => plays.map((entry) => `${entry.node}:${entry.hands.join('+')}`)

describe('what plays when the stage opens', () => {
  it('hands the work into each reached step in order, with the Planner\'s line into the same step and not after it', () => {
    const plays = play(line('done', 'done', 'wait'))
    expect(hands(plays)).toEqual(['trigger:', 'agent:0:track:1+plan:1', 'gate:track:2+plan:2'])
    const handed = plays.filter((entry) => entry.hands.length > 0)
    expect(handed.map((entry) => entry.delay)).toEqual([...handed.map((entry) => entry.delay)].sort((a, b) => a - b))
    expect(new Set(handed.map((entry) => entry.delay)).size).toBe(handed.length)
    expect(handed.every((entry) => entry.arrive === entry.delay + TRAVEL)).toBe(true)
  })

  it('closes each step that is done, as its work arrives, and lands a step at work or waiting in its live state', () => {
    const [first, agentStep, gate] = play(line('done', 'done', 'wait'))
    expect(first?.close).toBeGreaterThan(0)
    expect(agentStep?.close).toBeGreaterThan(agentStep?.arrive ?? Infinity)
    expect(gate).toMatchObject({ state: 'wait', close: null })
    expect(play(line('done', 'now')).at(-1)).toMatchObject({ state: 'now', close: null })
  })

  it('plays nothing for a step the run has not reached', () => {
    expect(play(line('done', 'now', 'todo', 'todo')).map((entry) => entry.node)).toEqual(['trigger', 'agent:0'])
    expect(play(line('todo', 'todo'))).toEqual([])
  })

  it('opens in about five seconds, for four steps and for six', () => {
    const six = [
      station('trigger', 'done', 'started'),
      station('agent:0', 'done', 'agent', agent),
      station('agent:1', 'done', 'agent', agent),
      station('agent:2', 'done', 'agent', agent),
      station('gate', 'done', 'gate'),
      station('write', 'done', 'write'),
    ]
    const plays = play(six)
    const handed = plays.filter((entry) => entry.hands.length > 0)
    expect(handed).toHaveLength(5)
    expect(handed.flatMap((entry) => entry.hands)).toHaveLength(9)
    expect(new Set(handed.map((entry) => entry.delay)).size).toBe(5)
    for (const opening of [lightAfter(plays), lightAfter(play(line('done', 'done', 'done', 'done')))]) {
      expect(opening).toBeGreaterThan(4.5)
      expect(opening).toBeLessThanOrEqual(5.5)
    }
  })

  it('shows each step at work before its ring closes, and closes it as the work leaves for the next step', () => {
    const [, read, gate, write] = play(line('done', 'done', 'done', 'done'))
    expect((read?.close ?? 0) - (read?.arrive ?? 0)).toBeGreaterThan(0.1)
    expect(read?.close).toBeCloseTo(gate?.delay ?? 0, 5)
    expect(gate?.close).toBeCloseTo(write?.delay ?? 0, 5)
  })

  it('opens a stopped run with the work flowing into the stop and the stop closing in red after it', () => {
    const [, stop] = play(line('done', 'err'))
    expect(stop).toMatchObject({ state: 'err', hands: ['track:1', 'plan:1'] })
    expect(stop?.close).toBeGreaterThan(stop?.arrive ?? Infinity)
  })

  it('opens a declined run with the work flowing into the gate, which does not close', () => {
    const declined = play(line('done', 'done', 'no')).at(-1)
    expect(declined).toMatchObject({ state: 'no', hands: ['track:2', 'plan:2'], close: null })
  })
})

describe('what plays after that, for each step that changed', () => {
  it('hands the work into a step newly at work or waiting, and plays it into a retry again', () => {
    expect(hands(play(line('done', 'now'), line('done', 'todo')))).toEqual(['agent:0:track:1+plan:1'])
    expect(play(line('done', 'now'), line('done', 'err'))[0]).toMatchObject({ hands: ['track:1', 'plan:1'], delay: 0, arrive: TRAVEL, close: null })
    expect(hands(play(line('done', 'done', 'wait'), line('done', 'done', 'todo')))).toEqual(['gate:track:2+plan:2'])
  })

  it('closes a step that was at work or waiting and is now done, with no new hand-off', () => {
    expect(play(line('done', 'done'), line('done', 'now'))).toEqual([expect.objectContaining({ node: 'agent:0', hands: [], arrive: null, close: 0 })])
    expect(play(line('done', 'done', 'done'), line('done', 'done', 'wait'))).toEqual([expect.objectContaining({ node: 'gate', hands: [], close: 0 })])
  })

  it('hands the work into a step that went to done without being seen at work, and closes it when it arrives', () => {
    expect(play(line('done', 'done'), line('done', 'todo'))[0]).toMatchObject({ hands: ['track:1', 'plan:1'], arrive: TRAVEL, close: TRAVEL + 0.05 })
  })

  it('shakes a stop that just happened, and hands nothing into it or into a decline', () => {
    expect(play(line('done', 'err'), line('done', 'now'))).toEqual([expect.objectContaining({ state: 'err', hands: [], close: 0 })])
    expect(play(line('done', 'done', 'no'), line('done', 'done', 'wait'))).toEqual([])
  })

  it('plays nothing when nothing changed', () => {
    const same = line('done', 'now')
    expect(play(same, same)).toEqual([])
  })

  it('gives a step that plays again a key of its own', () => {
    const next = playsOf(stageOf(line('done', 'now'))!, statesOf(line('done', 'todo')), 2)
    expect(next[0]?.key).not.toBe(play(line('done', 'now'), line('done', 'todo'))[0]?.key)
  })
})

describe('the token on a hand-off', () => {
  const stage = stageOf(line('done', 'done', 'done', 'done'))!
  const wire = (id: string) => stage.wires.find((candidate) => candidate.id === id)!

  it('carries what the work leaves: a start, a read, a gate\'s yes, and the Planner\'s brief on its own line', () => {
    expect(carriedBy(stage, wire('track:1'))).toBe('schedule')
    expect(carriedBy(stage, wire('track:2'))).toBe('read')
    expect(carriedBy(stage, wire('track:3'))).toBe('gate')
    expect(carriedBy(stage, wire('plan:1'))).toBe('brief')
    const person = stageOf([{ ...station('trigger', 'done', 'started'), icon: 'person' }, station('agent:0', 'done', 'agent', agent)])!
    expect(carriedBy(person, person.wires[0]!)).toBe('person')
    const write = stageOf([station('write', 'done', 'write'), station('agent:0', 'done', 'agent', agent)])!
    expect(carriedBy(write, write.wires[0]!)).toBe('write')
  })

  it('is blue for the work, violet for the brief, and amber for anything into the gate', () => {
    expect(toneOf(stage, wire('track:1'))).toBe('run')
    expect(toneOf(stage, wire('plan:1'))).toBe('ai')
    expect(toneOf(stage, wire('track:2'))).toBe('wait')
    expect(toneOf(stage, wire('plan:2'))).toBe('wait')
  })
})

describe('when a run is over', () => {
  it('is once it has an ending, and not while it works or waits', () => {
    for (const state of ['succeeded', 'failed', 'rejected', 'expired', 'lost', 'skipped'] as const) expect(runIsOver(state)).toBe(true)
    for (const state of ['pending', 'working', 'proposed', 'awaiting_approval', 'acting'] as const) expect(runIsOver(state)).toBe(false)
  })
})

describe('where the stop is', () => {
  it("is the middle of the stopped step's column, as a share of the stage's width, for the card that points at it", () => {
    expect(stoppedAt(line('done', 'err', 'todo', 'todo'))).toBeCloseTo(0.375, 5)
    expect(stoppedAt(line('err', 'todo', 'todo', 'todo'))).toBeCloseTo(0.125, 5)
  })

  it('is nothing when no step stopped, or when the stage is not drawn', () => {
    expect(stoppedAt(line('done', 'done', 'no', 'skip'))).toBeNull()
    expect(stoppedAt(line('done', 'now'))).toBeNull()
    const long = Array.from({ length: MAX_STAGE_STEPS + 1 }, (_, i) => station(`s${i}`, i === 2 ? 'err' : 'done', 'agent', agent))
    expect(stoppedAt(long)).toBeNull()
  })
})

interface Walk {
  readonly points: readonly (readonly [number, number])[]
  readonly end: readonly [number, number]
  readonly corners: number
  readonly start: readonly [number, number]
}

/** Follows a path made of M, V, H and Q, the only commands the wires use. */
function walk(d: string): Walk {
  let [x, y] = [0, 0]
  let corners = 0
  const points: [number, number][] = []
  let start: [number, number] = [0, 0]
  for (const [, command, rest] of d.matchAll(/([MVHQ])([^MVHQ]*)/g)) {
    const n = (rest ?? '').match(/-?\d+(?:\.\d+)?/g)?.map(Number) ?? []
    if (command === 'M') [x, y] = [n[0]!, n[1]!]
    if (command === 'M') start = [x, y]
    if (command === 'V') y = n[0]!
    if (command === 'H') x = n[0]!
    if (command === 'Q') {
      corners += 1
      ;[x, y] = [n[2]!, n[3]!]
    }
    points.push([x, y])
  }
  return { points, end: [x, y], corners, start }
}

describe('where each part sits', () => {
  it('centres each column, so the wires meet the steps', () => {
    const geometry = geometryOf(5, 1000)
    expect(geometry.columns).toEqual([100, 300, 500, 700, 900])
    expect(geometry.planner.x).toBe(500)
  })

  it('shrinks the circles in a narrow stage, never below 52', () => {
    expect(geometryOf(5, 1000).node).toBe(84)
    expect(geometryOf(6, 560).node).toBeLessThan(84)
    expect(geometryOf(6, 200).node).toBe(52)
  })

  it('draws a track from one circle\'s edge to 12 px short of the next, with its arrowhead on the end', () => {
    const geometry = geometryOf(5, 1000)
    expect(geometry.track(1)).toBe(`M${100 + geometry.node / 2} ${geometry.centreY}H${300 - geometry.node / 2 - 12}`)
    expect(geometry.trackHead(1)).toContain(`L${300 - geometry.node / 2 - 12} ${geometry.centreY}`)
    expect(geometry.trackRide(1)).toBe(`M100 ${geometry.centreY}H300`)
  })
})

describe('the Planner\'s lines', () => {
  const widths = [260, 420, 560, 900, 1400]

  it('leave from just under its name, 9 px to the side its step is on, and drop straight into the step, 12 px short of it', () => {
    for (const count of [1, 2, 3, 4, 5, 6]) {
      for (const width of widths) {
        const geometry = geometryOf(count, width)
        const top = geometry.centreY - geometry.node / 2
        for (let to = 0; to < count; to++) {
          const route = walk(geometry.plan(to))
          const column = geometry.columns[to]!
          const label = `${String(count)} steps, ${String(width)} px wide, step ${String(to)}`
          const off = column - geometry.planner.x
          const expectedX = geometry.planner.x + Math.max(-9, Math.min(9, off))
          expect(route.start[0], label).toBeCloseTo(expectedX, 0)
          expect(route.start[1], label).toBe(geometry.hubHeight - 17)
          expect(route.end[0], label).toBeCloseTo(column, 1)
          expect(route.end[1], label).toBe(top - 12)
          expect(route.corners, label).toBeLessThanOrEqual(2)
          const [low, high] = [Math.min(route.start[0], column), Math.max(route.start[0], column)]
          for (const [x] of route.points) expect(x, `${label}: no overshoot`).toBeGreaterThanOrEqual(low - 0.1)
          for (const [x] of route.points) expect(x, `${label}: no overshoot`).toBeLessThanOrEqual(high + 0.1)
          expect(geometry.planHead(to), label).toContain(`${String(top - 12)}L`)
          expect(walk(geometry.planRide(to)).end[1], label).toBe(geometry.centreY)
        }
      }
    }
  })

  it('goes out to the left for a step on the left, to the right for one on the right, and straight down for one right under it', () => {
    const four = geometryOf(4, 800)
    expect(walk(four.plan(0)).start[0]).toBe(400 - 9)
    expect(walk(four.plan(3)).start[0]).toBe(400 + 9)
    const three = geometryOf(3, 900)
    expect(three.plan(1)).toBe(`M450 ${three.hubHeight - 17}V${three.centreY - three.node / 2 - 12}`)
  })

  it('turns one rounded corner of radius 12 on each end of its run when the step is far enough away', () => {
    const geometry = geometryOf(4, 800)
    expect(walk(geometry.plan(0)).corners).toBe(2)
    expect(geometry.plan(0)).toBe('M391 95V104Q391 116 379 116H112Q100 116 100 128V144')
  })

  it('shrinks its corners for a step only a little off the Planner\'s centre, and never doubles back', () => {
    const geometry = geometryOf(2, 40)
    const route = walk(geometry.plan(0))
    expect(route.end[0]).toBeCloseTo(geometry.columns[0]!, 1)
    for (const [x] of route.points) expect(x).toBeGreaterThanOrEqual(Math.min(route.start[0], route.end[0]) - 0.1)
  })

  it('draws the one light across the whole line, first step to last', () => {
    const geometry = geometryOf(4, 800)
    expect(geometry.span).toBe(`M100 ${geometry.centreY}H700`)
  })
})

describe('the link into a step', () => {
  it('takes the state of the step it leads into', () => {
    const links: Record<StepState, string> = { todo: 'todo', now: 'flow', wait: 'wait', done: 'solid', err: 'stop', no: 'solid', skip: 'dead', notrun: 'todo' }
    for (const [state, link] of Object.entries(links)) expect(linkInto({ state: state as StepState })).toBe(link)
  })

  it('joins a step nobody was asked at solid, since the run did go that way', () => {
    expect(linkInto({ state: 'skip', notAsked: true })).toBe('solid')
  })
})

describe('which steps a run reached', () => {
  it('counts a step at work, waiting, done, stopped or declined, and not one skipped or not yet reached', () => {
    expect((['now', 'wait', 'done', 'err', 'no'] as const).every(reached)).toBe(true)
    expect((['todo', 'skip', 'notrun'] as const).some(reached)).toBe(false)
  })
})
