import { useEffect, useId, useRef } from 'react'
import { Button } from '../../ui/Button'
import { Tile } from '../../ui/Tile'
import type { Suggestion } from './home'
import { ProtoIcon } from './ProtoIcon'
import { ToolIcon } from './ToolIcon'
import styles from './Examples.module.css'

/** The words of Direction B's Examples list (ADR 0081). */
export const EXAMPLES_TITLE = 'Try the Planner'
export const EXAMPLES_LINK = 'Examples'

/**
 * Direction B's "Try the Planner": the box's examples as rows. Picking one sends it to the Planner at once, as a chip does (the team
 * lead's choice, 20 Dec 2026). Escape or Close shuts it, and focus goes back to Examples.
 */
export function ExamplesDialog({ examples, onPick, onClose }: { examples: readonly Suggestion[]; onPick: (example: Suggestion) => void; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  useEffect(() => {
    const element = dialog.current
    if (element && !element.open) element.showModal()
  }, [])
  return (
    <dialog
      ref={dialog}
      className={styles['dialog']}
      aria-labelledby={titleId}
      onClose={onClose}
    >
      <div className={styles['head']}>
        <h2 id={titleId}>{EXAMPLES_TITLE}</h2>
        <Button variant="secondary" onClick={() => dialog.current?.close()}>
          Close
        </Button>
      </div>
      <p className={styles['sub']}>Picking one sends it to the Planner now. What you typed stays in the box.</p>
      <ul className={styles['list']}>
        {examples.map((example) => (
          <li key={example.label}>
            <button
              type="button"
              className={styles['row']}
              onClick={() => {
                dialog.current?.close()
                onPick(example)
              }}
            >
              <Tile>{example.tool ? <ToolIcon tool={example.tool} size={18} /> : <ProtoIcon name="spark" size={18} />}</Tile>
              <span className={styles['words']}>{example.label}</span>
              <ProtoIcon name="right" size={16} />
            </button>
          </li>
        ))}
      </ul>
    </dialog>
  )
}
