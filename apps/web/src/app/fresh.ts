/**
 * Moving onto a new version of the app without anyone having to reload.
 *
 * The service worker precaches the build, so an open tab keeps running the JavaScript it
 * loaded. A deploy installs the new worker in the background (it takes over at once — see the
 * `workbox` options in `vite.config.ts`), but the page on screen is still the old one, and
 * creators were left on a screen that had already changed — even after one reload, because
 * that reload was served by the worker that was being replaced.
 *
 * So the page watches for the new worker taking over and loads the new version at a moment
 * that loses nothing:
 *
 *   - at once, if the creator has not touched the page since it opened (the reload straight
 *     after a deploy, which used to need doing twice);
 *   - otherwise at the next change of screen, which leaves the current one anyway.
 *
 * Never while something is being saved or sent: a reload then would drop it. The next screen
 * change after it finishes does it instead.
 */

let stale = false
let touched = false
let busy: () => boolean = () => false

/** How often an open tab asks whether there is a new version. The browser alone asks daily. */
const EVERY = 30 * 60_000
/** Coming back to the tab asks too, but not more than this often. */
const AT_MOST = 5 * 60_000

function load() {
  if (busy()) return false
  window.location.reload()
  return true
}

/**
 * Start watching. Production only: in development there is no worker (see `main.tsx`).
 *
 * `isBusy` says whether something is being saved or sent right now.
 */
export function watchForNewVersion(isBusy: () => boolean) {
  if (!('serviceWorker' in navigator)) return
  busy = isBusy
  //: The first visit ever has no worker, and the one it installs takes over this page too —
  //: that is not a new version, and reloading for it would only flash the screen.
  const hadOne = !!navigator.serviceWorker.controller

  const mark = () => {
    touched = true
  }
  window.addEventListener('pointerdown', mark, { capture: true, once: true })
  window.addEventListener('keydown', mark, { capture: true, once: true })

  navigator.serviceWorker.addEventListener('controllerchange', () => {
    if (!hadOne || stale) return
    stale = true
    if (!touched) load()
  })

  let asked = Date.now()
  const ask = () => {
    asked = Date.now()
    void navigator.serviceWorker
      .getRegistration()
      .then((r) => r?.update())
      .catch(() => {
        /* offline, or the worker script is unreachable: the next ask tries again */
      })
  }
  window.setInterval(ask, EVERY)
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible' && Date.now() - asked > AT_MOST) ask()
  })
}

/**
 * Called after every change of screen, once the address names the new one: loads the new
 * version there if one is waiting. Returns whether it did.
 */
export function freshOnNavigate(): boolean {
  return stale && load()
}
