# LuminaVideo Roadmap

Last synced: 2026-11-22

```mermaid
gantt
  title LuminaVideo Roadmap
  dateFormat YYYY-MM-DD
  axisFormat %b %d
  todayMarker on
  section Stage 3 – Public beta
  Rate limit on sign-up and session (#25) :done, i25, 2026-11-02, 2026-11-20
  Production settings (#26) :crit, i26, 2026-11-02, 2026-11-20
  Per-owner checks on assets (#27) :done, i27, 2026-11-02, 2026-11-21
  Monitoring and backups (#28) :done, i28, 2026-11-02, 2026-11-20
  Stage 3 due :milestone, s3, 2026-11-20, 0d
  section Stage 1 – Voices
  Friend voice (#19) :active, i19, 2026-11-02, 2026-11-27
  Respelling in the voice steps (#20) :done, i20, 2026-11-02, 2026-11-20
  Fish-seller word (#21) :active, i21, 2026-11-02, 2026-11-27
  Text to Burmese voice (#64) :active, i64, 2026-11-20, 2026-11-27
  Users clone their own voice (#65) :active, i65, 2026-11-20, 2026-11-27
  Our voices in every task (#66) :active, i66, 2026-11-20, 2026-11-27
  Voice-changer (#67) :active, i67, 2026-11-20, 2026-11-27
  Stage 1 due :milestone, s1, 2026-11-27, 0d
  section Stage 2 – Long Con
  Black Friday episode (#22) :done, i22, 2026-11-02, 2026-11-12
  Saved episode topics (#23) :crit, i23, 2026-11-02, 2026-12-04
  Hooks and retention (#24) :active, i24, 2026-11-02, 2026-12-04
  Stage 2 due :milestone, s2, 2026-12-04, 0d
  section Stage 4 – Series
  Agree the Series workflow (#29) :active, i29, 2026-11-02, 2026-12-11
  Series sample UI and screens (#30) :active, i30, 2026-11-02, 2026-12-11
  Build Series in the app (#31) :active, i31, 2026-11-02, 2026-12-11
  Stage 4 due :milestone, s4, 2026-12-11, 0d
  section Stage 5 – Motion graphics
  Look and engine (#32) :active, i32, 2026-11-02, 2026-12-18
  Motion graphics in the product (#33) :active, i33, 2026-11-02, 2026-12-18
  Stage 5 due :milestone, s5, 2026-12-18, 0d
  section Stage 6 – Paid plans
  Payment route (#34) :active, i34, 2026-11-02, 2027-01-15
  Checkout, packs and refills (#35) :active, i35, 2026-11-02, 2027-01-15
  Stage 6 due :milestone, s6, 2027-01-15, 0d
  section Stage 7 – Generate returns
  When Generate comes back (#36) :active, i36, 2026-11-02, 2027-01-29
  Generate narration provider (#37) :active, i37, 2026-11-02, 2027-01-29
  Stage 7 due :milestone, s7, 2027-01-29, 0d
```

| Milestone | Due | Progress | Status |
|---|---|---|---|
| Stage 3 – Public beta | 2026-11-20 | 3/4 (75%) | at risk |
| Stage 1 – Voices | 2026-11-27 | 1/7 (14%) | on track |
| Stage 2 – Long Con | 2026-12-04 | 1/3 (33%) | at risk |
| Stage 4 – Series | 2026-12-11 | 0/3 (0%) | on track |
| Stage 5 – Motion graphics | 2026-12-18 | 0/2 (0%) | on track |
| Stage 6 – Paid plans | 2027-01-15 | 0/2 (0%) | on track |
| Stage 7 – Generate returns | 2027-01-29 | 0/2 (0%) | on track |
| Stage 8 – Realistic video from 3D | no date | 0/3 (0%) | no date |

## At risk

- [#23 Work through the saved episode topics](https://github.com/1chimaruGin/LuminaVideo/issues/23): nine topics will not all be out by 4 December
- [#26 Production settings: secret key, domains, CORS, OAuth redirects](https://github.com/1chimaruGin/LuminaVideo/issues/26): still open two days after Stage 3 was due; the settings are checked on the live server, and one Google and one GitHub sign-in are left to confirm

## Blocked

- [#21 Fix the fish-seller word in Dog Shogun](https://github.com/1chimaruGin/LuminaVideo/issues/21): waits on a spelling to try
- [#24 Measure hooks with watch time and retention](https://github.com/1chimaruGin/LuminaVideo/issues/24): waits on the numbers from TikTok
- [#30 Series: sample UI, then design the screens](https://github.com/1chimaruGin/LuminaVideo/issues/30): waits on the Series workflow and a sample UI
- [#31 Build Series in the app](https://github.com/1chimaruGin/LuminaVideo/issues/31): waits on the Series workflow and screens
- [#33 Bring automated motion graphics into the product](https://github.com/1chimaruGin/LuminaVideo/issues/33): waits on the choice of look and engine
- [#35 Checkout, packs and refills](https://github.com/1chimaruGin/LuminaVideo/issues/35): waits on the choice of payment route
- [#62 Paint 3D previs into realistic video](https://github.com/1chimaruGin/LuminaVideo/issues/62): waits on budget: no paid video for now
- [#63 Konbaung duels: elephant vs elephant scene](https://github.com/1chimaruGin/LuminaVideo/issues/63): waits on budget, like the realistic-video step
