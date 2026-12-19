import { useEffect, useState } from 'react'
import { Link, Navigate, useNavigate, useSearchParams } from 'react-router'
import { useCapabilities } from '../../api/capabilityQueries'
import { isOperator } from '../../api/me'
import { useAgentCards, useMe, useTools } from '../../api/queries'
import { PageHead } from '../../shell/PageHead'
import { Button } from '../../ui/Button'
import { Tabs } from '../../ui/Tabs'
import { IconChevronLeft } from '../../ui/icons'
import { CardDialog, CardTile, PlatformDialog, PlatformTile, tileId, useCloseWithoutHistoryEntry, type ToolIndex } from './AgentCard'
import { CAN_DO_LEAD_END, countWords, faceId, PLATFORM_AGENTS, toolsUnavailableWords, viewOf, WHAT_IT_CAN_DO_TITLE, whatItCanDoPath, type CanDoView } from './agents'
import { CapabilitiesTab } from './CapabilitiesTab'
import { ToolsTab } from './ToolsTab'
import styles from './WhatItCanDo.module.css'

export const CARDS_UNAVAILABLE_WORDS = 'The specialist agents are not available right now.'
export const NOT_FOUND_WORDS = 'That agent is not in the library.'

const TITLES: Record<CanDoView, string> = { can: WHAT_IT_CAN_DO_TITLE, agents: 'Agents', tools: 'Tools' }

const VIEW_TABS: readonly { readonly value: CanDoView; readonly label: string }[] = [
  { value: 'can', label: 'Tasks' },
  { value: 'agents', label: 'Agents' },
  { value: 'tools', label: 'Tools' },
]

const LEADS: Record<Exclude<CanDoView, 'can'>, string> = {
  agents: 'The agents behind software version checks. A workflow goes live only through Deploy to live.',
  tools: 'Tools are how agents reach GitHub, Maven Central, npm, OSV, NVD, Jira and Confluence. A run waits for an Approver only at an Ask an Approver step.',
}

function useFocusBackToTile(shownId: string | null, cardOpen: boolean): void {
  const [lastShown, setLastShown] = useState<string | null>(null)
  if (shownId !== null && shownId !== lastShown) setLastShown(shownId)
  useEffect(() => {
    if (!cardOpen && lastShown !== null) document.getElementById(tileId(lastShown))?.focus()
  }, [cardOpen, lastShown])
}

/** What it can do, opened from the person menu, for Operators. Anyone else goes Home, as the old Agent library address did. */
export function WhatItCanDoPage({ now }: { now: Date }) {
  const me = useMe()
  if (me.isError || (me.data !== undefined && !isOperator(me.data))) return <Navigate to="/" replace />
  if (me.data === undefined) {
    return (
      <p className="muted" role="status">
        Loading
      </p>
    )
  }
  return <Loaded now={now} />
}

function Loaded({ now }: { now: Date }) {
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const agentId = params.get('agent')
  const cards = useAgentCards()
  const tools = useTools()
  const capabilities = useCapabilities()
  const view = viewOf(params.get('show'), agentId)

  const toolIndex: ToolIndex = new Map((tools.data ?? []).map((tool) => [tool.id, tool]))
  const card = agentId === null ? undefined : cards.data?.find((entry) => entry.card_id === agentId)
  const platform = agentId === null ? undefined : PLATFORM_AGENTS.find((entry) => entry.id === agentId)

  useFocusBackToTile(platform ? platform.id : card ? faceId(card) : null, agentId !== null)
  const close = useCloseWithoutHistoryEntry()

  const specialists = cards.data ?? []
  const counts = countWords(cards.isSuccess ? PLATFORM_AGENTS.length + specialists.length : null, tools.data ? tools.data.length : null)
  // An agent that opens from a link takes focus in its own dialog, so the heading doesn't. A link to an agent that isn't there opens nothing, so the heading does.
  const agentOpen = platform !== undefined || card !== undefined
  return (
    <div className={styles['page']}>
      {view === 'can' ? null : (
        <Link to={whatItCanDoPath()} className={styles['back']}>
          <IconChevronLeft size={16} />
          {WHAT_IT_CAN_DO_TITLE}
        </Link>
      )}
      <PageHead
        heading={TITLES[view]}
        movesFocus={agentOpen}
        narrow
        lead={
          view === 'can' ? (
            <>
              {counts.agents ? <Link to={whatItCanDoPath({ show: 'agents' })}>{counts.agents}</Link> : null}
              {counts.agents && counts.tools ? ' and ' : null}
              {counts.tools ? <Link to={whatItCanDoPath({ show: 'tools' })}>{counts.tools}</Link> : null}
              {counts.agents || counts.tools ? '. ' : null}
              {CAN_DO_LEAD_END}
            </>
          ) : (
            LEADS[view]
          )
        }
      />
      <Tabs
        label="What it can do"
        tabs={VIEW_TABS}
        value={view}
        onChange={(next) => void navigate(whatItCanDoPath(next === 'can' ? undefined : { show: next }))}
      />
      {agentId !== null && !platform && !card && cards.isSuccess ? (
        <p className={styles['notice']} role="status">
          {NOT_FOUND_WORDS}
        </p>
      ) : null}
      {tools.isError && view !== 'can' ? (
        <p className={styles['notice']} role="status">
          {toolsUnavailableWords(view === 'agents' && cards.isSuccess)}{' '}
          <Button onClick={() => void tools.refetch()}>Try again</Button>
        </p>
      ) : null}
      {view === 'tools' ? (
        tools.data ? (
          <ToolsTab tools={tools.data} cards={cards.data} capabilities={capabilities.data?.capabilities} now={now} />
        ) : tools.isError ? null : (
          <p className="muted" role="status">
            Loading
          </p>
        )
      ) : view === 'can' ? (
        <CapabilitiesTab cards={cards.data} now={now} />
      ) : (
        <>
          <section className={styles['section']}>
            <h2>Platform agents</h2>
            <div className={styles['grid']}>
              {PLATFORM_AGENTS.map((agent) => (
                <PlatformTile key={agent.id} agent={agent} />
              ))}
            </div>
          </section>
          <section className={styles['section']}>
            <h2>
              Specialist agents {cards.data ? <span className={styles['count']}>{specialists.length}</span> : null}
            </h2>
            {cards.isPending ? (
              <p className="muted" role="status">
                Loading
              </p>
            ) : cards.isError ? (
              <p className={styles['notice']} role="status">
                {CARDS_UNAVAILABLE_WORDS} <Button onClick={() => void cards.refetch()}>Try again</Button>
              </p>
            ) : (
              <div className={styles['grid']}>
                {specialists.map((entry) => (
                  <CardTile key={entry.card_id} card={entry} tools={toolIndex} />
                ))}
              </div>
            )}
          </section>
        </>
      )}
      {platform ? <PlatformDialog key={platform.id} agent={platform} onClose={close} /> : null}
      {card ? <CardDialog key={card.card_id} card={card} tools={toolIndex} onClose={close} /> : null}
    </div>
  )
}
