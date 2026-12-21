import { useEffect, useRef } from 'react'
import { AgentFace } from '../../ui/AgentFace'
import { cx } from '../../ui/cx'
import { IconCheck, IconGate, IconX, type Icon } from '../../ui/icons'
import { STEP_STATE_WORDS, type StepIcon, type StepState } from '../../ui/StepLine'
import { ProtoClock, ProtoDown, ProtoJira, ProtoPlay, ProtoSearch, ProtoShield } from '../../ui/protoIcons'
import { Tile, type TileTone } from '../../ui/Tile'
import type { Flow } from './flow'
import styles from './FlowDiagram.module.css'

function Badge({ state }: { state: StepState }) {
  if (state === 'err') return <IconX />
  if (state === 'wait') return <IconGate />
  return <IconCheck />
}

const MARKED: ReadonlySet<StepState> = new Set(['done', 'wait', 'err'])

const PICTURE: Readonly<Record<StepIcon, { readonly Mark: Icon; readonly tone: TileTone }>> = {
  schedule: { Mark: ProtoClock, tone: 'blue' },
  person: { Mark: ProtoPlay, tone: 'blue' },
  read: { Mark: ProtoSearch, tone: 'blue' },
  gate: { Mark: ProtoShield, tone: 'wait' },
  write: { Mark: ProtoJira, tone: 'jira' },
}

/**
 * A workflow page's steps as Direction B's Steps tab: a column of step boxes on a dotted canvas, an arrow between them, coloured by the latest run
 * when one is drawn, with a short note under a stop or a wait. A box's mark and its hidden state word say where the run left it. With no run there is no state: the steps alone, nothing guessed.
 */
export function FlowDiagram({ flow, selectedStep = null }: { flow: Flow; selectedStep?: string | null }) {
  const target = useRef<HTMLLIElement>(null)
  useEffect(() => {
    if (!selectedStep) return
    target.current?.focus({ preventScroll: true })
    target.current?.scrollIntoView({ block: 'center', inline: 'nearest' })
  }, [selectedStep])

  return (
    <section className={styles['card']} aria-label="Steps">
      {flow.ranWhen ? (
        <h2 className={styles['when']}>
          Steps · {flow.ranWhen}
        </h2>
      ) : null}
      {/* The canvas scrolls sideways when a box does not fit, so the keyboard can reach it (axe: scrollable-region-focusable). */}
      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
      <div className={styles['scroll']} tabIndex={0} role="group" aria-label="Steps">
        <ol className={styles['flow']} aria-label="Steps">
          {flow.steps.map((step, index) => {
            const { Mark, tone } = PICTURE[step.icon]
            const note = flow.note?.key === step.key ? flow.note : null
            return (
              <li
                key={step.key}
                ref={step.key === selectedStep ? target : null}
                tabIndex={step.key === selectedStep ? -1 : undefined}
                className={cx(styles['item'], step.state && styles[step.state])}
                data-state={step.state ?? undefined}
                aria-current={step.state === 'now' || step.state === 'wait' ? 'step' : undefined}
              >
                {index > 0 ? (
                  <span className={styles['wire']} aria-hidden="true">
                    <ProtoDown size={20} />
                  </span>
                ) : null}
                {step.state ? <span className="visually-hidden">{STEP_STATE_WORDS[step.state]}</span> : null}
                <div className={styles['box']}>
                  {step.agent ? (
                    <span className={styles['face']}>
                      <AgentFace id={step.agent.id} display={step.agent.display} size={38} state="idle" />
                    </span>
                  ) : (
                    <Tile tone={tone}>
                      <Mark size={21} />
                    </Tile>
                  )}
                  <span className={styles['copy']}>
                    <b>{step.label}</b>
                    {step.tag ? <span className={styles['tag']}>{step.tag}</span> : null}
                  </span>
                  {step.state && MARKED.has(step.state) ? (
                    <span className={styles['badge']} aria-hidden="true">
                      <Badge state={step.state} />
                    </span>
                  ) : null}
                </div>
                {note ? (
                  <p className={styles['note']} data-note={note.tone}>
                    {note.tone === 'err' ? <IconX /> : note.tone === 'wait' ? <IconGate /> : null}
                    <span>{note.text}</span>
                  </p>
                ) : null}
              </li>
            )
          })}
        </ol>
      </div>
    </section>
  )
}
