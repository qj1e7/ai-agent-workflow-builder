import { useNewNames } from '../../api/changeQueries'
import { useErrorWords } from '../../api/context'
import { useLatch } from '../../api/latch'
import type { UseCaseView } from '../../api/types'
import { Button } from '../../ui/Button'
import { useChatNavigate } from '../../ui/fromChat'
import { IconInfo } from '../../ui/icons'
import { Note } from './Banner'
import { newNamesLabel, newNamesOffer, renamingWords, repositoriesMoved } from './workflow'
import styles from './Workflows.module.css'

/** Use react/react: opens the change that reads the new name, then its workflow, where Deploy to live is (ADR 0065, amended 18 Dec 2026). */
export function UseNewNamesButton({ useCaseId, label, primary, describedBy }: { useCaseId: string; label: string; primary: boolean; describedBy?: string }) {
  const navigate = useChatNavigate()
  const rename = useNewNames(useCaseId)
  const latch = useLatch()
  const words = useErrorWords()
  const press = () => latch.run((settled) => rename.mutate(undefined, { onSuccess: () => navigate(`/workflows/${useCaseId}`), onSettled: settled }))
  return (
    <>
      <Button variant={primary ? 'primary' : 'secondary'} small={!primary} loading={rename.isPending} onClick={press} aria-describedby={describedBy}>
        {label}
      </Button>
      {rename.isError ? (
        <span className={styles['problem']} role="alert">
          {words(rename.error)}
        </span>
      ) : null}
    </>
  )
}

/**
 * Each GitHub repository the version in use reads that moved, on its workflow's page. An Operator, who may change it, gets the one action
 * its Needs you row leads to. Anyone else reads the words alone.
 */
export function MovedRepositories({ useCase, operator }: { useCase: Pick<UseCaseView, 'use_case_id' | 'repositories_moved' | 'repository_moves' | 'renaming'>; operator: boolean }) {
  const lines = repositoriesMoved(useCase)
  const moves = useCase.repository_moves ?? []
  if (lines.length === 0) return null
  const renaming = useCase.renaming ?? null
  return (
    <>
      {lines.map((moved) => (
        <Note key={moved}>{moved}</Note>
      ))}
      {operator && moves.length > 0 ? (
        <p className={styles['noteLine']}>
          <IconInfo size={16} />
          <span>{renaming === null ? newNamesOffer(moves) : renamingWords(renaming)}</span>
          {renaming === null ? <UseNewNamesButton useCaseId={useCase.use_case_id} label={newNamesLabel(moves)} primary={false} /> : null}
        </p>
      ) : null}
    </>
  )
}
