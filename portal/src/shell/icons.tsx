import type { ReactNode } from 'react'
import type { Icon, IconProps } from '../ui/icons'

function drawn(name: string, shapes: ReactNode, strokeWidth = 1.8): Icon {
  function ShellIcon({ size = 20, ...rest }: IconProps) {
    return (
      <svg
        viewBox="0 0 24 24"
        width={size}
        height={size}
        fill="none"
        stroke="currentColor"
        strokeWidth={strokeWidth}
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
        focusable="false"
        {...rest}
      >
        {shapes}
      </svg>
    )
  }
  ShellIcon.displayName = name
  return ShellIcon
}

/* The rail's icons are Direction B's own shapes (ADR 0081), drawn on a 24 px grid with a 1.8 stroke. */

/** Teams on the rail: Direction B's Teams logo. */
export const ChatIcon = drawn(
  'ChatIcon',
  <>
    <path fill="currentColor" stroke="none" d="M3 6h11v13H3z M15 9h7v5a4 4 0 0 1-7 3z" />
    <circle cx="18" cy="5" r="2" fill="currentColor" />
    <path d="M6 10h5m-2.5 0v6" stroke="var(--rail-bg)" />
  </>,
)

/** Jira on the rail: Direction B's Jira logo. */
export const TicketIcon = drawn(
  'TicketIcon',
  <path
    stroke="none"
    fill="currentColor"
    d="M9 2h12a1 1 0 0 1 1 1v12a5 5 0 0 1-5-5V7h-3a5 5 0 0 1-5-5ZM5 8h10a1 1 0 0 1 1 1v10a5 5 0 0 1-5-5v-1h-1a5 5 0 0 1-5-5ZM1 14h8a1 1 0 0 1 1 1v8a5 5 0 0 1-5-5 5 5 0 0 1-4-4Z"
  />,
)

/** Home on the rail. */
export const HomeIcon = drawn('HomeIcon', <path d="M3 10 12 3l9 7v10H15v-6H9v6H3z" />)

/** Workflows on the rail, and beside a recent workflow: two steps joined. */
export const WorkflowsIcon = drawn(
  'WorkflowsIcon',
  <>
    <rect x="3" y="3" width="7" height="7" rx="2" />
    <rect x="14" y="14" width="7" height="7" rx="2" />
    <path d="M10 6h5a2 2 0 0 1 2 2v6" />
  </>,
)

/** Activity on the rail: a pulse line. */
export const ActivityIcon = drawn('ActivityIcon', <path d="M2 12h5l3-8 4 16 3-8h5" />)

/** Approvals on the rail: a tick in a shield. */
export const ApprovalsIcon = drawn('ApprovalsIcon', <path d="M12 2c2 2 6 3 8 3v7c0 5-5 8-8 10-3-2-8-5-8-10V5c2 0 6-1 8-3Zm-3 10 2 2 4-4" />)

/** The header's menu button, which opens the rail in a narrow window. */
export const MenuIcon = drawn('MenuIcon', <path d="M3 5h18M3 12h18M3 19h18" />)

/** Help and tour at the rail's foot: a question mark in a ring. */
export const HelpIcon = drawn('HelpIcon', <path d="M3 12a9 9 0 1 0 18 0 9 9 0 1 0-18 0m6-3a3 3 0 1 1 4 3l-1 1v1m0 3v.1" />)

/** The product's mark at the top of the rail, as Direction B draws it: two blue shapes that read as a W. */
export function BrandMark() {
  return (
    <svg viewBox="0 0 24 24" width={29} height={32} aria-hidden="true" focusable="false">
      <path fill="var(--brand-mark)" d="M2 3h8l4 7-4 7zM10 18l5-9h8l-7 12h-4z" />
      <path fill="var(--brand-mark-light)" d="m13 3 3 5h7l-3-5z" />
    </svg>
  )
}

/** The header's button that folds the rail to its icons. */
export const CollapseIcon = drawn('CollapseIcon', <path d="M5 4h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2M9 4v16" />)

/** Settings at the rail's foot: a gear. */
export const SettingsIcon = drawn(
  'SettingsIcon',
  <path d="M10 3h4l1 2 2 1 2-.3 2 3-1.5 2v2.6l1.5 2-2 3-2-.3-2 1-1 2h-4l-1-2-2-1-2 .3-2-3 1.5-2v-2.6L3 9l2-3 2 .3 2-1z M15.4 12a3.4 3.4 0 1 1-6.8 0 3.4 3.4 0 1 1 6.8 0" />,
)

export function Mark({ height = 22 }: { height?: number }) {
  return (
    <svg width={Math.round((height * 228) / 144)} height={height} viewBox="4 0 228 144" aria-hidden="true" focusable="false">
      <path
        d="M30 57C34.5 75.5 34.5 75.5 53 80C34.5 84.5 34.5 84.5 30 103C25.5 84.5 25.5 84.5 7 80C25.5 75.5 25.5 75.5 30 57Z"
        fill="var(--ink)"
      />
      <g fill="var(--brand)" stroke="var(--brand)" strokeWidth={6} strokeLinejoin="round">
        <polygon points="52,58 94,58 116.6,89.4 94.4,121.6" />
        <polygon points="132.6,140 117.6,97.5 182.7,3.5 226.8,3.5" />
      </g>
    </svg>
  )
}
