/** The tools Home can name: the two systems the platform reads and writes, and the software watchlist. */
export type Tool = 'github' | 'jira' | 'list'

/** The tool a capability id names, such as "github.releases", or null when it names none Home draws. */
export function toolOfCapability(id: string | undefined): Tool | null {
  const system = id?.split('.')[0]
  return system === 'github' || system === 'jira' ? system : null
}
