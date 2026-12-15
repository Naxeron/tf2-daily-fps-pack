# Inside TF2 Casual Daily-Driver Stack v12: Source Engine Mechanics, Verified Citations & Isolated Ablations

This document is an **educational Source Engine reference**, not a "trust me bro" config dump. Every binary asset patch, HUD fix, and ConVar in `tf2-daily-fps-pack` is:

1. **Traced to exact C++ code** in Valve's publicly available 2020 Source Engine snapshot ([`OthmanAba/TeamFortress2`](https://github.com/OthmanAba/TeamFortress2/tree/master/tf2_src), referenced throughout as `tf2_src`), with clickable file/line citations and verbatim excerpts.
2. **Measured in isolation against pure vanilla `mastercomfig 9.100.1 low`** (no custom `modules.cfg`, no mastercomfig addons, stock Valve HUD, pristine stock TF2 assets, `fpscap=unlimited`, `mat_forcehardwaresync 1`, real low-latency PipeWire audio `snd_mixahead 0.025`, native `2560×1440`) using [`tf2bench`](https://github.com/Naxeron/tf2bench) (un-instrumented real-time MangoHud captures + `--vprof` CPU scope attribution).
3. **Audited ruthlessly for placebo, redundant, or inverted tweaks**: anything that turned out to be dead code, slower than default, clamped on `sv_cheats 0`, or redundant with `mastercomfig low` was **deleted** from the pack and documented in [Section 10](#10-convars--tweaks-we-audited-and-cut-zero-config-dump-policy).

> **Note on `tf2_src` (2020) vs. Live 64-bit TF2 (2026, build `27330496`)**:
> Almost all core rendering, animation, particle, VGUI2, and ConVar hot paths match byte-for-byte. Where live 64-bit TF2 has diverged from the 2020 snapshot (for example, `tf_ui_version` bumped from `"1"` to `"3"`, `mat_picmip` expanded to `-10..4`, `tf_water_resolution` added, and `phyheader_t::checkSum`), we call it out explicitly—and we also verify claims live in TF2's console (such as confirming `r_lod` is **still** clamped to `[-1, 2]` on `sv_cheats 0`).

---

## Table of Contents

1. [Why TF2 Is CPU-Bound & Design Invariants](#1-why-tf2-is-cpu-bound--design-invariants)
2. [How `sv_pure 1`, BSP `LUMP_PAKFILE` & `casual-pre-loader` Actually Work](#2-how-sv_pure-1-bsp-lump_pakfile--casual-pre-loader-actually-work)
3. [Package 1: Ultra 0-BP Null Cosmetics, Festivizers & Gibs](#3-package-1-ultra-0-bp-null-cosmetics-festivizers--gibs)
4. [Package 2: Player/Weapon MDLs, Bodygroup Locks, VMT Stripping, `$no_draw` & Cheap Water](#4-package-2-playerweapon-mdls-bodygroup-locks-vmt-stripping-no_draw--cheap-water)
5. [Package 3: DMX Binary Particle Compiler, Garbage Collector & the 52-Ray Bug](#5-package-3-dmx-binary-particle-compiler-garbage-collector--the-52-ray-bug)
6. [Package 4: Quake-Contrast Flat World, Props, Skybox & BSP Pakfiles](#6-package-4-quake-contrast-flat-world-props-skybox--bsp-pakfiles)
7. [Package 5a & 5b: VGUI2 Fixes — The 1440p/1080p `CTFTeamStatus` Hitch & Zero-Refract Sniper No-Scope](#7-package-5a--5b-vgui2-fixes--the-1440p1080p-ctfteamstatus-hitch--zero-refract-sniper-no-scope)
8. [Package 6: Single-Bind DXT5 Quake Brightskins, Exact UV Rasterization & ÜberCharge Fresnel Fix](#8-package-6-single-bind-dxt5-quake-brightskins-exact-uv-rasterization--übercharge-fresnel-fix)
9. [Audited Console Variables (`autoexec_fps_overrides.cfg`) — Strictly Beyond `mastercomfig low`](#9-audited-console-variables-autoexec_fps_overridescfg--strictly-beyond-mastercomfig-low)
10. [ConVars & Tweaks We Audited and Cut (Zero Config-Dump Policy)](#10-convars--tweaks-we-audited-and-cut-zero-config-dump-policy)
11. [Complete Isolated Ablation Tables & VPROF CPU Budget Breakdown](#11-complete-isolated-ablation-tables--vprof-cpu-budget-breakdown)
12. [Bonus: How Far Can `sv_cheats 0` Go? The `2,198 FPS` Theoretical Ceiling](#12-bonus-how-far-can-sv_cheats-0-go-the-2198-fps-theoretical-ceiling)
13. [Stack v12 Deep X-Ray: Custom Instrumented `client.so` Discoveries & Verified Gains](#13-stack-v12-deep-x-ray-custom-instrumented-clientso-discoveries--verified-gains)

---

## 1. Why TF2 Is CPU-Bound & Design Invariants

On modern hardware (Ryzen 7 7800X3D + RX 9070 XT at native `2560×1440`), TF2's GPU sits at **19%–35% utilization** even during chaotic 24-player and 100-player teamfights. Profiling vanilla `mastercomfig 9.100.1 low` on `sbmrk24.dem` (`pl_barnblitz`, 24p) with `--vprof` shows `CEngine::Frame` averaging **`1.643 ms/frame`** on Source's single main simulation/render-submission thread:

- **`C_BaseAnimating::SetupBones`** (`0.379 ms/f`, **23.1%** of the entire frame across `153.0` calls/frame): `StandardBlendingRules` (`0.230 ms/f`), `BuildTransformations` (`0.122 ms/f`), `MaintainSequenceTransitions` (`0.036 ms/f`), cosmetic `CBoneMergeCache` merges, foot IK raycasts, flexes, and procedural/jiggle bones.
- **`CViewRender::DrawOpaqueRenderables` & `DrawTranslucentRenderables`** (`0.404 ms/f`, **24.6%**): studio model setup, synchronous main-thread material proxy execution, dynamic shader state rebuilds, and shadow/world draw passes (`DrawWorld = 0.064 ms/f`).
- **`ParticleMgr()->Simulate` & `CNewParticleEffect::DrawModel`** (`0.224 + 0.071 ms/f`, **18.0%**): 115.7 simulated collections/frame, trace collisions (including Valve's 52-ray bug), noise SIMD operators, sorting (`64.0` heap sorts/frame), and attachment-driven `SetupBones` callbacks.
- **VGUI2 HUD** (`VGui_DrawHud 0.108 ms/f` + `CEngineVGui::Simulate 0.049 ms/f` with **`6–15 ms` spikes**): `CTFTeamStatus::PerformLayout()` proportional-rounding cascades, `CHudScope::Paint()` refraction copies, and looping HUD animations.
- **Software occlusion & shadow bookkeeping** (`CClientShadowMgr::PreRender 0.051 ms/f`, `COcclusionSystem::IsOccluded 0.028 ms/f`).

Config-only packs (`autoexec.cfg` / `mastercomfig`) can only toggle ConVars—our isolated ConVar sweep shows that **all verified ConVar tweaks beyond vanilla `mastercomfig low` combined add `+35.6 FPS` (`+6.5%`)**, whereas pairing those lean ConVars with surgical binary asset transforms pushes `sbmrk24.dem` from **`545.28 → 829.33–831.84 FPS` (`+286.6 FPS` / `+52.6%`)** and live Casual `swift.dem` from **`535.91 → 830.49 FPS` (`+294.6 FPS` / `+55.0%`)**!

### Three Non-Negotiable Invariants

1. **Minimum Input-to-Photon Latency First**:
   - **`mat_forcehardwaresync 1` is never disabled.** Inside `CMaterialSystem::BeginFrame()` ([`materialsystem/cmaterialsystem.cpp:3490-3494`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/materialsystem/cmaterialsystem.cpp#L3490-L3494)), checking `g_config.ForceHWSync()` ([`public/materialsystem/materialsystem_config.h:57`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/public/materialsystem/materialsystem_config.h#L57)) calls `pRenderContext->ForceHardwareSync()` so the CPU cannot queue buffered frames ahead of the GPU:
     ```cpp
     // materialsystem/cmaterialsystem.cpp:3490-3494
     if ( g_config.ForceHWSync() && (IsPC() || m_ThreadMode != MATERIAL_QUEUED_THREADED) )
     {
         tmZoneFiltered( TELEMETRY_LEVEL0, 50, TMZF_NONE, "ForceHardwareSync" );
         pRenderContext->ForceHardwareSync();
     }
     ```
     Turning it off adds queued-frame input lag for a tiny synthetic FPS bump (`+3.9 FPS` in `exp-05`)—an unacceptable trade-off for twitch shooters.
   - **Real low-latency audio mixing stays enabled** (`snd_mixahead 0.025`, zero `-nosound` benchmark cheating).
2. **Fair Play & Competitive Clarity (Zero Blatant Cheats)**:
   - Zero `$ignorez` / wallhacks anywhere; fences, grates, glass, foliage, payload carts, signs, and gameplay overlays stay intact.
   - Enemy Spy cloak invisibility & shimmer (`spy_invis` + `$cloakPassEnabled 1`) is preserved on all `223` player body VMTs, and `disguise.pcf` + `effects/smoke/smokelit.vmt` remain untouched.
   - **Verified working ÜberCharge fade-out flashing** in **both** Package 2 (stock textures) and Package 6 (Quake brightskins), even under `mat_bumpmap 0; mat_phong 0`!
   - Functional gameplay wearables (Razorback, Darwin's Danger Shield, Cozy Camper, Booties, Bootlegger, Mantreads) and all `56` Scout/Demo shoe-hiding cosmetics stay intact so real mercs never lose their feet, while vanilla TF2's disguised-Spy missing-feet tell still works.
3. **100% Wine-Free & `sv_pure 1` Native**:
   - Every package triggers **`0` QuickPrecache actions** in `casual-pre-loader` (never needing `wine` + `studiomdl.exe`).

---

## 2. How `sv_pure 1`, BSP `LUMP_PAKFILE` & `casual-pre-loader` Actually Work

Valve Casual servers run `sv_pure 1`. In `CPureServerWhitelist::Load()` ([`engine/pure_server.cpp:66-137`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/engine/pure_server.cpp#L66-L137)) and `SV_Pure_f` ([`engine/sv_main.cpp:154-162`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/engine/sv_main.cpp#L154-L162)):

- `sv_pure 0` loads `cfg/pure_server_minimal.txt` only (`pure_server.cpp:86-96`).
- **`sv_pure 1`** loads `cfg/pure_server_full.txt` (`line 101`, which enforces `trusted_source` across stock `models/`, `materials/`, `particles/`) **followed by** `cfg/pure_server_whitelist.txt` (`line 115`, where Valve's server-side Casual whitelist carves out paths such as `materials/console/...`), plus hardcoded exceptions (`line 136, 257-263`) and optional per-map whitelists (`sv_main.cpp:2362-2376`).
- `sv_pure 2` loads `cfg/pure_server_full.txt` only.

`casual-pre-loader` and this pack combine four well-defined Source Engine mechanisms cleanly under `sv_pure 1`:

```text
┌──────────────────────────────────────────────────────────────────────────────┐
│                     sv_pure 1 Asset Pipeline (Wine-Free)                     │
├───────────────────────────────┬──────────────────────────────────────────────┤
│ Asset Class                   │ Engine Mechanism Used                        │
├───────────────────────────────┼──────────────────────────────────────────────┤
│ Models (.mdl/.phy) + Model    │ Relocated into whitelisted materials/console/│
│ VMTs/VTFs (Packs 1, 2, 6)     │ via mdl_relocate.py (or authored directly in │
│                               │ console/ for Pack 6). 0 QuickPrecache!       │
├───────────────────────────────┼──────────────────────────────────────────────┤
│ World, Prop, Skybox, Effect   │ Preloaded into CMaterialSystem::m_MaterialDict│
│ & Water VMTs/VTFs (Packs 2,4) │ on the main menu BEFORE connecting via VGUI  │
│                               │ ImagePanels in vguipreload_generated.res.    │
├───────────────────────────────┼──────────────────────────────────────────────┤
│ Particles (.pcf) (Pack 3)     │ Patched IN-PLACE inside tf2_misc_*.vpk       │
│                               │ (requires len(patched) <= len(original) via  │
│                               │ DMX reachability garbage collection).        │
├───────────────────────────────┼──────────────────────────────────────────────┤
│ HUD (.res / animations)       │ Pure VGUI2 resource overrides in tf/custom/  │
│ (Packages 5a & 5b)            │ — natively allowed even on sv_pure 2!        │
└───────────────────────────────┴──────────────────────────────────────────────┘
```

### Four Crucial Source Filesystem & Material-Cache Mechanics

1. **`materials/console/` Relocation**:
   - `materials/console/` exists for menu backgrounds (`ComputeStartupGraphicName()`, [`engine/sys_getmodes.cpp:697-710`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/engine/sys_getmodes.cpp#L697-L710)) and is carved out by Valve's `sv_pure 1` whitelist.
   - `casual-pre-loader`'s `mdl_relocate.py` rewrites each custom `.mdl`'s `cdtextures` / material names into `console/...` whenever the matching `.vmt` is co-packaged alongside the `.mdl` (stripping redundant `cdtextures[0]` prefixes so `CStudioRender` hits on probe `#0`).
2. **How VGUI Preloading Survives `sv_pure 1` *and* Overrides BSP `LUMP_PAKFILE`s**:
   - **Important nuance on `sv_pure 1` eviction**: Source *does* have a whitelist-change eviction pipeline: `CBaseFileSystem::RegisterFileWhitelist()` ([`filesystem/basefilesystem.cpp:3583-3613`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/filesystem/basefilesystem.cpp#L3583-L3613)) → `CFileTracker2::GetFilesToUnloadForWhitelistChange()` ([`filesystem/filetracker.cpp:349-404`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/filesystem/filetracker.cpp#L349-L404)) → `CL_FullyConnected()` / `CL_ReloadFilesInList()` ([`engine/cl_main.cpp:167-190, 1064-1069`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/engine/cl_main.cpp#L1064-L1069)) → `CMaterialSystem::ReloadFilesInList()` ([`materialsystem/cmaterialsystem.cpp:4238-4268`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/materialsystem/cmaterialsystem.cpp#L4238-L4268)). Preloaded VGUI materials survive because `vgui/../` relative paths trigger path-normalization mismatches against `FileListToUnloadForWhitelistChange::GetFixedName()` ([`filesystem/filetracker.cpp:339-344`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/filesystem/filetracker.cpp#L339-L344), which omits `V_RemoveDotSlashes()`) and/or `IsPrecached()` checks ([`materialsystem/cmaterial.cpp:2133-2145`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/materialsystem/cmaterial.cpp#L2133-L2145)).
   - **How preloaded custom VPKs beat BSP `LUMP_PAKFILE` textures**: When a map loads, Source mounts its embedded `LUMP_PAKFILE` ZIP via `CBaseFileSystem::AddMapPackFile()` ([`filesystem/basefilesystem.cpp:1208-1237`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/filesystem/basefilesystem.cpp#L1208-L1237)) — and both engine callers ([`engine/sv_main.cpp:2578`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/engine/sv_main.cpp#L2578) and [`engine/modelloader.cpp:3587`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/engine/modelloader.cpp#L3587)) pass **`PATH_ADD_TO_HEAD`**, placing `LUMP_PAKFILE` at index `0` of `GAME`! The reason our Package 4 Pass C / Package 2 BSP overrides beat the BSP's embedded files anyway is **`CMaterialSystem::FindMaterialEx()`** ([`materialsystem/cmaterialsystem.cpp:2779-2801`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/materialsystem/cmaterialsystem.cpp#L2779-L2801)):
     ```cpp
     // materialsystem/cmaterialsystem.cpp:2791-2801
     Q_StripExtension( pFixedNameTemp, pTemp, nLen );
     ...
     IMaterialInternal *pExistingMaterial = m_MaterialDict.FindMaterial( pTemp, false );
     if ( pExistingMaterial )
         return pExistingMaterial->GetQueueFriendlyVersion();
     ```
     Because `vguipreload_generated.res` loads those materials into `m_MaterialDict` **before** any `.bsp` is mounted, `FindMaterialEx()` returns the already-cached custom `IMaterial` without ever touching the BSP's `LUMP_PAKFILE`!
3. **50% VGUI Preload Deduplication & Deferred `QuestMapPanel` Loading**:
   - Because `FindMaterialEx()` calls `Q_StripExtension()` at [`cmaterialsystem.cpp:2791`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/materialsystem/cmaterialsystem.cpp#L2791), `.vmt` and `.vtf` resolve to the exact same `IMaterial`; emitting one `ImagePanel` per `.vmt` (`+ skybox/*.vtf`) cuts preload entries in half.
   - Deferring `#base "../vguipreload_generated.res"` onto `resource/ui/econ/questmappanel.res` (triggered after `map itemtest; disconnect`) avoids reloading thousands of preloaded materials if `Map_CheckForHDR()` → `EnableHDR()` ([`engine/modelloader.cpp:930-987, 1016-1053`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/engine/modelloader.cpp#L930-L987)) detects an HDR state transition and calls `UpdateMaterialSystemConfig()` → `CMaterialSystem::UpdateConfig()` → `ReloadMaterials()` ([`materialsystem/cmaterialsystem.cpp:2509-2515`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/materialsystem/cmaterialsystem.cpp#L2509-L2515)).
4. **`info.vdf` `"ui_version" "3"`**:
   - Without a matching `info.vdf`, `CheckCustomModSearchPaths()` ([`game/client/tf/vgui/vgui_rootpanel_tf.cpp:24-67`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/tf/vgui/vgui_rootpanel_tf.cpp#L24-L67); `tf_ui_version` was `"1"` in 2020 `tf2_src` and `"3"` in live TF2) removes the custom VPK from `custom_mod` at startup. Including a 4-line `info.vdf` skips `RemoveSearchPath` (`lines 48-55`).
   - Combined with our `casual-pre-loader` fork cleanup, startup time with preloader active dropped from **`24.62 s → 13.67 s` (`-44.5%`)**, and cold map load from **`2.26 s → 1.84 s` (`-18.6%`)**.

---

## 3. Package 1: Ultra 0-BP Null Cosmetics, Festivizers & Gibs

**Target**: `tf2fps_01_nohats_ultra` — `10,966` null MDLs (`179` festivizers, `109` gibs) + `2,465` zero-solid PHYs; preserves `9` gameplay wearables + `56` Scout/Demo shoe-hiding cosmetics.

**Isolated Impact vs. Vanilla `mastercomfig 9.100.1 low` (`sbmrk24.dem`, 2-pass)**:
- **Avg FPS**: `545.28 →` **`600.19 FPS`** (**`+54.90 FPS` / `+10.1%`**)
- **1% Low / 0.1% Low**: `270.8 →` **`310.3 FPS`** (**`+14.6%`**) / `215.2 →` **`240.7 FPS`** (**`+11.8%`**)
- **VPROF CPU cuts**: `CEngine::Frame` `1.643 → 1.496 ms/f` (`-0.147 ms/f`), `C_BaseAnimating::DrawModel` `0.265 → 0.200 ms/f` (`-24.4%`), `SetupBones` `0.379 → 0.329 ms/f` (`-13.2%`), `Client SimulateEntities` `0.129 → 0.111 ms/f` (`-13.8%`), `CClientShadowMgr::PreRender` `0.051 → 0.041 ms/f` (`-18.0%`), `CClientLeafSystem::PreRender` `0.062 → 0.053 ms/f` (`-14.2%`).

### Why Standard "No-Hats" Packs Leave FPS on the Table

Every equipped hat, badge, misc, festivizer, and gib is a separate client entity (`C_TFWearable` / `C_BaseAnimating`) parented to a player with `EF_BONEMERGE`. If a naive no-hats mod merely blanks out a cosmetic's triangles, Source **still** executes:
1. `CBoneMergeCache::UpdateCache()` ([`game/client/bone_merge_cache.cpp:40-118`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/bone_merge_cache.cpp#L40-L118)): looks up every cosmetic bone on the parent via `Studio_BoneIndexByName()` (`line 83`), builds `m_MergedBones`, and computes `m_nFollowBoneSetupMask` (`BONE_USED_BY_BONE_MERGE` at `line 80`, or escalates to `BONE_USED_BY_ANYTHING` at `lines 95-97` if any matched parent bone lacks that flag!), forcing `MergeMatchingBones()` (`lines 125-183`) to call `m_pFollow->SetupBones()` with an expanded bone mask!
2. Full `C_BaseAnimating::SetupBones()`, `StandardBlendingRules()`, and `MaintainSequenceTransitions()`.
3. Render-bounds bloating in `CClientLeafSystem`, shadow tracking, and VPhysics convex collision loads.

### Anatomy of the Ultra 0-BP Null MDL (`build_ultra_zero_bp_template`)

`build_pack.py` constructs a minimal binary `studiohdr_t` template ([`public/studio.h:2062-2235`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/public/studio.h#L2062-L2235)) and stamps each cosmetic's original checksum (`buf[8:12]`) and internal model name (`buf[12:76]`):

| Binary Struct & Offset (`public/studio.h`) | Patched Value | Verified Engine Effect (`tf2_src`) |
|---|---|---|
| `studiohdr_t::hull_min..view_bbmax` (`+104`, `12f`) + `mstudioseqdesc_t::bbmin..bbmax` (`+32`, `6f`) | All `0.0` | Collapses `GetRenderBounds()` ([`c_baseanimating.cpp:4518-4560`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/c_baseanimating.cpp#L4518-L4560)) and `flBloatSize` inside `CalcRenderableWorldSpaceAABB_Fast()` ([`clientleafsystem.cpp:405-433`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/clientleafsystem.cpp#L405-L433)) — cutting `CClientLeafSystem::PreRender` by `-14.2%`. |
| `studiohdr_t::flags` (`+152`) | `STUDIOHDR_FLAGS_STATIC_PROP \| STUDIOHDR_FLAGS_DO_NOT_CAST_SHADOWS` (`0x00020010`) | `SetupBones()` ([`c_baseanimating.cpp:2918-2921`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/c_baseanimating.cpp#L2918-L2921)) short-circuits straight to `MatrixCopy(parentTransform, GetBoneForWrite(0))`! `modelloader.cpp:2936-2939` flags `MODELFLAG_STUDIOHDR_DO_NOT_CAST_SHADOWS`. |
| `studiohdr_t::numhitboxsets` (`+172`) | `0` | Zero hitbox allocations/queries. |
| `numtextures`, `numcdtextures`, `numskinref`, `numskinfamilies`, `numbodyparts` (`+204, +212, +220, +224, +232`) | All `0` | `numbodyparts == 0` early-exits `DrawModelSetup()` ([`l_studio.cpp:2387`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/engine/l_studio.cpp#L2387)), `DrawModelShadowSetup()` ([`l_studio.cpp:3206`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/engine/l_studio.cpp#L3206)), and `LoadHardwareData()` ([`mdlcache.cpp:1524-1529`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/datacache/mdlcache.cpp#L1524-L1529)) — zero meshes, zero hardware vertex uploads, zero material binds. |
| `mstudiobone_t[0]` name | `"__null__"` | `Studio_BoneIndexByName()` ([`bone_merge_cache.cpp:83`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/bone_merge_cache.cpp#L83)) returns `-1` → `m_MergedBones` is empty → `m_nFollowBoneSetupMask = 0` (`line 106`) → `MergeMatchingBones()` early-returns at `lines 130-131` without touching parent bones! |
| `mstudioanimdesc_t` (`+8, +16, +20`) | `fps=0.0`, `numframes=1`, `nummovements=0` | Zero animation advancement. |
| `mstudioseqdesc_t` (`+12, +104`) | `(flags & ~STUDIO_LOOPING) \| STUDIO_SNAP`, `fadein=fadeout=0` | Kills sequence looping (`studio.h:2972`) and transition queues (`studio.h:2973`). |
| `.phy` (`ZERO_SOLID_PHY`) | `16` bytes (`<iiii`: `16, 0, 0, 0`) | `header.solidCount == 0` skips `VCollideLoad()` in `CMDLCache::ProcessDataIntoCache()` ([`mdlcache.cpp:3005-3016`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/datacache/mdlcache.cpp#L3005-L3016), [`phyfile.h:14-21`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/public/phyfile.h#L14-L21)). |

### Fair-Play & Wine-Free Safeguards
- **Gameplay Wearables (`GAMEPLAY_WEARABLE_WHITELIST`, `9` MDLs)**: Razorback, Darwin's Danger Shield, Cozy Camper, Booties, Bootlegger, and Mantreads are never nulled.
- **No Missing Merc Feet + Disguised-Spy Tell (`extract_shoe_hiding_mdls`, `56` MDLs)**: Parses `tf/scripts/items/items_game.txt` to preserve every Scout/Demo cosmetic setting `player_bodygroups` `shoes_socks = 1` or `shoes = 1` (routing them to Package 2 for safe animation stripping instead), so real mercs keep their feet while vanilla TF2's disguised-Spy missing-feet giveaway still works.
- **Wine-Free Gibs**: Excludes `models/bots/gibs/` so `casual-pre-loader` never invokes QuickPrecache (`studiomdl.exe` under Wine).

---

## 4. Package 2: Player/Weapon MDLs, Bodygroup Locks, VMT Stripping, `$no_draw` & Cheap Water

**Target**: `tf2fps_02_players_weapons_materials` — `726` patched MDLs + `1,537` VMTs (`223` player bodies keeping `spy_invis` & ÜberCharge Fresnel flashing, `57` `$no_draw` overrides, `67` stock + BSP `$forcecheap 1` water VMTs).

**Isolated Impact vs. Vanilla `mastercomfig 9.100.1 low` (`sbmrk24.dem`, 2-pass)**:
- **Avg FPS**: `545.28 →` **`603.59 FPS`** (**`+58.31 FPS` / `+10.7%`** — larger than Package 1 solo!)
- **1% Low / 0.1% Low**: `270.8 →` **`307.3 FPS`** (**`+13.5%`**) / `215.2 →` **`236.8 FPS`** (**`+10.0%`**)
- **VPROF CPU cuts**: `SetupBones` `0.379 → 0.273 ms/f` (**`-28.0%`**), `MaintainSequenceTransitions` `0.0356 → 0.0011 ms/f` (**`-96.9%`**!), `StandardBlendingRules` `0.230 → 0.169 ms/f` (**`-26.4%`**), `BuildTransformations` `0.122 → 0.089 ms/f` (`-27.0%`), `C_BaseAnimating::DrawModel` `0.265 → 0.187 ms/f` (**`-29.2%`**).

> **Why MDLs and VMTs are co-packaged**: `casual-pre-loader`'s `mdl_relocate.py` only relocates a `.mdl`'s material directory into `materials/console/` when matching `.vmt` files exist alongside it in the staging tree.

### 4.1 Every Binary MDL Sub-Optimization — Measured Individually (`sbmrk24.dem`)

Rather than lumping six binary edits together and guessing which ones actually work, we tested **each binary MDL patch completely in isolation** against vanilla `mastercomfig 9.100.1 low` (`545.28 FPS`):

| Isolated Patch (`build_pack.py`) | Solo FPS | Delta vs Base | Exact `tf2_src` Hot Path |
|---|---:|---:|---|
| **`STUDIO_SNAP` + 0 fade/IK rules** (`11,023` seqs) | **`571.42`** | **`+26.14 (+4.8%)`** | `CSequenceTransitioner::CheckForSequenceChange()` ([`sequence_Transitioner.cpp:43-47`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/shared/sequence_Transitioner.cpp#L43-L47)) immediately calls `m_animationQueue.RemoveAll()` when `seqdesc.flags & STUDIO_SNAP`, slashing `MaintainSequenceTransitions()` ([`c_baseanimating.cpp:1852-1868`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/c_baseanimating.cpp#L1852-L1868)) from `0.0356 → 0.0011 ms/f` (**`-96.9%`**)! |
| **Stripped Model/Player VMTs** (`1,413` VMTs) | **`564.42`** | **`+19.14 (+3.5%)`** | Strips synchronous main-thread `CallBindProxy()` calls ([`cmatqueuedrendercontext.cpp:856`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/materialsystem/cmatqueuedrendercontext.cpp#L856), [`studiorendercontext.cpp:2189-2232, 2295`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/studiorender/studiorendercontext.cpp#L2189-L2232)), prevents `m_SemiStaticCmdsOut` rebuilds (`shadersystem.cpp:1626-1630`), and drops `$lightwarptexture`/`$detail` (neither is disabled by `mat_bumpmap 0` or `mat_phong 0`!). |
| **Zero Player IK Chains** (`184` cleared) | **`563.51`** | **`+18.22 (+3.3%)`** | Zeroes `studiohdr_t::numikchains` (`+284`). In [`c_baseanimating.cpp:2937-2940`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/c_baseanimating.cpp#L2937-L2940), `m_pIk` stays `NULL` permanently—eliminating `CalculateIKLocks()` ([`c_baseanimating.cpp:2428-2514`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/c_baseanimating.cpp#L2428-L2514)), which otherwise fires **up to 3 `enginetrace->TraceRay()` BSP ground raycasts** (`lines 2482, 2502, 2510`) per foot target per player every frame! |
| **Zero Flexes + Jiggle/Proc Bones** (`6,540` flexes, `108` jiggle, `12` proc) | **`554.33`** | **`+9.05 (+1.7%)`** | Zeroes `numflexdesc/controllers/rules/mouths` (`+260..292`, early-out in [`c_baseflex.cpp:1199`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/c_baseflex.cpp#L1199) and skips flex lock/copy in [`studiorendercontext.cpp:2297-2310`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/studiorender/studiorendercontext.cpp#L2297-L2310)). Clears `BONE_ALWAYS_PROCEDURAL` (`+160`) and zeroes `proctype`/`procindex` (`+164/+168`), bypassing both `CalcProceduralBone()` ([`bone_setup.cpp:4943`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/public/bone_setup.cpp#L4943)) for non-jiggle procedural bones **and** `CJiggleBones::BuildJiggleTransformations()` ([`c_baseanimating.cpp:1549-1592`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/c_baseanimating.cpp#L1549-L1592) → [`jigglebones.cpp:60`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/public/jigglebones.cpp#L60)) for spring-physics bones. |
| **Dead Bone Bitmask Trim** (`95` bones across 9 mercs) | **`552.35`** | **`+7.06 (+1.3%)`** | `SetupBones()` accumulates `boneMask |= m_iPrevBoneMask` ([`c_baseanimating.cpp:2911`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/c_baseanimating.cpp#L2911)), so `c_model` weapons drag `10–15` dead prop/medal/taunt bones per merc into `StandardBlendingRules()` and `BuildTransformations()` ([`c_baseanimating.cpp:1522`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/c_baseanimating.cpp#L1522)). Clearing `BONE_USED_BY_ATTACHMENT \| BONE_USED_BY_BONE_MERGE` on verified-dead prefixes (never touching hitboxes, LOD6 vertices, or Medic's `joint_hose*`/`joint_lever`/`effect_hand_*`!) recovers `+7.1 FPS` even at 24p. |
| **`STUDIOHDR_FLAGS_DO_NOT_CAST_SHADOWS`** solo | `544.56` | `-0.72` *(noise solo)* | Propagates to `MODELFLAG_STUDIOHDR_DO_NOT_CAST_SHADOWS` ([`modelloader.cpp:2936-2939`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/engine/modelloader.cpp#L2936-L2939)). Flat when `r_shadows 1` (blobby shadows still run), but combined with Package 1 + `r_shadows 0`, trims `CClientShadowMgr::PreRender` further from `0.0305 → 0.0249 ms/f`. |
| **`$no_draw 1` Effects/Overlays** (`57` VMTs) | `545.13` | `-0.15` *(clarity)* | Pure competitive clarity + eliminates per-frame `UpdateRefractTexture()` spikes when burning/jarated/ubered; `0.0%` cost. |

### 4.2 The Dual Bodygroup Lock (`sznameindex + 1` + `base` Bit-Shift)

When Package 1 nulls a head/hat/headphones/dogtags/backpack/grenades cosmetic, TF2's client-side wearable code still tries to hide the merc's stock head/hat (turning Pyro headless!). Look at [`game/shared/animation.cpp:868-884, 917-933`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/shared/animation.cpp#L868-L884), [`game/shared/tf/tf_player_shared.cpp:13000-13016`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/shared/tf/tf_player_shared.cpp#L13000-L13016), and the live wearable update path **`CEconWearable::UpdateWearableBodyGroups()`** ([`game/shared/econ/econ_wearable.cpp:290-323`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/shared/econ/econ_wearable.cpp#L290-L323)) → **`CEconEntity::UpdateBodygroups()`** ([`game/shared/econ/econ_entity.cpp:1988-2045`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/shared/econ/econ_entity.cpp#L1988-L2045)):

```cpp
// game/shared/animation.cpp:868-884
void SetBodygroup( CStudioHdr *pstudiohdr, int& body, int iGroup, int iValue ) {
    mstudiobodyparts_t *pbodypart = pstudiohdr->pBodypart( iGroup );
    int iCurrent = (body / pbodypart->base) % pbodypart->nummodels;
    body = (body - (iCurrent * pbodypart->base) + (iValue * pbodypart->base));
}
```

1. **Why shifting `base` alone failed**: Client-side `RecalculatePlayerBodygroups()` and `CEconEntity::UpdateBodygroups()` (`econ_entity.cpp:2013, 2027, 2038`) call `FindBodygroupByName("head")` and pass the index to `SetBodygroup()`, which multiplies `1 * pbodypart->base` using the *shifted* `base` and hides Pyro's head anyway!
2. **Why you can't touch `nummodels`**: Changing `nummodels` breaks the 1:1 structural match with Valve's `.dx90.vtx`, crashing `studiorender.so`.
3. **Why you can't overwrite `"head"` bytes in place**: In `pyro.mdl`, the compiler deduplicated strings—bodypart `"head"` shares the exact same 5 bytes in the string table as `mstudioattachment_t[0]` (`"head"`).
4. **The exact fix (`11` bodygroups locked across the 9 mercs)**:
   - Advance `mstudiobodyparts_t::sznameindex` by **`+1`** (`"head"` → `"ead"`, `"hat"` → `"at"`, etc.) without touching a single byte of the string table—leaving Pyro's `"head"` attachment intact while making `FindBodygroupByName()` return `-1`.
   - Simultaneously shift `mstudiobodyparts_t::base` to `1 << (24 + k)` so any raw server-replicated `m_nBody < 2^24` still evaluates `(body / base) % nummodels == 0` (stock mesh 0!).
   - **`medic_backpack` and `shoes`/`shoes_socks` stay unlocked** so Quick-Fix/Vaccinator backpacks never clip and the disguised-Spy missing-feet giveaway stays intact.

### 4.3 VMT Stripping, Working ÜberCharge Flashing, `$no_draw 1` & Cheap Water

- **Why Stripping Model VMTs Gains `+19.1 FPS` (`+3.5%`) Solo Even With `mat_bumpmap 0; mat_phong 0`**:
  1. **Synchronous proxy elimination**: Every `CMatQueuedRenderContext::Bind()` ([`materialsystem/cmatqueuedrendercontext.cpp:856`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/materialsystem/cmatqueuedrendercontext.cpp#L856)) and `CStudioRenderContext::DrawModel()` ([`studiorender/studiorendercontext.cpp:2295`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/studiorender/studiorendercontext.cpp#L2295)) runs material proxies **synchronously on the main thread**, queuing individual `CMaterialVar::Set*Value` calls ([`cmaterialvar.cpp:593-605`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/materialsystem/cmaterialvar.cpp#L593-L605)) and setting `m_bMaterialVarsChanged = true` ([`shadersystem.cpp:1626-1630`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/materialsystem/shadersystem.cpp#L1626-L1630)), which forces the render thread to rebuild `m_SemiStaticCmdsOut` every draw!
  2. **`$lightwarptexture` & `$detail` ignore `mat_bumpmap 0` / `mat_phong 0`**: In [`materialsystem/stdshaders/vertexlitgeneric_dx9_helper.cpp:336, 385, 670`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/materialsystem/stdshaders/vertexlitgeneric_dx9_helper.cpp#L336-L385), `$lightwarptexture` sets `bHasDiffuseWarp = true` regardless of `UseBumpmapping()` or `UsePhong()`, forcing models onto the heavier `vertexlit_and_unlit_generic_bump_*` shader with extra sampler binds and tangent spaces! Stripping `$lightwarptexture` + `$detail` + `$bumpmap` drops normal player/weapon models onto the leaner `vertexlit_and_unlit_generic_*` path.
  3. **Stack v11 Fix — Preserving ÜberCharge Fade-Out Flashing on Stock `*_invun*.vmt`s**: On normal player bodies, we keep only `$cloakPassEnabled 1` + `spy_invis` (`CSpyInvisProxy`, [`c_tf_player.cpp:1938-2012`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/tf/c_tf_player.cpp#L1938-L2012)). On all `54` player ÜberCharge VMTs (`*_invun*.vmt`), `strip_player_invun_vmt_keep_flash()` strips `$bumpmap`, `$envmap*`, `$phong*`, `$rimlight*`, and the 70 Hz `AnimatedTexture` proxy while **retaining `$lightwarptexture` + `InvulnLevel` (`CProxyInvulnLevel`, [`c_tf_player.cpp:2018-2066`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/tf/c_tf_player.cpp#L2018-L2066))** so `SELFILLUMFRESNEL` (`vertexlitgeneric_dx9_helper.cpp:670, 694`) actually flashes fading Übers even under `mat_bumpmap 0; mat_phong 0`!
- **Why `$no_draw 1` Beats `$alpha 0` (`57` effect/sprite overrides)**:
  - Stock full-screen overlays (`imcookin`, `jarate_overlay*`, `bleed_overlay*`, `gas_overlay*`, `invuln_overlay_*`, `stealth_overlay*`, `dodge_overlay`, `milk_screen`, `water_warp*`) use the `Refract` shader (`MATERIAL_VAR2_NEEDS_POWER_OF_TWO_FRAME_BUFFER_TEXTURE`, [`refract_dx9_helper.cpp:59`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/materialsystem/stdshaders/refract_dx9_helper.cpp#L59)), triggering `UpdateRefractTexture()` inside `CViewRender::PerformScreenOverlay()` ([`game/client/viewrender.cpp:1203-1206`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/viewrender.cpp#L1203-L1206)) every frame they are active.
  - Replacing them with `UnlitGeneric` + `$alpha 0` fails because `CRender::ViewDrawFade()` ([`engine/gl_rmain.cpp:923-940`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/engine/gl_rmain.cpp#L923-L940), `line 936`) calls `pFadeMaterial->AlphaModulate(...)`, turning your screen solid white!
  - Setting **`$no_draw 1`** (`MATERIAL_VAR_NO_DRAW`) short-circuits **`CMaterial::DrawMesh()`** ([`materialsystem/cmaterial.cpp:3053-3075`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/materialsystem/cmaterial.cpp#L3053-L3075)):
    ```cpp
    // materialsystem/cmaterial.cpp:3065-3069
    if ((GetMaterialVarFlags() & MATERIAL_VAR_NO_DRAW) == 0)
    {
        const char *pName = m_pShader->GetName();
        ShaderSystem()->DrawElements( ... );
    }
    ```
    Zero `DrawElements()`, zero refraction copy, immune to `AlphaModulate`.
- **Stock & BSP `$forcecheap 1` Water (`67` water VMTs — `+12.5 FPS` / `+2.4%` Solo on `koth_suijin`!)**:
  - In [`materialsystem/stdshaders/water.cpp:104-115, 530-566`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/materialsystem/stdshaders/water.cpp#L530-L566) and `CViewRender::DetermineWaterRenderInfo()` ([`game/client/viewrender.cpp:2433-2490`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/viewrender.cpp#L2433-L2490)), `"$forcecheap" "1"` immediately sets `bForceExpensive = false`, forces `DrawCheapWater()`, and early-returns before enabling reflection or refraction views!
  - **Stack v11 bug fix**: Previous versions checked `"$forcecheap" not in text.lower()` without stripping `//` comments first, silently skipping **`44` stock + BSP water VMTs** that contained a commented-out `// $forcecheap 1` (like `water_icelake.vmt`, `water_reactor_expensive.vmt`, `water_vshnucleus.vmt`). Stripping comments first boosted patched water VMTs from `23 → 67`, delivering **`+12.46 FPS` (`+2.4%`) solo on `suijin.dem`** over vanilla `mastercomfig low` (`water=low`)—beating even `r_WaterDrawRefraction 0` (`+9.40 FPS`)!

---

## 5. Package 3: DMX Binary Particle Compiler, Garbage Collector & the 52-Ray Bug

**Target**: `tf2fps_03_clean_comp_particles` — `135` DMX-GC'd `.pcf` files (`26.03 MB → 7.18 MB`, `0/135` VPK overflows, `disguise.pcf` & `error.pcf` untouched).

**Isolated Impact vs. Vanilla `mastercomfig 9.100.1 low` (`sbmrk24.dem`, 2-pass) — #1 BIGGEST SINGLE PACKAGE**:
- **Full Package 3 solo**: `545.28 →` **`620.93 FPS`** (**`+75.65 FPS` / `+13.9%`!!**), 1% low `270.8 →` **`312.2`** (**`+15.3%`**), 0.1% low `215.2 →` **`253.6`** (**`+17.8%`**).
- **Split ablation (each half tested independently against vanilla)**:
  - **Clutter PCFs only (`91` PCFs)**: `545.28 →` **`582.07 FPS`** (**`+36.79 FPS` / `+6.7%`**).
  - **Clean-Comp Combat PCFs only (`43` PCFs)**: `545.28 →` **`579.58 FPS`** (**`+34.30 FPS` / `+6.3%`**, 0.1% low `215.2 → 238.7` `+10.9%`).
- **VPROF CPU cuts**: `ParticleMgr()->Simulate` `0.224 → 0.069 ms/f` (**`-69.3%`**), `CParticleCollection::Simulate` `0.0879 → 0.0057 ms/f` (**`-93.5%`**!), `CNewParticleEffect::DrawModel` `0.0713 → 0.0067 ms/f` (**`-90.6%`**), `GenerateSortedIndexList` `0.0247 → 0.0005 ms/f` (**`-98.0%`**), **AND `C_BaseAnimating::SetupBones` dropped `0.379 → 0.302 ms/f` (`-20.3%` / `-0.077 ms/f`!)** because killing bone-locked/attachment-bound particles eliminates particle-triggered `GetAttachment()` → `SetupBones(BONE_USED_BY_ATTACHMENT)` calls on mercs!

### DMX `binary 2` Garbage Collection & the Raw-Pointer Persistence Trap

- Because `casual-pre-loader` patches `.pcf` files in-place inside `tf2_misc_*.vpk`, every modified `.pcf` must satisfy `len(patched) <= len(original)`. `build_pack.py`'s mark-and-sweep `gc_pcf()` compacts unreachable operator elements and dead strings (`26.03 MB → 7.18 MB`, `0` overflows).
- **`CParticleCollection::IsFinished()`** ([`particles/particles.cpp:2478-2505`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/particles/particles.cpp#L2478-L2505)) and `ProcessPSystem()` ([`game/client/particlemgr.cpp:1571-1585`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/particlemgr.cpp#L1571-L1585)):
  - **Instant-retire clutter (`85` PCFs)**: Setting `emitters = []`, `renderers = []`, `operators = []`, `children = []` makes `IsFinished()` return `true` on frame 2, immediately unlinking and destroying the collection (`0` ongoing CPU cost).
  - **Persistent-safe effects (`7` clutter PCFs + persistent combat children)**: Real raw `CNewParticleEffect*` pointers exist in TF2—most notably `CWeaponMedigun::m_hHealingTargetEffect.pEffect` ([`game/shared/tf/tf_weapon_medigun.cpp:2275-2282`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/shared/tf/tf_weapon_medigun.cpp#L2275-L2282), which calls `pEffect->StopEmission()` directly without `FindEffect()`), plus `C_TFPlayer::m_pTeleporterEffect` and `m_pSaveMeEffect` ([`game/client/tf/c_tf_player.cpp:5394, 8562-8572`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/tf/c_tf_player.cpp#L8562-L8572)). (Player condition effects in `c_tf_player.h:715-779` use auto-nulling `CUtlReference<CNewParticleEffect>`, `particles_new.h:334`, where persistence still prevents per-frame re-spawn churn.) For these, `_make_noop_pcf(..., persistent_safe=True)` injects a dummy `"emit_continuously"` emitter with `emission_rate = 1e-6`, `emission_duration = 0.0` so `MayCreateMoreParticles()` ([`particles/builtin_particle_emitters.cpp:405-419`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/particles/builtin_particle_emitters.cpp#L405-L419)) stays `true` while emitting effectively zero particles.

### Valve's 52-Ray Switch Fallthrough Bug & Case-Insensitive Operator Stripping

Inside `CWorldCollideContextData::CalculatePlanes()` ([`particles/builtin_constraints.cpp:466-534`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/particles/builtin_constraints.cpp#L466-L534)):

```cpp
// particles/builtin_constraints.cpp:492-533
case COLLISION_MODE_PER_FRAME_PLANESET:
{
    int nIndexOut = 0;
    for( int i = -1; i <= 1; i++ )
        for( int j = -1; j <= 1; j++ )
            for( int k = -1; k <= 1; k++ )
                if ( i || j || k )
                    SetBaseTrace( nIndexOut++, rayStart, 1000.0 * Vector( i, j, k ), nCollisionGroup, false ); // 26 TraceLine() calls!
    m_nNumFixedPlanes = nIndexOut;
    m_nActivePlanes = nIndexOut;
}
// Long missing break. Added to Source2 in change 700053.
// It's a bug, but changing it now could cause regressions, so
// leaving it for now until someone decides it's worth fixing.
#ifdef FP_EXCEPTIONS_ENABLED
break;
#endif
case COLLISION_MODE_USE_NEAREST_TRACE:
{
    int nIndexOut = 0;
    // Falls straight through and fires 26 MORE TraceLine() calls (52 total!),
    // overwriting all 26 results from the first loop!
```

This 52-ray bug is triggered unconditionally by `"Prevent passing through static part of world"` (`C_OP_WorldCollideConstraint`, [`builtin_constraints.cpp:575, 623`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/particles/builtin_constraints.cpp#L575)) and by `"Collision via traces"` (`C_OP_WorldTraceConstraint`, [`builtin_constraints.cpp:972, 1085`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/particles/builtin_constraints.cpp#L972)) whenever `collision mode == 0` (`COLLISION_MODE_PER_FRAME_PLANESET`). Inspecting all 135 pristine stock TF2 `.pcf` files reveals **`253` of `580`** `"Collision via traces"` operators (`238` explicit `0` + `15` default `0`) hit this 52-ray bug (`282` more run 26-ray mode `1`)!

**Stack v11 bug fix**: [`particles/particles.cpp:36-102`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/particles/particles.cpp#L36-L102) (`s_RemapOperatorNameTable`) remaps legacy PCF `functionName`s case-insensitively via `Q_stricmp`. Earlier versions matched `EXPENSIVE_FUNCS` case-sensitively, silently missing **14** `"Initial Velocity Noise"` and **5** `"Color Light From Control Point"` (capital `From`) operators across stock PCFs. Stack v11 matches all post-rename and legacy aliases case-insensitively, alongside setting `Sort particles = 0` ([`particles/particle_sort.cpp:170-190`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/particles/particle_sort.cpp#L170-L190)), `maximum time step >= 0.1` ([`particles/particles.cpp:1971-1992`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/particles/particles.cpp#L1971-L1992)), `Visibility Proxy Input Control Point Number = -1` ([`builtin_particle_render_ops.cpp:52-85`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/particles/builtin_particle_render_ops.cpp#L52-L85)), and surgical Cleanmaxx smoke/flame/ember pruning.

---

## 6. Package 4: Quake-Contrast Flat World, Props, Skybox & BSP Pakfiles

**Target**: `tf2fps_04_flat_world_props` — `10,479` stripped VMTs (`+7,419` BSP/HL2, `149` stock+BSP grime `$no_draw` overlays) + `8,066` Quake-muted `4×4` flat VTFs (`+5,203` BSP/HL2, `162` matte dark-slate `#1C202A` LDR+HDR sky faces).

**Honest Isolated Impact vs. Vanilla `mastercomfig 9.100.1 low` (`sbmrk24.dem`, 2-pass)**:
- **Full Package 4 solo**: `545.28 →` **`548.07 FPS`** (**`+2.79 FPS` / `+0.5%`**; VMT strip only: `+1.07 FPS`; flat VTFs only: `+3.28 FPS`).
- **Why this honesty matters**: Many TF2 FPS packs market "flat textures" as a massive +100 FPS trick. On a modern GPU at 30% utilization, our isolated ablation proves flat world textures add **`~0.5%` FPS**—they are **primarily a Quake-style competitive target-contrast upgrade** (muted `22%` saturation / `[0.16, 0.62]` luminance world + `#1C202A` dark-slate sky so neon mercs pop cleanly) plus a VRAM/bandwidth/low-end-GPU win! (Stripping `$detail` and `$envmap` from world VMTs still eliminates per-draw `SHADER_SAMPLER12` / `SHADER_SAMPLER2` binds at [`lightmappedgeneric_dx9_helper.cpp:797-809, 869-874`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/materialsystem/stdshaders/lightmappedgeneric_dx9_helper.cpp#L797-L809).)

### Technical Details Verified Against `tf2_src`

- **136-Byte `4×4` DXT1 VTF v7.4 Layout (`make_flat_1x1_vtf`)**: Matches `VTFFileHeaderV7_3_t` (`80 B`, [`public/vtf/vtf.h:541-556`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/public/vtf/vtf.h#L541-L556)) + 3 ascending `ResourceEntryInfo` entries (`24 B`, required by binary search in `CVTFTexture::FindResourceEntryInfo()`, [`vtf/vtf.cpp:1256-1280`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/vtf/vtf.cpp#L1256-L1280)) + `8 B` low-res thumb + `24 B` smallest-first high-res mips ([`vtf/vtf.cpp:727-729`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/vtf/vtf.cpp#L727-L729), [`bitmap/imageformat.cpp:141-166`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/bitmap/imageformat.cpp#L141-L166)). In [`materialsystem/ctexture.cpp:4420-4433`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/materialsystem/ctexture.cpp#L4420-L4433), `mat_picmip` degradation stops at `nClampX > 4 && nClampY > 4`, so `4×4` DXT1 loads cleanly across every `mat_picmip` setting without `TEXTUREFLAGS_NOLOD`.
- **Why `skybox/*.vmt` Is Never Stripped**: `Sky_HDR_DX9` ([`materialsystem/stdshaders/sky_hdr_dx9.cpp:175-176, 267-269`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/materialsystem/stdshaders/sky_hdr_dx9.cpp#L175-L176)) calls `params[HDRBASETEXTURE]->GetTextureValue()` unconditionally when HDR is active (`mat_hdr_level > 0`); stripping `$hdrbasetexture` makes `CMaterialVar::GetTextureValue()` ([`materialsystem/cmaterialvar.cpp:915-918`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/materialsystem/cmaterialvar.cpp#L915-L918)) return `ErrorTexture()` (pink/black checkerboard sky). Flattening stock LDR skybox faces (including Dustbowl/Upward/`tf2_04`/Harvest `*side` horizons) as `4×4` DXT1 plus stock RGBS `$hdrcompressedTexture` HDR faces (`sky_hdr_dx9.cpp:226-235`, `8.0 × rgb × a`) as `196`-byte `4×4` BGRA8888 leaves `skybox/*.vmt` intact and works in both LDR and HDR.
- **3-Pass Coverage & Checkerboard Prevention**: Pass A (stock opaque world, `lights/`, and prop/world-model VMTs, protecting alpha-bearing VTFs of translucent/alphatest/decal VMTs without blocking 0-alpha diffuse VTFs like `dirtground001`/`steeldoor001`), Pass B (remaining stock opaque VTFs + LDR/HDR skyboxes + selective grime `$no_draw`), and Pass C (all installed `tf/maps/*.bsp` `LUMP_PAKFILE`s plus HL2 shared world textures from `hl2_misc_dir.vpk`/`hl2_textures_dir.vpk`, using word-boundary skip filters and allowing accidental `TEXTUREFLAGS_NORMAL` flags on diffuse `$basetexture`s like `cp_overgrown`, flattening VTFs first and only emitting VMTs when every `$basetexture`/`$basetexture2` exists outside the BSP).

---

## 7. Package 5a & 5b: VGUI2 Fixes — The 1440p/1080p `CTFTeamStatus` Hitch & Zero-Refract Sniper No-Scope

Stack v12 ships **two** non-destructive HUD overlays (both pure VGUI2 `.res`, working even on **`sv_pure 2`**):
- **`!00_tf2fps_stock_hud_fixes`** (Package 5a): for **Stock Valve HUD** users (1440p constant-width `CTFTeamStatus` `169/10/1` fix + Zero-Refract Sniper No-Scope + off-screen `HudWeaponSelection` + `0×0` FreezePanel `itempanel` + disabled `RankUp*`).
- **`!00_tf2fps_lean_technohud`** (Package 5b): for **`technohud`** users (all Stock HUD fixes + stripped looping HUD animations + `26` heavy/invisible/duplicate subpanels disabled).

### 7.1 The 1440p (and 1080p!) `CTFTeamStatus::PerformLayout()` Proportional-Rounding Hitch

In [`game/client/tf/tf_teamstatus.cpp:425-458`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/tf/tf_teamstatus.cpp#L425-L458):

```cpp
// game/client/tf/tf_teamstatus.cpp:425-458
int& iMaxExpand = iTeam == TF_TEAM_BLUE ? m_iTeam1MaxExpand : m_iTeam2MaxExpand;
const int iGap  = RemapValClamped( iTeamCount, 6, 12, m_i6v6Gap, m_i12v12Gap );
...
int nNewWide = iTeamCount <= 6 ? m_iMaxSize : ( iMaxExpand - ( iGap * ( iTeamCount - 1 ) ) ) / iTeamCount;
...
// "This is expensive, so only do it if we need to"
if ( nNewWide != m_PlayerPanels[i]->GetWide() )
{
    m_pPlayerPanelKVs->SetInt( "wide",
        scheme()->GetProportionalNormalizedValueEx( GetScheme(), nNewWide ) );
    m_PlayerPanels[i]->ApplySettings( m_pPlayerPanelKVs );
    m_PlayerPanels[i]->InvalidateLayout( false, true );
    m_PlayerPanels[i]->Update();
}
```

And in [`vgui2/src/Scheme.cpp:1121-1137`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/vgui2/src/Scheme.cpp#L1121-L1137) (`proH = 480`, so at `2560×1440`, `scale = 1440 / 480 = 3.0`):

```cpp
// vgui2/src/Scheme.cpp:1121-1137
int CSchemeManager::GetProportionalScaledValue_( int rootWide, int rootTall, int normalizedValue ) {
    double scale = (double)rootTall / (double)proH; // 3.0 at 1440p, 2.25 at 1080p
    return (int)( normalizedValue * scale );
}
int CSchemeManager::GetProportionalNormalizedValue_( int rootWide, int rootTall, int scaledValue ) {
    float scale = (float)rootTall / (float)proH;    // INTEGER TRUNCATION!
    return (int)( scaledValue / scale );
}
```

Whenever `int(int(nNewWide / scale) * scale) != nNewWide` (at 1440p: whenever **`nNewWide % 3 != 0`**):
1. For 12 players with `technohud`'s `max_expand = 150, 12v12_gap = 1`: `nNewWide = (450 - 3 * 11) / 12 = 34 px` (`34 % 3 = 1`).
2. `GetProportionalNormalizedValueEx(34)` truncates `int(34 / 3.0) = 11`.
3. `ApplySettings()` scales `"wide" "11"` back to `11 * 3 = 33 px`.
4. `m_PlayerPanels[i]->GetWide()` becomes `33 != 34`! Every subsequent `PerformLayout()` pass sees `34 != 33` and re-runs `ApplySettings()` + `InvalidateLayout(false, true)` across every player panel and all their children—triggering a **`~1,376`-call `ApplySchemeSettings` cascade** (`5 ms` self, `7 ms` `InternalThinkTraverse`, **`14–15.7 ms` frametime hitches!**).

| Team Size `N` | Stock Valve HUD (`133 / 4 / 1`) `nNewWide` (`% 3`) | Stock `technohud` (`150 / 1 / 1`) `nNewWide` (`% 3`) | v11 Fix (`181 / 4 / 1`) `nNewWide` (`% 3`) | **v12 Constant-Width (`169 / 10 / 1`) `nNewWide` (`% 3`)** |
|---:|---|---|---|---|
| `1..6` (`max_size 19`) | `57 px` (`0` OK) | `57 px` (`0` OK) | `57 px` (`0` OK) | **`57 px` (`0` OK)** |
| `7` | `48 px` (`0` OK) | `61 px` (**`1` HITCH**) | `69 px` (`0` OK) | **`51 px` (`0` OK)** |
| `8` | `42 px` (`0` OK) | `53 px` (**`2` HITCH**) | `60 px` (`0` OK) | **`45 px` (`0` OK)** |
| `9` | `38 px` (**`2` HITCH**) | `47 px` (**`2` HITCH**) | `54 px` (`0` OK) | **`42 px` (`0` OK)** |
| `10` | `34 px` (**`1` HITCH**) | `42 px` (`0` OK) | `48 px` (`0` OK) | **`39 px` (`0` OK — CONSTANT)** |
| `11` | `32 px` (**`2` HITCH**) | `38 px` (**`2` HITCH**) | `45 px` (`0` OK) | **`39 px` (`0` OK — CONSTANT)** |
| `12` | `30 px` (`0` OK) | `34 px` (**`1` HITCH**) | `42 px` (`0` OK) | **`39 px` (`0` OK — CONSTANT)** |
| `13` | `27 px` (`0` OK) | `31 px` (**`1` HITCH**) | `39 px` (`0` OK) | **`36 px` (`0` OK)** |
| `14` | `25 px` (**`1` HITCH**) | `29 px` (**`2` HITCH**) | `36 px` (`0` OK) | **`33 px` (`0` OK)** |
| `15` | `23 px` (**`2` HITCH**) | `27 px` (`0` OK) | `33 px` (`0` OK) | `31 px` (`1`, >28p servers only) |

#### Isolated `--vprof` Proof on BOTH Stock Valve HUD and `technohud` (2560×1440)

| Demo (60 s live Casual window) | HUD Configuration | `ApplySchemeSettings` Calls | `InternalThinkTraverse` Peak | `_Host_RunFrame` Peak | Max Frametime | 0.1% Low |
|---|---|---:|---:|---:|---:|---:|
| **`pl_citadel`** (`10–11p` teams) | Stock Valve HUD (`133/4/1`) | `2,639` | `3.62 ms` | `7.47 ms` | `8.94 ms` | `198.8 FPS` |
| **`pl_citadel`** (`10–11p` teams) | **Stock Valve HUD + `181/4/1` ONLY** | **`1,616` (`-38.8%`)** | `3.68 ms` | **`5.94 ms`** | **`7.50 ms` (`-16.2%`)** | **`211.9 FPS` (`+13.1`)** |
| **`pl_citadel`** | Stock `technohud` (`150/1/1`) | `4,690` | `7.03 ms` | `11.92 ms` | `14.47 ms` | `163.9 FPS` |
| **`pl_citadel`** | **`technohud` + `181/4/1` ONLY** | **`1,615` (`-65.6%`)** | **`4.03 ms`** | **`6.22 ms`** | **`7.97 ms` (`-44.9%`)** | **`184.7 FPS` (`+20.9`)** |
| **`pl_patagonia`** (`12v12`) | Stock `technohud` (`150/1/1`) | `4,168` | `7.29 ms` | `13.47 ms` | `15.73 ms` | `173.6 FPS` |
| **`pl_patagonia`** (`12v12`) | **`technohud` + `181/4/1` ONLY** | **`1,378` (`-66.9%`)** | **`3.45 ms`** | **`6.01 ms`** | **`6.97 ms` (`-55.7%`)** | **`191.9 FPS` (`+18.3`)** |

*(Even the control case confirms the modular math: on `pl_patagonia`, teams stayed at 12v12 where Valve's stock `133/4/1` lands on `30 px` [`30 % 3 == 0`], so stock HUD `133` vs `181` were flat `6.55 vs 6.40 ms`—whereas `pl_citadel` hit 10–11p where Valve's stock `133` mismatches `34%3=1 / 32%3=2`, giving Valve's own stock HUD a **`+13.1 FPS` 0.1% low** and **`-16.2%` max frametime** win!)*

> **Note for `1920×1080` players (`scale = 1080 / 480 = 2.25 = 9/4`)**:
> At 1080p, `int(int(x / 2.25f) * 2.25) == x` holds **if and only if `x % 9 == 0`**! That means even Valve's default `max_size "19"` (`int(19 * 2.25) = 42` → `int(42 / 2.25) = 18` → `int(18 * 2.25) = 40 != 42`) hitches on 1v1–6v6 at 1080p (`max_size` needs to be a multiple of `4`, e.g., `16` or `20`), and both `181/4/1` and `169/10/1` are specifically tuned for **1440p**. At 1080p, test `(max_size, max_expand, 6v6_gap, 12v12_gap)` triples against `int(int(x / 2.25) * 2.25) == x`, or set `tf_use_match_hud 0` directly in `autoexec.cfg`.

### 7.2 Zero-Refract `pin_to_sibling` Sniper No-Scope & Looping HUD Animations

- **Sniper No-Scope**: `CHudScope::ApplySchemeSettings()` ([`game/client/tf/tf_hud_scope.cpp:360-363`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/tf/tf_hud_scope.cpp#L360-L363)) resets `HudScope` to fullscreen `(0, 0, W, H)`, and `CHudScope::Paint()` ([`tf_hud_scope.cpp:394-397`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/tf/tf_hud_scope.cpp#L394-L397)) immediately calls `UpdateRefractTexture()`. However, `Panel::PerformApplySchemeSettings()` ([`vgui2/vgui_controls/Panel.cpp:4150-4155`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/vgui2/vgui_controls/Panel.cpp#L4150-L4155)) calls `UpdateSiblingPin()` right *after* `ApplySchemeSettings()`. Pinning `HudScope` to an off-screen `EditablePanel` (`NoScopeAnchor` at `(9999, 9999)`) makes `VPanel::Solve()` ([`vgui2/src/VPanel.cpp:188-221`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/vgui2/src/VPanel.cpp#L188-L221)) shift `HudScope` off-screen so `Panel::PaintTraverse()` ([`vgui2/vgui_controls/Panel.cpp:1175-1180`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/vgui2/vgui_controls/Panel.cpp#L1175-L1180)) sets `repaint = false`—completely skipping `CHudScope::Paint()`, the black circle, 16:9 sidebars, **and** `UpdateRefractTexture()`, while keeping `HudScopeCharge` intact!
- **Looping HUD Animations (`!00_tf2fps_lean_technohud`)**: Inside `AnimationController::UpdateActiveAnimations()` ([`vgui2/vgui_controls/AnimationController.cpp:815-871, 1676-1693`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/vgui2/vgui_controls/AnimationController.cpp#L1676-L1693)), every custom animated panel property (`Alpha`, `Blur`, `TextColor`) **heap-allocates `new KeyValues(...)`, string-scans `PanelAnimationMap` via `SetInfo()`, and calls `deleteThis()` every single frame**. Stripping looping pulse events + 12 hidden/duplicate subpanels + the `181/4/1` fix gained **`+14.33 FPS` (`+2.6%`)** over stock `technohud` on `sbmrk24.dem` (`550.59 → 564.92 FPS`, 0.1% low `203.4 → 223.9`, max `13.46 → 9.94 ms`).

---

## 8. Package 6: Single-Bind DXT5 Quake Brightskins, Exact UV Rasterization & ÜberCharge Fresnel Fix

**Target**: `tf2fps_06_quake_brightskins` — `238` VMTs (`161` player VMTs across all 9 classes + `2` Uber `invulnfx` for Medic backpack & Spy mask + `75` zero-proxy neon projectiles, buildings & placed sappers) + `21` VTFs (`9 × 160 B` solid DXT5 incl. `#C4FF20` neutral projectiles, `2 × 136 B` solid DXT1 Uber, `10 × 512×256` conservative all-LOD `POINTSAMPLE | NOMIP | NOLOD` 2-tone DXT5), pre-prefixed under `materials/console/` for native `sv_pure 1` support.

**Measured Performance Impact**:
- On `sbmrk24.dem` (stacked on Package 2): `603.592 →` **`603.594 FPS`** (**`0.00%` overhead**).
- On live 2026 Casual `swift.dem` (Full Stack v11 without vs. with Package 6, 2-pass): `825.86 →` **`830.49 FPS`** (**`+4.63 FPS` FASTER** with Package 6 enabled! 1% low `516.8 → 520.1`, 0.1% low `401.3 → 408.8`), thanks to collapsing 223 large stock player/building/projectile textures into 20 tiny cached VTFs and zero-proxy building/projectile VMTs.

### 8.1 DXT5 Alpha Self-Illum vs. `$selfillummask` (`+3.84 FPS` saved)

In [`materialsystem/stdshaders/vertexlitgeneric_dx9_helper.cpp:271-285, 341-344, 928-938, 1068`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/materialsystem/stdshaders/vertexlitgeneric_dx9_helper.cpp#L928-L938) and [`vertexlit_and_unlit_generic_ps2x.fxc:439-444`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/materialsystem/stdshaders/vertexlit_and_unlit_generic_ps2x.fxc#L439-L444):
- When `$selfillum 1` is set *without* `$selfillummask`, Source skips loading a second custom VTF (`line 341`), binds the shared standard `TEXTURE_BLACK` dummy on `SHADER_SAMPLER11` (`line 936`, deduped in `CShaderAPIDx8::BindTexture` with zero per-material texture state churn), sets `c3.w = 0.0` (`line 1068`), and selects `baseColor.aaa` in the pixel shader (`lerp(baseColor.aaa, vSelfIllumMask, 0.0)`).
- Embedding uniform linear alpha **`204`** (`0.80` glow) / **`230`** (`0.90` on stickies/pipes) into a `160`-byte `4×4` DXT5 `$basetexture` (`TEXTUREFLAGS_EIGHTBITALPHA`) avoids unique `$selfillummask` binds and recovered **`+3.84 FPS`** (`842.64 → 846.48 FPS`) over Stack v8's 2-texture `$selfillummask`.

### 8.2 Conservative All-LOD `512×256` `POINTSAMPLE | NOMIP` UV Rasterization

For the 5 classes whose headgear/gas-mask shares material 0 with the body (Pyro, Soldier, Engineer, Scout, Sniper — all using 2:1 `2048×1024`/`1024×512` UV layouts), `build_bodypart_uv_mask()` parses `.vvd` LOD fixups (`48`-byte vertex stride, UV at `+40`), `.mdl` bodyparts, and `.dx90.vtx` triangle strips/lists across **every LOD (`0..6`) and every submodel** (matching in-game `r_rootlod 2; r_lod -1` decimated geometry, including Sniper's `darts` submodel and Engineer's LOD 3–6 thigh triangles), performs conservative triangle-box rasterization at `512×256`, enforces strict **body-always-wins** masking (1-px head dilation strictly outside an 8-neighbor body guard ring), and encodes DXT5 with `TEXTUREFLAGS_POINTSAMPLE | TEXTUREFLAGS_NOMIP | TEXTUREFLAGS_NOLOD` (`ctexture.cpp:2224-2238, 4288-4291, 4420`) plus body-guarded Valve-compliant mipmaps (`vtf.cpp:408, 1094`). Setting `POINTSAMPLE` (`SHADER_TEXFILTERMODE_NEAREST`) + `NOMIP` eliminates both bilinear cross-island bleed and distance mipmap smear (0/56,548 leaking body triangles across all 5 classes and all LODs 0–6).

### 8.3 Stack v11 Bug Fix: Making ÜberCharge Fresnel Fade-Flashing Actually Execute

Our `tf2_src` audit caught a subtle shader bug in Stack v8–v10's `_quake_uber_vmt`:
- In [`materialsystem/stdshaders/vertexlitgeneric_dx9_helper.cpp:670-750`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/materialsystem/stdshaders/vertexlitgeneric_dx9_helper.cpp#L670-L750), the `SELFILLUMFRESNEL` static combo (which reads pixel shader register `c11` set at `line 1096` from `$selfillumfresnelminmaxexp`) is **ONLY** compiled on the `if ( bHasBump || bHasDiffuseWarp )` branch (`vertexlit_and_unlit_generic_bump_ps*`)!
- Without `$bumpmap` or `$lightwarptexture`, `_quake_uber_vmt` took the `else` branch (`vertexlit_and_unlit_generic_ps2x.fxc`), which **completely ignores `c11`**, so fading ÜberCharges never flashed!
- **The Stack v11 fix**: Adding `"$lightwarptexture" "console/models/player/tf2fps_quake/{red,blue}_uber"` sets `bHasDiffuseWarp = true` (`lines 336, 385`—works even under `mat_bumpmap 0; mat_phong 0`!), routes into `vertexlit_and_unlit_generic_bump_ps*` with `SELFILLUMFRESNEL = 1` (`lines 694, 738`), binds `TEXTURE_NORMALMAP_FLAT` on `s3` (`line 1053`), and **skips binding/sampling `s9`** because `LIGHTWARPTEXTURE` checks `bHasDiffuseWarp && !bHasSelfIllumFresnel` (`lines 692, 1099`)! Zero extra VTFs, 100% `sv_pure 1` native, and fading ÜberCharges genuinely flash.

---

## 9. Audited Console Variables (`autoexec_fps_overrides.cfg`) — Strictly Beyond `mastercomfig low`

Stack v10's `autoexec_fps_overrides.cfg` had 88 ConVars—**64** of which were already identical to vanilla `mastercomfig 9.100.1 low`, plus 4 dead ConVars, 3 inverted ConVars, 1 Xbox-360-only ConVar, and `sv_cheats`-clamped `r_lod 6`.

Stack v11 trims `autoexec_fps_overrides.cfg` down to **only verified, non-redundant deltas beyond vanilla `mastercomfig 9.100.1 low`** (combined solo gain on `sbmrk24.dem`: **`+35.64 FPS` / `+6.5%`**, `545.28 → 580.93 FPS`, 1% low `+6.2%`, 0.1% low `+4.3%`):

| ConVar | `mc low` Value | Pack v11 Value | Isolated Measured Impact (`tf2bench`) | Exact `tf2_src` Citation & Mechanism |
|---|---|---|---|---|
| `r_shadows` | `1` (`shadows=low`) | **`0`** | **`+18.87 FPS` (`+3.5%`)** on `sbmrk24` (`545.3 → 564.2`, 1% low `+3.8%`) | Early-outs `ComputeShadowTextures()` ([`clientshadowmgr.cpp:4005`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/clientshadowmgr.cpp#L4005)) and `CShadowMgr::RenderShadows()` ([`shadowmgr.cpp:1316, 1866`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/engine/shadowmgr.cpp#L1866)). VPROF confirmed `CShadowMgr::RenderShadows` dropped `0.0311 → 0.0002 ms/f` (halving `DrawWorld`: `0.0644 → 0.0323 ms/f`), while `0.0305 ms/f` remained in `CClientShadowMgr::PreRender` ([`clientshadowmgr.cpp:2871, 3080`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/clientshadowmgr.cpp#L2871)) until Package 1+2's `DO_NOT_CAST_SHADOWS` trimmed it to `0.0249 ms/f`. |
| `anim_3wayblend` | `0` | **`1`** | **`+8.92 FPS` (`+1.6%`)** on `sbmrk24` (`545.3 → 554.2`, 1% low `+2.0%`) | Undoes `mastercomfig low`'s slower `0`! In [`public/bone_setup.cpp:2073-2114`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/public/bone_setup.cpp#L2073-L2114), `0` runs 4 `CalcAnimation` + 3 `BlendBones` (bilinear), whereas `1` runs 3 `CalcAnimation` + 2 `BlendBones` (or 2+1 on the diagonal). *Nuance*: `FCVAR_REPLICATED` (`line 1845`) blocks client edits while connected to a server (`engine/cvar.cpp:547-563`), so online servers already run Valve's default `1`, while `mastercomfig`'s `0` hurts local demos/practice unless reverted. |
| `r_occlusion` | `1` *(default)* | **`0`** | **`+6.77 FPS` (`+1.2%`)** on `sbmrk24` (`545.3 → 552.1`) | `COcclusionSystem::IsOccluded()` ([`engine/OcclusionSystem.cpp:2700-2701`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/engine/OcclusionSystem.cpp#L2700-L2701)) returns `false` immediately, dropping `COcclusionSystem::IsOccluded` from `0.0283 → 0.0000 ms/f` in VPROF. |
| `r_WaterDrawRefraction` + `tf_water_resolution` | `1` / `128` (`water=low`) | **`0` / `32`** | **`+9.40 FPS` (`+1.8%`)** on `suijin.dem` (`528.6 → 538.0`, 1% low `+5.3`) | With `r_WaterDrawReflection 0` (already in `mc low`), setting `r_WaterDrawRefraction 0` completes `info.m_bCheapWater = true` in `DetermineWaterRenderInfo()` ([`game/client/viewrender.cpp:2494-2524`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/viewrender.cpp#L2494-L2524)), skipping `m_RefractionView` (`viewrender.cpp:5782-5791`). Equivalent to `water=very_low` in `modules.cfg`. (`tf_water_resolution` is a post-2020 live TF2 ConVar.) |
| `r_staticprop_lod` | `-1` | **`4`** | **`+5.55 FPS` (`+1.0%`)** on `sbmrk24` (`545.3 → 550.8`) | Unlike `r_lod`, `r_staticprop_lod` ([`engine/l_studio.cpp:2803, 2818-2822`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/engine/l_studio.cpp#L2803-L2822)) has **no `CheckVarRange` clamp** and overrides static-prop LOD cleanly (clamped internally to `m_NumLODs - 1`). |
| `r_decals` / `mp_decals` / `r_drawmodeldecals` | `1` / `1` / `0` *(or `1` if `decals_models>off`)* | **`0` / `0` / `0`** | **`+4.09 FPS` (`+0.7%`)** on `sbmrk24` (0.1% low `+3.2`) | `mc low`'s `1` still passes `if (r_decals.GetInt())` ([`engine/servermsghandler.cpp:742`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/engine/servermsghandler.cpp#L742)), running `DecalShoot` → `R_DecalAlloc` slot-0 eviction + BSP/displacement polygon clipping on every shot; `r_drawmodeldecals 0` guards `C_BaseEntity::AddStudioDecal()` ([`game/client/c_baseentity.cpp:3608`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/c_baseentity.cpp#L3608)) against `modules.cfg` `decals_models>off` overrides (skipping software studio-mesh decal clipping). Comment out if you want sprays/bullet holes. |
| `cl_new_impact_effects` | `0` *(default)* | **`1`** | Eliminates legacy C++ bullet-impact traces & dust particles | Default `0` bypasses `impact_fx.pcf` and runs legacy C++ `FX_DebrisFlecks`/`FX_DustImpact`/`FX_MetalSpark` ([`game/client/fx_impact.cpp:211,310-350`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/fx_impact.cpp#L211)), whose `fx_drawimpactdebris`/`fx_drawimpactdust`/`fx_drawmetalspark` ConVars are `FCVAR_DEVELOPMENTONLY` ([`c_impact_effects.cpp:50-51`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/c_impact_effects.cpp#L50-L51), [`fx_sparks.cpp:41`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/fx_sparks.cpp#L41)) and ignored in release TF2. Setting `1` routes impacts onto Package 3's already-nulled `impact_fx.pcf` (`em=0`, `ReadsControlPoint(4)==false`), skipping per-pellet `GetColorForSurface()` BSP ray traces and 7–12 legacy particle allocations per shot. |
| `r_worldlightmin` | `0.0004` | **`999999`** | `+1.07 FPS` *(within noise on `pl_barnblitz`)* | Short-circuits `VectorNormalize` and `TraceRay` inside `LightIntensityAndDirectionAtPointOld()`/`New()` ([`engine/lightcache.cpp:875, 976`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/engine/lightcache.cpp#L875), called from `AddStaticLighting()` at `line 1822`) *before* `r_worldlights 0` is even checked (`line 1407`). Also used by `mastercomfig destitute`. |
| `r_drawbatchdecals` + `r_flashlightculldepth` | `0` / `0` *(inverted in `mc low`!)* | **`1` / `1`** | Reverts two inverted `mc low` cvars | Restores decal batching (`R_DrawDecalsAll` vs slower `R_DrawDecalsAllImmediate`, [`engine/r_decal.cpp:2862-2883`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/engine/r_decal.cpp#L2862-L2883)) and flashlight occluder backface culling ([`engine/shadowmgr.cpp:1715-1732`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/engine/shadowmgr.cpp#L1715-L1732)). |
| `cl_notifications_show_ingame`, `tf_contract_*`, `hud_achievement_count*` | `1` / `1,2` / `8,3` | **`0`** | `+1.63 FPS` *(clarity / zero overhead)* | Disables popup notifications, contract trackers, and achievement HUD—explicitly including **`hud_achievement_count_engineer 0`**, which fixes the Engineer bypass at [`game/client/tf/tf_hud_achievement_tracker.cpp:15, 65-68`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/tf/tf_hud_achievement_tracker.cpp#L15). |
| `r_lod` *(commented choice)* | `-1` *(with `r_rootlod 2`)* | **`-1` (default)** vs `2` | **`-1` wins 0.1% low (`+8.9 FPS`)**; `2` wins avg (`+2.5 FPS`) | Live TF2 clamps `r_lod` to `[-1, 2]` on `sv_cheats 0` ([`engine/l_studio.cpp:4772-4775`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/engine/l_studio.cpp#L4772-L4775)). With `r_rootlod 2`, `r_lod -1` ([`l_studio.cpp:2308-2353`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/engine/l_studio.cpp#L2308-L2353)) lets distant mercs drop to LOD 3–6 (`354.1` vs `345.1` 0.1% low on Full Stack v11!), whereas `r_lod 2` pins every model at LOD 2 forever to save `ComputePixelWidthOfSphere()`. |

### 9.1 Audited `mastercomfig` Modules (`modules_fps_overrides.cfg`) & Launch Options (`launch_options.txt`)

Instead of fighting `mastercomfig`'s per-class/map-load `run_game_overrides` hooks from `autoexec.cfg`, Stack v12 splits configuration cleanly between **`modules_fps_overrides.cfg`** (`tf/cfg/overrides/modules.cfg`), **`autoexec_fps_overrides.cfg`** (`tf/cfg/overrides/autoexec.cfg` — strictly ConVars that `mastercomfig` modules don't expose or invert, plus `cl_notifications_max_num_visible 0` and `cl_spec_carrieditems 0` [`tf_spectatorgui.cpp:934`]), and **`launch_options.txt`**:

- **Module upgrades beyond `preset=low`**: `shadows=off`, `water=very_low` (locks `cheap_water_override` to `cheap_water_full`), `lighting=very_low` (`r_worldlightmin 999999`), `effects=very_low` (`cl_particle_batch_mode 2`, `particle_property.cpp:125`), `sheens_speed=off` (`tf_sheen_framerate 0`, `c_tf_player.cpp:2861`), `fpscap=unlimited` (lifts `preset=low`'s default `fpscap=400` cap at `comfig.cfg:451`), `hud_achievement=off`, `hud_contracts=hide`, `hud_server_text=off`, `logo=off`, plus preset-independent low safety locks (`props=low` locking `detail_props_override`, etc.).
- **Why `texture_filter=blocky` and `texture_quality=low` were cut**: In `comfig.cfg:392-393`, `texture_filter=blocky` aliases `lightmaps_override` to `toggle mat_filterlightmaps` (flipping `mat_filterlightmaps` `0 → 1 → 0` on every `run_game_overrides` class spawn), and in paired `tf2bench compare` tests `texture_filter=blocky` + `texture_quality=low` regressed `1% low` by **`-4.03%`** / `p99 ms` by **`+6.47%`** in both pairs (removing them flipped every metric positive: avg `+1.00%`, 1% low `+1.09%`, 0.1% low `+3.13%`, p99 `-1.05%`, max `-3.87%`). With Pack 4 & Pack 6 already shrinking world/prop/player VTFs to `4×4`/`NOMIP`, `texture_quality=low` (`mat_picmip 2`) saved `<3 MB` VRAM while blurring signs/viewmodels.
- **Why `tf_time_loading_item_panels 0` (from `destitute`) was cut**: `item_model_panel.cpp:3489,3534` guards icon/description loading with `sm_flLoadingTimeThisFrame < tf_time_loading_item_panels.GetFloat()`, so `0` stalls backpack/loadout icon loading completely.
- **Verified Steam Launch Options (`launch_options.txt`)**: Every shipped flag (`-vulkan`, `-novid`, `-nojoy`, `-nosteamcontroller`, `-nohltv`, `-nostartupsound`, `-precachefontchars`, `-softparticlesdefaultoff`, `-particles 1`, `+exec w/config.cfg`) was verified present in live 64-bit TF2 binaries (`build 27330496`) and `source-sdk-2013` C++. In paired `tf2bench` A/B tests vs `-vulkan -novid`, the full set cut `Window / video / SetMode` identically by **`-110 ms`** (`0.553 → 0.443 s`), startup by **`-116 ms`**, cold load by **`-69 ms`**, warm reload by **`-47 ms`**, and lifted avg FPS by **`+1.18%`** (`1% low +0.67%`, `p99 -0.54%`). Common myth flags (`-noquicktime`, `-noipx`, `-nocdaudio`, `-high`, `-heapsize`, `-primarysound`, `-snoforceformat`, `-noff`, `-noaafonts`, `-small_dh`, `-novsync`) were confirmed absent from all 64-bit Linux TF2 binaries and excluded.

---

## 10. ConVars & Tweaks We Audited and Cut (Zero Config-Dump Policy)

Every item below was either shipped in earlier versions of this pack or circulates widely in TF2 FPS configs—and was **cut** after auditing `tf2_src` and running isolated `tf2bench` tests:

1. **4 Completely Dead `r_flashlight*` ConVars (Zero Reads in `tf2_src`)**:
   - `r_flashlightnodraw 1` ([`engine/shadowmgr.cpp:116`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/engine/shadowmgr.cpp#L116)), `r_flashlightupdatedepth 0` (`line 118`), `r_flashlightrenderworld 0` (`line 120`), `r_flashlightrendermodels 0` (`line 121`, [`engine/gl_rsurf.cpp:1852`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/engine/gl_rsurf.cpp#L1852)): literally defined and **never read anywhere in the entire TF2 codebase**. Cut completely.
2. **3 Inverted / Strictly Slower ConVars**:
   - **`r_drawbatchdecals 0`**: Does **not** disable decals! In [`engine/r_decal.cpp:2862-2883`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/engine/r_decal.cpp#L2862-L2883), `0` disables batching and falls back to slower immediate-mode `R_DrawDecalsAllImmediate`. Measured with decals active (`r_decals 2048; mp_decals 200`): `r_drawbatchdecals 0` ran **`543.89 FPS`** vs **`545.60 FPS`** for `1` (`-1.71 FPS` regression). Reverted to `1`.
   - **`r_flashlightculldepth 0`**: In [`engine/shadowmgr.cpp:1715-1732`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/engine/shadowmgr.cpp#L1715-L1732), `0` **disables backface culling** of flashlight shadow occluders, adding *more* surfaces to `m_OccluderBuckets`. Reverted to `1`.
   - **`rope_averagelight 0`**: In [`game/client/c_rope.cpp:2046-2064`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/c_rope.cpp#L2046-L2064), `if (!rope_averagelight.GetInt())` executes an **extra** 6-face `Length()` + `VectorNormalize()` loop per rope node (even at rope init `line 1902` when ropes aren't drawn!). Removed (default is `1`).
3. **Xbox 360-Only Dead Code on PC**:
   - **`r_fastzrejectdisp 0`** ([`engine/gl_rsurf.cpp:127, 2013-2040`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/engine/gl_rsurf.cpp#L2013-L2040)): wrapped strictly in `#ifdef _X360` and already defaults to `"0"`. Cut.
4. **Live `sv_cheats 0`-Clamped `r_lod 6`**:
   - Live 2026 TF2 (`build 27330496`) enforces `CheckVarRange_r_lod()` ([`engine/l_studio.cpp:4772-4775`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/engine/l_studio.cpp#L4772-L4775) ← `CheckSpecialCheatVars()`, [`engine/host.cpp:2755, 2766`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/engine/host.cpp#L2755)) every frame, printing `sv_cheats=0 prevented changing r_lod outside of the range [-1,2] (was 6)` and clamping it straight back to `2`! Cut from default config; kept `r_lod -1` (`+8.9 FPS` higher 0.1% low on Full Stack v11).
5. **64 Redundant ConVars Already Identical to Vanilla `mastercomfig 9.100.1 low` + Non-Persistent/Shadowed ConVars**:
   - Removed 64 duplicate cvars (`r_flex`, `r_eyes`, `mat_bumpmap`, `mat_phong`, `r_worldlights`, `rope_*`, `dsp_*`, `tf_clientsideeye_lookats`, etc.) that `mastercomfig low` already sets identically, plus shadowed/non-persistent commands:
     - `cl_detaildist 0` / `cl_detailfade 0`: unreachable when `r_DrawDetailProps 0` ([`detailobjectsystem.cpp:2246, 2761`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/detailobjectsystem.cpp#L2761)).
     - `r_cheapwaterstart 0` / `r_cheapwaterend 0.1`: `CON_COMMAND`s ([`viewrender.cpp:193, 208`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/viewrender.cpp#L193)), already reset to `0.0 / 0.1` in `LevelInit()` (`lines 932-933`), overwritten on connect by `C_WaterLODControl` ([`C_WaterLODControl.cpp:47-51`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/C_WaterLODControl.cpp#L47-L51)), and bypassed when `r_WaterDrawReflection 0; r_WaterDrawRefraction 0`.
     - `r_waterforcereflectentities 0`, `r_propsmaxdist 0`, `r_shadowmaxrendered 0`, `dsp_automatic 0`: default `0` or unreachable under their parent switches.
   - *(Note on `dsp_room` & `dsp_spatial`: both are already `0` in `mastercomfig low`, though any map `env_soundscape` with `"dsp" "1"` calls `CEngineSoundClient::SetRoomType()` at [`engine/EngineSoundClient.cpp:375-379`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/engine/EngineSoundClient.cpp#L375-L379) and flips `dsp_room` back to `1` mid-match unless soundscapes are stripped; if not using `mastercomfig low`, set `dsp_spatial 0` too so `SND_SetSpatialDelays()` at [`engine/audio/private/snd_dma.cpp:2469-2472`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/engine/audio/private/snd_dma.cpp#L2469-L2472) stops firing per-frame wall traces.)*
6. **Other Debunked Source Myths**:
   - **`r_threaded_client_shadow_manager 1`**: Literally commented out by Valve in [`game/client/clientshadowmgr.cpp:4008`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/clientshadowmgr.cpp#L4008): `m_bThreaded = false;//( r_threaded_client_shadow_manager.GetBool() ... );`.
   - **Lowering resolution / `mat_viewportscale` on modern GPUs**: Dropping to `mat_viewportscale 0.25` (1/16th pixels!) gained only `+0.6%` (`exp-01`).
   - **Adding `-threads 6` or disabling `mat_queue_mode 2`**: `-threads 6` regressed FPS by `-1.7%` (`exp-02`), and `mat_queue_mode 0` lost `-171.7 FPS` vs `mat_queue_mode 2` (`exp-41`).

---

## 11. Complete Isolated Ablation Tables & VPROF CPU Budget Breakdown

**Test Rig & Strict Isolation Protocol**:
- **Hardware / OS**: Gentoo Linux (`x86_64`), Ryzen 7 7800X3D, RX 9070 XT, native `2560×1440`, `mat_forcehardwaresync 1`, real PipeWire RT audio (`snd_mixahead 0.025`).
- **Control Baseline**: Pristine official `mastercomfig-base.vpk` (`9.100.1`), `preset=low`, `fpscap=unlimited`, **zero** custom `modules.cfg` overrides, **zero** addons (no `no-soundscapes`), **stock Valve HUD**, pristine stock Valve `.pcf` particles mounted via `-insert_search_path`. Baseline 2-pass repeatability on `sbmrk24.dem`: **`545.28` vs `545.29 FPS`** (`0.002%` spread; launch-to-launch noise floor across 3 baseline-equivalent launches: `±0.5%`).

### 11.1 Isolated Asset & Package Ablations on `sbmrk24.dem` (`pl_barnblitz`, 24p)

Every row below tests **only that single package or sub-feature** on top of vanilla `mastercomfig 9.100.1 low`:

| Isolated Layer Tested | Passes | Avg FPS | vs Base | 1% Low | 0.1% Low | p99 ms | Max ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| **Vanilla `mastercomfig 9.100.1 low` (Stock HUD)** | 2 | **`545.28`** | — | `270.8` | `215.2` | `3.365` | `9.414` |
| **Package 3: Clean-Comp DMX-GC'd Particles** *(full)* | 2 | **`620.93`** | **`+75.65 (+13.9%)`** | **`312.2`** | **`253.6`** | **`2.933`** | `9.161` |
| ↳ *3a. Clutter PCFs only (`91` PCFs)* | 1 | `582.07` | `+36.79 (+6.7%)` | `292.0` | `227.9` | `3.102` | `9.701` |
| ↳ *3b. Clean-Comp Combat PCFs only (`43` PCFs)* | 1 | `579.58` | `+34.30 (+6.3%)` | `291.8` | `238.7` | `3.151` | `9.179` |
| **Package 2: Player/Weapon MDLs + VMTs** *(full)* | 2 | **`603.59`** | **`+58.31 (+10.7%)`** | **`307.3`** | **`236.8`** | **`2.946`** | `9.000` |
| ↳ *2c. `STUDIO_SNAP` + 0 fade/IK rules (`11,023` seqs)* | 1 | `571.42` | `+26.14 (+4.8%)` | `285.6` | `223.3` | `3.175` | `9.132` |
| ↳ *2f. Stripped Model/Player VMTs (`1,413` VMTs)* | 1 | `564.42` | `+19.14 (+3.5%)` | `283.0` | `222.5` | `3.210` | `9.099` |
| ↳ *2b. Zero Player IK Chains (`184` cleared)* | 1 | `563.51` | `+18.22 (+3.3%)` | `282.9` | `224.6` | `3.223` | `9.235` |
| ↳ *2a. Zero Flexes + Jiggle/Proc Bones* | 1 | `554.33` | `+9.05 (+1.7%)` | `274.7` | `217.4` | `3.309` | `9.916` |
| ↳ *2d. Dead Bone Bitmask Trim (`95` bones)* | 1 | `552.35` | `+7.06 (+1.3%)` | `272.1` | `214.0` | `3.351` | `9.479` |
| ↳ *2e. `DO_NOT_CAST_SHADOWS` solo (`r_shadows 1`)* | 1 | `544.56` | `-0.72 (-0.1%)` | `269.5` | `215.6` | `3.375` | `9.433` |
| ↳ *2g. `$no_draw 1` Effects/Overlays (`57` VMTs)* | 1 | `545.13` | `-0.15 (-0.0%)` | `270.6` | `213.9` | `3.371` | `9.512` |
| **Package 1: Ultra 0-BP Null Cosmetics/Gibs** | 2 | **`600.19`** | **`+54.90 (+10.1%)`** | **`310.3`** | **`240.7`** | **`2.942`** | `9.449` |
| **Package 4: Quake Flat World/Props/Skybox** *(full)* | 2 | **`548.07`** | `+2.79 (+0.5%)` | `270.6` | `211.9` | `3.348` | `9.265` |
| ↳ *4a. Stripped World/Prop VMTs only* | 1 | `546.35` | `+1.07 (+0.2%)` | `270.3` | `213.8` | `3.355` | `9.577` |
| ↳ *4b. `4×4` DXT1 Flat VTFs only* | 1 | `548.57` | `+3.28 (+0.6%)` | `273.9` | `217.6` | `3.314` | `10.026` |
| **Package 5b (`technohud` control → Lean `technohud`)** | 1 | `550.59 →` **`564.92`** | **`+14.33 (+2.6%)`** | `272.3 →` **`279.1`** | `203.4 →` **`223.9`** | `3.309 → 3.264` | **`13.46 → 9.94`** |
| **Package 6: Quake Brightskins (on top of Pack 2)** | 2 | `603.59 →` **`603.59`** | **`+0.00 (0.0%)`** | `304.7` | `235.3` | `2.955` | `9.138` |
| **Clean Audited ConVars Alone (`autoexec_fps_overrides`)** | 2 | **`580.93`** | **`+35.64 (+6.5%)`** | **`287.5`** | **`224.3`** | **`3.152`** | `9.152` |
| **Combined Full Stack v11 (`r_lod -1`, Stock HUD `181`)** | 2 | **`829.33`** | **`+284.05 (+52.1%)`** | **`457.0`** | **`354.1`** | **`1.975`** | **`8.771`** |
| **Combined Full Stack v11 (`r_lod 2`, Stock HUD `181`)** | 2 | **`831.84`** | **`+286.56 (+52.6%)`** | `454.8` | `345.1` | `1.972` | `8.889` |

*(Note: The remaining `8.77 ms` max spike on `sbmrk24.dem` with `match_hud=on` is a single legitimate player-join TeamStatus resize (`ghost of lockout connected` → `ApplySchemeSettings` `4.20 ms` once); setting `match_hud=off` eliminates that spike down to `~3.7 ms`.)*

### 11.2 Isolated Fresh-Launch ConVar Ablations Beyond `mastercomfig 9.100.1 low` (`sbmrk24.dem`)

| Isolated ConVar Test | Passes | Avg FPS | vs Base (`545.28`) | 1% Low | 0.1% Low | p99 ms |
|---|---:|---:|---:|---:|---:|---:|
| `r_shadows 0` *(vs `mc low`'s `1`)* | 2 | **`564.15`** | **`+18.87 (+3.5%)`** | **`281.2`** | **`220.6`** | **`3.220`** |
| `anim_3wayblend 1` *(vs `mc low`'s `0`)* | 2 | **`554.20`** | **`+8.92 (+1.6%)`** | **`276.2`** | `216.6` | **`3.285`** |
| `r_occlusion 0` *(vs default `1`)* | 2 | **`552.06`** | **`+6.77 (+1.2%)`** | `272.2` | `214.5` | `3.341` |
| `r_staticprop_lod 4` *(vs `-1`)* | 1 | `550.84` | `+5.55 (+1.0%)` | `271.9` | `213.2` | `3.356` |
| `r_lod 2` *(vs `-1` on vanilla)* | 1 | `550.59` | `+5.30 (+1.0%)` | `274.1` | `216.5` | `3.308` |
| `r_decals 0; mp_decals 0` *(vs `1`)* | 1 | `549.37` | `+4.09 (+0.7%)` | `273.4` | `218.4` | `3.332` |
| `cl_notifications_* / tf_contract_* / hud_achievement_* 0` | 1 | `546.92` | `+1.63 (+0.3%)` | `270.5` | `213.9` | `3.368` |
| `r_worldlightmin 999999` *(vs `0.0004`)* | 1 | `546.35` | `+1.07 (+0.2%)` | `273.3` | `216.1` | `3.340` |
| **Combined Clean ConVars Alone** | 2 | **`580.93`** | **`+35.64 (+6.5%)`** | **`287.5`** | **`224.3`** | **`3.152`** |
| *Myth test*: `r_decals 2048; r_drawbatchdecals 1` vs `0` | 1 | `545.60 → 543.89` | **`-1.71 (-0.3%)`** | `270.9 → 272.7` | `214.0 → 215.3` | `3.37 → 3.36` |

### 11.3 VPROF Main-Thread CPU Budget Breakdown (`ms/frame` on `sbmrk24.dem`)

| Engine Scope (`ms` / real frame) | Vanilla `mc low` | Pack 1 | Pack 2 | Pack 3 | Pack 4 | `r_shadows 0` | **Full Stack v11** | Total Cut |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **Total `CEngine::Frame`** | **`1.6434`** | `1.4961` | `1.4917` | `1.4355` | `1.6299` | `1.5873` | **`1.0971`** | **`-33.2%`** |
| `CViewRender::RenderView` (inc) | `0.9134` | `0.8057` | `0.8247` | `0.8803` | `0.9064` | `0.8610` | **`0.6057`** | **`-33.7%`** |
| `C_BaseAnimating::SetupBones` (inc) | `0.3794` | `0.3294` | `0.2732` | `0.3022` | `0.3785` | — | **`0.1599`** | **`-57.9%`** |
| ↳ `StandardBlendingRules` (inc) | `0.2295` | `0.1925` | `0.1689` | `0.2018` | `0.2292` | — | **`0.1054`** | **`-54.1%`** |
| ↳ `MaintainSequenceTransitions` (inc) | `0.0356` | `0.0311` | **`0.0011`** | `0.0310` | `0.0359` | — | **`0.0007`** | **`-98.0%`** |
| ↳ `BuildTransformations` (inc) | `0.1218` | `0.1136` | `0.0889` | `0.0767` | `0.1217` | — | **`0.0462`** | **`-62.1%`** |
| `C_BaseAnimating::DrawModel` (inc) | `0.2647` | `0.2000` | `0.1873` | `0.3059` | `0.2638` | — | **`0.1491`** | **`-43.7%`** |
| `ParticleMgr()->Simulate` (inc) | `0.2244` | `0.2182` | `0.1823` | **`0.0689`** | `0.2236` | — | **`0.0466`** | **`-79.2%`** |
| ↳ `CParticleCollection::Simulate` | `0.0879` | `0.0880` | `0.0808` | **`0.0057`** | `0.0881` | — | **`0.0052`** | **`-94.1%`** |
| `CNewParticleEffect::DrawModel` | `0.0713` | `0.0709` | `0.0723` | **`0.0067`** | `0.0710` | — | **`0.0070`** | **`-90.2%`** |
| `GenerateSortedIndexList` | `0.0247` | `0.0245` | `0.0248` | **`0.0005`** | `0.0245` | — | **`0.0005`** | **`-98.0%`** |
| `DrawWorld` (inc) | `0.0644` | `0.0595` | `0.0636` | `0.0606` | `0.0625` | **`0.0323`** | **`0.0321`** | **`-50.2%`** |
| `CShadowMgr::RenderShadows` | `0.0311` | — | — | — | — | **`0.0002`** | **`0.0000`** | **`-100%`** |
| `CClientShadowMgr::PreRender` | `0.0505` | `0.0414` | `0.0485` | `0.0473` | `0.0484` | `0.0305` | **`0.0249`** | **`-50.7%`** |
| `COcclusionSystem::IsOccluded` | `0.0283` | `0.0285` | `0.0286` | `0.0272` | `0.0281` | — | **`0.0000`** | **`-100%`** |

### 11.4 Live 2026 EU Casual Map Validation (Vanilla `mastercomfig 9.100.1 low` vs. Stack v11)

| Live 2026 Casual Demo | Configuration | Avg FPS | Gain | 1% Low | 0.1% Low | p99 ms | Max ms |
|---|---|---:|---:|---:|---:|---:|---:|
| **`swift.dem`** (`pl_swiftwater_final1`, 114 s, 2-pass) | Vanilla `mc low` | `535.91` | — | `320.2` | `260.6` | `2.929` | `9.241` |
| **`swift.dem`** (2-pass) | Stack v11 (no Pack 6) | `825.86` | `+289.95 (+54.1%)` | `516.8` | `401.3` | `1.792` | `8.624` |
| **`swift.dem`** (2-pass) | **Stack v11 (+ Pack 6)** | **`830.49`** | **`+294.58 (+55.0%)`** | **`520.1`** | **`408.8`** | **`1.780`** | **`8.492`** |
| **`suijin.dem`** (`koth_suijin`, 113 s, heavy water) | Vanilla `mc low` (`water=low`) | `528.57` | — | `294.3` | `215.9` | `3.088` | `10.305` |
| **`suijin.dem`** | ↳ `r_WaterDrawRefraction 0` solo | `537.97` | `+9.40 (+1.8%)` | `299.5` | `220.9` | `3.041` | `10.313` |
| **`suijin.dem`** | ↳ Pack 2 `$forcecheap 1` water solo | `541.03` | `+12.46 (+2.4%)` | `303.3` | `222.7` | `3.008` | `10.410` |
| **`suijin.dem`** (2-pass) | **Stack v11** | **`819.35`** | **`+290.78 (+55.0%)`** | **`490.5`** | **`366.2`** | **`1.857`** | **`5.561`** |
| **`pl_embargo`** (`19602–23562`, 60 s boss) | Vanilla `mc low` | `500.25` | — | `260.3` | `193.1` | `3.167` | `5.913` |
| **`pl_embargo`** | **Stack v11** | **`731.51`** | **`+231.26 (+46.2%)`** | **`387.8`** | **`255.2`** | **`2.043`** | **`4.331`** |
| **`pl_patagonia`** (`1848–5808`, 60 s boss) | **Stack v11** *(un-instrumented)* | **`816.99`** | — | **`477.6`** | **`284.2`** | **`1.807`** | **`5.829`** |
| **`pl_citadel`** (`74712–78672`, 60 s boss) | **Stack v11** *(un-instrumented)* | **`813.38`** | — | **`438.8`** | **`313.3`** | **`2.089`** | **`5.865`** |

*(Note on `pl_thundermountain` 100-player `sbmrk.dem`: earlier Stack v6 testing also verified `467.76 FPS` avg / `253.3` 1% low / `197.8` 0.1% low — above 360 Hz average in a 100-player server — and caught `mastercomfig`'s `detail_props_override` re-enabling `181M` grass `CDetailObjectSystem::EnumerateLeaf` calls [`detailobjectsystem.cpp:2710`], costing `0.545 ms/f` when `props > low`.)*

---

## 12. Bonus: How Far Can `sv_cheats 0` Go? The `2,198 FPS` Theoretical Ceiling

> **Research-only note**: None of the extreme unplayable tricks below are shipped in `tf2-daily-fps-pack`. We ran a separate `sv_cheats 0` "world-record ceiling" study alongside the daily-driver work specifically to map Source's absolute main-thread floor—and several of its safe discoveries (`STUDIO_SNAP`, clearing `STUDIO_LOOPING`, `r_worldlightmin`, `r_fastzreject 0`, `$no_draw 1`) were backported directly into the playable daily-driver pack.

Using an unmodified TF2 binary with `sv_cheats 0` and real-time MangoHud frame capture on the same 7800X3D + RX 9070 XT:

| Ceiling Tier (`sv_cheats 0`) | Resolution | Benchmark | Avg FPS | 1% Low | 0.1% Low | p99 ms |
|---|---|---|---:|---:|---:|---:|
| **Vanilla `mastercomfig 9.100.1 low`** | `2560×1440` | `sbmrk24.dem` (24p) | `545.28` | `270.8` | `215.2` | `3.365` |
| **Playable Daily-Driver Stack v11** | `2560×1440` | `sbmrk24.dem` (24p) | **`829.33–831.84`** (`1.52×`) | `457.0` | `354.1` | `1.975` |
| **WR Tier 1 (Native Fullscreen 1440p)** | `2560×1440` | `sbmrk24.dem` (24p) | **`1,548.52`** (`2.84×`) | `876.4` | `685.6` | `1.02` |
| **WR Tier 2 (Standard 4:3 `640×480`)** | `640×480` | `sbmrk24.dem` (24p) | **`1,605.49`** (`2.94×`) | `891.4` | `691.9` | `0.99` |
| **WR Tier 3 (v11c 2-Pass Peak)** | `1×1440` | `sbmrk24.dem` (24p) | **`2,194.83`** *(peak `2,198.31`, `4.03×`)* | **`1,196.8`** | **`862.0`** | **`0.72`** |
| **WR Tier 3 (v11c 100-Player Peak)** | `1×1440` | `sbmrk.dem` (100p) | **`1,160.13`** | **`520.7`** | **`376.1`** | **`1.60`** |

Five extra Source Engine mechanics uncovered at the ceiling:
1. **Spatial-Partition & Interpolation-Array Elimination** ([`c_baseanimating.cpp:1165, 1261-1284`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/c_baseanimating.cpp#L1165)): `OnNewModel()` sets `EFL_USE_PARTITION_WHEN_NOT_SOLID` whenever `hdr->GetNumAttachments() != 0`; zeroing `numlocalattachments`, `numlocalposeparameters`, `numbonecontrollers`, and `keyvaluesize` across all `14,682` MDLs cut 100p `Client Thinks` by `-34%` and added `+113.8 FPS` on 24p.
2. **In-Place 0-BP + `STUDIO_ACTIVITY` Model Collapse** ([`public/studio.h:2984`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/public/studio.h#L2984), [`public/studio.cpp:1650`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/public/studio.cpp#L1650)): dropped `SetupBones` from `0.203 → 0.000 ms/f` (`-100%`).
3. **Zero-Persistence Particle Extinction**: retiring all 136 PCFs dropped `CParticleMSG::UpdateNewEffects` to `0.000 ms/f`.
4. **Narrow-Frustum Aspect Culling (`-windowed -noborder -w 1 -h 1440` + `fov_desired 20`)**: `ScaleFOVByWidthRatio()` ([`game/client/view.cpp:1000`](https://github.com/OthmanAba/TeamFortress2/blob/master/tf2_src/game/client/view.cpp#L1000)) collapses horizontal FOV to `0.056°`, cutting `CViewRender::RenderView` from `0.625 → 0.130 ms/f`.
5. **Thread-Pool Pruning & 7800X3D `prefcore` Affinity**: once bones/particles/models are zeroed, `-threads 1`, `r_threaded_particles 0`, `r_queued_* 0`, `studio_queue_mode 0`, `dxvk.numCompilerThreads=1`, `taskset -c 1,3,5,7`, and `MESA_VK_WSI_PRESENT_MODE=mailbox` hit **`2,198.31 FPS`** (`0.422 ms/f` main thread).

---

## 13. Stack v12 Deep X-Ray: Custom Instrumented `client.so` Discoveries & Verified Gains

Standard Valve `--vprof` stops at coarse function totals (`SetupBones`, `ParticleMgr::Simulate`, `VGui_DrawHud`). To expose the remaining per-asset bottlenecks on top of Stack v11, we built a custom instrumented 64-bit `client.so` (`source-sdk-2013` branch `tf2bench-prof`, profiler v2) integrated into `tf2bench --client-trace`, recording per-frame sub-stages (`OnRenderStart`, `View_Render`, `SetupBones`, `DrawModel`), per-HUD-panel self paint time, per-particle-effect simulation time, per-`(classname, model)` `SetupBones`/`DrawModel` + bitwise-OR'd live `boneMask`, and per-entity-class `ClientThink`/`Simulate`/`OnDataChanged` spikes.

### 13.1 Model & Bone-Setup Discoveries (Package 1 & Package 2)

1. **`mstudiolinearbone_t::flags` Desync Bug (101 Dead Merc Bones Left Active in Stack v11)**:
   - In `public/bone_setup.cpp:483`, whenever a model has a `studiohdr2_t::linearboneindex` table (`pLinearBones != NULL` — true on **all 9 stock merc MDLs**!), `InitPose` / `AccumulatePose` / `BuildTransformations` test `pLinearBones->flags(i) & boneMask` directly instead of `pBone(i)->flags` (which `CStudioHdr::m_boneFlags` reads at `public/studio.cpp:781`).
   - Stack v11 only patched `mstudiobone_t::flags` (`off + 160`), leaving `9–15` dead cosmetic/taunt/prop bones per merc (`101` total across all 9 classes) still active in `pLinearBones`! Stack v12 locates `studiohdr2index` (`+400`) → `linearboneindex` (`+16`) → `flagsindex` (`+4`) and keeps every bone flag synced unconditionally (`bone_fixes=392`), dropping `SetupBones` on **every single merc** (`pyro`, `spy`, `sniper`, `soldier`, `scout`, `medic`).
2. **Live `CBoneMergeCache::UpdateCache()` `0x0007ff00` (`BONE_USED_BY_ANYTHING`) Escalations**:
   - In `game/client/bone_merge_cache.cpp:95-99`, if *any* bone in a bone-merged weapon or wearable matches a parent merc bone lacking `BONE_USED_BY_BONE_MERGE` (`0x00040000`), `m_nFollowBoneSetupMask` escalates to **`BONE_USED_BY_ANYTHING` (`0x0007ff00`)**, forcing `SetupBones()` to blend and transform all `73–92` bones (including LOD0 fingers/face/props) instead of `26–50`.
   - Live `.models.csv` bone-mask traces caught three active escalations in-game and a full static scan found six total:
     - **Vaccinator** `c_medigun_defensepack.mdl` → `medic.mdl` (`prp_hippouch_0_b`, `92 → 50` bones): **`medic.mdl` `25.90 → 22.33 us/f` (`-3.57 us/f`)** + **`-2.75 us/f`** inside `medicgun_beam_attrib_overheal_blue` / `medicgun_invulnstatus_fullcharge_blue` (whose `UpdateControlPoint()` triggers `SetupBones`!) on `swift.dem`.
     - **Thermal Thruster** `c_rocketpack.mdl` → `pyro.mdl` (`prp_fueltank`, `76 → 46` bones): **`pyro.mdl` `34.91 → 30.30 us/f` (`-4.62 us/f`)** on `sbmrk24.dem`.
     - **Elf Sneakers / `ai_legs`** `xms_scout_elf_sneakers*.mdl` & `ai_legs.mdl` → `scout.mdl` (`hlp_forearm_l/r`, plus 30 unused finger bones unlinked on `ai_legs.mdl`; `78 → 39` bones): **`scout.mdl` `13.21 → 11.38 us/f` (`-1.83 us/f` bones, `-1.68 us/f` draw)** on `sbmrk24.dem`.
     - **Cow Mangler** `c_drg_cowmangler.mdl` → `soldier.mdl` (`handle_bone`, `86 → 31` bones), **Shin Shredders** `dec15_shin_shredders.mdl` → `demo.mdl` (`bip_crotchflap_0`, `bip_hippouch_0`), and **Ludmila** `c_v_ludmila.mdl` → `heavy.mdl` (`15` dead `flags=0` left-hand finger bones unlinked via `sznameindex + 1`).
3. **Safe Identity 1-Bone `STATIC_PROP` `w_models` & Zeroed Auxiliary Null-MDL Headers**:
   - Older projectiles (`w_rocket`, `w_grenade_*`, `w_stickybomb`) bake non-identity `pos`/`quat` offsets into bone 0, so forcing `STUDIOHDR_FLAGS_STATIC_PROP` blindly breaks orientation. Checking `|pos| < 1e-3 && |abs(quat.w) - 1| < 1e-3` safely fast-paths `18` identity 1-bone `w_models`. Package 1's null template also zeroes all remaining unused `studiohdr_t` counts (`164, 240, 248, 260..300, 316, 320, 336`).

### 13.2 Particle Discoveries & Medigun Beam Clarity Fix (Package 3)

1. **`medicgun_beam.pcf` Beam-Clarity Fix + Speedup**:
   - Auditing the top remaining particle (`medicgun_beam_blue` / `medicgun_beam_red`) uncovered two subtle bugs inherited from earlier packs: (a) `medicgun_beam_blue_invun` and `dispenser_heal_blue` have `max_particles == 0` with a vestigial unused `render_animated_sprites`, so `keep_n = 0 if has_renderers` dropped their children completely (making BLU Über and BLU Dispenser beams invisible); (b) keeping `children[:1]` blindly kept `drips` on RED and `healing` on BLU instead of the actual continuous heal beam (`*_trail_stage1` / `*_trail`).
   - Requiring `cur_max > 0` for `has_renderers` and sorting Medigun children to prefer `("trail_stage1", "_trail", "stage1", "healing")` with `max_particles_cap=16` **restores crystal-clear RED/BLU normal, Über, and Dispenser heal beams AND cuts `medicgun_beam_red` (`8.66 → 4.63 us/f`) and `medicgun_beam_blue` (`1.46 → 0.20 us/f`) by `-5.29 us/f`**!
2. **Off-Screen `SetupBones`-Triggering Clutter Retired Safely**:
   - `CParticleProperty::StopEmission(pEffect)` (`game/shared/particle_property.cpp:259`) always validates `FindEffect(pEffect) != -1` before dereferencing, so `speechbubbles.pcf` (`m_pSaveMeEffect`, `c_tf_player.cpp:8215`) and `teleported_fx.pcf` (`m_pTeleporterEffect`, `c_tf_player.cpp:5163`) safely instant-retire.
   - `particles_manifest.txt` also loads `item_fx.pcf` *after* `speechbubbles.pcf`, overriding `speech_mediccall*` (`5.22 us/f` on `swift`, `2.81 us/f` on `sbmrk24`). Retiring `538` clutter defs across combat PCFs (`speech_mediccall*`, `speech_medichurt*`, `killstreak_t*`, `cart_flashinglight*`, `achieved`, `taunt_gasblast_*`, `pyrotaunt*`, `halopoint`, `dxhr_sniper_muzzleflash`, `muzzle_dragons_fury`) eliminates all of them cleanly (`0.00 us/f`).
3. **Why `disguise.pcf` Stays Pristine Vanilla**:
   - Even though `disguise.pcf` costs `~0.9–1.7 us/f` in isolation, `casual-pre-loader`'s fair-play anti-cheat guard (`core/handlers/pcf_handler.py:update_materials`) intentionally preserves vanilla `disguise.pcf`'s structure and only copies `material` attributes onto it—so keeping `disguise.pcf` untouched prevents `vgui/white` flash artifacts and preserves full Spy disguise smoke visibility.

### 13.3 VGUI2 HUD Discoveries (Package 5a & Package 5b)

Per-panel self-paint tracing revealed that on `swift.dem`, only `~15%` of `VGui_DrawHud` (`99.6 us/f`, peak `990 us`) was core gameplay HUD:
1. **`HudWeaponSelection` (`~11 us/f` on `swift`, `176 us` peak)**: Even with `hud_fastswitch 1`, `CHudWeaponSelection::ShouldDrawInternal()` (`tf_hud_weaponselection.cpp:345`) draws `modelpanel0..2`, `namelabel`, `itemmodelpanel`, and `LoadingSpinner` on ~51% of all frames, and `ApplySchemeSettings()` (`line 902`) hardcodes `SetBounds(0, 0, screenWide, screenTall)`. Pinning `HudWeaponSelection` to `NoScopeAnchor` (identical to `HudScope`) clips out every child panel (`0.00 us/f`) while `FastWeaponSwitch()`/`SelectSlot()` and the independent Engineer PDA / Spy Disguise menus keep working identically.
2. **FreezePanel & Spectator `itempanel` (`4.5–5.5 us/f` + `303–388 us` spikes)**: Both `CTFFreezePanel` (`tf_hud_freezepanel.cpp:489`) and `CTFSpectatorGUI` (`tf_spectatorgui.cpp:1011`) show a `CItemModelPanel` with `resize_to_text 1`. Clamping `"itempanel"` in `freezepanel_basic.res`, `spectator.res`, and `spectatortournament.res` to `wide 0`, `tall 0`, `resize_to_text 0`, `name_only 1`, `xpos 9999` drops `attriblabel`, `namelabel`, `ItemModelPanel`, and `ItemLabel` to **`0.00 us/f`** (and eliminates the `303–388 us` spikes) while leaving `F`-key `hudinspectpanel.res` untouched.
3. **Invisible `alpha 0` Panels & Depth-Independent Shadow Disabling**: PC `Panel::PaintTraverse` does not early-out on `alpha == 0` (`Panel.cpp:1152` is `#ifdef IsXbox()`), so `RankUpLabel`/`RankUpShadowLabel` (`0.54–0.73 us/f` on Stock & `technohud`) and full-screen `HitMarker` (`0.40–0.59 us/f` on `technohud`) painted every frame invisibly. Upgrading `_disable_vdf_blocks()` to a brace-balanced depth-independent parser disables all of them plus all missed drop-shadows (`26` subpanels in `technohud`), cutting `VGui_DrawHud` by **`-21.4 us/f` (`-40.1 us` p99)** on `swift.dem` and **`-11.8 us/f` (`-21.9 us` p99)** on `sbmrk24.dem`.
4. **Non-`client.so` Tail-Spike Hunt (`vprof_dump_spikes` + `DXVK_LOG_LEVEL`), Constant-Width `169/10/1` Fix & `tf_use_match_hud 0`**:
   - Correlating `client.so` frame timestamps (`t_start_ns`/`t_end_ns`) with Source's `vprof_dump_spikes` and `DXVK_LOG_LEVEL=info` proved that DXVK v2.3 + RADV 26.2.7 had **zero** `5–6 ms` GPU/pipeline stalls on `swift.dem`. Instead, every single `5.6–6.0 ms` mid-fight spike (`ticks 5832, 6394, 7182`) was **`CEngineVGui::Simulate → SolveTraverse → InternalThinkTraverse → ApplySchemeSettings` firing `623`, `647`, and `753` times in one frame (`3.5–4.1 ms` self)** whenever a player joined or left a Casual team (`10 ↔ 11 ↔ 12`). Even with exact-multiple-of-3 `181/4/1` geometry, `nNewWide` still changed (`48 ↔ 45 ↔ 42 px`), tripping `nNewWide != GetWide()` (`tf_teamstatus.cpp:461-483`) across all 12 player panels at once!
   - **Upgrading `181/4/1` → `169/10/1` (`team*_max_expand=169, 6v6_gap=10, 12v12_gap=1`)** keeps `0` rounding mismatches across `N=1..14` AND locks `N=10, 11, 12` to the **exact same `39 px` (`norm 13`) width**. Verified on full 108 s `swift.dem` with **`tf_use_match_hud 1`**: **all three `5.6–6.0 ms` join/leave spikes vanish** (every combat frame `≤ 3.33 ms`), `VGui_DrawHud` drops `78.1 → 70.4 us/f` (p99 `93.8 → 82.4`), and **0.1% low jumps `+19.2 FPS` (`372.2 → 391.4`)**.
   - **Optional `tf_use_match_hud 0`** (added as a commented toggle in `autoexec_fps_overrides.cfg`): disables the top Casual portrait bar completely, cutting `VGui_DrawHud` `78.1 → 42.5 us/f` (`-35.6 us/f`), lifting `swift.dem` **`765.87 → 791.11 FPS` (`+25.24 FPS`)**, 1% low `482.2 → 496.3`, and **0.1% low `372.2 → 405.4` (`+33.2 FPS`)** with zero `>3.33 ms` combat frames. Note: `mastercomfig`'s `match_hud=off` (`comfig.cfg:508-511`) initially sets `tf_use_match_hud 1` and defers `tf_use_match_hud 0` until `game_overrides_once` (first class spawn), leaving Match HUD active during demos and pre-spawn; putting `tf_use_match_hud 0` directly in `autoexec.cfg` applies it immediately at startup.
   - **Remaining Spawn-Only Spike (`tick 1619`, `8.1–8.4 ms`)**: `vprof_dump_spikes` isolated the engine half alongside `C_TFPlayer::OnDataChanged` (`4.37 ms`, `OnPlayerClassChange()` reloading class HUD `.res` files at `c_tf_player.cpp:5257`) to **`Cbuf_Execute` (`2.89 ms`, `28` calls) + `110` `FindFile` / `20` `OpenForRead` (`0.43 ms`)** from `demoman.cfg → comfig/game_overrides.cfg` when switching Scout → Demoman inside spawn.
   - `HudChat/HudChatHistory` (`9.0–10.2 us/f`, #1 remaining panel) and `HudSpectatorExtras` (`2.2–3.0 us/f`) carry social/gameplay trade-offs and remain commented optional toggles in `autoexec_fps_overrides.cfg`.

### 13.4 Verified Stack v11 → Stack v12 Benchmarks (`2560×1440`, `mat_forcehardwaresync 1`)

#### Instrumented Custom `client.so` v2 Diffs (Exact Stage Attribution)

| Demo | Stack v11 | **Stack v12** | Client CPU Delta | `VGui_DrawHud` | `ParticleMgr::Simulate` | `SetupBones` |
|---|---:|---:|---:|---:|---:|---:|
| **`swift.dem`** | `739.23 FPS` (`1.182 ms`) | **`765.87 FPS`** (`1.138 ms`) | **`-44 us/f`** (`+26.64 FPS`) | `99.6 → 78.1` (**`-21.4`**, p99 `-40.1`) | `76.0 → 58.2` (**`-17.8`**, p99 `-34.2`) | `139.0 → 128.8` (**`-10.1`**) |
| **`sbmrk24.dem`** | `541.34 FPS` (`1.177 ms`) | **`554.91 FPS`** (`1.143 ms`) | **`-34 us/f`** (`+13.57 FPS`) | `60.8 → 48.9` (**`-11.8`**, p99 `-21.9`) | `59.2 → 52.2` (**`-7.1`**, p99 `-4.5`) | `147.9 → 140.2` (**`-7.7`**) |

#### Un-instrumented Real-Time MangoHud Paired A/B (`tf2bench compare`, Stock `client.so`, 2 Randomized Pairs, `--mute`)

| Demo | Stack v11 *(paired base)* | **Stack v12** *(paired cand)* | Avg Delta | 1% Low | 0.1% Low | p99 ms |
|---|---:|---:|---:|---:|---:|---:|
| **`sbmrk24.dem`** | `874.02 FPS` | **`891.99 FPS`** | **`+17.97 (+2.06% ± 0.17%)`** | `495.95 →` **`500.84`** (`+0.99%`) | `405.61 →` **`411.58`** (`+1.47%`) | `1.84 →` **`1.82 ms`** (`-0.92%`) |
| **`swift.dem`** | `859.33 FPS` | **`872.77 FPS`** | **`+13.44 (+1.57% ± 0.31%)`** | `535.94 →` **`540.61`** (`+0.87%`) | `408.24 → 406.13` *(flat ±0.5%)* | `1.72 →` **`1.70 ms`** (`-1.19%`) |
