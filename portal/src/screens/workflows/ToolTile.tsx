import type { UseCaseView } from '../../api/types'
import { ProtoBook, ProtoFlow, ProtoGithub, ProtoJira, ProtoList } from '../../ui/protoIcons'
import { Tile, type TileTone } from '../../ui/Tile'
import type { Icon } from '../../ui/icons'

export type Tool = 'GitHub' | 'Jira' | 'Confluence' | 'Watchlist'

const ICON: Readonly<Record<Tool, Icon>> = { GitHub: ProtoGithub, Jira: ProtoJira, Confluence: ProtoBook, Watchlist: ProtoList }
const TONE: Readonly<Record<Tool, TileTone>> = { GitHub: 'github', Jira: 'jira', Confluence: 'blue', Watchlist: 'blue' }
const NAMED: readonly Tool[] = ['GitHub', 'Jira', 'Confluence']

/**
 * The tool a workflow works with, as the prototype's list shows it: the software watchlist is a list, and any other names its tool in the
 * values its agents run with ("GitHub repository", "Jira project"). Null when none says, and the row shows the generic workflow mark.
 */
export function toolOf(useCase: Pick<UseCaseView, 'agents'> & Partial<Pick<UseCaseView, 'template'>>): Tool | null {
  if (useCase.template === 'software_watchlist') return 'Watchlist'
  const named = useCase.agents.flatMap((agent) => Object.keys(agent.values))
  return NAMED.find((tool) => named.some((key) => key.toLowerCase().includes(tool.toLowerCase()))) ?? null
}

/** The row's square mark: its tool's logo when the workflow names a tool, the plain workflow mark when it does not. It only decorates, as the name beside it says the rest. */
export function ToolTile({ tool }: { tool: Tool | null }) {
  const Mark = tool ? ICON[tool] : ProtoFlow
  return (
    <Tile tone={tool ? TONE[tool] : 'blue'} data-tool={tool ?? undefined}>
      <Mark size={21} />
    </Tile>
  )
}
