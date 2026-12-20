import type { DraftSettingView, DraftedWorkflowView, N8nBlockKind, N8nBlockView } from '../../api/types'
import { SUB } from '../../ui/Canvas'
import { ProtoAlert, ProtoBook, ProtoClock, ProtoDown, ProtoFlow, ProtoGithub, ProtoJira, ProtoPlay, ProtoSearch, ProtoShield, ProtoStop, ProtoTeams, ProtoTool, ProtoVerify } from '../../ui/protoIcons'
import type { Icon } from '../../ui/icons'
import { Tile, type TileTone } from '../../ui/Tile'
import { stepLineOf } from './drafted'
import styles from './StepCards.module.css'

/** Which kind of block each setting that can still be needed belongs to, so its step carries the Needed mark. */
const SETTING_BLOCK: Partial<Record<DraftSettingView['kind'], N8nBlockKind>> = {
  run_time: 'schedule',
  repository: 'read',
  address: 'read',
  confluence_page: 'read',
  jira_project: 'write',
  channel: 'write',
  approvers: 'ask',
  ask_above: 'ask',
  tell: 'tell',
}

interface Look {
  readonly Mark: Icon
  readonly tone: TileTone
}

/** The picture and tone of a step's tile, as Direction B's step cards draw them. A read of a repository wears the GitHub mark, a write to Jira the Jira mark. */
function lookOf(kind: N8nBlockKind, settings: readonly DraftSettingView[]): Look {
  const has = (setting: DraftSettingView['kind']) => settings.some((found) => found.kind === setting)
  switch (kind) {
    case 'schedule':
      return { Mark: ProtoClock, tone: 'blue' }
    case 'start':
    case 'manual':
      return { Mark: ProtoPlay, tone: 'blue' }
    case 'read':
      return has('repository') ? { Mark: ProtoGithub, tone: 'github' } : { Mark: ProtoSearch, tone: 'github' }
    case 'agent':
    case 'propose':
      return { Mark: ProtoVerify, tone: 'verify' }
    case 'ask':
      return { Mark: ProtoShield, tone: 'wait' }
    case 'write':
      return has('jira_project') ? { Mark: ProtoJira, tone: 'jira' } : { Mark: ProtoTool, tone: 'jira' }
    case 'tell':
    case 'report':
      return { Mark: has('channel') ? ProtoTeams : ProtoBook, tone: 'blue' }
    case 'branch':
    case 'merge':
      return { Mark: ProtoFlow, tone: 'blue' }
    case 'error':
      return { Mark: ProtoAlert, tone: 'stop' }
    case 'end':
    case 'off':
      return { Mark: ProtoStop, tone: 'stop' }
    default:
      return { Mark: ProtoTool, tone: 'blue' }
  }
}

/** The names of the steps that still need an answer: the first step of the kind each Needed setting belongs to. */
function neededNames(view: Pick<DraftedWorkflowView, 'state' | 'in_n8n' | 'settings'>, steps: readonly N8nBlockView[]): ReadonlySet<string> {
  if (view.state !== 'draft' || view.in_n8n !== null) return new Set()
  const names = view.settings.flatMap((setting) => {
    const kind = SETTING_BLOCK[setting.kind]
    return setting.mark === 'needed' && kind !== undefined ? [steps.find((block) => block.kind === kind)?.name ?? ''] : []
  })
  return new Set(names.filter((name) => name !== ''))
}

/**
 * The draft's steps as a column of cards joined by down arrows, as Direction B's Steps tab draws them. The steps are the line the card
 * shows (`stepLineOf`), each with its tile, its name, and what kind of block it is. A step whose setting is still Needed says so.
 * No pencil and no Add a step: the Portal changes a step by a typed change, so a button for it would be a dead one (principle 5).
 */
export function StepCards({ view }: { view: DraftedWorkflowView }) {
  const { stations } = stepLineOf(view.blocks)
  const byName = new Map(view.blocks.map((block) => [block.name, block]))
  const steps = stations.flatMap((station) => byName.get(station.label) ?? [])
  if (steps.length === 0) return null
  const needed = neededNames(view, steps)
  return (
    <ol className={styles['steps']} aria-label="Steps in order">
      {steps.map((block, index) => {
        const { Mark, tone } = lookOf(block.kind, view.settings)
        const missing = needed.has(block.name)
        return (
          <li key={block.name} className={styles['step']}>
            {index > 0 ? (
              <span className={styles['wire']} aria-hidden="true">
                <ProtoDown size={20} />
              </span>
            ) : null}
            <div className={styles['card']} data-needed={missing || undefined}>
              <Tile tone={tone}>
                <Mark size={21} />
              </Tile>
              <span className={styles['copy']}>
                <b>{block.name}</b>
                <span className={styles['line']}>{block.tag ?? SUB[block.kind]}</span>
              </span>
              {missing ? <span className={styles['needed']}>Needed</span> : null}
            </div>
          </li>
        )
      })}
    </ol>
  )
}
