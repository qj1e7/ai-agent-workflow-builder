import type { UseCaseView } from '../../api/types'
import { IconBrief, IconFork, IconPlay, IconTicket, type Icon } from '../../ui/icons'
import styles from './Workflows.module.css'

type Tool = 'GitHub' | 'Jira' | 'Confluence'

const ICON: Readonly<Record<Tool, Icon>> = { GitHub: IconFork, Jira: IconTicket, Confluence: IconBrief }
const TOOLS: readonly Tool[] = ['GitHub', 'Jira', 'Confluence']

/** The tool a workflow works with, read from the names of the values its agents run with ("GitHub repository", "Jira project"). Null when none says. */
export function toolOf(useCase: Pick<UseCaseView, 'agents'>): Tool | null {
  const named = useCase.agents.flatMap((agent) => Object.keys(agent.values))
  return TOOLS.find((tool) => named.some((key) => key.toLowerCase().includes(tool.toLowerCase()))) ?? null
}

/** The row's square mark: its tool's icon when the agents name a tool, a plain one when they do not. It only decorates, as the name beside it says the rest. */
export function ToolTile({ tool }: { tool: Tool | null }) {
  const Mark = tool ? ICON[tool] : IconPlay
  return (
    <span className={styles['tile']} data-tool={tool ?? undefined} aria-hidden="true">
      <Mark size={20} />
    </span>
  )
}
