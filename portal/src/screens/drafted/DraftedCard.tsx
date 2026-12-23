import { Fragment, useContext, useEffect } from 'react'
import { useDrafted } from '../../api/draftedQueries'
import { draftStage } from '../../api/draftProgress'
import type { DraftedWorkflowView } from '../../api/types'
import { Button } from '../../ui/Button'
import { Card } from '../../ui/Card'
import { OpenButton } from '../../ui/OpenItem'
import { OpensInPanel } from '../../ui/sidePanel'
import { AskTheTeam } from '../home/AskTheTeam'
import { recordDraft } from '../home/plannerTiming'
import { useShowBesideOnWide } from '../home/autoOpen'
import { offerLabel } from '../home/answers'
import { useAsker } from '../home/asker'
import { AskPlanner, useMainButton } from '../home/primary'
import { deployLines, DISCARDED_WORDS, draftedPath, draftedTitle, DRAFTING_TITLE, inN8nWords, needsBookingSystem, notDraftedWords, OPEN_THE_DRAFT, REQUEST_DETAILS, settledWords } from './drafted'
import { CARD_ORDER } from './draftTabs'
import { BookingQuestion, DraftReadProblem, Elapsed, Foot, Head, LeftOutLine, NotChangedLine, piecesOf, ProblemLine, statusOf, useDraftWork, useLife } from './DraftParts'
import styles from './Drafted.module.css'

export { EditInN8n, InN8nActions } from './DraftParts'

/** A revision that has been read, whole, on a page outside the chat: the step line, In short, what was added, the flags, and where it stands. */
function Revision({ view }: { view: DraftedWorkflowView }) {
  const work = useDraftWork(view)
  const pieces = piecesOf(view, work)
  return (
    <Card title={draftedTitle(view)} pill={<Head view={view} revision={view.revision} life={work.life} />} status={statusOf(view, work)} actions={<Foot view={view} send={work.send} onProblem={work.setProblem} />}>
      <NotChangedLine view={view} />
      <LeftOutLine view={view} />
      {CARD_ORDER.map((id) => (
        <Fragment key={id}>{pieces[id]}</Fragment>
      ))}
      <ProblemLine work={work} />
    </Card>
  )
}

/**
 * The newest revision in the chat: its title, where it stands and one button that opens the draft beside the chat (ADR 0081, point 7).
 * On a wide screen the draft opens by itself when this card arrives, as a run or a request does. A change the drafter couldn't make
 * says so first, so the card never reads as if it was made.
 */
function CompactDraft({ view }: { view: DraftedWorkflowView }) {
  const main = useMainButton()
  const life = useLife(view)
  useShowBesideOnWide({ kind: 'draft', id: view.drafted_id })
  const stands = view.not_changed ?? inN8nWords(view) ?? deployLines(view)[0]?.words
  return (
    <Card
      title={draftedTitle(view)}
      pill={<Head view={view} revision={view.revision} life={life} />}
      status={stands ? <span role="status">{stands}</span> : undefined}
      actions={
        <OpenButton item={{ kind: 'draft', id: view.drafted_id }} to={draftedPath(view.drafted_id)} variant={main}>
          {OPEN_THE_DRAFT}
        </OpenButton>
      }
    />
  )
}

interface RequestRecovery {
  readonly restoreRequest?: ((draftedId: string) => void) | undefined
}

/**
 * A draft the drafter couldn't make: the heading says so, the words say why once, and the task it could draft instead is a button
 * that asks the Planner for it, as a free reply's offer does. Only an Operator in the chat gets it: an Approver's words never start
 * a draft (ADR 0057), and outside the chat nothing could send it.
 */
function NotDrafted({ view, revision, restoreRequest }: { view: DraftedWorkflowView; revision: number } & RequestRecovery) {
  const main = useMainButton()
  const ask = useContext(AskPlanner)
  const operator = useAsker() === 'operator'
  const said = view.said?.trim() || 'I couldn’t draft that.'
  const why = notDraftedWords(said)
  const instead = view.instead && ask && operator ? view.instead : null
  const edit = !instead && operator && main === 'primary' && view.revision === 1 && view.words.trim() ? restoreRequest : null
  return (
    <Card title={draftedTitle(view)} pill={<Head view={view} revision={revision} />} foot={<AskTheTeam capability="Draft an n8n workflow" starter={`I asked the Planner for: ${view.words}\n\n${said}`} />}>
      {why || !instead ? <p className={styles['said']} role="status">{why || REQUEST_DETAILS}</p> : null}
      {edit ? (
        <div className={styles['picks']}>
          <Button variant={main} onClick={() => edit(view.drafted_id)}>Edit request</Button>
        </div>
      ) : null}
      {instead ? (
        <div className={styles['picks']}>
          <Button variant={main} onClick={() => ask?.(instead)}>
            {offerLabel(instead)}
          </Button>
        </div>
      ) : null}
    </Card>
  )
}

/**
 * The drafted workflow's card, from the platform's own account of it (ADR 0051). Each card knows its revision: once a newer one
 * exists, an older card settles into one line, so only the newest asks anything. `pressed` is when the person sent the words the
 * Planner started it from, so its working time counts the Planner's own time too.
 */

export function DraftedCard({ draftedId, revision, pressed = null, restoreRequest }: { draftedId: string; revision: number; pressed?: number | null } & RequestRecovery) {
  const query = useDrafted(draftedId)
  const opener = useContext(OpensInPanel)
  const view = query.data
  useEffect(() => recordDraft(pressed, revision, view), [pressed, revision, view])
  if (query.isError && (!view || (revision >= view.card_revision && (view.state === 'drafting' || revision > view.revision)))) {
    return <Card title="Draft status unavailable"><DraftReadProblem query={query} /></Card>
  }
  if (view === undefined) {
    return (
      <Card title={DRAFTING_TITLE} pill={<Head view={{ state: 'drafting' }} revision={revision} />}>
        <Elapsed since={pressed} />
      </Card>
    )
  }
  if (revision < view.card_revision) {
    return (
      <Card title={draftedTitle(view)}>
        <p className={styles['note']}>{settledWords(revision, view.card_revision)}</p>
      </Card>
    )
  }
  if (view.state === 'discarded') {
    return (
      <Card title={draftedTitle(view)} pill={<Head view={view} revision={view.revision} />}>
        <p className={styles['note']}>{DISCARDED_WORDS}</p>
      </Card>
    )
  }
  if (view.state === 'drafting' || revision > view.revision) {
    return (
      <Card title={draftedTitle(view)} pill={<Head view={{ state: 'drafting' }} revision={revision} />}>
        <Elapsed since={pressed ?? (view.state === 'drafting' ? Date.parse(view.started_at) : null)} stage={revision <= view.revision ? draftStage(view) : undefined} />
      </Card>
    )
  }
  if (needsBookingSystem(view)) {
    return (
      <Card title={draftedTitle(view)} pill={<Head view={view} revision={revision} />}>
        <BookingQuestion view={view} restoreRequest={restoreRequest} />
      </Card>
    )
  }
  if (view.state === 'not_drafted') return <NotDrafted view={view} revision={revision} restoreRequest={restoreRequest} />
  return opener ? <CompactDraft view={view} /> : <Revision view={view} />
}
