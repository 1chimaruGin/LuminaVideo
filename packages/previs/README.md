# @lumina/previs — shot formats and the previs engine

Previs = a rough 3D version of a shot, made before any AI picture or video. It fixes **who is where, how big, facing
which way, moving how, seen from where**. The renders it makes (grey reference, depth, edges, masks, first frame) then
guide the video model, so the model paints the shot instead of inventing its layout.

Phase 0 defined the formats; Phase 1 (this package's `src/`) is the engine that turns a shot file into render passes.
Real models (CC0 glTF) and the planner come later.

## Decisions (2026-11-18)

- **Three.js is the engine.** It renders in the user's browser on their own GPU, so we rent no GPU server. Automated
  jobs render the same scene in headless Chromium (software WebGL when there is no GPU). Blender is only for inspecting
  or editing models.
- **One shot = one JSON file**, checked against [`schema/shot.schema.json`](schema/shot.schema.json). Claude writes them
  now; the planner writes them inside the app later (the schema doubles as its structured-output format).
- **Scene + shot split, now.** A [scene file](schema/scene.schema.json) holds what happens once (world, cast, scenery,
  actors, crowds, markers); short shot files point at it (`"scene": "<id or relative path>"`) and add only the camera,
  their time span `t` on the scene timeline, target, outputs and small overrides (`cast`, `world`, `hide`). One action,
  many angles, no copy-paste. A self-contained shot (everything in one file) stays valid.
- **Shot intent: later.** The app's planner may one day output a smaller "shot intent" (a few words → cast, formation,
  camera) that our code expands into this format. Not in v1: the planner writes full shots.
- **Shots name roles, the cast picks the look.** `"role": "soldier"` plus `"cast": {"soldier": …}`. The same shot can use
  a stand-in, a free CC0 model or the user's upload, depending on the task.
- **Assets carry real sizes and named sockets** (attach points), so a lance sits in a hand and a rider on a seat
  without anyone typing coordinates. Catalogue entries follow [`schema/asset.schema.json`](schema/asset.schema.json).
- **Licences: CC0 only in v1** (plus our own models and the user's uploads). `license.status: pending` makes the engine
  refuse the asset unless a dev flag is set (`allowPending` / `--allow-pending`). CC-BY waits until videos carry credits.
- **Model storage: R2, addressed by sha256.** The glTF loader will take a resolver function (`sha256 → bytes`); there
  is no R2 code yet, and until a model is loaded a box of its catalogue size stands in.
- **Crowds are instanced.** Every primitive in a shot is an instance of one shared unit geometry, drawn through one
  InstancedMesh per shape; a crowd's members share N animation phase variants (default 6), so the rig runs N times per
  frame, not once per soldier. That is what makes the 239-soldier S02 march build in ~40 ms instead of Blender's minutes.

## Conventions

| | |
|---|---|
| Units | metres, seconds, degrees |
| Axes | Y up, right-handed (same as glTF and Three.js). The ground is the XZ plane. |
| Facing | `yaw` 0 faces +Z, 90 faces +X |
| Asset space | faces +Z, origin at the feet or base centre; long props (spears, poles, umbrellas) stand along +Y |
| Ids | lowercase, digits, `_` and `-`; asset ids are `family/name` |
| Sockets | lowercase: `hand_l`, `hand_r`, `head`, `hip`, `back`; `neck`, `rump` on animals; `driver`, `wheel_fl` on cars; `grip`, `tip` on props |
| Determinism | same file + same `seed` = the same frames, every time (seeded RNG, no clock; tested down to PNG bytes) |
| Time | every time in a file is scene time; a shot's frame i shows `t[0] + i / fps` |
| Lens | mm on a full-frame 36 × 24 mm sensor; landscape and square fit 36 mm across, portrait fits it top to bottom |

## A shot file

```json
{
  "version": "previs/1",
  "id": "anawrahta_p2_s02",
  "target": "omni-1.2", "frames": 81, "fps": 16, "aspect": "16:9",
  "world": { "set": { "asset": "set/riverside_road", "params": { "river_at": 14 } }, "sky": "golden_hour" },
  "cast": { "king": { "asset": "person/standin", "params": { "headwear": "crown" } }, "royal_lance": "prop/lance_royal" },
  "actors": [
    { "id": "el0", "asset": "kit/war_elephant", "at": [6, 0, 0], "yaw": 90,
      "parts": { "rider": { "role": "king", "hold": { "hand_l": "@royal_lance" } } },
      "motion": [{ "type": "path", "t": [0, 5.06], "points": [[6, 0, 0], [13.6, 0, 0]], "gait": "walk" }] }
  ],
  "crowds": [{ "id": "army", "role": "soldier", "formation": { "type": "column", "center": [-7, 0, 0], "yaw": 90, "abreast": 9 },
               "action": "march", "march": { "t": [0, 5.06], "speed": 1.5 } }],
  "camera": { "lens": 38.6, "move": { "type": "track", "pos": [-10, 9, 22], "look": [-2, 1.5, 0], "by": [7.6, 0, 0] } },
  "outputs": { "passes": ["ref", "depth", "first_frame"] }
}
```

Full examples, all valid against the schemas (`pnpm --filter @lumina/previs check`):

| File | Shows |
|---|---|
| [`anawrahta_p2_s02_march.json`](examples/anawrahta_p2_s02_march.json) | crewed war elephants (kit), a 9-abreast army mixing spearmen, archers and banners, a tracking camera |
| [`anawrahta_p2_lance.scene.json`](examples/anawrahta_p2_lance.scene.json) | a **scene**: the king throws the lance overhand (`ballistic` with `point: tip`: 24 m/s, 9.6° down from y 3.99); the blade passes 0.292 m out on the outside of Kyansittha's left arm at 1.434 s, cutting the rope, and sticks tip-first 3.36 m behind the post at 1.582 s, 22° deep 0.45 m |
| [`anawrahta_p2_s13_throw_wide.json`](examples/anawrahta_p2_s13_throw_wide.json) | shot of that scene: the wide throw, t 0–2 s |
| [`anawrahta_p2_s14_cut_down.json`](examples/anawrahta_p2_s14_cut_down.json) | shot: straight down over Kyansittha's left shoulder at the cut, t 1.25–1.65 s |
| [`anawrahta_p2_s15_landing.json`](examples/anawrahta_p2_s15_landing.json) | shot: side view of the landing, t 1.35–3 s |
| [`car_city_drive.json`](examples/car_city_drive.json) | a car with a driver changing lanes, oncoming traffic, pedestrians, a chase camera, 9:16 |
| [`plane_takeoff.json`](examples/plane_takeoff.json) | ground roll, rotation and climb from keyframes; a panning camera |
| [`ad_bottle_orbit.json`](examples/ad_bottle_orbit.json) | an ad: the advertiser's real bottle size and label image, studio set, orbiting 85 mm camera |

### What a shot can say

- **world**: a set (riverside road, palace courtyard, city street, studio…) with its own params, plus ground, sky, sun, fog.
- **scenery**: static things, placed once, along a line (`along`) or scattered (`scatter`); repeats are instanced.
- **actors**: anything that matters one by one. Start `at` a position or `on` another actor's socket, with a `pose`,
  things it `hold`s, kit `parts` to change, and a `motion` list:
  - `path`: move along points; the walk, run, gallop or drive animation is picked from the speed so feet don't slide;
  - `keys`: exact keyframes (position, yaw, pitch, roll, pose);
  - `clip`: play a body motion in place (throw, wave, shoot_bow);
  - `attach`: ride on / be held by a socket for a span;
  - `ballistic`: thrown or falling under gravity, sticking where it hits;
  - `follow`, `orbit`, `hold`.
- **crowds**: a role (or a weighted `mix` of roles, each holding its own thing) in a `block`, `column`, `line`, `scatter`
  or `ring`, kept clear of named actors (`avoid`), marching together with animation phase variants so they don't move in lockstep.
- **camera**: lens in mm and one move: `static`, `pan`, `track`, `dolly`, `orbit`, `crane`, `follow` or `keys`; optional handheld `shake`.
- **markers**: named moments (where a voice line starts, when the rope is cut).
- **outputs**: `ref`, `depth`, `edges`, `normals`, `masks`, `first_frame`, `last_frame`.
- **target**: a video-model preset from [`schema/targets.json`](schema/targets.json) (Omni, LTX, Wan VACE, HeyGen) that
  sets fps, length limits, resolution and which passes that model can use. Explicit fields win.

### A scene and its shots

```json
{ "version": "previs-scene/1", "id": "anawrahta_p2_lance", "duration": 3,
  "world": { … }, "cast": { … }, "actors": [ … ], "markers": [{ "t": 1.0, "label": "release" }] }
```

```json
{ "version": "previs/1", "id": "anawrahta_p2_s14", "scene": "anawrahta_p2_lance.scene.json", "t": [1.2, 1.65],
  "target": "omni-1.2", "fps": 24,
  "camera": { "lens": 40, "move": { "type": "static", "pos": [10.6, 6.5, 0.45], "look": [10.6, 1.0, 0.45] } } }
```

`scene` is a path relative to the shot, or a scene id found next to it (`<id>.scene.json`, `<id>.json`, or any scene
file in that folder). With a scene, the shot may add `cast` and `world` entries (they win), `markers`, and `hide` (actor
or crowd ids to leave out); its actors, crowds and scenery come only from the scene. Without frames or duration the
shot lasts `t[1] − t[0]`.

## A catalogue entry

One file per asset at `catalogue/<family>/<name>.json`. Version 1 has 21 entries, all code-built stand-ins (Phase 1
builds every one): a person, an elephant, the war-elephant kit, a howdah, lance, spear, bow, goad, banner, umbrella,
post, rope, toddy palm, a car, a plane, a bottle, and five sets.

A **kit** is a base plus parts on its sockets. [`kit/war_elephant`](catalogue/kit/war_elephant.json) is the elephant
with a howdah, the mahout astride the neck, the rider cross-legged in the howdah, a kneeling attendant behind him, and
a rear rider astride the rump. Only the king's attendant holds the shwe hti; it is the king's alone. Its crew comes from published sources (see its notes). A shot changes one part, e.g.
`"parts": {"rider": {"role": "king"}}` or `{"rear": {"hold": {"hand_l": "prop/bow"}}}`.

A downloaded model looks like this:

```json
{
  "version": "previs-asset/1",
  "id": "quadruped/horse_cc0",
  "family": "quadruped",
  "source": { "kind": "gltf", "file": "assets/quadruped/horse.glb", "sha256": "…", "fix": { "yaw": 180 } },
  "size": { "height": 1.6, "fit": "height" },
  "sockets": { "saddle": { "at": [0, 1.45, 0.1], "kind": "seat", "pose": "astride" } },
  "clips": { "walk": { "source": "Walk", "loop": true, "stride": 1.8, "speed": [0.5, 2.0] },
             "gallop": { "source": "Gallop", "loop": true, "stride": 6.0, "speed": [6, 15] } },
  "license": { "name": "CC0-1.0", "status": "verified", "author": "…", "url": "…", "checked": "2026-11-20" }
}
```

`license.status: pending` blocks an asset (the engine refuses it) until someone has checked it.


## The engine (Phase 1)

```sh
pnpm --filter @lumina/previs check                       # catalogue + every example (or given files)
pnpm --filter @lumina/previs render packages/previs/examples/anawrahta_p2_s02_march.json --out out/s02
pnpm --filter @lumina/previs render <shot.json> --passes ref,depth --frames 10 --size 512x288 [--no-shadows] [--allow-pending]
pnpm --filter @lumina/previs preview                     # http://localhost:5181: pick a shot, scrub, switch passes
pnpm --filter @lumina/previs test                        # vitest (PREVIS_SKIP_BROWSER=1 skips the headless test)
```

`render` checks the shot, bundles the engine with Vite, opens it in headless Chromium through Playwright (the browsers
apps/web's e2e tests already installed; SwiftShader when there is no GPU), renders each frame on request — there is no
real-time clock — and writes `<out>/<pass>/f_0001.png…`, `<out>/<pass>.mp4` (ffmpeg, H.264) and
`first_frame.png` / `last_frame.png`. Paths are relative to where you ran pnpm; the default is `packages/previs/out/<id>/`.

| Module | Does |
|---|---|
| `src/validate.ts` | Ajv (2020-12) on shots, scenes and catalogue entries, then cross-references: assets exist, roles are cast, sockets exist, kit parts, avoid / attach / follow targets, clips and gaits, params against each asset's params schema, licences. Every problem has `file:path` and a reason. |
| `src/catalogue.ts` | entries by id, sockets (a kit offers its base's), licence gate, params check, one shared model per (asset, params, look) |
| `src/builders/` | every builder the catalogue names: `standin.person` (stand, sit, kneel, kneel_sit, cross, lie, astride, drive, crouch, tied; thighs + shins so seated people fold at the knee), `standin.quadruped` (elephant, horse, buffalo), lance, rod, umbrella, banner, bow, post, rope_binding, howdah, palm, car, plane, `product.bottle`, and the five sets. Primitives at real size, faces +Z, named sockets. |
| `src/plan.ts`, `src/crowd.ts` | a shot → nodes (actors, kit parts, held props), crowds (block / column / line / scatter / ring, seeded jitter, weighted mix with per-role holds, avoid with clearance from actors' footprints), scenery, set |
| `src/timeline.ts`, `src/motion.ts` | `evaluate(plan, t)`: pure and deterministic. hold, path (linear / smooth, speed or span, ease, face along, bank; gait from speed and clip stride, phase = distance / stride so feet don't slide), keys (monotone smooth, linear, step; pos, yaw, pitch, roll, pose), clip (throw, wave, shoot_bow), attach (socket follow, aim), ballistic (velocity, or hit + speed solved; gravity; along_flight / spin / keep; `point` = which socket flies the parabola, e.g. a lance's tip; sticks `depth` into the ground; the hand-off from an attach starts where the hand left it), follow, orbit |
| `src/camera.ts` | lens → FOV, static / pan / track / dolly / orbit / crane / follow / keys, seeded shake |
| `src/render/view.ts` | Three.js: one InstancedMesh per primitive shape; passes ref (flat colours, hemisphere + sun with shadows + a fill from the camera), depth (linear, near white → far black; near / far fitted to what the camera sees unless `outputs.depth` gives them), edges, normals, masks (per actor or per role) |

Measured on this machine (WSL, SwiftShader, no GPU), S02 at 1024×576: scene build 44 ms (plan 35 + Three.js 9),
4 736 instances in 5 InstancedMeshes, 239 soldiers + 3 crewed elephants; per frame ref ≈ 170 ms, depth ≈ 110 ms
including PNG encoding and transfer; 81 frames of both passes plus mp4s in 25 s. The same frame renders to identical
PNG bytes every time (`test/render.test.ts`).

Depth fit: near = the closest visible surface (ignoring stray pixels), but no more than half the subjects' depth span or
35 % of their distance in front of them; far = the farthest actor or crowd member plus the same margin. Sets and
scenery beyond go black. S02 gets 15.8–40.3 m (the Blender test used a hand-set 14–45 m).

### Format changes made while building Phase 1

- **shot.schema.json**: added `scene`, `t` (span on the scene timeline) and `hide`; a shot with `scene` may not have
  `actors`, `crowds` or `scenery`, and `hide` needs a `scene`. Descriptions now say key times are scene times, orbit
  `height` is absolute y and orbit angles use the yaw convention, shake is in degrees and Hz; target presets live in
  `schema/targets.json`. Ballistic segments gained `point` (a socket of the thrown thing that flies the parabola, e.g.
  `tip`, so a lance lands tip-first where the point-mass maths says; default the origin).
- **scene.schema.json** (new): `previs-scene/1`; world, cast, scenery, actors, crowds, markers, seed, duration; it reuses
  the shot schema's `$defs`.
- **asset.schema.json**: sockets gained `straddle` (how far a rider's knees spread on that seat); licence descriptions
  state the v1 rule; the glTF source says files come through a resolver.
- **catalogue**: `person/standin` gained the `tied` pose (used by the lance scene; arms pulled back round the post,
  shoulders drawn in to 0.21 m); the elephant's neck / rump sockets
  carry `straddle` 0.36 / 0.55 (from build_p2.py); the sedan's driver and passenger seats moved from 0.55 to 0.45 m and
  the plane's pilot seat from 1.25 to 1.0 m, so a seated 1.72 m person's head stays under the roof and the wing; notes on
  each set say which way it runs.
- **examples**: S02's river now starts 14 m from the road and is 46 m wide (as in the Blender test; at 8 m + 60 m the
  far-bank palms stood in the water) and the king's howdah is `royal_gold`; the car example now keeps right-hand traffic
  (hero and same-way lane on −X, oncoming traffic on +X; before, the hero drove on the left); the plane's keys gained a
  10 s key so the climb doesn't ease to a stop inside the 8 s shot; `anawrahta_p2_s13_throw.json` became
  `anawrahta_p2_lance.scene.json` plus three shots. Its physics are the ones approved in the Blender LanceScene: overhand
  release at 1.0 s with the blade tip 1.59 m above the 2.4 m steps, 24 m/s at 9.6° down, the tip flying the parabola;
  the post 10.41 m down range (0.44 s) with Kyansittha's centreline 0.292 m inside the flight line; rope cut at 1.434 s
  (blade crosses his body plane), landing 3.36 m behind the post at 1.582 s, stuck at 22.3°, blade 0.45 m deep. Markers
  and the rope swap are those computed times; `test/engine.test.ts` checks them and that the lance never touches him or
  the post (closest surface gap 17 mm, at his left arm).

### Known gaps

- **Stand-in bodies are primitives** with procedural cycles; arms have elbows (two-bone IK) since Phase 2. The throw (overhand) releases at the clip's end, so the clip span sets the release time, and the lance's angle in
  the hand at release is a fixed −9.6°.
- `look.texture` (a product label image) is not loaded: the label renders in its slot colour. `look.variant` works for
  the howdah (royal_gold), elephants (white, plain) and rope (cut).
- Ballistic `stick.on: any` behaves like `ground` (y = 0); hitting other actors is not detected.
- Crowd `avoid` is tested at the crowd's start time; actors that cross a marching crowd later can walk through it.
  Crowds of kits are refused.
- Masks are flat per actor (a kit and its crew share one colour) or per role; set and scenery are black.
- Headless rendering uses SwiftShader: long thin triangles seen side-on get dropped, so long set boxes and the ground
  are tiled (≤ 50 m and 200 m pieces). Shadows cover the moving things only (up to 150 m round them).

## Phase 2: real models (CC0), chosen per task through the cast

Real models go where they help the video model most; stand-ins stay where nothing good and CC0 exists. Nothing is
hard-wired: a shot names roles, and a cast picks the stand-in or the CC0 model. `render --cast <file>` merges a cast
file over the shot's (`examples/casts/*.json`; the preview page has the same switch).

```sh
pnpm --filter @lumina/previs render packages/previs/examples/anawrahta_p2_s02_march.json --cast packages/previs/examples/casts/anawrahta_cc0.json
pnpm --filter @lumina/previs render packages/previs/examples/horse_ride.json            # CC0 by default
pnpm --filter @lumina/previs render packages/previs/examples/horse_ride.json --cast packages/previs/examples/casts/horse_standin.json
pnpm --filter @lumina/previs clips quadruped/horse_cc0                                  # measure a model's strides
```

### Models and licences (all CC0 1.0, verified on the creator's own page, 2026-11-18)

| Asset | Model | Source | Licence statement |
|---|---|---|---|
| `person/mannequin_cc0` | Quaternius, Universal Animation Library [Standard], `UAL1_Standard.glb` (mannequin + 43 clips) | quaternius.itch.io/universal-animation-library | itch.io "Asset license: Creative Commons Zero v1.0 Universal"; page "(CC0 License)"; License.txt "CC0 1.0 Universal" |
| `person/base_male_cc0` | Quaternius, Universal Base Characters [Standard], Superhero male, dark skin; clips from the library above | quaternius.itch.io/universal-base-characters | itch.io "Asset license: Creative Commons Zero v1.0 Universal"; page "(CC0 License)"; License_Standard.txt "CC0 1.0 Universal" |
| `quadruped/horse_cc0` | Quaternius horse (Ultimate Animated Animal Pack): Walk, Gallop, Idle… | poly.pizza/m/qvTrSG9pZF | Poly Pizza "Public Domain (CC0)"; quaternius.com pack page "License CC0" |
| `vehicle_land/car_sedan_cc0` | Kenney Car Kit 3.1, `sedan.glb` | kenney.nl/assets/car-kit | page "License: Creative Commons CC0"; License.txt "Creative Commons Zero, CC0" |

Not found as CC0, so the stand-ins stay: **a light plane** (Kenney and Quaternius have none; every aircraft on Poly
Pizza is CC-BY) and **an elephant** (no CC0 rigged elephant; Poly Pizza's are CC-BY). The Quaternius site now also
publishes a "Quaternius Asset License (QAL)" for future releases; every pack used here is labelled CC0 on its own page
and its itch.io page, and its bundled licence file says CC0.

`assets.manifest.json` lists each file (sha256, bytes, page, exact download, licence quote, date). The files live in a
repo, in `packages/previs/assets/` (12.6 MB), with the creators' licence files in `assets/licenses/` (decided
2026-11-18: in the repo for now; R2 by sha256 later). Catalogue `source.file` is the path in that store and
`sha256` is checked on every load (Node and browser); a mismatch is refused.

### Adding a model

1. Check the licence **on the creator's own page**: CC0 only. Quote it, with the URL and date, in the catalogue
   entry's `license` and `notes` and in `assets.manifest.json`. No Mixamo, CC-BY, "personal use" or ripped models.
2. Download into a fresh directory; extract only model and texture files; run nothing from it.
3. Make one self-contained GLB: `python3 -I tools/pack_glb.py <in.gltf|in.glb> assets/<family>/<name>.glb` (embeds
   images, keeps only base-colour textures). FBX needs converting first (Blender headless, `--factory-startup`).
4. Write `catalogue/<family>/<name>.json`: `source: {kind: gltf, file, sha256}` (plus `animations` for clips in another
   file on the same skeleton), `size` and `fit` (`box` stretches toy proportions to real ones), `fix.yaw` if it does not
   face +Z, sockets (`bone` makes one follow a bone), `rig` (humanoid bone names if not the Unreal defaults, vehicle
   `wheels`), and clips by name. Measure strides with `pnpm --filter @lumina/previs clips <id>`.
5. Add it to `assets.manifest.json`, then `check`, `test` and a render.

### How rigged models are posed and drawn

- **One pose, any skeleton.** The stand-in rig turns a state (pose, gait phase, body clip, holds) into intents: arm
  directions, reach, elbow pole, carry, folded-leg directions, hip height. Stand-ins solve them with their own
  two-bone IK (Phase 2 gave them elbows: upper arm, forearm, hand); a glTF humanoid samples a base clip (the gait clip at
  `phase = distance / stride`, else the pose's own clip, e.g. Sitting or Driving) and applies the same intents to its
  bones. So riders sit astride on CC0 bodies, holds put spears in CC0 hands, and throw / wave / shoot_bow work on both.
- **Deterministic.** A poser resets to the bind pose, samples the clip at an exact time and applies the overrides. No
  clock, no blending state between frames (`test/gltf.test.ts`, and byte-identical PNGs in `test/render.test.ts`).
- **No foot sliding.** Strides come from the clips: the human ones from Quaternius' own root-motion file (walk 1.223 m,
  jog 4.702 m, sprint 5.172 m at 1.72 m), the horse's from its planted hooves (walk 1.373 m, gallop 2.924 m). Tests check
  that planted feet stay put, and that the catalogue stride beats one 15 % off.
- **Crowds.** Each crowd group has N phase variants (default 6); every variant is one pose slot: its skeleton is posed,
  the mesh is skinned **on the CPU into that slot's own geometry**, and the slot is drawn as one InstancedMesh for all
  members sharing that pose. Crowd slots use a **level of detail made by vertex clustering on the bind pose** (3.5 cm
  cells; only the index changes, so the kept vertices still skin exactly). Single actors keep the full mesh. We chose
  this over GPU skinned instancing (three.js has none) and vertex-animation textures (big to bake, and the poses must
  follow arbitrary holds and IK).

Measured on this machine (WSL, SwiftShader, no GPU), S02 at 1024×576 with all 239 soldiers and the elephant crews on
the CC0 body: models load 0.85–0.93 s (parse + sha256), plan + Three.js build + shader compile under 0.25 s (scene
build target < 5 s); about 0.6 s per frame for the ref pass with shadows (target < 1 s), depth about 0.22 s; 81 frames
of ref + depth + mp4s in 61 s. Without the LOD it was 1.2 s per frame. Stand-in S02: 0.2 s per frame.

### Format changes in Phase 2

- **asset.schema.json**: glTF `source.animations` (clip files on the same skeleton); `rig` (`kind`, humanoid `bones`,
  vehicle `wheels`); `size.fit: box` (scale each axis); descriptions for sockets on bones and for clip sources.
- **catalogue**: new `person/mannequin_cc0`, `person/base_male_cc0`, `quadruped/horse_cc0`,
  `vehicle_land/car_sedan_cc0`, and a stand-in `quadruped/horse_standin` (so the horse shot has both casts).
- **examples**: `horse_ride.json` (rider astride, walk then gallop, tracking camera), `gestures.json` (throw, wave,
  shoot_bow), and cast files in `examples/casts/`. The render CLI gained `--cast`.

### Remaining gaps (Phase 2)

- The plane and the elephants are still stand-ins (no CC0 source). The Kenney sedan is stylised, stretched by
  `fit: box`, and its windows are opaque (a driver is not seen).
- Rigged humans: no lying pose; the body's lean in seated poses comes from the clip, not the stand-in; the
  bare-chested body has no Bagan clothing (outfit params do nothing on it), and the king has no crown on it.
- The horse has no trot clip, and its authored clip never plants the hooves perfectly (about 20 % residual drift at
  the best stride).
- Model files are committed in the repo; the R2 resolver is not written yet (the resolver interface is).
- `look.tint` on a textured glTF multiplies the whole texture (the sedan tinted red tints its windows too).
