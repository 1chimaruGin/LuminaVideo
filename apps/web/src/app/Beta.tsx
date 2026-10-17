/**
 * The beta badge.
 *
 * Lumina is in open beta, and parts of it show it — sign-in providers marked "not set up", an
 * identity kit with fixed rows. Said once, plainly, beside the name, those read as early
 * rather than broken. A small pill rather than a banner: it sets an expectation, it is not an
 * apology, and it should not compete with the mark.
 *
 * It opens a two-line note on click, closed by a click elsewhere or Escape. There is no
 * feedback link yet; when there is, it belongs in that note. Removing the badge at launch is
 * deleting its two uses.
 */
import { usePopover } from './popover'

export function Beta({ align = 'start' }: { align?: 'start' | 'center' }) {
  const { open, setOpen, root } = usePopover()
  return (
    <span className="beta-wrap" ref={root} data-align={align}>
      <button
        type="button"
        className="beta"
        aria-expanded={open}
        aria-label="Open beta: what that means"
        onClick={() => setOpen((v) => !v)}
      >
        Beta
      </button>
      {open ? (
        <span className="beta-note" role="note">
          <b>Lumina is in open beta.</b>
          Some parts are still being built, and things will change as early creators use it.
        </span>
      ) : null}
    </span>
  )
}
