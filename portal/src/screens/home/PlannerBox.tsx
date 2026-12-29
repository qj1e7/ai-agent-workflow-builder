import { useEffect, useRef, type KeyboardEvent, type ReactNode, type RefObject } from 'react'
import { tourMark } from '../../tour/mark'
import { cx } from '../../ui/cx'
import { Link } from '../../ui/Link'
import { CHANGE_PLACEHOLDER, changingWords } from '../drafted/drafted'
import { EXAMPLES_LINK } from './ExamplesDialog'
import { ProtoIcon } from './ProtoIcon'
import styles from './Planner.module.css'

interface PlannerBoxProps {
  readonly text: string
  readonly busy: boolean
  /** Before the first message the box is the hero's, taller, as in the sketch. */
  readonly empty: boolean
  readonly problem: string | null
  readonly boxRef: RefObject<HTMLTextAreaElement | null>
  readonly onChange: (text: string) => void
  readonly onSend: () => void
  /** The Visor bot, drawn at the box's left edge on Home's first screen, as the sketch has it. */
  readonly bot?: ReactNode
  /** Set while the next message changes a drafted workflow. The box says so, and Cancel goes back to the Planner. */
  readonly changing?: { readonly name: string; readonly revision: number; readonly onCancel: () => void } | null
  /** Opens Direction B's Examples list, from a link at the box's foot, left of Send. */
  readonly onExamples?: (() => void) | null
  /** What it can do, linked beside Examples for someone who may open it. */
  readonly canDoPath?: string | null
  readonly tools?: ReactNode
  readonly hint?: string
  readonly keepTyping?: boolean
}

/** The sketch's words, the same for everyone and before and after the first message. */
export const BOX_WORDS = 'Ask, or describe a task'

/** The most the Planner and a change take, as the API checks it after trimming. */
export const BOX_LIMIT = 2000

/** How many characters past the limit the words are, or 0 when they fit. A long paste stays in the box whole, so nothing is cut silently. */
export const overLimit = (text: string): number => Math.max(0, Array.from(text.trim()).length - BOX_LIMIT)

/** The line under the box while the words are too long. Send waits until they fit. */
export const tooLongWords = (over: number): string =>
  `This is ${over.toLocaleString('en-GB')} ${over === 1 ? 'character' : 'characters'} too long to send. The limit is ${BOX_LIMIT.toLocaleString('en-GB')}.`

/** The Planner's box. Enter sends, Shift+Enter starts a new line, and the box grows with the text. */
export function PlannerBox({ text, busy, empty, problem, boxRef, onChange, onSend, bot = null, changing = null, onExamples = null, canDoPath = null, tools, hint = BOX_WORDS, keepTyping = false }: PlannerBoxProps) {
  const grown = useRef(0)
  useEffect(() => {
    const box = boxRef.current
    if (!box) return
    box.style.height = 'auto'
    grown.current = Math.min(box.scrollHeight, 160)
    box.style.height = `${grown.current}px`
  }, [text, boxRef])
  const over = overLimit(text)
  const ready = text.trim() !== '' && !busy && over === 0
  const line = over > 0 ? tooLongWords(over) : problem
  // Send stays black, as in the sketch. With nothing typed it takes them to the box, so it never does nothing.
  const send = () => (ready ? onSend() : boxRef.current?.focus())
  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return
    event.preventDefault()
    if (ready) onSend()
  }
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault()
        send()
      }}
    >
      {changing ? (
        <p className={styles['changing']} role="status">
          <span>{changingWords(changing.name, changing.revision)}</span>
          <button type="button" className={styles['linkButton']} onClick={changing.onCancel}>
            Cancel
          </button>
        </p>
      ) : null}
      <div className={cx(styles['composer'], empty && styles['fresh'])} {...tourMark('planner-box')}>
        {bot ? <span className={styles['inBox']}>{bot}</span> : null}
        <label className="visually-hidden" htmlFor="planner-box">
          {BOX_WORDS}
        </label>
        <textarea
          id="planner-box"
          ref={boxRef}
          rows={1}
          value={text}
          readOnly={busy && !keepTyping}
          aria-busy={busy || undefined}
          aria-invalid={over > 0 || undefined}
          placeholder={changing ? CHANGE_PLACEHOLDER : hint}
          enterKeyHint="send"
          aria-describedby={line ? 'planner-problem' : undefined}
          onChange={(event) => onChange(event.target.value)}
          onKeyDown={onKeyDown}
        />
        {tools}
        {!tools && onExamples ? (
          <button type="button" className={styles['examples']} aria-disabled={busy || undefined} aria-haspopup="dialog" onClick={() => (busy ? undefined : onExamples())}>
            <ProtoIcon name="spark" size={16} />
            {EXAMPLES_LINK}
          </button>
        ) : null}
        {!tools && canDoPath ? <Link to={canDoPath} className={styles['examples']}>What it can do</Link> : null}
        <button type="submit" className={styles['send']} aria-label="Send" aria-disabled={busy || undefined} data-quiet={!!tools && !ready || undefined}>
          <ProtoIcon name="up" size={22} />
        </button>
      </div>
      {line ? (
        <p id="planner-problem" className={styles['problem']} role={over > 0 ? 'status' : 'alert'}>
          {line}
        </p>
      ) : null}
    </form>
  )
}
