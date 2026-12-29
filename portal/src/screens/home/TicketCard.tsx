import { useContext } from 'react'
import type { SetupCardReply } from '../../api/types'
import { Button } from '../../ui/Button'
import { Card, CardFold } from '../../ui/Card'
import { AnyBlockLink } from '../drafted/AnyBlockLink'
import { AskPlanner, CardLive, CardUpdated, useMainButton } from './primary'

/** A question about the contents of a single ticket, before there is a search to
 * set up or a reminder to draft. Only the current, saved chat turn can answer it. */
export function TicketCard({ reply }: { reply: SetupCardReply }) {
  const ask = useContext(AskPlanner)
  const live = useContext(CardLive)
  const replaced = useContext(CardUpdated)
  const main = useMainButton()
  const ticket = reply.ticket
  if (!ticket) return null
  const when = reply.rows.find(row => row.kind === 'schedule')?.text
  if (replaced) return <p className="muted">Earlier plan · {ticket.title ?? reply.name} · {when}</p>

  const active = live && reply.chat_editable && ask
  const ready = ticket.reminder && ticket.project && ticket.has_time && ticket.title
  const actions = active && !ticket.reminder ? (
    <Button variant={main} onClick={() => active('One reminder ticket')}>One reminder ticket</Button>
  ) : null

  return (
    <Card
      title={ticket.title ?? reply.name}
      actions={actions ?? undefined}
      foot={active && ready && reply.draft_words ? <AnyBlockLink words={reply.draft_words} action="Prepare reminder draft" /> : undefined}
    >
      <p>{when}{ticket.project ? ' · Jira project ' + ticket.project : ''}</p>
      {active && !ticket.project ? <p>Which Jira project should the reminder go in? Type its project key.</p> : null}
      {ticket.reminder ? <p>One new reminder ticket each time. No ticket search.</p> : null}
      {ticket.details ? <p>{ticket.details}</p> : null}
      <p className="muted">
        {reply.ask_before_writes === false
          ? 'Each run would create a ticket without asking an Approver.'
          : 'Each run would ask an Approver in Teams before creating the ticket.'}
        {' '}Your team’s rules for going live still apply.
      </p>
      {live && !active ? <p role="status">I couldn’t confirm this card as the current plan. Ask for a recap before making changes.</p> : null}
      {active && !ticket.reminder ? (
        <CardFold summary="Use existing tickets">
          <p>Describe which tickets to summarise, or choose a search.</p>
          <Button small onClick={() => active('Open bugs')}>Open bugs</Button>{' '}
          <Button small onClick={() => active('Closed tickets')}>Closed tickets</Button>
        </CardFold>
      ) : null}
      {active && !ticket.has_time ? (
        <div>
          <p>What time in Singapore? Pick one or type a time.</p>
          <Button small onClick={() => active('At 9 am Singapore time.')}>9 am</Button>{' '}
          <Button small onClick={() => active('At 4 pm Singapore time.')}>4 pm</Button>
        </div>
      ) : null}
      {active && !ticket.title ? <p>Give the ticket a title, for example “Call it Weekly housekeeping.”</p> : null}
      {active && ready ? (
        <p>{reply.draft_words
          ? 'You can add a short description with “Details: Check the support rota.” Preparing a draft creates no ticket.'
          : 'The drafter isn’t available here. I’ve kept the plan in this chat.'}</p>
      ) : null}
    </Card>
  )
}
