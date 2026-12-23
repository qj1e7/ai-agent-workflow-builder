import { isNotFound } from '../../api/queries'

export const DRAFT_GONE = 'That draft is gone. Ask for it again below.'
/** A read that failed for any reason but a 404: the draft is still saved, so the address keeps it and Try again reads it again. */
export const DRAFT_UNREAD = 'I couldn’t open that draft just now. It is still saved.'

/** Only a 404 means the draft is gone. Any other failure is the platform not answering, and the draft is still there. */
export const draftIsGone = (error: unknown): boolean => isNotFound(error)

export interface DraftVisit {
  readonly id: string
  /** The router has applied this card's address. The next blank address ends this visit. */
  readonly arrived: boolean
}

export function draftVisit(previous: DraftVisit | null, address: string | null, newest: string | null, otherInAddress: boolean): DraftVisit | null {
  if (address === null && otherInAddress) return null
  const id = address ?? newest
  if (id === null) return previous?.arrived ? null : previous
  if (id !== newest && id !== previous?.id) return null
  const arrived = address !== null
  return previous?.id === id && previous.arrived === arrived ? previous : { id, arrived }
}

export interface DraftedAddress {
  /** The drafted workflow the address names, from `?drafted=`. */
  readonly address: string | null
  /** The drafted workflow the newest card in the chat shows, if the newest message is one. */
  readonly newest: string | null
  /** The address's draft was shown as the newest card on this visit. */
  readonly shown: boolean
  /** The address's draft was read. */
  readonly loaded: boolean
  /** Why reading the address's draft failed, or null. */
  readonly error: unknown
  /** Another card's id is in the address, such as `?draft=` or `?change=`, and is being opened. */
  readonly otherInAddress: boolean
}

export type DraftedStep =
  | { readonly do: 'nothing' }
  /** The newest card is a drafted workflow, so the address names it, and a reload or a copied link opens it again. */
  | { readonly do: 'write'; readonly id: string }
  /** The card the address named is no longer the newest, after a newer answer or New chat. */
  | { readonly do: 'clear' }
  /** Open the address's draft as the newest card. */
  | { readonly do: 'open'; readonly id: string }
  /** The platform says the draft is gone. */
  | { readonly do: 'gone' }

/**
 * What Home does with `?drafted=` (desktop review F15 and F33). The address keeps a drafted workflow's id while its card is the
 * newest, so a reload opens it again. Only a 404 says it is gone. Any other failure keeps the address, and Try again reads it again.
 */
export function draftedStep({ address, newest, shown, loaded, error, otherInAddress }: DraftedAddress): DraftedStep {
  if (address === null) return newest !== null && !otherInAddress ? { do: 'write', id: newest } : { do: 'nothing' }
  if (newest === address) return { do: 'nothing' }
  if (shown) return { do: 'clear' }
  if (loaded) return { do: 'open', id: address }
  if (error !== null && error !== undefined && draftIsGone(error)) return { do: 'gone' }
  return { do: 'nothing' }
}
