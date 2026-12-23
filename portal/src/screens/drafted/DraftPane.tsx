import { Fragment, useState } from 'react'
import { useDrafted } from '../../api/draftedQueries'
import { draftStage } from '../../api/draftProgress'
import type { DraftedWorkflowView } from '../../api/types'
import { cx } from '../../ui/cx'
import { Tabs } from '../../ui/Tabs'
import { AskTheTeam } from '../home/AskTheTeam'
import { DISCARDED_WORDS, draftedPill, needsBookingSystem, notDraftedWords, REQUEST_DETAILS, revisionWords } from './drafted'
import { DraftPill } from '../home/Building'
import { DRAFT_TABS, shownTab, tabsNeedingYou, type DraftTabId, type TabShown } from './draftTabs'
import { BookingQuestion, DraftReadProblem, Elapsed, Foot, LeftOutLine, NotChangedLine, piecesOf, ProblemLine, statusOf, useDraftWork, useLife } from './DraftParts'
import styles from './DraftPane.module.css'

/** Said under the Checks tab while nothing has been tried and no fix is offered. */
export const NO_CHECK_YET = 'There is no check result yet.'

/** The state pill beside the title in the panel's head, as Direction B puts it. It reads the draft the pane reads, from the same query. */
export function DraftHeadPill({ id }: { id: string }) {
  const view = useDrafted(id).data
  return view ? <HeadPill view={view} /> : null
}

function HeadPill({ view }: { view: DraftedWorkflowView }) {
  const pill = draftedPill(view.state, useLife(view))
  return pill ? <DraftPill label={pill.label} tone={pill.tone} /> : null
}

/**
 * The newest revision of a drafted workflow, beside the chat (ADR 0081, point 7): its head, four tabs, and at the foot the status line
 * and the one button. Every tab stays drawn, so what the person typed in the settings is never lost by looking at another tab.
 */
function Workspace({ view, tab, onTab }: { view: DraftedWorkflowView; tab: DraftTabId; onTab: (tab: DraftTabId) => void }) {
  const work = useDraftWork(view)
  const pieces = piecesOf(view, work, 'pane')
  const needing = tabsNeedingYou(view, work.ask.edits)
  const nothingChecked = view.simulation == null && view.refinement == null
  return (
    <div className={styles['pane']}>
      <div className={styles['top']}>
        <div className={styles['head']}>
          <span className={styles['version']}>{revisionWords(view.revision)}</span>
        </div>
        <NotChangedLine view={view} />
        <LeftOutLine view={view} />
        <Tabs
          className={cx(styles['tabs'])}
          label="Draft sections"
          value={tab}
          onChange={onTab}
          tabs={DRAFT_TABS.map(({ id, label }) => ({
            value: id,
            label: needing.has(id) ? (
              <>
                {label}
                <span className={styles['dot']} aria-hidden="true" />
                <span className="visually-hidden"> (needs you)</span>
              </>
            ) : (
              label
            ),
          }))}
        />
      </div>
      <div className={styles['views']} data-shown={tab}>
        {DRAFT_TABS.map(({ id, sections }) => (
          <div key={id} className={styles['view']} hidden={tab !== id} data-view={id}>
            {sections.map((section) => (
              <Fragment key={section}>{pieces[section]}</Fragment>
            ))}
            {id === 'checks' && nothingChecked ? <p className="muted">{NO_CHECK_YET}</p> : null}
          </div>
        ))}
      </div>
      <div className={styles['bar']} data-bar>
        <ProblemLine work={work} />
        <span className={styles['status']}>{statusOf(view, work)}</span>
        <span className={styles['actions']}>
          <Foot view={view} send={work.send} onProblem={work.setProblem} />
        </span>
      </div>
    </div>
  )
}

/**
 * The draft the side panel shows. While a newer revision is being drafted, or after a discard, it says so in place of the tabs. Each
 * revision draws afresh, but the tab it shows is kept here, for this draft only, so a new revision opens where the last one was
 * unless it asks the person something.
 */
export function DraftPane({ id }: { id: string }) {
  const query = useDrafted(id)
  const view = query.data
  const [shown, setShown] = useState<(TabShown & { readonly draft: string }) | null>(null)
  if (query.isError && (!view || view.state === 'drafting')) return <DraftReadProblem query={query} />
  if (view === undefined) {
    return (
      <p className="muted" role="status">
        Reading the draft
      </p>
    )
  }
  if (view.state === 'discarded') return <p className="muted">{DISCARDED_WORDS}</p>
  if (view.state === 'drafting') return <Elapsed since={Date.parse(view.started_at)} stage={draftStage(view)} />
  if (needsBookingSystem(view)) return <BookingQuestion view={view} />
  if (view.state === 'not_drafted') {
    // The panel's title already says it couldn't draft it. The reason, when there is one, then the card's way to get help, so it is never blank.
    const said = view.said?.trim() || 'I couldn’t draft that.'
    const why = notDraftedWords(said)
    return (
      <>
        <p className="muted" role="status">{why || REQUEST_DETAILS}</p>
        <AskTheTeam capability="Draft an n8n workflow" starter={`I asked the Planner for: ${view.words}\n\n${said}`} />
      </>
    )
  }
  const revision = view.revision
  const tab = shownTab(view, shown?.draft === id ? shown : null)
  // Kept as it is drawn, so the next revision starts from it.
  if (shown?.draft !== id || shown.revision !== revision || shown.tab !== tab) setShown({ draft: id, revision, tab })
  return <Workspace key={revision} view={view} tab={tab} onTab={(next) => setShown({ draft: id, revision, tab: next })} />
}
