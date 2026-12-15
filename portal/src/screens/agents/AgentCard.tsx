import { useEffect, useEffectEvent, useId, useRef, type ReactNode } from 'react'
import { Link, useLocation, useNavigate } from 'react-router'
import type { CardView, ToolId, ToolView } from '../../api/types'
import { agentIdentity } from '../../ui/agents'
import { AgentFace } from '../../ui/AgentFace'
import { Button } from '../../ui/Button'
import { cx } from '../../ui/cx'
import { FROM_LIST, openedFromList } from '../../ui/fromList'
import { IconX } from '../../ui/icons'
import iconButton from '../../shell/IconButton.module.css'
import {
  accessLabel,
  approvalWords,
  CHANGE_LATER_NOTE,
  kindLabel,
  PLATFORM_NOTE,
  PLATFORM_AGENT_MARK,
  toolCountWords,
  versionWords,
  watchlistTools,
  WATCHLIST_NOTE,
  cardAccess,
  faceId,
  whatItCanDoPath,
  type Access,
  type PlatformAgent,
} from './agents'
import styles from './WhatItCanDo.module.css'

export const tileId = (id: string) => `agent-tile-${id}`

export function useCloseWithoutHistoryEntry(): () => void {
  const navigate = useNavigate()
  const location = useLocation()
  return () => {
    if (openedFromList(location.state)) void navigate(-1)
    else void navigate(whatItCanDoPath({ show: new URLSearchParams(location.search).get('show') }), { replace: true })
  }
}

export type ToolIndex = ReadonlyMap<ToolId, ToolView>

function AccessTag({ access }: { access: Access }) {
  return <span className={access === 'writes' ? styles['writeTag'] : styles['tag']}>{accessLabel(access)}</span>
}

interface TileProps {
  id: string
  name: string
  what: string
  note?: string | undefined
  access: Access
  toolCount: number
  platform: boolean
  to: string
}

function Tile({ id, name, what, note, access, toolCount, platform, to }: TileProps) {
  return (
    <article className={styles['tile']}>
      <div className={styles['tileTop']}>
        <AgentFace id={id} size={52} />
        <div>
          <h3>
            <Link id={tileId(id)} to={to} state={FROM_LIST} className={styles['tileLink']}>
              {name}
            </Link>
          </h3>
          {platform ? <span className={styles['mark']}>{PLATFORM_AGENT_MARK}</span> : null}
        </div>
      </div>
      <p>{what}</p>
      {note ? <p className={styles['small']}>{note}</p> : null}
      <p className={styles['small']}>
        <AccessTag access={access} />
        {toolCount > 0 ? <span className="muted"> {toolCountWords(toolCount)}</span> : null}
      </p>
    </article>
  )
}

export function PlatformTile({ agent }: { agent: PlatformAgent }) {
  return (
    <Tile
      id={agent.id}
      name={agentIdentity(agent.id).name}
      what={agent.what}
      access="none"
      toolCount={0}
      platform
      to={whatItCanDoPath({ show: 'agents', agent: agent.id })}
    />
  )
}

export function CardTile({ card, tools }: { card: CardView; tools: ToolIndex }) {
  const kinds = new Map([...tools].map(([id, tool]) => [id, tool.kind]))
  const extra = watchlistTools(card, tools.values())
  return (
    <Tile
      id={faceId(card)}
      name={card.name}
      what={card.purpose}
      note={extra.length > 0 ? WATCHLIST_NOTE : undefined}
      access={cardAccess(card, kinds)}
      toolCount={card.tools.length + extra.length}
      platform={false}
      to={whatItCanDoPath({ show: 'agents', agent: card.card_id })}
    />
  )
}

interface ModalProps {
  face: string
  title: string
  under: ReactNode
  onClose: () => void
  children: ReactNode
}

const TAB_STOPS = 'a[href], button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"])'

interface Box<At> {
  contains(other: At | null): boolean
}

/**
 * Browsers let Tab leave a modal dialog for their own controls, and Chrome focuses the dialog itself after a click on its text,
 * so focus there or outside goes to an end, and the ends wrap round. Null leaves the move to the browser.
 */
export function nextTabStop<At, Stop extends At>(at: At | null, stops: readonly Stop[], box: Box<At>, shift: boolean): Stop | null {
  const first = stops[0]
  const last = stops.at(-1)
  if (first === undefined || last === undefined) return null
  if (at === box || !box.contains(at)) return shift ? last : first
  if (shift && at === first) return last
  if (!shift && at === last) return first
  return null
}

function keepTabInside(box: HTMLElement, event: KeyboardEvent): void {
  if (event.key !== 'Tab') return
  const next = nextTabStop(document.activeElement, [...box.querySelectorAll<HTMLElement>(TAB_STOPS)], box, event.shiftKey)
  if (!next) return
  event.preventDefault()
  next.focus()
}

type Spot = Pick<MouseEvent, 'clientX' | 'clientY'>
type Edges = Pick<DOMRect, 'left' | 'right' | 'top' | 'bottom'>

const offCard = (spot: Spot, card: Edges) => spot.clientX < card.left || spot.clientX > card.right || spot.clientY < card.top || spot.clientY > card.bottom

export function pressClosesCard(start: Spot | null, end: Spot, card: Edges): boolean {
  return start !== null && offCard(start, card) && offCard(end, card)
}

/**
 * The address says which agent is open, so closing asks for the address to change and the dialog goes when the address no
 * longer names the agent. Closing the dialog first would hide it while a step back was still on its way, and that step
 * could land after the person had already gone somewhere else.
 */
function Modal({ face, title, under, onClose, children }: ModalProps) {
  const dialog = useRef<HTMLDialogElement>(null)
  const topClose = useRef<HTMLButtonElement>(null)
  const titleId = useId()
  const asked = useRef(false)
  const close = () => {
    if (asked.current) return
    asked.current = true
    onClose()
  }
  const closeFromEffect = useEffectEvent(close)
  useEffect(() => {
    const element = dialog.current
    if (!element) return
    if (!element.open) element.showModal()
    topClose.current?.focus()
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !event.isComposing) {
        event.preventDefault()
        closeFromEffect()
        return
      }
      keepTabInside(element, event)
    }
    let pressStart: Spot | null = null
    const onPointerDown = (event: PointerEvent) => {
      pressStart = event
    }
    const onClick = (event: MouseEvent) => {
      const closes = event.target === element && pressClosesCard(pressStart, event, element.getBoundingClientRect())
      pressStart = null
      if (closes) closeFromEffect()
    }
    document.addEventListener('keydown', onKey)
    element.addEventListener('pointerdown', onPointerDown)
    element.addEventListener('click', onClick)
    return () => {
      document.removeEventListener('keydown', onKey)
      element.removeEventListener('pointerdown', onPointerDown)
      element.removeEventListener('click', onClick)
    }
  }, [])
  return (
    <dialog ref={dialog} className={styles['dialog']} aria-labelledby={titleId} onClose={close}>
      <div className={cx(styles['tileTop'], styles['dialogTop'])}>
        <AgentFace id={face} size={56} />
        <div>
          <h2 id={titleId}>{title}</h2>
          {under}
        </div>
        <button ref={topClose} type="button" className={cx(iconButton['button'], styles['dialogClose'])} aria-label="Close" onClick={close}>
          <IconX size={18} strokeWidth={3} />
        </button>
      </div>
      {children}
      <Button onClick={close}>Close</Button>
    </dialog>
  )
}

function Steps({ steps }: { steps: readonly string[] }) {
  return (
    <section>
      <h3>How it works</h3>
      <ol className={styles['steps']}>
        {steps.map((step) => (
          <li key={step}>{step}</li>
        ))}
      </ol>
    </section>
  )
}

function Rules({ rules }: { rules: readonly string[] }) {
  return (
    <section>
      <h3>Rules it always follows</h3>
      <ul className={styles['plain']}>
        {rules.map((rule) => (
          <li key={rule}>{rule}</li>
        ))}
      </ul>
    </section>
  )
}

export function PlatformDialog({ agent, onClose }: { agent: PlatformAgent; onClose: () => void }) {
  return (
    <Modal face={agent.id} title={agentIdentity(agent.id).name} under={<span className={styles['mark']}>{PLATFORM_AGENT_MARK}</span>} onClose={onClose}>
      <p>{agent.what}</p>
      <Steps steps={agent.steps} />
      <section>
        <h3>Tools it may use</h3>
        <p className="muted">
          {accessLabel('none')}. {agent.reach}
        </p>
      </section>
      <Rules rules={agent.rules} />
      <p className={styles['note']}>{PLATFORM_NOTE}</p>
    </Modal>
  )
}

export function CardDialog({ card, tools, onClose }: { card: CardView; tools: ToolIndex; onClose: () => void }) {
  const nameOf = (id: ToolId) => tools.get(id)?.name ?? id
  const extra = watchlistTools(card, tools.values())
  return (
    <Modal face={faceId(card)} title={card.name} under={<span className="muted">{versionWords(card)}</span>} onClose={onClose}>
      <p>{card.purpose}</p>
      {extra.length > 0 ? <p>{WATCHLIST_NOTE}</p> : null}
      <Steps steps={card.blocks.map((block) => block.say)} />
      <section>
        <h3>Tools it may use</h3>
        {card.tools.length + extra.length === 0 ? (
          <p className="muted">{accessLabel('none')}.</p>
        ) : (
          <ul className={styles['toolList']}>
            {card.tools.map((id) => {
              const tool = tools.get(id)
              const approval = card.approvals.find((entry) => entry.tool === id)
              return (
                <li key={id} data-tool-id={id}>
                  {tool ? <span className={tool.kind === 'write' ? styles['writeTag'] : styles['tag']}>{kindLabel(tool.kind)}</span> : null}
                  <span>{nameOf(id)}</span>
                  {approval ? <span className="muted">{approvalWords(approval.approvers)}</span> : null}
                </li>
              )
            })}
            {extra.map((tool) => (
              <li key={tool.id} data-tool-id={tool.id}>
                <span className={styles['tag']}>{kindLabel(tool.kind)}</span>
                <span>{tool.name}</span>
                <span className="muted">On the Software watchlist</span>
              </li>
            ))}
          </ul>
        )}
      </section>
      {card.inputs.length > 0 ? (
        <section>
          <h3>What it asks for</h3>
          <ul className={styles['plain']}>
            {card.inputs.map((input) => (
              <li key={input.name}>
                <b>{input.name}</b>
                {input.what ? <span className="muted">. {input.what}</span> : null}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      {card.good_for.length > 0 ? (
        <section>
          <h3>Good for</h3>
          <ul className={styles['plain']}>
            {card.good_for.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </section>
      ) : null}
      <p className={styles['note']}>{CHANGE_LATER_NOTE}</p>
    </Modal>
  )
}
