// "Back to Lumina" on Privacy and Terms: back where the reader came from — the Studio or the
// landing — instead of always the landing. Kept for the visit, so moving between Privacy and
// Terms does not make the other legal page the way back.
;(() => {
  const link = document.querySelector('[data-back]')
  if (!link) return
  const ours = /^https?:\/\/((app|www)\.)?lumina-video\.app\/|^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?\//
  const legal = /\/(privacy|terms)(\.html)?([?#]|$)/
  let back = null
  try { back = sessionStorage.getItem('lumina.back') } catch {}
  const from = document.referrer
  if (from && ours.test(from) && !legal.test(new URL(from).pathname)) {
    back = from
    try { sessionStorage.setItem('lumina.back', from) } catch {}
  }
  if (!back) return
  link.href = back
  //: The Studio is on its own address; the label says where the button goes.
  if (/\/\/(app\.|localhost:5173)/.test(back)) link.textContent = 'Back to the Studio'
})()
