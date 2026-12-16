/** What an Ask an Approver step's number may be, and the words for one that isn't (ADR 0070, section 5). One place, so a draft and Settings say the same. */
export const ASK_BAD = 'Use a whole number from 1 to 100.'
export const FIX_THE_NUMBER = 'Fix the number first'
export const ASK_RECORDS_LABEL = 'Records, 1 to 100'
export const ONLY_ABOVE = 'Only above'
export const EVERY_TIME = 'Every time'

/** A whole number from 1 to 100, as the platform takes it. Anything else is not. */
export function askNumberOf(typed: string): { readonly ok: true; readonly number: number } | { readonly ok: false } {
  const text = typed.trim()
  if (!/^[0-9]{1,3}$/.test(text)) return { ok: false }
  const number = Number(text)
  return number >= 1 && number <= 100 ? { ok: true, number } : { ok: false }
}
