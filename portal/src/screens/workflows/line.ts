import type { UseCaseView } from '../../api/types'
import { faceId } from '../agents/agents'
import { emptyModel, planOf, stationsOf, type Station } from '../run/runModel'
import { scheduleShort } from '../run/words'
import { cardsOf } from './workflow'

/** What each kind of step can touch, in a few words under it. A step that writes says it waits for a yes. A step drawn from an n8n block has its own words. */
const TAGS: Record<Exclude<Station['spot']['at'], 'step'>, string> = {
  started: 'No system access',
  planner: 'No system access',
  agent: 'Reads only',
  gate: 'Waits for approval',
  write: 'Writes after approval',
  done: 'No system access',
}

/**
 * The run line for a workflow that is not running: the same steps a run draws, none reached yet, with the agents' faces above their steps and a tag under each.
 * The page draws it with the run line's large variant, so the workflow and its runs read as one picture.
 */
export function templateLine(useCase: Pick<UseCaseView, 'schedule' | 'plan' | 'blocks' | 'agents' | 'template'>): Station[] {
  const plan = planOf(useCase)
  const said = new Map(useCase.plan.map((block) => [block.key, block.description]))
  const agents = cardsOf(useCase).map((card) => ({ id: faceId(card), display: card.name }))
  const trigger = useCase.schedule ? scheduleShort(useCase.schedule) : 'Run now'
  const model = { ...emptyModel, trigger: useCase.schedule ? ('schedule' as const) : emptyModel.trigger, agents }
  return stationsOf(model, plan, trigger).map((station) => ({
    ...station,
    state: 'todo',
    face: 'idle',
    under: { kind: 'note', text: station.spot.at === 'step' ? (said.get(station.key) ?? '') : TAGS[station.spot.at] },
  }))
}
