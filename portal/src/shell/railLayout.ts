import { useMediaQuery } from '../ui/media'

/** At 1150 px and narrower the rail shows icons only. */
export const ICONS_AT = '(max-width: 1150px)'
/** At 860 px and narrower the rail is hidden, and the header's menu button opens it over the page. */
export const DRAWER_AT = '(max-width: 860px)'

/** How the rail is drawn: with labels, with icons only, or as a drawer opened from the header. */
export type RailMode = 'full' | 'icons' | 'drawer'

export function railMode(narrow: boolean, medium: boolean, collapsed: boolean): RailMode {
  if (narrow) return 'drawer'
  return medium || collapsed ? 'icons' : 'full'
}

export interface RailLayout {
  readonly mode: RailMode
  /** The header offers to fold the rail only where the window leaves the choice. */
  readonly canCollapse: boolean
}

export function useRailLayout(collapsed: boolean): RailLayout {
  const narrow = useMediaQuery(DRAWER_AT)
  const medium = useMediaQuery(ICONS_AT)
  return { mode: railMode(narrow, medium, collapsed), canCollapse: !medium && !narrow }
}
