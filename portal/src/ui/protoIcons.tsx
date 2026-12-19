import type { ReactNode } from 'react'
import type { Icon } from './icons'

/** Icons drawn as Direction B draws them (its `shapes` table): 24 box, 1.8 stroke, round joins. Filled marks say so in their paths. */
function proto(name: string, shapes: ReactNode): Icon {
  function ProtoIcon({ size = 17, ...rest }: Parameters<Icon>[0]) {
    return (
      <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false" {...rest}>
        {shapes}
      </svg>
    )
  }
  ProtoIcon.displayName = name
  return ProtoIcon
}

export const ProtoGithub = proto(
  'ProtoGithub',
  <path
    fill="currentColor"
    stroke="none"
    d="M12 1a11 11 0 0 0-3.48 21.44c.55.1.75-.24.75-.53v-2.06c-3.06.66-3.71-1.31-3.71-1.31-.5-1.27-1.22-1.61-1.22-1.61-1-.68.08-.67.08-.67 1.1.08 1.68 1.13 1.68 1.13.98 1.68 2.57 1.2 3.2.92.1-.71.38-1.2.7-1.48-2.44-.28-5.01-1.22-5.01-5.44 0-1.2.43-2.18 1.13-2.95-.11-.28-.49-1.4.11-2.91 0 0 .93-.29 3.03 1.13a10.6 10.6 0 0 1 5.5 0c2.1-1.42 3.03-1.13 3.03-1.13.6 1.51.22 2.63.11 2.91.7.77 1.13 1.75 1.13 2.95 0 4.23-2.57 5.16-5.02 5.43.39.34.75 1.01.75 2.04v3.05c0 .29.19.63.76.53A11 11 0 0 0 12 1Z"
  />,
)
export const ProtoJira = proto(
  'ProtoJira',
  <path
    fill="currentColor"
    stroke="none"
    d="M9 2h12a1 1 0 0 1 1 1v12a5 5 0 0 1-5-5V7h-3a5 5 0 0 1-5-5ZM5 8h10a1 1 0 0 1 1 1v10a5 5 0 0 1-5-5v-1h-1a5 5 0 0 1-5-5ZM1 14h8a1 1 0 0 1 1 1v8a5 5 0 0 1-5-5 5 5 0 0 1-4-4Z"
  />,
)
export const ProtoBook = proto('ProtoBook', <path d="M4 4h6l2 2 2-2h6v15h-6l-2 2-2-2H4zM12 6v15" />)
export const ProtoList = proto('ProtoList', <path d="M9 6h12M9 12h12M9 18h12M3 6h1m-1 6h1m-1 6h1" />)
export const ProtoShield = proto('ProtoShield', <path d="M12 2c2 2 6 3 8 3v7c0 5-5 8-8 10-3-2-8-5-8-10V5c2 0 6-1 8-3Zm-3 10 2 2 4-4" />)
export const ProtoFlow = proto(
  'ProtoFlow',
  <>
    <rect x="3" y="3" width="7" height="7" rx="2" />
    <rect x="14" y="14" width="7" height="7" rx="2" />
    <path d="M10 6h5a2 2 0 0 1 2 2v6" />
  </>,
)
export const ProtoEdit = proto('ProtoEdit', <path d="m4 16 12-12a2.8 2.8 0 0 1 4 4L8 20l-5 1zm10-10 4 4" />)
export const ProtoPlay = proto('ProtoPlay', <path d="M6 4v16l14-8z" />)
export const ProtoMore = proto(
  'ProtoMore',
  <>
    <circle cx="5" cy="12" r="1.1" />
    <circle cx="12" cy="12" r="1.1" />
    <circle cx="19" cy="12" r="1.1" />
  </>,
)
export const ProtoTeams = proto(
  'ProtoTeams',
  <>
    <path fill="currentColor" stroke="none" d="M3 6h11v13H3z M15 9h7v5a4 4 0 0 1-7 3z" />
    <circle cx="18" cy="5" r="2" fill="currentColor" stroke="none" />
    <path d="M6 10h5m-2.5 0v6" stroke="white" />
  </>,
)
export const ProtoSpark = proto('ProtoSpark', <path d="m11 4 2.4 6.6L20 13l-6.6 2.4L11 22l-2.4-6.6L2 13l6.6-2.4z M19 2v6m-3-3h6" />)
export const ProtoSearch = proto('ProtoSearch', <path d="M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0m-2 5 6 6" />)
export const ProtoVerify = proto('ProtoVerify', <path d="M12 2 3.5 6.5v10L12 22l8.5-5.5v-10zM8 12l2.6 2.6 5.4-5.4" />)
export const ProtoTool = proto('ProtoTool', <path d="M15 5a5 5 0 0 0-5 7L3 19l2 2 7-7a5 5 0 0 0 7-5l-3 3-4-4z" />)
export const ProtoX = proto('ProtoX', <path d="m6 6 12 12M6 18 18 6" />)
export const ProtoDone = proto(
  'ProtoDone',
  <>
    <circle cx="12" cy="12" r="9" />
    <path d="m8 12 3 3 5-6" />
  </>,
)
export const ProtoStop = proto(
  'ProtoStop',
  <>
    <circle cx="12" cy="12" r="9" />
    <path d="M12 7v6m0 3v.3" />
  </>,
)
export const ProtoClock = proto(
  'ProtoClock',
  <>
    <circle cx="12" cy="12" r="9" />
    <path d="M12 6.6V12l3.5 2" />
  </>,
)
export const ProtoPulse = proto('ProtoPulse', <path d="M2 12h5l3-8 4 16 3-8h5" />)
export const ProtoRight = proto('ProtoRight', <path d="m9 6 6 6-6 6" />)
export const ProtoArrow = proto('ProtoArrow', <path d="M4 12h16m-6-6 6 6-6 6" />)
export const ProtoPause = proto('ProtoPause', <path d="M8 5v14m8-14v14" />)
export const ProtoTrash = proto('ProtoTrash', <path d="M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7" />)
export const ProtoInfo = proto(
  'ProtoInfo',
  <>
    <circle cx="12" cy="12" r="9" />
    <path d="M12 16v-5m0-3v-.3" />
  </>,
)
export const ProtoAlert = proto('ProtoAlert', <path d="M11 4a1.2 1.2 0 0 1 2 0l9 15a1 1 0 0 1-1 1.5H3A1 1 0 0 1 2 19zM12 10v4m0 3v.2" />)
export const ProtoPlus = proto('ProtoPlus', <path d="M12 4v16M4 12h16" />)
export const ProtoChevDown = proto('ProtoChevDown', <path d="m6 9 6 6 6-6" />)

/** A button's icon is 17 px in Direction B, where the Button component asks for 18. */
const atButtonSize =
  (Mark: Icon): Icon =>
  (props) => <Mark {...props} size={17} />
export const ButtonPlus = atButtonSize(ProtoPlus)
export const ButtonEdit = atButtonSize(ProtoEdit)
export const ButtonPlay = atButtonSize(ProtoPlay)
export const ProtoDown = proto('ProtoDown', <path d="M12 1v20m-5-5 5 5 5-5" />)
