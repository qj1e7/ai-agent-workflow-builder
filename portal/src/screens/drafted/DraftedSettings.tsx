import { useEffect, useState, type FormEvent } from 'react'
import { useErrorWords } from '../../api/context'
import { useAnswerDrafted } from '../../api/draftedQueries'
import { pressOnce, useLatch } from '../../api/latch'
import type { DraftedWorkflowView, DraftSettingView } from '../../api/types'
import { Button } from '../../ui/Button'
import { IconAlert, IconCheck, IconPencil } from '../../ui/icons'
import { Words } from '../explain/Report'
import { APPROVES, approvesLine } from '../home/approves'
import { askNumberOf, ASK_BAD, ASK_RECORDS_LABEL, EVERY_TIME, ONLY_ABOVE } from './askNumber'
import { askRowsOf, defaultsOf, DEFAULTS_KEY, DEFAULTS_WORDS, FROM_YOUR_LINK, guessesOf, linksOf, PASTE_A_LINK, PLACE_WORDS, questionOf, tellsOf, typedPlaceholder, USE_LINK, waitingOf } from './drafted'
import styles from './Drafted.module.css'

interface Picks {
  readonly view: DraftedWorkflowView
  readonly setting: DraftSettingView
  /** Called after the platform took an answer. */
  readonly onAnswered?: () => void
}

/** One button for each choice, a button that opens a box to type in when the platform reads typed answers, and one that opens a box for a link when the setting is a place. A refusal shows under them. */
export function AnswerPicks({ view, setting, onAnswered }: Picks) {
  const words = useErrorWords()
  const answer = useAnswerDrafted(view.drafted_id)
  const latch = useLatch()
  const [box, setBox] = useState<'typed' | 'link' | null>(null)
  const [text, setText] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  const counted = setting.kind === 'ask_above'
  const send = (body: { choice: string } | { typed: string } | { link: string }) =>
    pressOnce(latch, (outcome) => answer.mutate({ revision: view.revision, setting: setting.id, ...body }, outcome), {
      onSuccess: () => {
        setProblem(null)
        setBox(null)
        setText('')
        onAnswered?.()
      },
      onError: (error) => setProblem(words(error)),
    })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    // An empty box answers nothing, so nothing is sent.
    if (text.trim() === '') return
    // A number the platform would refuse is said here, in its words, and not sent.
    if (counted && box === 'typed' && !askNumberOf(text).ok) return setProblem(ASK_BAD)
    send(box === 'link' ? { link: text.trim() } : { typed: text.trim() })
  }
  const toggle = (which: 'typed' | 'link') => {
    // The box of a number starts at the number the platform offers.
    setText(counted && which === 'typed' && setting.number ? String(setting.number.start_at) : '')
    setProblem(null)
    setBox((was) => (was === which ? null : which))
  }
  const place = setting.linkable ? PLACE_WORDS[setting.kind] : undefined
  const problemId = `problem-${setting.id.replace(/[^a-z0-9]/gi, '-')}`
  return (
    <>
      <span className={styles['picks']}>
        {setting.choices.map((choice) => (
          <Button key={choice.value} loading={answer.isPending} onClick={() => send({ choice: choice.value })}>
            {choice.label}
          </Button>
        ))}
        {setting.typed !== null ? (
          <Button aria-expanded={box === 'typed'} onClick={() => toggle('typed')}>
            {setting.typed}
          </Button>
        ) : null}
        {place ? (
          <Button aria-expanded={box === 'link'} onClick={() => toggle('link')}>
            {PASTE_A_LINK}
          </Button>
        ) : null}
      </span>
      {box !== null ? (
        <form className={styles['typeForm']} onSubmit={submit}>
          <input
            // The box opened on a press for it, so focus goes to it.
            ref={(node) => node?.focus()}
            type="text"
            autoComplete="off"
            className={styles['input']}
            aria-label={box === 'link' && place ? `${PASTE_A_LINK} to the ${place.noun.toLowerCase()}` : counted ? ASK_RECORDS_LABEL : (setting.typed ?? 'Type it here')}
            inputMode={counted ? 'numeric' : undefined}
            aria-invalid={problem ? true : undefined}
            aria-describedby={problem ? problemId : undefined}
            placeholder={box === 'link' && place ? place.example : typedPlaceholder(setting.kind)}
            value={text}
            onChange={(event) => setText(event.target.value)}
          />
          {counted ? <span aria-hidden="true">records</span> : null}
          <Button type="submit" loading={answer.isPending}>
            {box === 'link' ? USE_LINK : 'Set'}
          </Button>
        </form>
      ) : null}
      {problem ? (
        <span id={problemId} className={styles['problem']} role="alert">
          {problem}
        </span>
      ) : null}
    </>
  )
}

/** The one question the platform asks now: its key, its words, and its answers. */
function QuestionRow({ view, setting }: { view: DraftedWorkflowView; setting: DraftSettingView }) {
  return (
    <li className={styles['part']}>
      <span className={styles['icon']} role="img" aria-label="Question">
        ?
      </span>
      <span className={styles['key']}>{setting.key}</span>
      <span className={styles['value']}>
        <span>{setting.question}</span>
        <AnswerPicks view={view} setting={setting} />
      </span>
    </li>
  )
}

/** A setting the drafter guessed, or a Tell's place however it was given, with where it came from and a way to change it. With nothing else to pick, the platform's reason stands where Change would. */
function GuessRow({ view, setting }: { view: DraftedWorkflowView; setting: DraftSettingView }) {
  const [changing, setChanging] = useState(false)
  const fixed = setting.choices.length === 0 && setting.typed === null && !setting.linkable && setting.waits !== null
  return (
    <li className={styles['part']}>
      {setting.mark === 'guessed' ? (
        <span className={styles['icon']} role="img" aria-label="Guess">
          <IconPencil aria-hidden="true" />
        </span>
      ) : (
        <span className={styles['icon']} role="img" aria-label="Filled in">
          <IconCheck aria-hidden="true" />
        </span>
      )}
      <span className={styles['key']}>{setting.key}</span>
      <span className={styles['value']}>
        <span>
          <span className={styles['chip']}>{setting.value}</span> <span className={styles['note']}>{setting.said}.</span>{' '}
          {fixed ? (
            <span className={styles['note']}>{setting.waits}</span>
          ) : (
            <button type="button" className={styles['linkButton']} aria-expanded={changing} aria-label={`Change ${setting.key}`} onClick={() => setChanging((was) => !was)}>
              Change
            </button>
          )}
        </span>
        {changing ? <AnswerPicks view={view} setting={setting} onAnswered={() => setChanging(false)} /> : null}
      </span>
    </li>
  )
}

/** Every team default the Planner filled in, as one guess row with a chip for each. A chip opens that default's picks. */
function DefaultsRow({ view, defaults }: { view: DraftedWorkflowView; defaults: readonly DraftSettingView[] }) {
  const [openId, setOpenId] = useState<string | null>(null)
  const open = defaults.find((setting) => setting.id === openId)
  return (
    <li className={styles['part']}>
      <span className={styles['icon']} role="img" aria-label="Guess">
        <IconPencil aria-hidden="true" />
      </span>
      <span className={styles['key']}>{DEFAULTS_KEY}</span>
      <span className={styles['value']}>
        <span className={styles['note']}>{DEFAULTS_WORDS}</span>
        <span className={styles['picks']}>
          {defaults.map((setting) => (
            <Button key={setting.id} aria-expanded={openId === setting.id} onClick={() => setOpenId((was) => (was === setting.id ? null : setting.id))}>
              {setting.key} {setting.value}
            </Button>
          ))}
        </span>
        {open ? <AnswerPicks view={view} setting={open} onAnswered={() => setOpenId(null)} /> : null}
      </span>
    </li>
  )
}

/** A place filled in from a pasted link: what it is called, where it came from, and a way to change it. */
function LinkRow({ view, setting }: { view: DraftedWorkflowView; setting: DraftSettingView }) {
  const [changing, setChanging] = useState(false)
  const noun = PLACE_WORDS[setting.kind]?.noun ?? setting.key
  return (
    <li className={styles['part']}>
      <span className={styles['icon']} role="img" aria-label="Filled in">
        <IconCheck aria-hidden="true" />
      </span>
      <span className={styles['key']}>{setting.key}</span>
      <span className={styles['value']}>
        <span>
          <span className={styles['chip']}>
            {noun}: {setting.name ?? setting.value}
          </span>{' '}
          <span className={styles['note']}>{FROM_YOUR_LINK}</span>{' '}
          <button type="button" className={styles['linkButton']} aria-expanded={changing} aria-label={`Change ${setting.key}`} onClick={() => setChanging((was) => !was)}>
            Change
          </button>
        </span>
        {changing ? <AnswerPicks view={view} setting={setting} onAnswered={() => setChanging(false)} /> : null}
      </span>
    </li>
  )
}

/** A setting that cannot be answered now, with the platform's reason and nothing to press. */
function WaitingRow({ setting }: { setting: DraftSettingView }) {
  return (
    <li className={styles['part']}>
      <span className={styles['icon']} role="img" aria-label="Waiting">
        ?
      </span>
      <span className={styles['key']}>{setting.key}</span>
      <span className={styles['value']}>
        <span>
          <Words segments={setting.label} />
        </span>
        <span className={styles['note']}>{setting.waits}</span>
      </span>
    </li>
  )
}


/** The edits a person is making to the number boxes of a draft, by setting. A box with no edit shows the platform's number, or the one it offers. */
export interface AskEdits {
  readonly edits: Readonly<Record<string, string>>
  readonly type: (id: string, text: string | null) => void
}

export function useAskEdits(): AskEdits {
  const [edits, setEdits] = useState<Record<string, string>>({})
  return {
    edits,
    type: (id, text) =>
      setEdits((was) => {
        const rest = Object.fromEntries(Object.entries(was).filter(([key]) => key !== id))
        return text === null ? rest : { ...rest, [id]: text }
      }),
  }
}

/** What a number box holds: what the person typed, else the number the platform has, else the one it offers. */
export const typedOf = (setting: DraftSettingView, edits: AskEdits['edits']): string => edits[setting.id] ?? String(setting.number?.above ?? setting.number?.start_at ?? '')

/** The rows with a number box: the step asks above a number now. */
const countedOf = (view: DraftedWorkflowView): DraftSettingView[] => askRowsOf(view).filter((setting) => setting.number !== null && setting.number !== undefined && setting.number.above !== null)

/** Whether a number in a box isn't one the platform takes, so the draft can't be sent. */
export const unfixedOf = (view: DraftedWorkflowView, edits: AskEdits['edits']): boolean => countedOf(view).some((setting) => !askNumberOf(typedOf(setting, edits)).ok)

/** Whether a number the person typed is still on its way to the platform, so what the button would send isn't what the box says. */
export const unsavedOf = (view: DraftedWorkflowView, edits: AskEdits['edits']): boolean =>
  countedOf(view).some((setting) => {
    const typed = askNumberOf(typedOf(setting, edits))
    return typed.ok && typed.number !== setting.number?.above
  })

const SAVE_AFTER_MS = 700

interface AskRowProps {
  readonly view: DraftedWorkflowView
  readonly setting: DraftSettingView
  /** What the number box holds. */
  readonly typed: string
  readonly onType: (text: string | null) => void
}

/**
 * The Approval step row (ADR 0070, section 5): Every time, or Only above a number of records. A number that is a whole number from 1 to
 * 100 goes to the platform once the person stops typing, and the draft can't be sent until it has. One that isn't is said in the platform's words.
 */
export function AskAboveRow({ view, setting, typed, onType }: AskRowProps) {
  const words = useErrorWords()
  const answer = useAnswerDrafted(view.drafted_id)
  const latch = useLatch()
  const [problem, setProblem] = useState<string | null>(null)
  const above = setting.number?.above ?? null
  const counts = setting.number !== null && setting.number !== undefined
  const parsed = askNumberOf(typed)
  const bad = above !== null && !parsed.ok
  const save = (body: { choice: string } | { typed: string }) =>
    pressOnce(latch, (outcome) => answer.mutate({ revision: view.revision, setting: setting.id, ...body }, outcome), {
      onSuccess: () => {
        setProblem(null)
        onType(null)
      },
      onError: (error) => setProblem(words(error)),
    })
  const saveNow = parsed.ok && parsed.number !== above ? parsed.number : null
  useEffect(() => {
    if (saveNow === null || above === null) return
    const timer = setTimeout(() => save({ typed: String(saveNow) }), SAVE_AFTER_MS)
    return () => clearTimeout(timer)
    // The press goes once for each number the person settles on.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [saveNow, above, view.revision])
  const errorId = `ask-bad-${setting.id.replace(/[^a-z0-9]/gi, '-')}`
  const guess = setting.mark === 'guessed' && above !== null && typed === String(above)
  return (
    <li className={styles['part']}>
      <span className={styles['icon']} role="img" aria-label={bad ? 'To fix' : guess ? 'Guess' : 'Approval step'}>
        {bad ? <IconAlert aria-hidden="true" /> : guess ? <IconPencil aria-hidden="true" /> : <IconCheck aria-hidden="true" />}
      </span>
      <span className={styles['key']}>{setting.key}</span>
      <span className={styles['value']}>
        {counts ? (
          <>
            <span className={styles['asks']}>
              <span className={styles['picks']} role="group" aria-label="When the step asks">
                <Button aria-pressed={above === null} loading={answer.isPending && above !== null} onClick={() => above !== null && save({ choice: 'every_time' })}>
                  {EVERY_TIME}
                </Button>
                <Button aria-pressed={above !== null} loading={answer.isPending && above === null} onClick={() => above === null && save({ typed: String(setting.number?.start_at ?? 20) })}>
                  {ONLY_ABOVE}
                </Button>
              </span>
              {above !== null ? (
                <label className={styles['askNumber']}>
                  <input
                    type="text"
                    inputMode="numeric"
                    autoComplete="off"
                    spellCheck={false}
                    className={styles['input']}
                    aria-label={ASK_RECORDS_LABEL}
                    aria-invalid={bad ? true : undefined}
                    aria-describedby={bad ? errorId : undefined}
                    value={typed}
                    onChange={(event) => onType(event.target.value)}
                    onKeyDown={(event) => {
                      if (event.key === 'Enter' && parsed.ok && parsed.number !== above) {
                        event.preventDefault()
                        save({ typed: String(parsed.number) })
                      }
                    }}
                  />{' '}
                  <span>records</span>
                </label>
              ) : null}
            </span>
            {bad ? (
              <span id={errorId} className={styles['problem']} role="alert">
                {ASK_BAD}
              </span>
            ) : guess ? (
              <span className={styles['note']}>{setting.said}</span>
            ) : null}
          </>
        ) : (
          <span className={styles['note']}>{setting.waits ?? setting.said}</span>
        )}
        {problem ? (
          <span className={styles['problem']} role="alert">
            {problem}
          </span>
        ) : null}
      </span>
    </li>
  )
}

/** The Approves row of a draft with an Ask an Approver step, with the step's number, from the platform's own fields. */
export function ApprovesRow({ view, unfixed }: { view: DraftedWorkflowView; unfixed: boolean }) {
  return (
    <li className={styles['part']}>
      <span className={styles['icon']} role="img" aria-label="Approves">
        <IconCheck aria-hidden="true" />
      </span>
      <span className={styles['key']}>{APPROVES}</span>
      <span className={styles['value']}>
        <span>{approvesLine(view, [{ kept: true }], unfixed ? 'unfixed' : (view.asks_above ?? null))}</span>
      </span>
    </li>
  )
}

/** What a draft asks and shows about its settings: the question, then what waits, then guesses. Nothing but a draft asks. */
export function DraftedSettings({ view, ask }: { view: DraftedWorkflowView; ask: AskEdits }) {
  if (view.state !== 'draft' || view.in_n8n !== null) return null
  const question = questionOf(view)
  const guesses = guessesOf(view)
  const defaults = defaultsOf(view)
  const links = linksOf(view)
  const waits = waitingOf(view)
  const asks = askRowsOf(view)
  const tells = tellsOf(view)
  if (question === null && guesses.length === 0 && waits.length === 0 && defaults.length === 0 && links.length === 0 && asks.length === 0 && tells.length === 0) return null
  return (
    <ul className={styles['parts']} aria-label="Settings">
      {question ? <QuestionRow key={question.id} view={view} setting={question} /> : null}
      {waits.map((setting) => (
        <WaitingRow key={setting.id} setting={setting} />
      ))}
      {defaults.length > 0 ? <DefaultsRow view={view} defaults={defaults} /> : null}
      {links.map((setting) => (
        <LinkRow key={setting.id} view={view} setting={setting} />
      ))}
      {[...guesses, ...tells].map((setting) => (
        <GuessRow key={setting.id} view={view} setting={setting} />
      ))}
      {asks.map((setting) => (
        <AskAboveRow key={setting.id} view={view} setting={setting} typed={typedOf(setting, ask.edits)} onType={(text) => ask.type(setting.id, text)} />
      ))}
      {asks.length > 0 && question === null ? <ApprovesRow view={view} unfixed={unfixedOf(view, ask.edits)} /> : null}
    </ul>
  )
}
