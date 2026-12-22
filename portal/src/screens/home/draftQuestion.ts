/**
 * Whether words typed while a drafted workflow is open for a change ask a question about it, as "Who would approve this?" or "Does
 * that create a ticket now?", rather than ask for a change (C04). Code decides, never a model. A question goes to the Planner, which
 * only reads, with the draft as its context, and the draft stays open for a change: no new revision is made, and a deploy approval
 * that waits is never replaced. Anything that asks for something to be done stays a change, so "Can you make it 10 am?", "What
 * about Fridays?" and "Make it 10 am instead." are changes, and so is a question beside a change.
 */
export function asksAboutTheDraft(text: string): boolean {
  if (isConversation(text)) return true
  const sentences = text
    .split(/(?<=[.?!])\s+|\n+/)
    .map((sentence) => sentence.trim())
    .filter((sentence) => /\w/.test(sentence))
  return sentences.length > 0 && sentences.every(isAQuestion)
}

const OPENING = /^(?:(?:ok(?:ay)?|so|and|but|hi|hey|also|then|quick question|one more thing|sorry)\b[\s,:;-]*)*/i
/** "Can you make it 10 am?" asks for a change. "Can you tell me who approves it?" asks a question. */
const ASKS_TO_DO =
  /^(?:please\s+)?(?:can|could|would|will|won['’]?t|shall)\s+(?:you|we|u|i)\s+(?:please\s+|just\s+|also\s+)?(?!tell\b|show\b|explain\b|say\b|let\s+me\s+know\b|see\b|check\s+(?:who|what|whether|if)\b|find\s+out\b)\w/i
const SUGGESTS = /^(?:what|how)\s+about\b|^why\s+not\b|^let['’]?s\b|^(?:maybe|perhaps)\b|^(?:is|would)\s+it\s+(?:be\s+)?possible\s+to\b|^is\s+there\s+a\s+way\s+to\b/i
const CHANGE_WORDS = /\b(?:instead|rather)\b/i
const ASKS = /^(?:who|whom|whose|what|when|where|why|which|how|is|are|was|were|does|do|did|has|have|had|will|would|can|could|should|shall|may|might|must|isn['’]?t|aren['’]?t|doesn['’]?t|don['’]?t|won['’]?t|wouldn['’]?t|can['’]?t)\b/i
const TELL_ME = /^(?:please\s+)?(?:tell\s+me|show\s+me|explain|remind\s+me|i\s+(?:want|need|would\s+like)\s+to\s+know|i\s+wonder)\b/i

// Acknowledgements and approval questions have no edit to apply. Keep the draft selected.
const SMALL_TALK = /^(?:(?:ok(?:ay)?|great|nice|perfect|cool|thanks|thank you)[ ,!]+)*(?:hi(?: there)?|hey|hello|thanks|thank you|cheers|that helps|looks good(?: to me)?|sounds good|great|perfect|yes|yeah|yep|sure|do it|go ahead|ok(?:ay)?|no(?:,? not yet)?|nope|wait|not yet|never mind|got it|approve (?:it|this|that)|agreed|cancel)[.!? ]*$/i
const APPROVAL = /^(?:(?:can|could|may|would|will|should) (?:i|we|you) |(?:please )?)(?:approve\b|(?:skip|bypass|avoid|turn off|disable)\b.*\bapproval)/i
const PREVIEW = /^(?:preview (?:it|this|that|the draft)|(?:please )?(?:don['’]t|do not|never) (?:run|start|deploy|send|post|create)\b|(?:just )?(?:a )?preview\b|what (?:if|would happen)|walk me through\b)/i

export function isConversation(text: string): boolean {
  return SMALL_TALK.test(text.trim()) || APPROVAL.test(text.replace(OPENING, '').trim())
}

export const startsOver = (text: string): boolean => /^(?:(?:please|let['’]s) )?(?:start (?:over|again|from scratch|a new (?:task|plan))|new (?:task|plan|chat)|forget (?:that|this|it|the (?:plan|task))|scratch that)[.!? ]*$/i.test(text)

function isAQuestion(sentence: string): boolean {
  if (isConversation(sentence) || PREVIEW.test(sentence.replace(OPENING, ''))) return true
  const said = sentence.replace(OPENING, '').trim()
  if (ASKS_TO_DO.test(said) || SUGGESTS.test(said) || CHANGE_WORDS.test(said)) return false
  return ASKS.test(said) || TELL_ME.test(said)
}
