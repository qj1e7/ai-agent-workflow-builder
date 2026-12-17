export interface Size {
  readonly width: number
  readonly height: number
}

export interface Box extends Size {
  readonly left: number
  readonly top: number
}

/** The window, less the rail on its left or top and a box docked at its foot. */
export interface View extends Size {
  readonly left: number
  readonly top: number
  readonly foot: number
}

/** The order the card tries them in. Bottom right is its own corner. */
const CORNERS = ['bottom-right', 'bottom-left', 'top-right', 'top-left'] as const
export type Corner = (typeof CORNERS)[number]

export interface Spot {
  readonly corner: Corner
  /** Only the card's one line shows. */
  readonly folded: boolean
}

/** What is on the page where the card could go. */
export interface Around {
  /** What the card never covers: an open menu, and the buttons that decide something. */
  readonly clear: readonly Box[]
  /** What the step points at. */
  readonly target: Box | null
  /** What the keyboard is on. */
  readonly focused: Box | null
}

export const CARD_GAP = 16
/** Room for a button's focus ring between it and the card. */
const CLEAR_GAP = 8

const shared = (aFrom: number, aSize: number, bFrom: number, bSize: number) => Math.max(0, Math.min(aFrom + aSize, bFrom + bSize) - Math.max(aFrom, bFrom))

function covered(corner: Corner, card: Size, view: View, box: Box): number {
  const left = corner.endsWith('left') ? view.left + CARD_GAP : view.width - card.width - CARD_GAP
  const top = corner.startsWith('top') ? view.top + CARD_GAP : view.height - view.foot - card.height - CARD_GAP
  return shared(left, card.width, box.left, box.width) * shared(top, card.height, box.top, box.height)
}

const grown = ({ left, top, width, height }: Box): Box => ({ left: left - CLEAR_GAP, top: top - CLEAR_GAP, width: width + 2 * CLEAR_GAP, height: height + 2 * CLEAR_GAP })

/** The corner of `from` that covers least of each group in turn. The card stays where it is while no other is better. */
function leastCovering(now: Corner, from: readonly Corner[], card: Size, view: View, groups: readonly (readonly Box[])[]): Corner {
  let left = from
  for (const boxes of groups) {
    const covers = (corner: Corner) => boxes.reduce((sum, box) => sum + covered(corner, card, view, box), 0)
    const fewest = Math.min(...left.map(covers))
    left = left.filter((corner) => covers(corner) === fewest)
  }
  return left.includes(now) ? now : (left[0] ?? now)
}

const groupsOf = ({ clear, target, focused }: Around) => [clear, target ? [target] : [], focused ? [focused] : []]

/** Where the open card goes when the person asked for it and there is no clear place. */
export const leastBad = (now: Corner, card: Size, view: View, around: Around): Corner => leastCovering(now, CORNERS, card, view, groupsOf(around))

/**
 * Where the card goes: whole in a corner clear of `clear` that doesn't hide what the step points at, or as its one line where no
 * corner has room for that, or nowhere when a menu fills the window. A target bigger than the card can't be hidden by it.
 */
export function spotFor(now: Corner, { whole, line }: { readonly whole: Size; readonly line: Size }, view: View, around: Around): Spot | null {
  const { target } = around
  const clear = around.clear.map(grown)
  const clearCorners = (card: Size) => CORNERS.filter((corner) => clear.every((box) => covered(corner, card, view, box) === 0))
  const hides = (corner: Corner) => target !== null && target.width <= whole.width && target.height <= whole.height && covered(corner, whole, view, target) > 0
  const fits = whole.height + 2 * CARD_GAP <= view.height - view.top - view.foot
  const open = fits ? clearCorners(whole).filter((corner) => !hides(corner)) : []
  if (open.length > 0) return { corner: leastCovering(now, open, whole, view, groupsOf(around)), folded: false }
  const folded = clearCorners(line)
  return folded.length > 0 ? { corner: leastCovering(now, folded, line, view, groupsOf(around)), folded: true } : null
}
