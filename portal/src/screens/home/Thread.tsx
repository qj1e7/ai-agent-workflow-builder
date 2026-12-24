import { useContext, useEffect, useState, useSyncExternalStore } from 'react'
import type { PlannerReply } from '../../api/types'
import { PlannerBot, type BotState } from '../../ui/PlannerBot'
import { OpensInPanel, type PanelItem } from '../../ui/sidePanel'
import { workflowInFocus } from '../explain/explain'
import { AboutRows } from './AboutRows'
import { Answer, type Page } from './AnswerCards'
import { EditCard } from './EditCard'
import { CardMemoryContext, NO_MEMORY, PriorPlan, type CardMemory } from './cardMemory'
import { Leftovers } from './PartsList'
import { AskPlanner, CardLive, CardUpdated, NewestAnswer } from './primary'
import { changedPlan, planThread } from './planThread'
import { SetupCard } from './SetupCard'
import { ownWorkQuestion, readOut, sayOf, whoOf, wordsOnly } from './answers'
import { useAsker } from './asker'
import { DraftedCard } from '../drafted/DraftedCard'
import { RunCardMessage } from './RunCard'
import { BehindAnswer, CheckWorkflowsAnswer, DecideAnswer, DecidedAnswer, IdeasSentence, NeedsMeAnswer, OperatorsAnswer, RequestsToOpen, useSaidOnce, type Say } from './StateAnswers'
import { failedAgain, isAnswer, sayInRegion, type Message, type Said, type Thread as ThreadState } from './threadState'
import { Waiting } from './Waiting'
import { recordReply } from './plannerTiming'
import styles from './Planner.module.css'

const SORRY = new Set(['cant', 'refused', 'offline', 'operators', 'didnt_follow'])

const isSorry = (reply: PlannerReply): boolean => SORRY.has(reply.answer) || (reply.answer === 'reply' && reply.form === 'cant')
const RESUMED = 'Here’s your draft. Pick up where you left off.'
const FACE = 26

interface ThreadProps {
  readonly thread: ThreadState
  readonly now: Date
  readonly page: Page
  /** What each message's card remembers when the page is left. Without it a card starts afresh whenever it is drawn. */
  readonly memory?: (messageId: number) => CardMemory
}

/**
 * The one workflow an answer was about, which "it" in the next request means: the one it named, or the one they picked on its
 * edit card. A card in between, such as a draft, means no one workflow.
 */
function aboutBefore(messages: readonly Message[], index: number, memory: ThreadProps['memory']): string | null {
  const before = messages.slice(0, index).findLast((message) => message.kind !== 'me' && message.kind !== 'thinking')
  if (before?.kind !== 'reply') return null
  const { reply } = before
  if (reply.answer === 'edit') return reply.use_case_id ?? memory?.(before.id).edit.kept()?.picks.useCaseId ?? null
  return reply.answer === 'why_stopped' || reply.answer === 'check_workflows' ? reply.use_case_id : null
}

/** The workflow “explain it” means: the one open in the side panel, else the one the newest earlier answer named. */
function focusBefore(messages: readonly Message[], index: number, panel: PanelItem | null): string | null {
  const replies = messages.slice(0, index).flatMap((message) => (message.kind === 'reply' ? [message.reply] : []))
  return workflowInFocus(panel, replies)
}

function ReplyBody({ message, now, page, say, about, focus, again, update }: { update: string | null; message: Extract<Message, { kind: 'reply' }>; now: Date; page: Page; say: Say; about: string | null; focus: string | null; again: boolean }) {
  const { reply } = message
  useEffect(() => recordReply(message.pressed, reply), [message.pressed, reply])
  const asker = useAsker()
  const memory = useContext(CardMemoryContext)
  // The card says how many parts are open as it changes, so the line above it and its footer count the same.
  const open = useSyncExternalStore(memory.open.subscribe, memory.open.get, () => undefined)
  const replaced = useContext(CardUpdated)
  const direct = ownWorkQuestion(reply, message.typed)
  const sentence = replaced ? null : direct ?? sayOf(reply, asker, open === undefined ? undefined : { plan: null, matches: [], open }, again, update)
  useSaidOnce(readOut(reply, sentence), say)
  const words = direct !== null || wordsOnly(reply, asker)
  const conversation = reply.answer === 'discovery' || reply.answer === 'discovery_created'
  return (
    <div className={conversation ? styles['conversation'] : words ? styles['words'] : styles['cards']}>
      {words && !conversation ? (
        <span className={styles['who']}>
          Planner<span className="visually-hidden">:</span>
        </span>
      ) : (
        <span className="visually-hidden">Planner: </span>
      )}
      {sentence !== null ? <p>{sentence}</p> : null}
      <Leftovers reply={reply} ask={page.ask} typed={message.typed} />
      {reply.answer === 'check_workflows' ? <CheckWorkflowsAnswer useCaseId={reply.use_case_id} typed={message.typed} now={now} say={say} /> : null}
      {reply.answer === 'ideas' ? <IdeasSentence say={say} /> : null}
      {reply.answer === 'needs_me' ? <NeedsMeAnswer now={now} say={say} /> : null}
      {reply.answer === 'edit' ? <EditCard reply={reply} typed={message.typed} page={page} say={say} now={now} about={about} /> : null}
      {reply.answer === 'operators' ? <OperatorsAnswer say={say} /> : null}
      {reply.answer === 'decided' ? <DecidedAnswer only={reply.only} now={now} say={say} /> : null}
      {reply.answer === 'decide' ? <DecideAnswer say={say} /> : null}
      {reply.answer === 'reply' ? <AboutRows about={reply.about} now={now} /> : null}
      {direct === null ? <Answer reply={reply} typed={message.typed} page={page} focus={focus} pressed={message.pressed} again={again} retryRead={message.retryRead ?? null} /> : null}
      {reply.answer === 'refused' && asker === 'approver' ? <RequestsToOpen /> : null}
    </div>
  )
}

/**
 * The person's messages and the Planner's answers, newest last. One polite region reads the newest answer's sentence as it is now, and a
 * newer answer replaces the older one there. The thread lives on the page and is never saved.
 */
export function Thread({ thread, now, page, memory }: ThreadProps) {
  const [said, setSaid] = useState<Said | null>(null)
  const last = thread.messages.at(-1)
  const newest = last?.id ?? 0
  const savedCard = last?.kind === 'reply' ? last.savedCard : undefined
  const plans = planThread(thread.messages)
  const pending = thread.messages.at(-1)?.kind === 'thinking'
  const panel = useContext(OpensInPanel)?.shown ?? null
  const sayFor = (id: number): Say => (text) => setSaid((now) => sayInRegion(now, id, text))
  return (
    <AskPlanner.Provider value={page.ask}>
      <h2 className="visually-hidden" id="thread-h">
        Conversation with the Planner
      </h2>
      <ol className={styles['thread']} aria-labelledby="thread-h">
        {thread.messages.map((message, index) => {
          if (message.kind === 'me') {
            return (
              <li key={message.id} className={styles['me']}>
                <div className={styles['bubble']}>
                  <span className="visually-hidden">You: </span>
                  {message.text}
                </div>
              </li>
            )
          }
          if (message.kind === 'reply' && whoOf(message.reply) === 'troubleshooter' && message.reply.answer === 'why_stopped') {
            return (
              <li key={message.id} className={styles['said']} tabIndex={-1} data-answer data-who="troubleshooter">
                <CardMemoryContext.Provider value={memory?.(message.id) ?? NO_MEMORY}>
                  <CardLive.Provider value={message.id === newest}>
                    <RunCardMessage useCaseId={message.reply.use_case_id} say={message.id === newest ? sayFor(message.id) : () => undefined} leftovers={<Leftovers reply={message.reply} />} />
                  </CardLive.Provider>
                </CardMemoryContext.Provider>
              </li>
            )
          }
          const prior = plans.before.get(message.id)
          const update = prior && message.kind === 'reply' && (message.reply.answer === 'setup_card' || message.reply.answer === 'part') ? changedPlan(prior.plan, message.reply) : null
          const priorCard = prior ? memory?.(prior.id).kept() : undefined
          const state: BotState = message.kind === 'thinking' ? 'thinking' : message.kind === 'reply' && isSorry(message.reply) ? 'sorry' : 'idle'
          return (
            <li key={message.id} className={styles['said']} tabIndex={-1} data-answer={isAnswer(message) || undefined} inert={pending && (plans.live === message.id || plans.choice === message.id)}>
              <PlannerBot state={state} size={FACE} />
              <CardMemoryContext.Provider value={memory?.(message.id) ?? NO_MEMORY}>
                {message.kind === 'card' ? (
                  <div className={styles['cards']}>
                    <span className="visually-hidden">Planner: </span>
                    <CardLive.Provider value={message.id === newest || message.id === savedCard}>
                      <>
                        <p>{RESUMED}</p>
                        <SetupCard start={message.start} />
                      </>
                    </CardLive.Provider>
                  </div>
                ) : message.kind === 'behind' ? (
                  <div className={styles['cards']}>
                    <span className="visually-hidden">Planner: </span>
                    <NewestAnswer.Provider value={message.id === newest}>
                      <BehindAnswer now={now} say={message.id === newest ? sayFor(message.id) : () => undefined} />
                    </NewestAnswer.Provider>
                  </div>
                ) : message.kind === 'drafted' ? (
                  <div className={styles['cards']}>
                    <span className="visually-hidden">Planner: </span>
                    <NewestAnswer.Provider value={message.id === newest}>
                      <CardLive.Provider value={message.id === newest}>
                        <DraftedCard draftedId={message.draftedId} revision={message.revision} pressed={message.at ?? null} restoreRequest={page.restoreRequest} />
                      </CardLive.Provider>
                    </NewestAnswer.Provider>
                  </div>
                ) : message.kind === 'thinking' ? (
                  <div className={styles['thinking']}>
                    <span className={styles['dots']} aria-hidden="true">
                      <i />
                      <i />
                      <i />
                    </span>
                    <Waiting since={message.pressed} />
                  </div>
                ) : (
                  <NewestAnswer.Provider value={message.id === newest}>
                    <CardLive.Provider value={message.id === newest || message.id === plans.live || message.id === plans.choice}>
                      <CardUpdated.Provider value={plans.replaced.has(message.id)}>
                        <PriorPlan.Provider value={priorCard}>
                          <ReplyBody update={update} message={message} now={now} page={page} say={message.id === newest ? sayFor(message.id) : () => undefined} about={aboutBefore(thread.messages, index, memory)} focus={focusBefore(thread.messages, index, panel)} again={failedAgain(thread.messages, index)} />
                        </PriorPlan.Provider>
                      </CardUpdated.Provider>
                    </CardLive.Provider>
                  </NewestAnswer.Provider>
                )}
              </CardMemoryContext.Provider>
            </li>
          )
        })}
      </ol>
      <div className="visually-hidden" role="status" aria-live="polite">
        {thread.messages.at(-1)?.kind === 'thinking' ? '' : said?.text ?? ''}
      </div>
    </AskPlanner.Provider>
  )
}
