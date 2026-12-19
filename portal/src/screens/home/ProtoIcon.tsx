import type { ReactNode } from 'react'

/** The icons Direction B's Home draws, with its own paths (`script.js` in the prototype), so each looks as it does there. */
const SHAPES: Record<string, ReactNode> = {
  github: (
    <path
      fill="currentColor"
      stroke="none"
      d="M12 1a11 11 0 0 0-3.48 21.44c.55.1.75-.24.75-.53v-2.06c-3.06.66-3.71-1.31-3.71-1.31-.5-1.27-1.22-1.61-1.22-1.61-1-.68.08-.67.08-.67 1.1.08 1.68 1.13 1.68 1.13.98 1.68 2.57 1.2 3.2.92.1-.71.38-1.2.7-1.48-2.44-.28-5.01-1.22-5.01-5.44 0-1.2.43-2.18 1.13-2.95-.11-.28-.49-1.4.11-2.91 0 0 .93-.29 3.03 1.13a10.6 10.6 0 0 1 5.5 0c2.1-1.42 3.03-1.13 3.03-1.13.6 1.51.22 2.63.11 2.91.7.77 1.13 1.75 1.13 2.95 0 4.23-2.57 5.16-5.02 5.43.39.34.75 1.01.75 2.04v3.05c0 .29.19.63.76.53A11 11 0 0 0 12 1Z"
    />
  ),
  jira: <path stroke="none" fill="currentColor" d="M9 2h12a1 1 0 0 1 1 1v12a5 5 0 0 1-5-5V7h-3a5 5 0 0 1-5-5ZM5 8h10a1 1 0 0 1 1 1v10a5 5 0 0 1-5-5v-1h-1a5 5 0 0 1-5-5ZM1 14h8a1 1 0 0 1 1 1v8a5 5 0 0 1-5-5 5 5 0 0 1-4-4Z" />,
  up: <path d="M12 20V4m-7 7 7-7 7 7" />,
  spark: <path d="m11 4 2.4 6.6L20 13l-6.6 2.4L11 22l-2.4-6.6L2 13l6.6-2.4z M19 2v6m-3-3h6" />,
  right: <path d="m9 6 6 6-6 6" />,
  arrow: <path d="M4 12h16m-6-6 6 6-6 6" />,
  shield: <path d="M12 2c2 2 6 3 8 3v7c0 5-5 8-8 10-3-2-8-5-8-10V5c2 0 6-1 8-3Zm-3 10 2 2 4-4" />,
  stop: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7v6m0 3v.3" />
    </>
  ),
  alert: <path d="M11 4a1.2 1.2 0 0 1 2 0l9 15a1 1 0 0 1-1 1.5H3A1 1 0 0 1 2 19zM12 10v4m0 3v.2" />,
  info: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 16v-5m0-3v-.3" />
    </>
  ),
  question: <path d="M3 12a9 9 0 1 0 18 0 9 9 0 1 0-18 0m6-3a3 3 0 1 1 4 3l-1 1v1m0 3v.1" />,
  flow: (
    <>
      <rect x="3" y="3" width="7" height="7" rx="2" />
      <rect x="14" y="14" width="7" height="7" rx="2" />
      <path d="M10 6h5a2 2 0 0 1 2 2v6" />
    </>
  ),
  clock: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7v5l3 2" />
    </>
  ),
}

export type ProtoIconName = keyof typeof SHAPES

/** One of the prototype's icons, in the colour of the text around it. For the eye only. */
export function ProtoIcon({ name, size = 17 }: { name: ProtoIconName; size?: number }) {
  return (
    <svg aria-hidden="true" focusable="false" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" strokeLinecap="round">
      {SHAPES[name]}
    </svg>
  )
}
