import { Link } from 'react-router'
import { useCapabilities, useConnections } from '../../api/capabilityQueries'
import type { CapabilityView, CardView, ConnectionOut } from '../../api/types'
import { Button, buttonClassName } from '../../ui/Button'
import { agentNames, boxOf, CAPABILITIES_UNAVAILABLE_WORDS, capabilityNote, settingsPathFor } from './capabilities'
import styles from './WhatItCanDo.module.css'

function Box({ title, lines, cards }: { title: string; lines: readonly CapabilityView[]; cards: readonly CardView[] | undefined }) {
  if (lines.length === 0) return null
  return (
    <section className={styles['box']} aria-labelledby={`can-${title.replace(/\W+/g, '-')}`}>
      <h2 id={`can-${title.replace(/\W+/g, '-')}`}>{title}</h2>
      <ul className={styles['capList']}>
        {lines.map((capability) => (
          <li key={capability.id} className={styles['capRow']} data-capability={capability.id} data-state={capability.state}>
            <span>{capability.plain}</span>
            <span className={styles['small'] + ' muted'}>{agentNames(capability, cards).join(', ')}</span>
          </li>
        ))}
      </ul>
    </section>
  )
}

/** A line that needs setup or is down, as a box of its own with its reason and where to fix it. */
function SetupBox({ capability, cards, connections, now }: { capability: CapabilityView; cards: readonly CardView[] | undefined; connections: readonly ConnectionOut[] | undefined; now: Date }) {
  const note = capabilityNote(capability, cards, now)
  return (
    <section className={styles['setup']} data-capability={capability.id} data-state={capability.state}>
      <div>
        <h2>{capability.plain}</h2>
        {capability.state === 'down' ? <p className={styles['small']}>Not working right now.</p> : null}
        {note ? <p className={styles['small']}>{note}</p> : null}
      </div>
      <Link className={buttonClassName()} to={settingsPathFor(capability, connections)}>
        Open Settings<span className="visually-hidden"> for {capability.plain}</span>
      </Link>
    </section>
  )
}

export function CapabilitiesTab({ cards, now }: { cards: readonly CardView[] | undefined; now: Date }) {
  const capabilities = useCapabilities()
  const connections = useConnections().data?.connections
  if (capabilities.isPending) {
    return (
      <p className="muted" role="status">
        Loading
      </p>
    )
  }
  if (capabilities.isError) {
    return (
      <p className={styles['notice']} role="status">
        {CAPABILITIES_UNAVAILABLE_WORDS} <Button onClick={() => void capabilities.refetch()}>Try again</Button>
      </p>
    )
  }
  const all = capabilities.data.capabilities.filter((capability) => capability.focus)
  const inBox = (box: ReturnType<typeof boxOf>) => all.filter((capability) => boxOf(capability) === box)
  const setups = all.filter((capability) => boxOf(capability) === 'setup' || boxOf(capability) === 'down')
  return (
    <div className={styles['canGrid']}>
      <Box title="Agents can" lines={inBox('agents')} cards={cards} />
      <div className={styles['canSide']}>
        <Box title="Every workflow can" lines={inBox('workflow')} cards={cards} />
        {setups.map((capability) => (
          <SetupBox key={capability.id} capability={capability} cards={cards} connections={connections} now={now} />
        ))}
      </div>
    </div>
  )
}
