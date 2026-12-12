import { useWorkflowChange } from '../../api/changeQueries'
import { ButtonLink } from '../../ui/Button'
import { MakeASandboxCopy } from '../workflows/Change'
import { sandboxOf } from '../workflows/sandboxChange'

export const CHANGE_IT = 'Change it'

/**
 * Change it, for a stop whose cause is in a block's code. It is the step that changes the code, a sandbox copy of the version in use,
 * the workflow page's own change flow, so it never lands on a page whose main button reads Open the run. Nothing is drawn until the
 * platform says whether a copy can be made. Where none can, the workflow's page is plainly that, and it says why there.
 */
export function ChangeIt({ useCaseId, primary }: { readonly useCaseId: string; readonly primary: boolean }) {
  const sandbox = sandboxOf(useWorkflowChange(useCaseId))
  if (sandbox.kind === 'loading') return null
  if (sandbox.kind === 'offered' && sandbox.offer.can_change) return <MakeASandboxCopy useCaseId={useCaseId} offer={sandbox.offer} leads={primary} running={false} label={CHANGE_IT} />
  return <ButtonLink to={`/workflows/${encodeURIComponent(useCaseId)}`}>Open the workflow</ButtonLink>
}
