# Stickers

Built-in stickers a creator can place over their video (like, subscribe, bell, follow, ...).
One copy serves both the editor preview and the export, so what is previewed is what is
burnt in.

## Layout

One folder per kind of sticker, one file per style:

```
stickers/
  subscribe/
    red.webm
    neon.webm
    minimal.png
  like/
    neon.png
  like-subscribe-bell/     ← a combo: its parts, in the order they appear on screen
    neon.webm
```

A project stores `<kind>/<style>` (`subscribe/neon`). The editor shows each folder as a row
and each file in it as one of its styles, so a new style is a new file — no code change.

- **Names:** lowercase, hyphenated, for kinds and styles alike (`thumbs-up/dark-round.png`).
- **Styles line up:** reuse a style name across kinds when the look matches (`red`, `white`,
  `neon`, `minimal`, `cartoon`), so `like/neon` and `subscribe/neon` belong together.
- **Combos** are kinds named by their parts in on-screen order (`like-subscribe-bell/`), never
  `all/` or `combo/`; the same parts always give the same name.
- **One file per style:** a project stores `kind/style`, so `subscribe/red.webm` and
  `subscribe/red.png` cannot both exist — give the still its own style (`red-still.png`).
- **Never rename or overwrite** a file projects use — add a new style (`red-2.webm`).
- **Formats:** PNG with transparency, at least 512 px on the long side, for still stickers;
  WebM (VP9 with alpha) for animated ones. A GIF is converted to WebM by `make stickers` and
  then ignored; a green-screen GIF must be keyed out first.
- **After adding or removing a file**, run `make stickers`: it writes `index.json` (each
  sticker's length, size and visible box), which the editor and the renderer read. Commit
  the index with the files.

## Rules
- **Licence:** every file must allow commercial use in videos creators publish. No platform
  logos or button art (YouTube, TikTok, ...) — those are trademarks.

## Sources

| File | Source | Licence |
|---|---|---|
| `like-comment-share/red.png` | Downloaded by the owner as "Like comment share icon transparent png.jpeg"; background cut out and enlarged | Not recorded — to check |
| `like-comment-share/blue.png` | Downloaded by the owner as "Facebook Social Media Icon Facebook Logo, Facebook Icons, Social Icons…"; background cut out and enlarged | Not recorded — to check. **Facebook's button art**: added on the owner's decision (28 November 2026) despite the rule above |
| `like-love/3d.png` | Downloaded by the owner as "Mídia Social 3d Como Com Coração PNG…" (a free-download PNG site); background cut out and enlarged | Not recorded — to check. **Facebook's reaction art**: added on the owner's decision (28 November 2026) despite the rule above |
