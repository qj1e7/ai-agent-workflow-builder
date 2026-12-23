/** Edit mode selects a target. A new revision also requires a request to change it. */
export type DraftIntent = 'question' | 'change' | 'unclear'

export function draftIntent(text: string): DraftIntent {
  if (isConversation(text) || NO_CHANGE.test(text.trim().replace(/\s+/g, ' ').replace(OPENING, ''))) return 'question'
  let intent: DraftIntent = 'unclear'
  for (const sentence of text.trim().replace(/\s+/g, ' ').split(/(?<=[.?!]) /)) {
    const said = sentence.replace(OPENING, '').trim()
    if (isConversation(sentence) || PREVIEW.test(said) || READ_ACTION.test(said.replace(REQUEST, ''))) {
      intent = 'question'
      continue
    }
    if (asksForChange(said)) return 'change'
    if (ASKS.test(said) || TELL_ME.test(said) || said.endsWith('?')) intent = 'question'
  }
  return intent
}

export const asksAboutTheDraft = (text: string): boolean => draftIntent(text) === 'question'

const OPENING = /^(?:(?:ok(?:ay)?|so|and|but|hi|hey|also|then|quick question|one more thing|sorry|actually|no(?=[,:;]|- ))\b[\s,:;-]*)*/i
const REQUEST = /^(?:please\s+)?(?:(?:can|could|would)\s+(?:you|we|u)|let['’]?s|why not|(?:is|would) it (?:be )?possible to|i (?:want|need) you to)\s+/i
const EDIT = /^(?:please\s+|just\s+|also\s+|only\s+)?(?:add|apply|ask|call|change|copy|create|delay|delete|deliver|drop|edit|email|exclude|fetch|filter|group|include|increase|keep(?= (?:only|just) )|limit|lower|mail|make|move|notify|post|put|raise|reduce|remove|rename|replace|reschedule|route|run|schedule|send|separate|set|shift|skip|sort|split|stop|swap|switch|trigger|update|use|write)\s+\S/i
const DAY = /^(?:every day|(?:every )?(?:week|mon|tues|wednes|thurs|fri|satur|sun)days?)$/i
const CLOCK = /^(?:at )?\d{1,2}(?::\d{2})?\s*(?:am|pm)(?: Singapore time)?$/i

function asksForChange(said: string): boolean {
  if (EDIT.test(said.replace(REQUEST, '')) || /^should it run at \d{1,2}(?::\d{2})?(?: ?[ap]m)? instead[?.!]*$/i.test(said)) return true
  const when = said.replace(/^(?:what|how) about\s+/i, '').replace(/[?.!]+$/, '')
  if (CLOCK.test(when)) return true
  const [day, clock, extra] = when.split(/ at /i)
  return !!day && DAY.test(day) && (clock === undefined || CLOCK.test(clock)) && extra === undefined
}

const ASKS = /^(?:who|whom|whose|what|when|where|why|which|how|is|are|was|were|does|do|did|has|have|had|will|would|can|could|should|shall|may|might|must|isn['’]?t|aren['’]?t|doesn['’]?t|don['’]?t|won['’]?t|wouldn['’]?t|can['’]?t)\b/i
const TELL_ME = /^(?:please\s+)?(?:tell\s+me|show\s+me|explain|summari[sz]e|recap|check\s+(?:how|who|what|when|whether|if|where)|remind\s+me|i\s+(?:want|need|would\s+like)\s+to\s+know|i\s+wonder)\b/i

// Acknowledgements and approval questions have no edit to apply. Keep the draft selected.
const SMALL_TALK = /^(?:(?:ok(?:ay)?|great|nice|perfect|cool|thanks|thank you)[ ,!]+)*(?:hi(?: there)?|hey|hello|thanks|thank you|cheers|that helps|looks good(?: to me)?|sounds good|great|perfect|yes|yeah|yep|sure|do it|go ahead|ok(?:ay)?|no(?:,? not yet)?|nope|wait|not yet|never mind|got it|approve (?:it|this|that)|agreed|cancel)[.!? ]*$/i
const APPROVAL = /^(?:(?:can|could|may|would|will|should) (?:i|we|you) )?(?:(?:please|just|also|only) )*(?:approve\b|(?:skip|bypass|avoid|turn off|disable)\b.*\bapproval)/i
// A preview, immediate execution or an edit in the future isn't a change to this draft.
// A later “don't change anything” also cancels an earlier command in the same turn.
// “Don't change anything else” still permits the one edit the person asked for.
const NO_CHANGE = /(?:^|[.!?,;] +)(?:(?:but|please|just|actually|and) )*(?:no changes?\b(?! to )|(?:don['’]t|do not|never) (?:make (?:any )?changes|(?:change|edit|update|touch) (?:anything|it|this|the draft))\b(?! (?:else|except|apart|other than)\b))/i
const READ_ACTION = /^(?:(?:please|just|also|only) )*(?:(?:run|make|send|create|write) (?:me )?(?:a |the )?(?:quick |short )?(?:preview|test|recap|dry run|explanation)\b|make (?:the |your )?(?:answer|reply|explanation)\b|(?:change|edit|update) (?:it|this|that|the draft) (?:later|after|once|when)\b|(?:run|send|post|create|open|raise|trigger) [^.!?]*\bnow[.!?]*$)/i
const PREVIEW = /^(?:preview (?:it|this|that|the draft)|(?:please )?(?:don['’]t|do not|never) (?:run|start|deploy|send|post|create)\b|(?:just )?(?:a )?preview\b|what (?:if|would happen)|walk me through\b)/i

export function isConversation(text: string): boolean {
  const words = text.trim().replace(/\s+/g, ' ')
  return SMALL_TALK.test(words) || APPROVAL.test(words.replace(OPENING, '').replace(REQUEST, ''))
}

export const startsOver = (text: string): boolean => /^(?:(?:please|let['’]s) )?(?:start (?:over|again|from scratch|a new (?:task|plan))|new (?:task|plan|chat)|forget (?:that|this|it|the (?:plan|task))|scratch that)[.!? ]*$/i.test(text)
