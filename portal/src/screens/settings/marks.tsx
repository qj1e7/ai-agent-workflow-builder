import type { HTMLAttributes, ReactNode } from 'react'
import { Note } from '../../ui/Note'

function Mark({ size, children }: { size: number; children: ReactNode }) {
  return (
    <svg
      viewBox="0 0 24 24"
      width={size}
      height={size}
      fill="none"
      stroke="currentColor"
      strokeWidth={2.2}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      {children}
    </svg>
  )
}

export function ShieldMark({ size = 16 }: { size?: number }) {
  return (
    <Mark size={size}>
      <path d="M12 3l7.5 3v5.5c0 4.6-3.2 8.3-7.5 9.9-4.3-1.6-7.5-5.3-7.5-9.9V6z" />
      <path d="M8.5 12l2.5 2.5 4.5-5" />
    </Mark>
  )
}

export function CheckMark({ size = 14 }: { size?: number }) {
  return (
    <Mark size={size}>
      <path d="M5 12.5l4.5 4.5L19 7.5" />
    </Mark>
  )
}

export function AlertMark({ size = 16 }: { size?: number }) {
  return (
    <Mark size={size}>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7.5v5.5M12 16.5v.01" />
    </Mark>
  )
}

export type SystemIcon = 'write' | 'code' | 'msg' | 'book'

/** The sketch's small icon for each kind of system: tickets, code, messages and pages. */
export function SystemMark({ kind }: { kind: SystemIcon }) {
  return (
    <svg viewBox="0 0 16 16" width={22} height={22} fill="none" stroke="currentColor" strokeWidth={1.7} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      {kind === 'write' ? (
        <>
          <rect x="2.6" y="3" width="10.8" height="10" rx="1.6" />
          <path d="M5.2 6.6h5.6M5.2 9.4h3.6" />
        </>
      ) : kind === 'code' ? (
        <path d="M5.5 5L2.5 8l3 3M10.5 5l3 3-3 3" />
      ) : kind === 'book' ? (
        <path d="M3.5 12.5v-9a1.4 1.4 0 0 1 1.4-1.4h7.6v10H4.9a1.4 1.4 0 0 0 0 2.8h7.6" />
      ) : (
        <path d="M3 3.5h10a1 1 0 0 1 1 1v5.5a1 1 0 0 1-1 1H7.5L4.5 13.5v-2.5H3a1 1 0 0 1-1-1V4.5a1 1 0 0 1 1-1z" />
      )}
    </svg>
  )
}

export type LogoKind = 'github' | 'jira' | 'teams' | 'book' | 'list' | 'flow'

const GITHUB_PATH =
  'M12 1a11 11 0 0 0-3.48 21.44c.55.1.75-.24.75-.53v-2.06c-3.06.66-3.71-1.31-3.71-1.31-.5-1.27-1.22-1.61-1.22-1.61-1-.68.08-.67.08-.67 1.1.08 1.68 1.13 1.68 1.13.98 1.68 2.57 1.2 3.2.92.1-.71.38-1.2.7-1.48-2.44-.28-5.01-1.22-5.01-5.44 0-1.2.43-2.18 1.13-2.95-.11-.28-.49-1.4.11-2.91 0 0 .93-.29 3.03 1.13a10.6 10.6 0 0 1 5.5 0c2.1-1.42 3.03-1.13 3.03-1.13.6 1.51.22 2.63.11 2.91.7.77 1.13 1.75 1.13 2.95 0 4.23-2.57 5.16-5.02 5.43.39.34.75 1.01.75 2.04v3.05c0 .29.19.63.76.53A11 11 0 0 0 12 1Z'
const JIRA_PATH =
  'M9 2h12a1 1 0 0 1 1 1v12a5 5 0 0 1-5-5V7h-3a5 5 0 0 1-5-5ZM5 8h10a1 1 0 0 1 1 1v10a5 5 0 0 1-5-5v-1h-1a5 5 0 0 1-5-5ZM1 14h8a1 1 0 0 1 1 1v8a5 5 0 0 1-5-5 5 5 0 0 1-4-4Z'

/** The tool's own mark for a system's tile, as Direction B draws it (ADR 0081): a logo for GitHub, Jira and Teams, a book, a list or the flow mark. */
export function ToolMark({ kind, size = 21 }: { kind: LogoKind; size?: number }) {
  return (
    <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      {kind === 'github' ? (
        <path fill="currentColor" stroke="none" d={GITHUB_PATH} />
      ) : kind === 'jira' ? (
        <path fill="currentColor" stroke="none" d={JIRA_PATH} />
      ) : kind === 'teams' ? (
        <>
          <path fill="currentColor" stroke="none" d="M3 6h11v13H3z M15 9h7v5a4 4 0 0 1-7 3z" />
          <circle cx="18" cy="5" r="2" fill="currentColor" stroke="none" />
          <path d="M6 10h5m-2.5 0v6" style={{ stroke: 'var(--on-ink)' }} />
        </>
      ) : kind === 'book' ? (
        <path d="M4 4h6l2 2 2-2h6v15h-6l-2 2-2-2H4zM12 6v15" />
      ) : kind === 'list' ? (
        <path d="M9 6h12M9 12h12M9 18h12M3 6h1m-1 6h1m-1 6h1" />
      ) : (
        <>
          <rect x="3" y="3" width="7" height="7" rx="2" />
          <rect x="14" y="14" width="7" height="7" rx="2" />
          <path d="M10 6h5a2 2 0 0 1 2 2v6" />
        </>
      )}
    </svg>
  )
}

export type NoteKind = 'info' | 'bad' | 'warn' | 'ok'

/** The icon at the start of a note, as Direction B draws each: a circled i, a circled !, a triangle, a circled tick. 18 px, a 1.8 stroke. */
export function NoteMark({ kind }: { kind: NoteKind }) {
  return (
    <svg viewBox="0 0 24 24" width={18} height={18} fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      {kind === 'warn' ? (
        <path d="M11 4a1.2 1.2 0 0 1 2 0l9 15a1 1 0 0 1-1 1.5H3A1 1 0 0 1 2 19zM12 10v4m0 3v.2" />
      ) : (
        <>
          <circle cx="12" cy="12" r="9" />
          <path d={kind === 'ok' ? 'm8 12 3 3 5-6' : kind === 'bad' ? 'M12 7v6m0 3v.3' : 'M12 16v-5m0-3v-.3'} />
        </>
      )}
    </svg>
  )
}

/** A note in Direction B's look: the icon for its tone, then the words. */
export function SettingsNote({ tone = 'info', children, ...rest }: { tone?: NoteKind; children: ReactNode } & Omit<HTMLAttributes<HTMLDivElement>, 'children'>) {
  return (
    <Note tone={tone} {...rest}>
      <NoteMark kind={tone} />
      <div>{children}</div>
    </Note>
  )
}
