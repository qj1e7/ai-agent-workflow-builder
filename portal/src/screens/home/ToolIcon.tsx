import type { SVGProps } from 'react'
import { IconBrief } from '../../ui/icons'
import type { Tool } from './tool'

const GITHUB =
  'M12 .3a12 12 0 0 0-3.8 23.4c.6.1.8-.3.8-.6v-2c-3.3.7-4-1.6-4-1.6-.6-1.4-1.4-1.8-1.4-1.8-1-.7.1-.7.1-.7 1.2.1 1.8 1.2 1.8 1.2 1 1.8 2.8 1.3 3.5 1 .1-.8.4-1.3.8-1.6-2.7-.3-5.5-1.3-5.5-5.9 0-1.3.5-2.4 1.2-3.2-.1-.4-.5-1.6.1-3.2 0 0 1-.3 3.3 1.2a11.5 11.5 0 0 1 6 0c2.3-1.5 3.3-1.2 3.3-1.2.7 1.6.2 2.8.1 3.2.8.8 1.2 1.9 1.2 3.2 0 4.6-2.8 5.6-5.5 5.9.4.4.8 1.1.8 2.2v3.3c0 .3.2.7.8.6A12 12 0 0 0 12 .3Z'
const JIRA = 'M9 2h12a1 1 0 0 1 1 1v12a5 5 0 0 1-5-5V7h-3a5 5 0 0 1-5-5ZM5 8h10a1 1 0 0 1 1 1v10a5 5 0 0 1-5-5v-1h-1a5 5 0 0 1-5-5ZM1 14h8a1 1 0 0 1 1 1v8a5 5 0 0 1-5-5 5 5 0 0 1-4-4Z'

/** A tool's mark in the colour of the text around it. For the eye only: the words beside it name the tool. */
export function ToolIcon({ tool, size = 16, ...rest }: { tool: Tool; size?: number } & Omit<SVGProps<SVGSVGElement>, 'children'>) {
  if (tool === 'list') return <IconBrief size={size} {...rest} />
  return (
    <svg viewBox="0 0 24 24" width={size} height={size} fill="currentColor" aria-hidden="true" focusable="false" {...rest}>
      <path d={tool === 'github' ? GITHUB : JIRA} />
    </svg>
  )
}

/** The arrow beside Home's "View all" links. */
export function ArrowRight({ size = 16 }: { size?: number }) {
  return (
    <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      <path d="M5 12h14M13 6l6 6-6 6" />
    </svg>
  )
}
