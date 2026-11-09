/* The Studio's Space theme, painted behind the page: two faint nebulae and a field of stars
   from a fixed seed, so it is the same sky as in the Studio (apps/web/src/frame/Theme.tsx,
   `Space`). Keep the two in step. */
;(function () {
  var c = document.querySelector('canvas.sky')
  if (!c) return
  function paint() {
    var dpr = Math.min(window.devicePixelRatio || 1, 2)
    var w = (c.width = Math.round(window.innerWidth * dpr))
    var h = (c.height = Math.round(window.innerHeight * dpr))
    var g = c.getContext('2d')
    if (!g) return
    g.fillStyle = '#03040a'
    g.fillRect(0, 0, w, h)
    function glow(x, y, r, colour) {
      var gr = g.createRadialGradient(x, y, 0, x, y, r)
      gr.addColorStop(0, colour)
      gr.addColorStop(1, 'rgba(0,0,0,0)')
      g.fillStyle = gr
      g.fillRect(0, 0, w, h)
    }
    glow(w * 0.78, h * 0.22, w * 0.45, 'rgba(110,80,210,.30)')
    glow(w * 0.2, h * 0.8, w * 0.4, 'rgba(30,110,210,.22)')
    glow(w * 0.55, h * 0.55, w * 0.3, 'rgba(230,120,170,.10)')
    glow(w * 0.92, h * 0.05, w * 0.25, 'rgba(255,175,95,.12)')
    var seed = 7
    function rnd() {
      return (seed = (seed * 16807) % 2147483647) / 2147483647
    }
    var n = Math.round((w * h) / (2600 * dpr))
    for (var k = 0; k < n; k++) {
      var x = rnd() * w
      var y = rnd() * h
      var r = (Math.pow(rnd(), 3) * 1.3 + 0.35) * dpr
      g.globalAlpha = 0.25 + rnd() * 0.75
      g.fillStyle = rnd() > 0.85 ? '#cfe0ff' : rnd() > 0.9 ? '#ffe2c4' : '#fff'
      g.beginPath()
      g.arc(x, y, r, 0, Math.PI * 2)
      g.fill()
    }
    g.globalAlpha = 1
  }
  paint()
  var wait = 0
  window.addEventListener('resize', function () {
    clearTimeout(wait)
    wait = setTimeout(paint, 300)
  })
})()
