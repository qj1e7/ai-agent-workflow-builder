import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { ConfirmLine } from './ConfirmLine'

const noop = () => undefined
const draw = (busy: boolean) => renderToStaticMarkup(<ConfirmLine groupName="Remove" question="Remove it?" keep="Keep it" yes="Remove" busy={busy} onKeep={noop} onYes={noop} />)

describe('a confirm line', () => {
  it('lets the person keep things before saying yes', () => {
    expect(draw(false)).not.toMatch(/<button[^>]*aria-disabled="true"[^>]*>Keep it/)
  })

  it('stops keep from dismissing a yes that is still being sent, since it can still complete (F17)', () => {
    expect(draw(true)).toMatch(/<button[^>]*aria-disabled="true"[^>]*>Keep it/)
  })
})
