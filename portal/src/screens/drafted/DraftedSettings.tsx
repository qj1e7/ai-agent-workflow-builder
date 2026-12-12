import { useState, type FormEvent } from 'react'
import { useErrorWords } from '../../api/context'
import { useAnswerDrafted } from '../../api/draftedQueries'
import { pressOnce, useLatch } from '../../api/latch'
import type { DraftedWorkflowView, DraftSettingView } from '../../api/types'
import { Button } from '../../ui/Button'
import { IconCheck, IconPencil } from '../../ui/icons'
import { Words } from '../explain/Report'
import { defaultsOf, DEFAULTS_KEY, DEFAULTS_WORDS, FROM_YOUR_LINK, guessesOf, linksOf, PASTE_A_LINK, PLACE_WORDS, questionOf, typedPlaceholder, USE_LINK, waitingOf } from './drafted'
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
    send(box === 'link' ? { link: text.trim() } : { typed: text.trim() })
  }
  const toggle = (which: 'typed' | 'link') => {
    setText('')
    setProblem(null)
    setBox((was) => (was === which ? null : which))
  }
  const place = setting.linkable ? PLACE_WORDS[setting.kind] : undefined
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
            aria-label={box === 'link' && place ? `${PASTE_A_LINK} to the ${place.noun.toLowerCase()}` : (setting.typed ?? 'Type it here')}
            placeholder={box === 'link' && place ? place.example : typedPlaceholder(setting.kind)}
            value={text}
            onChange={(event) => setText(event.target.value)}
          />
          <Button type="submit" loading={answer.isPending}>
            {box === 'link' ? USE_LINK : 'Set'}
          </Button>
        </form>
      ) : null}
      {problem ? (
        <span className={styles['problem']} role="alert">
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

/** A setting the drafter guessed, shown as a guess with a way to change it. */
function GuessRow({ view, setting }: { view: DraftedWorkflowView; setting: DraftSettingView }) {
  const [changing, setChanging] = useState(false)
  return (
    <li className={styles['part']}>
      <span className={styles['icon']} role="img" aria-label="Guess">
        <IconPencil aria-hidden="true" />
      </span>
      <span className={styles['key']}>{setting.key}</span>
      <span className={styles['value']}>
        <span>
          <span className={styles['chip']}>{setting.value}</span> <span className={styles['note']}>{setting.said}.</span>{' '}
          <button type="button" className={styles['linkButton']} aria-expanded={changing} aria-label={`Change ${setting.key}`} onClick={() => setChanging((was) => !was)}>
            Change
          </button>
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

/** What a draft asks and shows about its settings: the question, then what waits, then guesses. Nothing but a draft asks. */
export function DraftedSettings({ view }: { view: DraftedWorkflowView }) {
  if (view.state !== 'draft' || view.in_n8n !== null) return null
  const question = questionOf(view)
  const guesses = guessesOf(view)
  const defaults = defaultsOf(view)
  const links = linksOf(view)
  const waits = waitingOf(view)
  if (question === null && guesses.length === 0 && waits.length === 0 && defaults.length === 0 && links.length === 0) return null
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
      {guesses.map((setting) => (
        <GuessRow key={setting.id} view={view} setting={setting} />
      ))}
    </ul>
  )
}
