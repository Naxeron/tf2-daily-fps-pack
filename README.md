# TF2 Casual Daily-Driver FPS Pack (Stack v11)

Pure-Python (stdlib-only) generator and pre-built **Casual Daily-Driver Stack v11** packages designed for **Valve Casual (`sv_pure 1`) via [`casual-pre-loader` (fork)](https://github.com/Naxeron/casual-pre-loader)** (100% Wine-free, `0` QuickPrecache triggers) — **not a config dump**.

Every single optimization in this pack has been:
- **Verified against Valve's 2020 Source Engine C++ source** ([`OthmanAba/TeamFortress2`](https://github.com/OthmanAba/TeamFortress2/tree/master/tf2_src)), with exact file/line citations and shader/VGUI2/MDL/PCF mechanics.
- **Measured in isolation against pure vanilla `mastercomfig 9.100.1 low`** (zero custom `modules.cfg`, zero addons, stock Valve HUD, stock TF2 assets, `fpscap=unlimited`, `mat_forcehardwaresync 1`, real audio `snd_mixahead 0.025`, native `2560×1440`) using [`tf2bench`](https://github.com/Naxeron/tf2bench) + `--vprof`.
- **Audited to remove dead, inverted, clamped, and redundant tweaks** (cutting `autoexec_fps_overrides.cfg` from 88 lines down to only the verified deltas beyond `mastercomfig low`).

> **Want the full Source Engine deep dive, C++ citations, VPROF breakdown & list of ConVars we audited and cut?**
> Read **[`OPTIMIZATIONS.md`](OPTIMIZATIONS.md)** — covers `sv_pure 1` & BSP `LUMP_PAKFILE` mechanics, every binary `.mdl`/`.vtf`/`.pcf` patch, Valve's 52-ray particle collision bug, the 1440p/1080p `CTFTeamStatus` rounding hitch, zero-refract Sniper No-Scope, single-bind DXT5 brightskins, and every ConVar myth debunked by source inspection + `tf2bench`.

---

## Isolated Impact vs. Pure Vanilla `mastercomfig 9.100.1 low` (`2560×1440`, `mat_forcehardwaresync 1`)

### Headline Full-Stack Gains Across Benchmarks (Un-instrumented Real-Time Captures)

| Benchmark | Vanilla `mastercomfig 9.100.1 low` | **Stack v11** | Avg Gain | 1% Low | 0.1% Low | Max Frametime |
|---|---:|---:|---:|---:|---:|---:|
| **`sbmrk24.dem`** (`pl_barnblitz`, 24p, 2-pass) | `545.28 FPS` | **`829.33–831.84 FPS`** | **`+52.6%`** (`+286.6`) | `270.8 →` **`457.0`** (`+68.7%`) | `215.2 →` **`354.1`** (`+64.5%`) | `9.41 → 8.77 ms` |
| **`swift.dem`** (`pl_swiftwater_final1`, live 2026 Casual, 2-pass) | `535.91 FPS` | **`830.49 FPS`** | **`+55.0%`** (`+294.6`) | `320.2 →` **`520.1`** (`+62.4%`) | `260.6 →` **`408.8`** (`+56.9%`!) | `9.24 → 8.49 ms` |
| **`suijin.dem`** (`koth_suijin`, heavy water + PVS, 2-pass) | `528.57 FPS` | **`819.35 FPS`** | **`+55.0%`** (`+290.8`) | `294.3 →` **`490.5`** (`+66.7%`) | `215.9 →` **`366.2`** (`+69.6%`!) | `10.31 →` **`5.56 ms`** (`-46%`) |
| **`pl_embargo`** (`19602–23562`, 60 s boss teamfight) | `500.25 FPS` | **`731.51 FPS`** | **`+46.2%`** (`+231.3`) | `260.3 →` **`387.8`** (`+49.0%`) | `193.1 →` **`255.2`** (`+32.2%`) | `5.91 →` **`4.33 ms`** (`-27%`) |
| **`pl_patagonia`** / **`pl_citadel`** (60 s boss teamfights) | `469–473 FPS` *(vprof)* | **`817.0` / `813.4 FPS`** | — | **`477.6` / `438.8`** | **`284.2` / `313.3`** | **`5.83` / `5.87 ms`** |

### Every Optimization Tested Solo vs. Vanilla `mastercomfig 9.100.1 low` (`sbmrk24.dem`)

| Isolated Optimization | Avg FPS | vs Vanilla `mc low` | Primary Engine Mechanism (`tf2_src`) |
|---|---:|---:|---|
| **Vanilla `mastercomfig 9.100.1 low`** *(control)* | `545.28` | — | Pure `mastercomfig-base.vpk` + stock Valve HUD + stock assets |
| **Package 3: Clean-Comp DMX-GC'd Particles** | **`620.93`** | **`+75.65 (+13.9%)`** | Clutter (`+36.8`) + Combat (`+34.3`): kills 253× 52-ray `CalculatePlanes` bugs, sorting (`-98%`), and attachment-driven `SetupBones` (`-20%`) |
| **Package 2: Player/Weapon MDLs + VMTs** | **`603.59`** | **`+58.31 (+10.7%)`** | `STUDIO_SNAP` (`+26.1`), stripped model VMTs (`+19.1`), zero player IK raycasts (`+18.2`), zero flex/jiggle/proc (`+9.1`), dead-bone trim (`+7.1`) |
| **Package 1: Ultra 0-BP Null Cosmetics/Gibs** | **`600.19`** | **`+54.90 (+10.1%)`** | Zeroes `numbodyparts`, bboxes, `__null__` bone (`CBoneMergeCache` mask `= 0`), `STATIC_PROP` fast path |
| **Clean Audited ConVars Alone** *(beyond `mc low`)* | **`580.93`** | **`+35.64 (+6.5%)`** | `r_shadows 0` (`+18.9`), `anim_3wayblend 1` (`+8.9`), `r_occlusion 0` (`+6.8`), `r_staticprop_lod 4` (`+5.6`), `r_decals 0` (`+4.1`) |
| **Package 5b (`technohud` → Lean `technohud`)** | **`564.92`** | **`+14.33 (+2.6%)`** | Over stock `technohud` (`550.59`); cuts max spike `13.46 → 9.94 ms` (`-55.7%` on `pl_patagonia`!) |
| **Package 2 Cheap Water** *(on `suijin.dem`)* | **`541.03`** | **`+12.46 (+2.4%)`** | `$forcecheap 1` on `67` stock+BSP water VMTs (`water.cpp:530`, `viewrender.cpp:2489`) — beats `r_WaterDrawRefraction 0` (`+9.4`) |
| **Package 4: Quake Flat World/Props/Skybox** | `548.07` | `+2.79 (+0.5%)` | **Honest note**: primarily Quake target-contrast clarity & VRAM/low-end-GPU win on modern GPUs |
| **Package 6: Quake Brightskins** *(on Pack 2 / `swift`)* | `603.59` / `830.49` | **`0.0%` / `+4.63 FPS`** | Single-bind DXT5 alpha self-illum (`+0.0%` cost on `sbmrk24`, `+4.6 FPS` faster on `swift.dem`!) |

### 1440p `CTFTeamStatus::PerformLayout()` Hitch Fix (`181/4/1`) — Works on Stock Valve HUD *and* `technohud`
- **Stock Valve HUD (`133/4/1` → `181/4/1`) on `pl_citadel`**: `ApplySchemeSettings` `2,639 →` **`1,616`** (`-38.8%`), max frametime `8.94 →` **`7.50 ms`** (`-16.2%`), **0.1% low `198.8 → 211.9 FPS` (`+13.1 FPS`)**.
- **`technohud` (`150/1/1` → `181/4/1`) on `pl_patagonia` / `pl_citadel`**: `ApplySchemeSettings` **`-66.9%` / `-65.6%`**, max frametime **`15.73 → 6.97 ms` (`-55.7%`)** and **`14.47 → 7.97 ms` (`-44.9%`)**, 0.1% low **`+18.3` / `+20.9 FPS`**.

---

## Fair-Play & Minimum-Latency Guarantees
- **`mat_forcehardwaresync 1` preserved** (`cmaterialsystem.cpp:3490`) — zero extra queued-frame input lag; real low-latency audio mixing (`snd_mixahead 0.025`).
- Zero `$ignorez`/wallhacks; fences, grates, glass, foliage, payload carts, signs, and gameplay overlays stay intact.
- Spy cloak shimmer (`spy_invis` + `$cloakPassEnabled 1`) preserved on all `223` player body VMTs, plus `disguise.pcf` & `effects/smoke/smokelit.vmt` untouched.
- **Verified working ÜberCharge fade-out Fresnel flashing** in both Package 2 and Package 6 even with `mat_bumpmap 0; mat_phong 0`.
- **No missing merc feet** and **disguised-Spy tell preserved**: `9` gameplay wearables + `56` Scout/Demo shoe-hiding cosmetics stay intact; `11` head/hat/headphones/dogtags/backpack/grenades bodygroups are locked to stock mesh 0 via `sznameindex + 1` + `base` bit-shift (`nummodels` untouched, Pyro's `"head"` attachment intact, `medic_backpack` unlocked, Medic hose bones intact).

---

## What's New in Stack v11 (Source-Code Audit & Zero-Config-Dump Overhaul)
- **Fixed ÜberCharge fade-out Fresnel flashing in BOTH Package 2 & Package 6**: `vertexlitgeneric_dx9_helper.cpp:670-750` only enables `SELFILLUMFRESNEL` (`c11`) when `bHasBump || bHasDiffuseWarp`. Retaining `$lightwarptexture` + `InvulnLevel` on Package 2's 54 `*_invun*.vmt` files and adding `$lightwarptexture` to Package 6's `_quake_uber_vmt` restores genuine flashing even under `mat_bumpmap 0; mat_phong 0` while skipping lightwarp sampling (`line 692, 1099`).
- **Fixed 44 skipped water VMTs in Package 2**: stripping `//` comments before checking for `$forcecheap` boosted patched water VMTs from `23 → 67` (`+12.46 FPS` solo on `suijin.dem`).
- **Fixed 19 missed expensive particle operators in Package 3**: case-insensitive + legacy alias matching (`particles/particles.cpp:36-102`) now catches `14` `"Initial Velocity Noise"` and `5` `"Color Light From Control Point"` operators.
- **Added standalone `!00_tf2fps_stock_hud_fixes` (Package 5a)**: gives **Stock Valve HUD** players the 1440p `CTFTeamStatus` `181/4/1` fix and Zero-Refract Sniper No-Scope without needing `technohud`.
- **Pruned `autoexec_fps_overrides.cfg` from 88 lines to ~15 verified deltas**: removed 64 `mastercomfig low` duplicates, 4 dead `r_flashlight*` cvars (0 reads in `tf2_src`), 3 inverted/slower cvars (`r_drawbatchdecals 0`, `r_flashlightculldepth 0`, `rope_averagelight 0`), Xbox-360-only `r_fastzrejectdisp 0`, and live-clamped `r_lod 6` (`CheckVarRange_r_lod` clamps `[-1, 2]` on `sv_cheats 0`). Added `hud_achievement_count_engineer 0`.

---

## Packages in `dist/` (and `dist/zips/`)

| Package | Type | What It Does |
|---|---|---|
| `tf2fps_01_nohats_ultra` | Addon (`Model`) | `10,966` 0-BP, 0-texture, 0-bbox, 0-fps, `STUDIO_SNAP`, `__null__`-bone, `STATIC_PROP` null MDLs + `2,465` 0-solid PHYs. Preserves 9 gameplay wearables + 56 Scout/Demo shoe MDLs. |
| `tf2fps_02_players_weapons_materials` | Addon (`Skin`) | Co-packaged `726` patched MDLs (0 flex/jiggle/proc/IK, `11,023` `STUDIO_SNAP` seqs, `95` dead bones trimmed, `11` stock bodygroups locked) + `1,537` VMTs keeping `spy_invis` & Uber fade flashing + `57` `$no_draw` overrides + `67` stock & BSP `$forcecheap 1` water VMTs. |
| `tf2fps_03_clean_comp_particles` | Particles | `135` DMX-GC'd PCFs (`26.03 → 7.18 MB`, `0` overflows, `disguise.pcf` untouched): `85` instant-retire + `7` persist-safe clutter PCFs, `43` Clean-Comp combat PCFs (zero-smoke explosions, compact translucent flames, minimal burning embers). |
| `tf2fps_04_flat_world_props` | Addon (`Texture`) | Quake-contrast muted flat world, static props, custom BSP models & dark-slate skybox across stock VPKs + all installed `.bsp` pakfiles (`9,637` VMTs, `7,522` 136B `4×4` DXT1 VTFs, `149` grime `$no_draw`). Preserves fences, grates, glass, foliage, payloads, signs, and gameplay overlays. |
| `!00_tf2fps_stock_hud_fixes` | HUD (`Hud`) | Standalone override for **Stock Valve HUD** (`sv_pure 2` safe): 1440p `CTFTeamStatus` `181/4/1` fix + Zero-Refract Sniper No-Scope (keeping `HudScopeCharge`). |
| `!00_tf2fps_lean_technohud` | HUD (`Hud`) | Non-destructive override for **`technohud`**: 1440p `CTFTeamStatus` `181/4/1` fix + Zero-Refract Sniper No-Scope + stripped looping animations + 12 hidden/duplicate subpanels disabled. |
| `tf2fps_06_quake_brightskins` | Addon (`Skin`) | Optional Quake High-Contrast Team Neon brightskins (`191` VMTs + `20` DXT5/DXT1 VTFs): all 9 classes w/ triangle-exact 2-tone heads, working Uber Fresnel flashing, plus neon Stickies, Pipes/Cannonballs, and Engineer buildings. Native `sv_pure 1` under `console/`. |
| `autoexec_fps_overrides.cfg` | Cvars | Minimal, zero-config-dump overrides strictly beyond vanilla `mastercomfig low` (`~15` audited ConVars with inline `tf2_src` citations). |

---

## Building, Installing & Updating After a TF2 Patch

```sh
python3 build_pack.py
```

Pass `--tf-dir /path/to/tf` if TF2 is in a non-default location, `--out PATH` to change the output directory, or `--include-cosmetic-vmts` if you plan to use Package 2 without Package 1.

1. Import the generated archives from `dist/zips/` (`tf2fps_01`..`04`, optional `tf2fps_06`) into `casual-pre-loader` (Packages `01`, `02`, `04`, `06` as addons; `03` as particles) and run Install.
2. Copy **either** `dist/!00_tf2fps_stock_hud_fixes` (for Stock Valve HUD) **or** `dist/!00_tf2fps_lean_technohud` (for `technohud`) into `tf/custom/`.
3. Append `dist/autoexec_fps_overrides.cfg` to `tf/cfg/overrides/autoexec.cfg` (assuming `mastercomfig low` or `destitute` as your base preset).

For every C++ citation, ablation number, VPROF scope delta, and debunked myth, see **[`OPTIMIZATIONS.md`](OPTIMIZATIONS.md)**.
