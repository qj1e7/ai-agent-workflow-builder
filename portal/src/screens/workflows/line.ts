import type { UseCaseView } from '../../api/types'
import { faceId } from '../agents/agents'
import { emptyModel, planOf, stationsOf, type Station } from '../run/runModel'
import { scheduleShort } from '../run/words'
import { cardsOf } from './workflow'

/** What each kind of step can touch, in a few words under it. A step that touches nothing says nothing, and an Ask an Approver step says who can approve (see `gateTag`). A step that writes says it waits for a yes only where a gate stands before it (see `tagOf`). A step drawn from an n8n block has its own words. */
const TAGS: Record<Exclude<Station['spot']['at'], 'step' | 'gate'>, string> = {
  started: '',
  planner: '',
  agent: 'Reads only',
  write: 'Writes',
  done: '',
}

type PlanBlock = UseCaseView['plan'][number]

/**
 * What a write after Ask an Approver steps says. A step with a number asks only above it, so a write is not always approved: at the
 * number or fewer the run goes on with nobody asked (ADR 0070, section 5). The highest number in use is the one a run must pass to be
 * sure of an Approver, as the platform's pages say it. A step that asks every time adds nothing.
 */
export function writeAfterGates(gates: readonly (PlanBlock | undefined)[]): string {
  const numbers = gates.map((gate) => gate?.asks_above).filter((above): above is number => typeof above === 'number')
  if (numbers.length === 0) return 'Writes after approval'
  const above = Math.max(...numbers)
  const records = `${String(above)} ${above === 1 ? 'record' : 'records'}`
  const alike = new Set(gates.map((gate) => gate?.asks_above ?? null)).size === 1
  return `Writes after approval above ${records}. At ${String(above)} or fewer, ${alike ? 'nobody is asked' : 'a run may go on with nobody asked'}`
}

/** Who can approve at an Ask an Approver step that asks this many Approvers, in a few words. */
export type GateTag = (approvers: number) => string

/**
 * The run line for a workflow that is not running: the same steps a run draws, none reached yet, with the agents' faces above their steps and a tag under each.
 * The page draws it with the run line's large variant, so the workflow and its runs read as one picture. `gateTag` says who can approve at a step that asks that many Approvers.
 */
export function templateLine(useCase: Pick<UseCaseView, 'schedule' | 'plan' | 'blocks' | 'agents' | 'template'>, gateTag: GateTag = () => ''): Station[] {
  const plan = planOf(useCase)
  const said = new Map(useCase.plan.map((block) => [block.key, block.description]))
  const agents = cardsOf(useCase).map((card) => ({ id: faceId(card), display: card.name }))
  const trigger = useCase.schedule ? scheduleShort(useCase.schedule) : 'Run now'
  const model = { ...emptyModel, trigger: useCase.schedule ? ('schedule' as const) : emptyModel.trigger, agents }
  const stations = stationsOf(model, plan, trigger)
  const tagOf = (station: Station, index: number): string => {
    if (station.spot.at === 'step') return said.get(station.key) ?? ''
    if (station.spot.at === 'write') {
      const gates = stations.slice(0, index).filter((before) => before.spot.at === 'gate')
      if (gates.length > 0) return writeAfterGates(gates.map((gate) => useCase.plan.find((block) => block.key === gate.key) ?? useCase.plan.find((block) => block.kind === 'approval')))
    }
    if (station.spot.at === 'gate') {
      const ask = useCase.plan.find((block) => block.key === station.key) ?? useCase.plan.find((block) => block.kind === 'approval')
      const who = gateTag(ask?.approvers ?? 1)
      // A step with a number asks only above it (ADR 0070, section 5); a step that asks every time says nothing more.
      if (who && typeof ask?.asks_above === 'number') return `${who}, above ${String(ask.asks_above)} ${ask.asks_above === 1 ? 'record' : 'records'}`
      return who && ask?.only_when_proposed === true ? `${who}, when it proposes a change` : who
    }
    return TAGS[station.spot.at]
  }
  return stations.map((station, index) => ({ ...station, state: 'todo', face: 'idle', under: { kind: 'note', text: tagOf(station, index) } }))
}
