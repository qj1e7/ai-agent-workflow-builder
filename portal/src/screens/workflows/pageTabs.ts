/** The workflow page's three sections, in the prototype's order. The first is the page's own address. */
export type PageTab = 'overview' | 'steps' | 'history'

export const PAGE_TABS: readonly (readonly [PageTab, string])[] = [
  ['overview', 'Overview'],
  ['steps', 'Steps'],
  ['history', 'Versions and runs'],
]

/** The tab an address names. Anything else is the Overview. */
export function tabOf(value: string | null): PageTab {
  return PAGE_TABS.find(([key]) => key === value)?.[0] ?? 'overview'
}
