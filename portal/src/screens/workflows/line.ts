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
    if (station.spot.at === 'write' && stations.slice(0, index).some((before) => before.spot.at === 'gate')) return 'Writes after approval'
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
