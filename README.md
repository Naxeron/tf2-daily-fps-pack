# TF2 Casual Daily-Driver FPS Pack (Stack v10)

Pure-Python (stdlib-only) generator and pre-built **Casual Daily-Driver Stack v10** packages designed for **Valve Casual (`sv_pure 1`) via [`casual-pre-loader` (fork)](https://github.com/Naxeron/casual-pre-loader)** (100% Wine-free, `0` QuickPrecache triggers) and verified with [`tf2bench`](https://github.com/Naxeron/tf2bench) across seven benchmarks: 24-player `sbmrk24.dem`, 100-player `sbmrk.dem`, live 2026 EU Casual `suijin.dem`, `swift.dem`, and three heavy live Casual boss demos (`pl_embargo`, `pl_patagonia`, `pl_citadel`).

> **Want to understand *why* every optimization works under the hood?**
> Read **[`OPTIMIZATIONS.md`](OPTIMIZATIONS.md)** — a full Source Engine deep dive covering exact `tf2_src` C++ hot paths, binary `.mdl`/`.vtf`/`.pcf`/`.bsp` formats, how `sv_pure 1` and `casual-pre-loader` work, the 1440p `CTFTeamStatus` rounding bug, zero-refract Sniper No-Scope, single-bind DXT5 brightskins, ConVar mechanics, and Source myths debunked by `--vprof`.

## Measured Impact (Native 2560×1440, `mat_forcehardwaresync 1`, Real Audio Mixing)

### Live 2026 EU Casual `swift.dem` (`pl_swiftwater_final1`, 108 s window, 24p Payload)
- **Stack v7 (`--vprof`)**: `749.42 FPS` avg, `462.5` 1% low, `323.5` 0.1% low, `1.97 ms` p99, `31%` GPU, `1.00×` scene passes.
- **Stack v7 Un-instrumented (2-pass live install)**: **`850.55 FPS`** avg (Pass 1 `851.23`, Pass 2 `849.87`), **`517.4`** 1% low, **`350.8`** 0.1% low, `1.74–1.75 ms` p99, `35%` GPU.
- **Stack v8 (`$selfillummask`, 2 texture binds)**: `842.64 FPS` avg (`842.52` / `842.75`), `517.0` 1% low, `354.9` 0.1% low, `1.75 ms` p99, `35%` GPU.
- **Stack v8.1 (single-bind DXT5 alpha self-illum + triangle-exact UV masks, live install)**: **`846.48 FPS`** avg (`846.54` / `846.42`, `+3.84 FPS` over v8), `516.6` 1% low, `347.7` 0.1% low, `1.75 ms` p99, `12.59–12.65 ms` max, `35%` GPU.
- **Stack v9 Cleanmaxx (2-pass live install)**: `845.84 FPS` avg (`846.61` / `845.08`), `517.0` 1% low, `353.1` 0.1% low, `1.75–1.76 ms` p99, `12.12–12.17 ms` max, `35%` GPU.
- **Stack v10 (Zero-Hitch 1440p `CTFTeamStatus` + BSP custom models/water/clutter + `r_flashlight*` cull, 2-pass live install)**: **`844.89 FPS`** avg (`845.65` / `844.12`), **`523.9`** 1% low (**`+6.9 FPS`**, `+163.9 FPS` above 360 Hz!), **`392.9`** 0.1% low (**`+39.8 FPS` / `+11.3%` over v9 — above 360 Hz even at the 0.1% tail!!**), `1.74–1.76 ms` p99, **`8.46–8.52 ms`** max (**`-3.66 ms` / `-30.1%`!**), `35%` GPU, `0` new material/HUD warnings.

### Live 2026 EU Casual Boss Demos (`--vprof` A/B, 60 s worst-case teamfight windows)
- **`pl_patagonia` (`1848–5808`, 22–24p Payload)**:
  - Stack v9 → **Stack v10**: Max frametime `14.36 ms` → **`5.87 ms`** (**`-8.49 ms` / `-59.1%`!**), `_Host_RunFrame` peak `12.13 ms` → **`4.94 ms`**, 0.1% low `248.9` → **`278.9 FPS`** (**`+30.0 FPS` / `+12.1%`!**), 1% low `427.6` → **`435.6 FPS`** (`+8.0 FPS`), `ApplySchemeSettings` `4,168` calls (`5.12 ms` peak) → **`1,378` calls** (`2.42 ms` peak, strictly the one legitimate player-join team resize).
- **`pl_citadel` (`74712–78672`, 24p Payload)**:
  - Stack v9 → **Stack v10**: Max frametime `12.68 ms` → **`6.31 ms`** (**`-6.37 ms` / `-50.2%`!**; `_Host_RunFrame` peak `10.39 ms` → **`5.12 ms`**), 0.1% low `260.2` → **`286.1 FPS`** (**`+25.9 FPS` / `+10.0%`!**), 1% low `391.4` → **`393.7 FPS`**.
- **`pl_embargo` (`19602–23562`, #1 heaviest 24p Payload stress test)**:
  - Stack v10: **`666.96 FPS`** avg (`353.9` 1% low, `246.7` 0.1% low, `2.26 ms` p99, `31%` GPU) with cheap `water_salvador_1`, `$no_draw` casino-chip/shore/jacuzzi-splash/paint clutter, blanked pinup/card overlays, and flattened custom models.

### Live 2026 EU Casual `suijin.dem` (`koth_suijin`, 107 s window, worst-case 24p PVS + water)
- **Stack v6.1 → Stack v7 (`--vprof` A/B)**: `710.45` → **`733.17 FPS`** avg, 1% low `396.2` → **`429.9–431.9`** (`+9.0%`), 0.1% low `212.5` → **`300.8–302.3`** (**`+42.3%`!**), `Mat_ThreadedEndframe` peak `7.38 ms` → **`0.22–0.53 ms`**, scene draw passes `1.82×` → **`1.00×`**.
- **Stack v7 Un-instrumented (2-pass live install)**: **`843.88 FPS`** avg (Pass 1 `843.20`, Pass 2 `844.57`), **`492.4`** 1% low (**`+132 FPS` above 360 Hz!**), **`335.2`** 0.1% low, `1.83 ms` p99, `43–44%` GPU.

### 24-Player `sbmrk24.dem` (`pl_barnblitz`)
Over already-optimized `mastercomfig 9.100.1` (`564.16 FPS` baseline):
- **Avg FPS**: `564.16` → **`846.83–850.77`** (**`+50.8%`**, `+286.6 FPS` over baseline)
- **1% Low / 0.1% Low**: `294.2` → **`483.8–485.3`** (`+65%`) / `238.6` → **`396.2`** (**`+66.1%`**, `+36 FPS` above 360 Hz!)
- **p99 / Max Frame Time**: `3.08 ms` → **`1.88–1.89 ms`** (`-39%`) / `8.21 ms` → **`3.73–3.80 ms`** (`-54%`)

### 100-Player `sbmrk.dem` (`pl_thundermountain`, 174 s window)
- **Stack v5 → Stack v6 (`--vprof` A/B)**: `312.18` → **`422.75 FPS`** (**`+110.57 FPS` / `+35.4%`!**), 1% low `177.9 → 232.2` (`+30.5%`), 0.1% low `147.3 → 184.4` (`+25.2%`).
- **Stack v6 Un-instrumented**: **`467.76 FPS`** avg, **`253.3`** 1% low, **`197.8`** 0.1% low, `3.58 ms` p99, `19%` GPU — **above 360 Hz average even in a 100-player server!**

All packages preserve **fair play (no blatant cheats)** and **minimum input-to-photon latency** (`mat_forcehardwaresync 1`):
- Zero `$ignorez`/wallhacks; fences, grates, glass, foliage, signs, overlays, and water stay intact.
- Spy cloak shimmer (`spy_invis` + `$cloakPassEnabled`) preserved on all `223` player body VMTs across all 9 classes, plus `disguise.pcf` untouched.
- **No missing merc feet** and **disguised-Spy tell preserved**: functional gameplay wearables (Booties, Bootlegger, Mantreads, Razorback, Danger Shield, Cozy Camper) and the `56` Scout/Demo shoe-hiding cosmetics from `items_game.txt` stay intact so real mercs never lose feet, while the vanilla TF2 disguised-Spy missing-feet giveaway still works.
- **No headless Pyros, bald silhouettes, or stretched Medigun hoses**: `head`, `hat`, `headphones`, `dogtags`, `backpack`, and `grenades` bodygroups (`11` total) are locked to stock mesh 0 by advancing `mstudiobodyparts_t::sznameindex` by `+1` (so client-side `FindBodygroupByName()` inside `RecalculatePlayerBodygroups()` skips them while leaving `pyro.mdl`'s shared `att[0]` `"head"` attachment intact!) plus `mstudiobodyparts_t::base` bit-shift (`nummodels` untouched so `.mdl` and `.dx90.vtx` match 100%). `medic_backpack` stays unlocked so Quick-Fix & Vaccinator backpacks never clip, and `medic.mdl` `joint_hose01..05` / `joint_lever` + `effect_hand_L/R` bones stay intact.

## What's New in Stack v10 (Uncovered by Live Casual Boss Demos!)
- **Fixed the 1440p `CTFTeamStatus::PerformLayout()` 14 ms Mid-Match Hitch (`!00_tf2fps_lean_technohud/resource/ui/hudmatchstatus_base.res`)**:
  - Source's `CTFTeamStatus::PerformLayout()` (`tf_teamstatus.cpp:435-458`) computes `nNewWide = (iMaxExpand - iGap * (iTeamCount - 1)) / iTeamCount`, checks `if (nNewWide != m_PlayerPanels[i]->GetWide())`, then normalizes via integer truncation `GetProportionalNormalizedValueEx(nNewWide) = int(nNewWide / 3.0)` at 1440p (`1440 / 480 = 3.0`) and calls `ApplySettings()` + `InvalidateLayout(false, true)`.
  - Whenever `nNewWide % 3 != 0`, the resulting `GetWide()` (`(nNewWide // 3) * 3`) *never* equals `nNewWide`, cascading `~1,376` `ApplySchemeSettings` calls (`5.1–5.3 ms` self, `7.0–7.6 ms` `InternalThinkTraverse`, **`12–14.4 ms` max frame hitches!**) on every layout pass. `technohud`'s `150 / 1 / 1` mismatched on **5 of 6** Casual team sizes (`7, 8, 9, 11, 12`)—and even Valve's stock `133 / 4 / 1` mismatches on `9, 10, 11`.
  - Setting `team1_max_expand "181"`, `team2_max_expand "181"`, `6v6_gap "4"`, `12v12_gap "1"` guarantees **`nNewWide % 3 == 0` for EVERY team size 1v1 through 15v15 at 2560×1440**, keeping `technohud`'s exact styling while slashing max frametime by **`-50%` to `-59%`** and lifting 0.1% lows by **`+25.9` to `+39.8 FPS`**.
- **Complete BSP Custom-Model Flattening & BSP Cosmetic Overlay Blanking (`tf2fps_04`)**:
  - Expanded Pass C beyond `models/props*` to flatten **all** opaque BSP `materials/models/<custom_dir>/*` folders (`models/custom/`, `models/propper/`, `models/applejack/`, `models/premuda/`, `models/rumford/`, `models/venice/`, etc., excluding players/weapons/buildables/items/flags/effects/payloads/bombs): **`+981` newly flattened BSP custom-model VMTs** (`9,637` VMTs & `7,522` VTFs total).
  - Selectively `$no_draw`-blanks `+57` pure-cosmetic BSP overlays (`embargo/overlays/*` pinups/toucans, `casino/overlays/*` playing cards, BSP graffiti/dartboards/leaf piles; `149` grime overlays total) while preserving gameplay arrows, cap lines, signs, and doors.
- **BSP `$forcecheap 1` Water + Ambient Map Smoke & BSP Decorative Clutter `$no_draw 1` (`tf2fps_02`)**:
  - Patches `47` BSP-packed `"Water"`-shader VMTs (`water_salvador_1.vmt`, `water_icelake.vmt`, `lazarus_water001/002`, `water_megaton`, `water_pier2`, etc.) with `$forcecheap 1`, stripped `Proxies` & `$refracttexture`/`$reflecttexture`, and stock normalmap fallbacks for zero missing-VTF preload skips.
  - Adds `$no_draw 1` for ambient map smoke/steam VMTs (`effects/smoke/smokelit_nofade*`, `effects/smokelit2/smoke2lit.vmt` — **strictly preserving `effects/smoke/smokelit.vmt`** used by Spy `disguise.pcf`!) and `pl_embargo`'s `12` decorative clutter particle VMTs (`materials/effects/embargo/*`: casino chips, ocean shore foam, jacuzzi splash, paint goop).
- **Verified Non-Cheat Flashlight/Shadow Culling Cvars (`autoexec_fps_overrides.cfg`)**:
  - Adds `r_flashlightnodraw 1`, `r_flashlightupdatedepth 0`, `r_flashlightrenderworld 0`, `r_flashlightrendermodels 0`, `r_flashlightrender 0`, `r_flashlightculldepth 0` (`engine/shadowmgr.cpp:116-123`).

## What's New in Stack v9 Cleanmaxx
- **Zero-Refract Sniper No-Scope Overlay (`!00_tf2fps_lean_technohud/scripts/hudlayout_base.res`)**:
  - Pins `HudScope` via `pin_to_sibling` to a dummy off-screen `EditablePanel` (`NoScopeAnchor` at `9999, 9999`). Because `Panel::PerformApplySchemeSettings()` runs `UpdateSiblingPin()` immediately *after* `CHudScope::ApplySchemeSettings()` resets bounds (`Panel.cpp:4155`), `VPanel::Solve()` moves `HudScope` off-screen and `Panel::PaintTraverse()` sets `repaint = false` (`Panel.cpp:1177`)—completely skipping the black circle, 16:9 sidebars, **and** `CHudScope::Paint()`'s per-frame 1440p `UpdateRefractTexture()` copy! Keeps `HudScopeCharge` intact and works natively even on `sv_pure 2`.
- **`$no_draw 1` Full-Screen Status Overlays, Legacy Sprite Muzzleflashes & Volumetric Glare (`tf2fps_02` + `casual-pre-loader`)**:
  - Replaces `41` effect/sprite VMTs with non-`Refract` `UnlitGeneric` (`$no_draw 1`, `$translucent 1`, `$alpha 0`) so `CMaterial::DrawMesh()` skips `DrawElements()` (`cmaterial.cpp:3065`) and `ViewDrawFade()` (`gl_rmain.cpp:936`) never triggers white screens or 1440p framebuffer copies: Burning (`effects/imcookin`), Jarate (`jarate_overlay*`), Bleed (`bleed_overlay*`), Gas Passer (`gas_overlay*`), Uber borders (`invuln_overlay_*`), Spy Cloak (`stealth_overlay*`), Bonk (`dodge_overlay`), Mad Milk (`milk_screen`), water warps (`water_warp*`), legacy `hl2` sprite muzzleflashes (`effects/muzzleflash1..4`), impact rings (`circle_nocull`), volumetric doorway cones (`light_cone01`, `spotlight_single*`, `lightbulb_glow_*`), and lamp/sun halos (`sprites/light_glow03`, `sprites/glow02`).
- **Surgical Zero-Smoke Explosions, Compact Translucent Pyro Flames & Minimal Burning-Player Embers (`tf2fps_03`)**:
  - Resolves `DmeParticleChild` wrappers to prune smoke, dustup, and dark debris chunks (`Explosion_Debris001`, `Explosion_Smoke_1`, `Explosions_MA_Smoke_1`) from `explosion.pcf` and `drg_cowmangler.pcf`, keeping only crisp `0.05–0.16 s` flash/shockwave cues (`Explosion_CoreFlash`, `Explosions_MA_coreflash`, `max_particles <= 4`).
  - Shrinks active Pyro flame quads (`flamethrower.pcf` `new_flame_core` & `drg_pyro.pcf`) to `0.55×` radius and `alpha 20–38` while nulling Dragon's Fury smoke (`projectile_fireball_smoke*`).
  - Shrinks `burningplayer.pcf` (`burningplayer_red/blue`) to `0.30×` scale, `alpha 22–40`, `max_particles 6`, `0.15–0.45 s` lifetime, and kills `burningplayer_smoke*` so burning targets' neon heads stay 100% unobstructed.
- **Quake-Contrast Muted Flat World, Matte Dark-Slate Skybox & Selective Grime Removal (`tf2fps_04`)**:
  - Desaturates all `7,171` flattened stock + BSP world/prop VTFs to `22%` saturation and `[0.16, 0.62]` luminance (preserving subtle RED/BLU base tint & architectural depth while eliminating bright terracotta/snow glare).
  - Flattens `113` stock LDR skybox faces (`sky_*{up,dn,lf,rt,ft,bk}.vtf`) to matte dark-slate `#1C202A` (`r_fastsky 1` contrast for airborne targets).
  - Selectively `$no_draw`-blanks `92` cosmetic grime/stain/blood/crack/poster VMTs in `materials/overlays/` while keeping capture-zone lines, arrows, cart start, and gameplay floor patches intact.
- **High-Contrast Team-Neon Projectiles & Engineer Buildings (`tf2fps_06`)**:
  - Adds `30` zero-proxy single-bind DXT5 VMTs (`191` total) under `console/` (`sv_pure 1` native) for `90%`-lit neon Stickybombs (all 4 variants), Demoman Pipes / Iron Bomber / Loose Cannon balls, and `80%`-lit Sentries, Mini-Sentries, Dispensers, Teleporters, and Toolboxes (leaving Wrangler shields, Dispenser screens, and teleporter direction arrows intact).
- **Verified Non-Cheat Cleanmaxx Cvars (`autoexec_fps_overrides.cfg`)**:
  - Adds `r_renderoverlayfragment 0`, `pyro_vignette 0`, `pyro_dof 0`, `mat_colorcorrection 0`, `mat_motion_blur_enabled 0`, `r_dynamic 0`, `muzzleflash_light 0`, `r_drawflecks 0`, `cl_ejectbrass 0`, `cl_show_splashes 0`, `cl_burninggibs 0`, `tf_particles_disable_weather 1`, `cl_notifications_show_ingame 0`, `tf_contract_progress_show 0`, `tf_contract_competitive_show 0`, `cl_disablehtmlmotd 1`, `hud_achievement_count 0`.

## What's New in Stack v8
- **Fixed missing Pyro heads (client-side `RecalculatePlayerBodygroups()` bypass)**:
  - Previously, shifting `mstudiobodyparts_t::base` alone did not stop client-side `CTFWearable::UpdateBodygroups()` from calling `FindBodygroupByName("head")` and writing `1 * base` into `m_nBody`, which still hid Pyro's head whenever a nulled head cosmetic was equipped.
  - Advancing `sznameindex` by `+1` (`"head"` → `"ead"`, `"hat"` → `"at"`, etc.) without mutating the string table keeps Pyro's shared `"head"` attachment intact while making `FindBodygroupByName()` return `-1`. Also unlocked `medic_backpack` (for Quick-Fix / Vaccinator) and locked `grenades`.
- **New Optional Package 6: `tf2fps_06_quake_brightskins` (Quake High-Contrast Team Neon + Single-Bind 80% Glow)**:
  - **All 9 classes** get vivid RED (`#FF1824`) / electric cyan-blue BLU (`#00AEFF`) bodies with blazing bright gold (`#FFEC20`) / electric ice-cyan (`#C0FFFF`) heads **top-to-bottom**, including `128×128` `NOLOD` `.dx90.vtx` triangle-exact UV-segmented 2-tone DXT5 VTFs (+ 2-px background-only gutter padding) for Pyro (gas mask), Soldier (helmet), Engineer (hard hat), Scout (cap & headphones), and Sniper (hat).
  - Embeds the linear `0.80` (`alpha = 204`) self-illum mask directly into the DXT5 `$basetexture` alpha channel (`TEXTUREFLAGS_EIGHTBITALPHA`, zero `$selfillummask`), keeping `VertexLitGeneric` (`$selfillum 1`, `$selfillumtint "[1.05 1.05 1.05]"`) to a **single texture bind per player drawcall** (`+3.84 FPS` over 2-bind `$selfillummask`) — pre-prefixed under `materials/console/models/player/` for native `sv_pure 1` support and independent on/off toggling in `casual-pre-loader`.
  - Preserves Spy cloak invisibility/shimmer (`$cloakPassEnabled 1` + `spy_invis`), unmistakable white-tinted ÜberCharge with `InvulnLevel` fade-out flashing, Spy disguise masks, Sniper sunglasses, and clean first-person arms. Zero `$ignorez`.

## What's New in Stack v7 (Uncovered by Live 2026 EU Casual `koth_suijin` Profiling!)
- **Kills dual-pass water reflections/refractions (`+42.3%` 0.1% low, `+9%` 1% low on water maps!)**:
  - `water=ultra` in `modules.cfg` forced `CAboveWaterView::Draw()` (`2.00×` `DrawWorld`, `DrawOpaqueRenderables`, `DrawTranslucentRenderables`, `BuildWorldRenderLists` into a 2048×2048 render target on 82.5% of frames on `koth_suijin`!).
  - `autoexec_fps_overrides.cfg` now explicitly locks `r_WaterDrawReflection 0`, `r_WaterDrawRefraction 0`, `r_waterforceexpensive 0`, `r_waterforcereflectentities 0`, `tf_water_resolution 32`, `r_cheapwaterstart 0`, `r_cheapwaterend 0.1`, plus `props=low` (`cl_phys_props_enable 0`, `r_propsmaxdist 0`, `lod_TransitionDist -1`), `shading=low` / `phong=off` (`mat_bumpmap 0`, `mat_specular 0`, `mat_phong 0`, `mat_reducefillrate 1`, `mat_disable_fancy_blending 1`), and `r_worldlightmin 999999`.
- **Complete CleanTF2+ coverage across ALL 243 installed maps (BSP `LUMP_PAKFILE` Pass C!)**:
  - Source mounts BSP `LUMP_PAKFILE` at the *tail* of `GAME` (`basefilesystem.cpp:932`), so custom VPK textures override BSP-packed community map & prop textures (`koth_suijin`'s `japan/*` & `models/props_japan/*`, `pl_embargo`, `pl_patagonia`, `pl_enclosure_final`, `pl_pier`, `pl_citadel`, etc.).
  - `tf2fps_04_flat_world_props` now flattens **`+6,078` BSP-packed opaque VMTs** and **`+4,415` BSP-packed VTFs** (`8,935` VMTs + `7,176` VTFs total), only emitting a BSP VMT when every referenced `$basetexture` exists outside the BSP (preventing any MainMenu preload missing-texture checkerboards).
- **Medic hose fix + safe WR v11 backports**:
  - Removed `joint_hose`, `joint_lever`, and `effect_hand_` from `DEAD_PLAYER_BONE_PREFIXES` (`95` verified-unused dead bones remain stripped across all 9 mercs).
  - Cleared `STUDIO_LOOPING` (`0x0001`) on the `10,966` nulled cosmetic/festivizer/gib MDLs in `tf2fps_01_nohats_ultra`, and extended `tf2fps_02` to patch all `65` preserved shoe & gameplay wearable MDLs (`661 → 726` MDLs).
- **`casual-pre-loader` VGUI preload 50% deduplication**:
  - Updated `core/operations/vgui_preload.py` and `core/constants.py` so `vguipreload_generated.res` emits **one** `ImagePanel` per real `.vmt` (`+ skybox/*.vtf`) instead of redundant `.vmt`+`.vtf` duplicates (`FindMaterial` calls `Q_StripExtension` in `cmaterialsystem.cpp:2758`), covering all stock + BSP-packed map & prop textures on `sv_pure 1`.

## Packages in `dist/` (and `dist/zips/`)

| Package | Type | What It Does |
|---|---|---|
| `tf2fps_01_nohats_ultra` | Addon (`Model`) | `10,966` true 0-BP, 0-texture, 0-cdtexture, 0-bbox, 0-fps, `STUDIO_SNAP` + non-looping, `__null__`-bone, `STATIC_PROP` null MDLs (cosmetics, festivizers, gibs) + `2,465` 0-solid PHYs. Preserves 9 gameplay wearables + 56 Scout/Demo shoe-hiding MDLs. `0` QuickPrecache triggers (Wine-free). |
| `tf2fps_02_players_weapons_materials` | Addon (`Skin`) | Co-packaged `726` MDLs (player, workshop-anim, weapon, buildable, plus 65 preserved shoes/wearables: zero `flex`/`jiggle`/`12` proc bones/`184` player IK chains; `11,023` `STUDIO_SNAP` sequences; `95` verified-unused dead bone flags cleared; `11` stock head/hat/headphones/dogtags/backpack/grenades bodygroups locked via `sznameindex+1` + `base` shift) + `1,524` stripped VMTs keeping `spy_invis` on all `223` player bodies plus `57` `$no_draw` status-overlay, muzzleflash, volumetric glare, ambient-smoke & BSP-clutter overrides + `47` BSP `$forcecheap 1` Water VMTs. |
| `tf2fps_03_clean_comp_particles` | Particles | `135` DMX-GC'd PCFs (`26.03 MB → 7.19 MB`, `0/135` VPK overflows, `disguise.pcf` untouched): `85` instant-retire clutter/unusual/killstreak/taunt PCFs, `7` persist-safe PCFs, `43` surgical Clean-Comp combat PCFs (zero-smoke explosions, compact translucent Pyro flames, minimal burning-player embers). |
| `tf2fps_04_flat_world_props` | Addon (`Texture`) | Quake-contrast CleanTF2+ flat world, static props, custom BSP models & skybox across stock VPKs **and all 243 installed `.bsp` pakfiles**: `9,637` stripped flat/grime VMTs (`+6,631` BSP incl. `models/custom/`, `models/propper/`, etc.; `149` stock+BSP grime `$no_draw`) + `7,522` Quake-muted 136-byte `4×4` DXT1 VTFs (`+4,766` BSP, `113` matte dark-slate `#1C202A` sky faces), preserving fences, grates, glass, foliage, payloads, signs, and gameplay overlays. |
| `!00_tf2fps_lean_technohud` | HUD Overlay (`Hud`) | Non-destructive override for `technohud` (`!00_` sorts first in `tf/custom/`). Fixes the 1440p `CTFTeamStatus::PerformLayout()` rounding hitch (`181/4/1` → `0` mismatches for 1v1–15v15, eliminating `12–14.4 ms` spikes), removes Sniper scope overlay + 16:9 black bars & per-frame `UpdateRefractTexture()` via zero-refract `pin_to_sibling` (preserving `HudScopeCharge`), and strips looping pulse animations + 12 hidden/decorative subpanels. |
| `tf2fps_06_quake_brightskins` | Addon (`Skin`) | Optional Quake-style High-Contrast Team Neon brightskins (`191` single-bind VMTs + `20` DXT5/DXT1 VTFs): vivid RED/BLU bodies + blazing gold/ice-cyan heads across all 9 classes (`.dx90.vtx` triangle-exact 2-tone heads, 80% DXT5 alpha self-illum), **plus** `30` zero-proxy 90%-lit neon Stickybombs, Pipes/Cannonballs, and Engineer buildings. Pre-prefixed under `console/` (`sv_pure 1` native, toggleable independently). |
| `autoexec_fps_overrides.cfg` | Cvars | Zero-latency CPU & cleanmaxx visual overrides for `tf/cfg/overrides/autoexec.cfg` (commented options for `r_lod 6` vs `2`, `r_renderoverlayfragment`, and decals). |

## Building, Installing & Updating After a TF2 Patch

```sh
python3 build_pack.py
```

Pass `--tf-dir /path/to/tf` if TF2 is in a non-default location, `--out PATH` to change the output directory, or `--include-cosmetic-vmts` if you plan to use Package 2 without Package 1.

1. Import the generated archives from `dist/zips/` (`tf2fps_01`..`04`, optional `tf2fps_06`) into `casual-pre-loader` (Packages `01`, `02`, `04`, `06` as addons; `03` as particles) and run Install.
2. Copy `dist/!00_tf2fps_lean_technohud` into `tf/custom/` (if using `technohud`).
3. Append `dist/autoexec_fps_overrides.cfg` to `tf/cfg/overrides/autoexec.cfg`.

For the full engine-level rationale behind every package, binary patch, and ConVar—plus Source Engine myths debunked by profiling—see **[`OPTIMIZATIONS.md`](OPTIMIZATIONS.md)**.
