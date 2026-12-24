import { useContext, useEffect, useId, useMemo, useState } from 'react'
import type { Pager } from '../../api/homeQueries'
import { useApproval, useRun } from '../../api/queries'
import type { RunView } from '../../api/types'
import { Button } from '../../ui/Button'
import { Card } from '../../ui/Card'
import { cx } from '../../ui/cx'
import { Pill } from '../../ui/Pill'
import { IconCheck } from '../../ui/icons'
import { OpenButton } from '../../ui/OpenItem'
import { ShowMore } from '../../ui/ShowMore'
import { approvalPill, approvalTitle, cardStatusWords, turnWords } from '../run/approvalWords'
import { standingOf } from '../run/decision'
import { count, titleOf, type NameOf, type StageFacts } from '../run/words'
import { stageOfRun } from '../workflows/workflow'
import { useShowBesideOnWide } from './autoOpen'
import { CardMemoryContext, type RequestRef } from './cardMemory'
import { approvalItem, runItem } from './home'
import { useMainButton } from './primary'
import styles from './Planner.module.css'
import answers from './StateAnswers.module.css'

/** The chat shows this many requests at a time, in the order the caller supplies. */
export const REQUESTS_SHOWN = 3

/** How often a card reads its run while the approved write is being made, so "Approved." becomes "Approved. MOCK-22 created.". */
const WRITING_POLL_MS = 2_000

/** The run's facts, with the keys of what it wrote, so the card names the ticket it made. */
function factsOfRun(run: RunView): StageFacts {
  const facts = stageOfRun(run)
  return run.state === 'succeeded' ? { ...facts, refs: run.written.map((write) => write.external_reference).filter((ref) => ref !== '') } : facts
}

const READING = (failed: boolean, retry: () => void) => (
  <p className="muted" role="status">
    {failed ? <>I couldn’t read that request just now. <Button small onClick={retry}>Try again</Button></> : 'Reading the request'}
  </p>
)

interface CardProps {
  readonly request: RequestRef
  readonly listed: boolean
  readonly main: boolean
  readonly identify: boolean
  readonly nameOf: NameOf
}

/** A request waiting for someone else's yes is known by its run, which names its approval. */
function ApprovalCard(props: CardProps) {
  const { request } = props
  const run = useRun(request.approvalId === null ? request.runId : '')
  const approvalId = request.approvalId ?? (run.data && 'approval' in run.data ? run.data.approval?.approval_id : null)
  return approvalId ? <RequestCard {...props} approvalId={approvalId} /> : READING(run.isError, () => void run.refetch())
}

/**
 * One request as the sketch's approval card: what it writes, its pill, the first change, and Review and decide or Open. It follows
 * the request, so after a decision it keeps its place and says what happened at the left of its foot.
 */
function RequestCard({ request, approvalId, listed, main, identify, nameOf }: CardProps & { readonly approvalId: string }) {
  const source = useId()
  const { data: shown, isError, isFetching, refetch } = useApproval(approvalId)
  const standing = shown ? standingOf(shown.steps) : null
  const run = useRun(request.runId, { poll: standing?.is === 'approved' ? WRITING_POLL_MS : false })
  // Home refreshes even when the card is idle. A missing row may mean a decision
  // in another session or a page change. Recheck this request once to find out.
  const recheck = !listed && standing?.is === 'open'
  useEffect(() => {
    if (recheck) void refetch({ cancelRefetch: false })
  }, [recheck, refetch])
  if (!shown || !standing || (recheck && (isFetching || isError))) return READING(isError && !isFetching, () => void refetch())
  const canDecide = shown.you_can_decide && standing.is === 'open'
  const pill = approvalPill(standing, canDecide)
  const done = cardStatusWords(standing, run.data ? factsOfRun(run.data) : null)
  const [first] = shown.actions
  const summary = first ? titleOf(first) : null
  const others = shown.actions.length - 1
  const turn = turnWords(standing, nameOf)
  const result = done === null ? undefined : (
    <span className={cx(styles['cardDone'], standing.is === 'approved' && styles['cardOk'])}>
      {standing.is === 'approved' ? <IconCheck size={15} /> : null}
      {done}
    </span>
  )
  return (
    <Card
      title={approvalTitle(shown.actions)}
      pill={
        <Pill tone={pill.tone} data-approval-pill>
          {pill.label}
        </Pill>
      }
      status={
        identify ? (
          <span className={answers['requestRecord']}>
            <span id={source}>
              <bdi>{shown.use_case_name}</bdi> · Requested by <bdi>{nameOf(shown.requester)}</bdi>
            </span>
            {result}
          </span>
        ) : result
      }
      actions={
        <OpenButton
          variant={canDecide && main ? 'primary' : 'secondary'}
          item={approvalItem(approvalId)}
          to={`/approvals/${approvalId}`}
          {...(identify ? { 'aria-describedby': source } : {})}
        >
          {canDecide ? 'Review and decide' : 'Open'}
        </OpenButton>
      }
    >
      {shown.actions.length === 0 && shown.guards.length > 0 ? <p>Next: {shown.guards.map((guard) => guard.block).join(', ')}</p> : null}
      {summary ? <p>{others > 0 ? `${summary}, and ${count(others, 'more change')}` : summary}</p> : null}
      {turn ? <p className="muted">{turn}</p> : null}
    </Card>
  )
}

interface ApprovalCardsProps {
  /** What waits for me? Keep the way to the full queue beside this sentence. */
  readonly lead?: string
  /** Requests awaiting this person's decision follow Needs you. Their own pending requests come newest first. */
  readonly items: readonly RequestRef[]
  readonly total: number
  readonly nameOf: NameOf
  /**
   * For their own requests, which Needs you doesn't list: the rest come here, three at a time, with Show more, reading the next page
   * when the cards run past what is read. Without it, “N more” opens Needs you, which lists every request waiting for their yes.
   */
  readonly more?: Pager
}

/**
 * The requests as cards, three at first, then the rest in Needs you or with Show more. The answer keeps the requests it showed,
 * so a card stays after its decision. With one, it opens beside the chat on a wide screen.
 */
export function ApprovalCards({ items, total, nameOf, more, lead }: ApprovalCardsProps) {
  const memory = useContext(CardMemoryContext).approvals
  const [followed, setFollowed] = useState<readonly RequestRef[]>(() => memory.kept() ?? items.slice(0, REQUESTS_SHOWN))
  const [wanted, setWanted] = useState(followed.length)
  const shown = useMemo(() => {
    const fresh = items.filter((item) => !followed.some((request) => request.runId === item.runId))
    return [...followed, ...fresh.slice(0, Math.max(0, wanted - followed.length))]
  }, [followed, items, wanted])
  useEffect(() => memory.keep(shown), [memory, shown])
  const [only] = shown
  useShowBesideOnWide(shown.length === 1 && only ? (only.approvalId === null ? runItem(only.runId) : approvalItem(only.approvalId)) : null)
  const main = useMainButton() === 'primary'
  // Decided cards stay visible. Only cards still in this queue count towards its total.
  // A later approval on the same run is a different request.
  const pending = shown.filter((request) =>
    items.some((item) => request.approvalId === null ? request.runId === item.runId : request.approvalId === item.approvalId),
  )
  const left = Math.max(0, total - pending.length)
  const kept = shown.length - pending.length
  const pager: Pager | null = more
    ? {
        busy: more.busy,
        failed: more.failed,
        showMore: () => {
          setFollowed(shown)
          setWanted(shown.length + REQUESTS_SHOWN)
          if (items.length - pending.length < REQUESTS_SHOWN && items.length < total) more.showMore()
        },
      }
    : null
  // An older card may have dropped off a partially loaded page. In that case
  // the full count is known but the number beyond the cards is not.
  const all = total === 1 ? 'View request' : `View all ${String(total)} requests`
  const overflow = !pager && left > 0 ? (
    <OpenButton item={{ kind: 'needs' }} to="/workflows" variant={main && pending.length === 0 ? 'primary' : 'secondary'}>
      {lead || (kept > 0 && total > items.length) ? all : `${String(left)} more`}
    </OpenButton>
  ) : null
  return (
    <>
      {lead ? (
        <div className={answers['requestLead']}>
          <p>{lead}</p>
          {overflow}
        </div>
      ) : null}
      {shown.map((request) => (
        <div key={request.runId} data-run-card={request.runId} className={styles['cardSlot']}>
          <ApprovalCard
            request={request}
            listed={pending.includes(request)}
            main={main && request === pending[0]}
            identify={shown.length > 1 || total > 1}
            nameOf={nameOf}
          />
        </div>
      ))}
      {pager ? (
        <ShowMore shown={shown.length} total={total + kept} pager={pager} keys={shown.map((request) => request.runId)} rowAttr="data-run-card" />
      ) : !lead && overflow ? (
        <p className={styles['more']}>{overflow}</p>
      ) : null}
    </>
  )
}
