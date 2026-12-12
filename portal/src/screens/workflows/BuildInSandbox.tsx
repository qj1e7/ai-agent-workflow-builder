import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router'
import { useErrorWords } from '../../api/context'
import { useBuildInSandbox } from '../../api/draftedQueries'
import { newIdempotencyKey } from '../../api/idempotency'
import { pressOnce, useLatch } from '../../api/latch'
import { isOperator } from '../../api/me'
import type { DraftedWorkflowView, Me } from '../../api/types'
import { Button } from '../../ui/Button'
import { IconExternal } from '../../ui/icons'
import { useShowDraft } from '../home/ChatProvider'
import { EVERY_BLOCK_WORKS } from './n8nChange'
import { openEditorTab, type EditorTab } from './editorTab'
import { WithN8nLogin } from './N8nLoginHint'
import { BUILD_IN_SANDBOX, BUILT_THERE } from './sandboxChange'
import styles from './Workflows.module.css'

/**
 * Build it in the sandbox (ADR 0058, point 6): a new workflow made from nothing in the sandbox n8n, opened in a new tab. Its card
 * goes in the chat, where Done in the sandbox reads it back as a draft for the same checks and approval. Drawn only for an Operator
 * who can edit in the sandbox n8n here, so nothing is shown where there is no sandbox.
 */
export function BuildInSandbox({ me }: { me: Me }) {
  const build = useBuildInSandbox()
  const show = useShowDraft()
  const navigate = useNavigate()
  const latch = useLatch()
  const words = useErrorWords()
  const [key, setKey] = useState(newIdempotencyKey)
  const [problem, setProblem] = useState<string | null>(null)
  const waiting = useRef<EditorTab | null>(null)
  useEffect(() => {
    const close = () => waiting.current?.close()
    window.addEventListener('pagehide', close)
    return () => {
      window.removeEventListener('pagehide', close)
      close()
    }
  }, [])
  if (!isOperator(me) || me.n8n_access !== true || show === null) return null
  const press = () => {
    const tab = openEditorTab(window)
    waiting.current = tab
    setProblem(null)
    pressOnce<DraftedWorkflowView>(latch, (outcome) => build.mutate(key, outcome), {
      onSuccess: (view) => {
        waiting.current = null
        if (view.in_n8n?.editor_url) tab?.go(view.in_n8n.editor_url)
        else tab?.close()
        setKey(newIdempotencyKey())
        show(view.drafted_id)
        void navigate('/')
      },
      onError: (error) => {
        tab?.close()
        setProblem(words(error))
      },
      onSettled: () => {
        waiting.current = null
      },
    })
  }
  return (
    <section className={styles['block']} aria-label={BUILD_IN_SANDBOX} data-section="build-in-sandbox">
      <div className={styles['sandboxOpen']}>
        <WithN8nLogin>
          <Button loading={build.isPending} onClick={press}>
            {BUILD_IN_SANDBOX}
            <IconExternal size={16} />
            <span className="visually-hidden"> (opens in a new tab)</span>
          </Button>
        </WithN8nLogin>
        <p className={styles['small']}>{BUILT_THERE} {EVERY_BLOCK_WORKS}</p>
      </div>
      {problem ? (
        <p className={styles['problem']} role="alert">
          {problem}
        </p>
      ) : null}
    </section>
  )
}
