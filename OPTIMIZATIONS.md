# Inside TF2 Casual Daily-Driver Stack v10: Architecture & Engine Mechanics

This document explains **why** every optimization in `tf2-daily-fps-pack` exists and **how** it works inside Valve's Source Engine (`tf2_src`), binary asset formats (`.mdl`, `.vvd`, `.dx90.vtx`, `.phy`, `.vtf`, `.vmt`, `.pcf`, `.bsp`), VGUI2, and `sv_pure 1` via `casual-pre-loader`.

Every optimization here was discovered by profiling real 24-player and 100-player demos—including heavy 2026 EU Casual maps (`pl_swiftwater_final1`, `koth_suijin`, `pl_embargo`, `pl_patagonia`, `pl_citadel`)—with `tf2bench` (`--vprof` paired A/B + un-instrumented multi-pass runs) and inspecting the exact C++ hot paths in the Source Engine.

---

## Table of Contents

1. [Why TF2 Is CPU-Bound & Design Invariants](#1-why-tf2-is-cpu-bound--design-invariants)
2. [How `sv_pure 1` and `casual-pre-loader` Actually Work](#2-how-sv_pure-1-and-casual-pre-loader-actually-work)
3. [Package 1: Ultra 0-BP Null Cosmetics, Festivizers & Gibs](#3-package-1-ultra-0-bp-null-cosmetics-festivizers--gibs)
4. [Package 2: Player/Weapon MDLs, Bodygroup Locks, `$no_draw` & Cheap Water](#4-package-2-playerweapon-mdls-bodygroup-locks-no_draw--cheap-water)
5. [Package 3: DMX Binary Particle Compiler & Garbage Collector](#5-package-3-dmx-binary-particle-compiler--garbage-collector)
6. [Package 4: Quake-Contrast Flat World, Props, Skybox & BSP Pakfiles](#6-package-4-quake-contrast-flat-world-props-skybox--bsp-pakfiles)
7. [Package 5: Lean `technohud` — Two Deep VGUI2 Engine Fixes](#7-package-5-lean-technohud--two-deep-vgui2-engine-fixes)
8. [Package 6: Single-Bind DXT5 Quake Brightskins & Exact UV Rasterization](#8-package-6-single-bind-dxt5-quake-brightskins--exact-uv-rasterization)
9. [Console Variables (`autoexec_fps_overrides.cfg`) by Engine Subsystem](#9-console-variables-autoexec_fps_overridescfg-by-engine-subsystem)
10. [Dead Ends, Source Myths & Lessons Learned](#10-dead-ends-source-myths--lessons-learned)
11. [Benchmarking Methodology, Isolated Ablations & VPROF Breakdown](#11-benchmarking-methodology-isolated-ablations--vprof-breakdown)
12. [Bonus: How Far Can `sv_cheats 0` Go? The `2,198 FPS` Theoretical Ceiling](#12-bonus-how-far-can-sv_cheats-0-go-the-2198-fps-theoretical-ceiling)

---

## 1. Why TF2 Is CPU-Bound & Design Invariants

On modern hardware (for example, a Ryzen 7 7800X3D + RX 9070 XT at native 2560×1440), TF2's GPU sits at **19%–35% utilization** even during chaotic 24-player and 100-player teamfights. Nearly all frametime cost lives on Source's **single main simulation/render-submission thread**:

- **Entity animation & bone setup** (`C_BaseAnimating::SetupBones`, `StandardBlendingRules`, `MaintainSequenceTransitions`, `CBoneMergeCache`, IK solving, procedural/jiggle bones, facial flexes)
- **Scene traversal & draw submission** (`CViewRender`, dual-pass water views, material proxy evaluation, texture binding, dynamic shadow bookkeeping)
- **Particle simulation** (`CParticleCollection::Simulate`, trace collisions, noise operators, sorting, child-system fan-out)
- **VGUI2 HUD layout & repainting** (`CTFTeamStatus::PerformLayout`, `ApplySchemeSettings`, `CHudScope::Paint` refraction copies, looping HUD animations)
- **Audio spatial DSP raycasting** (`DAS_CheckNewRoomDSP`)

Standard config-only packs (`autoexec.cfg` / `mastercomfig`) can only toggle ConVars—they cannot remove the hundreds of cosmetics merging bones onto players, strip player IK chains and sequence cross-fades, garbage-collect particle operator graphs, flatten BSP-packed community textures, or fix VGUI2 proportional-rounding hitches. That is why this pack pairs lean ConVars with surgical binary transforms on TF2's actual assets.

### Three Non-Negotiable Invariants

1. **Minimum Input-to-Photon Latency First**:
   - **`mat_forcehardwaresync 1` is never disabled.** In `materialsystem/cmaterialsystem.cpp:3490`, `ForceHWSync()` calls `pRenderContext->ForceHardwareSync()` before beginning the next frame, preventing the CPU from queuing extra buffered frames ahead of the GPU. Turning it off can inflate benchmark FPS numbers while adding frames of input latency—an unacceptable trade-off for twitch shooters.
   - **Real low-latency audio mixing stays enabled** (`snd_mixahead 0.025`, zero `-nosound` benchmark cheating).
2. **Fair Play & Competitive Clarity (Zero Blatant Cheats)**:
   - Zero `$ignorez` / wallhacks anywhere.
   - Fences, grates, glass, foliage, payload carts, signs, and gameplay overlays stay intact.
   - Enemy Spy cloak invisibility & shimmer (`spy_invis` + `$cloakPassEnabled 1`) is preserved on all `223` player body VMTs, and `disguise.pcf` + `effects/smoke/smokelit.vmt` remain completely untouched.
   - ÜberCharge fade-out flashing (`InvulnLevel` proxy chain) stays unmistakable.
   - Functional gameplay wearables (Razorback, Darwin's Danger Shield, Cozy Camper, Ali Baba's Wee Booties, Bootlegger, Mantreads) and all `56` Scout/Demo shoe-hiding cosmetics stay intact so real mercs never lose their feet, while vanilla TF2's disguised-Spy missing-feet tell still works.
3. **100% Wine-Free & `sv_pure 1` Native**:
   - Every package triggers **`0` QuickPrecache actions** in `casual-pre-loader` (never requiring `wine` + `studiomdl.exe`).

---

## 2. How `sv_pure 1` and `casual-pre-loader` Actually Work

Valve Casual servers run `sv_pure 1` with `pure_server_minimal.txt` (`engine/pure_server.cpp:115`, `engine/sv_main.cpp:158`). That whitelist enforces VPK CRC checks on most stock `models/`, `materials/`, and `particles/` paths—**but** leaves four well-defined engine mechanisms that `casual-pre-loader` and this pack combine cleanly:

```text
┌──────────────────────────────────────────────────────────────────────────────┐
│                     sv_pure 1 Asset Pipeline (Wine-Free)                     │
├───────────────────────────────┬──────────────────────────────────────────────┤
│ Asset Class                   │ Mechanism Used                               │
├───────────────────────────────┼──────────────────────────────────────────────┤
│ Models (.mdl/.phy) + Model    │ Relocated into whitelisted materials/console/│
│ VMTs/VTFs (Packs 1, 2, 6)     │ via mdl_relocate.py (or authored directly in │
│                               │ console/ for Pack 6). 0 QuickPrecache!       │
├───────────────────────────────┼──────────────────────────────────────────────┤
│ World, Prop, Skybox, Effect   │ Preloaded into CMaterialSystem's dictionary  │
│ & Water VMTs/VTFs (Packs 2,4) │ BEFORE joining Casual via VGUI ImagePanels   │
│                               │ in vguipreload_generated.res.                │
├───────────────────────────────┼──────────────────────────────────────────────┤
│ Particles (.pcf) (Pack 3)     │ Patched IN-PLACE inside tf2_misc_*.vpk       │
│                               │ (requires len(patched) <= len(original) via  │
│                               │ DMX reachability garbage collection).        │
├───────────────────────────────┼──────────────────────────────────────────────┤
│ HUD (.res / animations)       │ Pure VGUI2 resource overrides in tf/custom/  │
│ (Pack 5)                      │ — natively allowed even on sv_pure 2!        │
└───────────────────────────────┴──────────────────────────────────────────────┘
```

### Four Crucial `casual-pre-loader` & Source Filesystem Mechanics

1. **`materials/console/` Relocation & Zero-Waste Material Probing**:
   - `pure_server_minimal.txt` allows custom files under `materials/console/` (originally intended for menu backgrounds, `engine/sys_getmodes.cpp:700`).
   - `casual-pre-loader`'s `mdl_relocate.py` rewrites each custom `.mdl`'s `cdtextures` / material names to point into `console/...` whenever the matching `.vmt` is co-packaged alongside the `.mdl`.
   - Our `mdl_relocate.py` enhancement also strips any redundant `cdtextures[0]` prefix from relocated material names so `CStudioRender` hits on probe `#0` instead of failing on doubled paths like `console/models/foo/console/models/foo/bar.vmt`.
2. **VGUI Preload Deduplication, Deferred QuestMap Loading & Pruning (`vgui_preload.py`)**:
   - Once a material is loaded into `CMaterialSystem` on the main menu (before connecting to a `sv_pure 1` server), `sv_pure 1` does not evict already-cached materials. `casual-pre-loader` triggers this by generating `ImagePanel` entries in `resource/ui/vguipreload_generated.res`.
   - **50% deduplication**: `CMaterialSystem::FindMaterial()` calls `Q_StripExtension()` (`materialsystem/cmaterialsystem.cpp:2758`), so `.vmt` and `.vtf` resolve to the exact same `IMaterial`. Indexing only `.vmt` files (plus `skybox/*.vtf`, whose stock `.vmt` lives in `tf2_misc_dir.vpk`) cuts `vguipreload_generated.res` entries in half with zero loss in coverage.
   - **Deferred loading via `QuestMapPanel.res`**: `casual-pre-loader`'s startup `map itemtest; disconnect` invokes `SV_SpawnServer`, which unconditionally runs `materials->ReloadMaterials(NULL)` in TF2. Deferring `#base "../vguipreload_generated.res"` onto `resource/ui/econ/questmappanel.res` and toggling `show_quest_log` twice *after* `disconnect` prevents Source from loading thousands of VMTs twice (`~1.6 s` faster startup).
   - **Seasonal & missing-VTF pruning**: `_compute_skippable_materials()` drops BSP-only VMTs used exclusively by Halloween/Smissmas/MvM/VSH/Arena maps and skips any VMT whose `$basetexture` does not exist outside a `.bsp`, keeping preload lean and error-free.
   - **`info.vdf` `"ui_version" "3"`**: Without `info.vdf`, `CheckCustomModSearchPaths()` (`game/client/tf/vgui/vgui_rootpanel_tf.cpp:24-56`) removes `_casual_preloader_dir.vpk` from `custom_mod` at startup (`~110 ms` penalty on Linux). Writing a 4-line `info.vdf` skips `RemoveSearchPath`.
   - **Measured Startup & Load-Time Speedup (`tf2bench loadtime`)**: Combining the `casual-pre-loader` fork changes above with custom module cleanup cut total TF2 startup time with preloader active from **`24.62 s` → `13.67 s` (`-10.95 s` / `-44.5%`)**, and cold map load from **`2.26 s` → `1.84 s`** (`-18.6%`).
3. **Why Custom VPKs Override Community Map `.bsp` Pakfiles**:
   - When a map loads, Source mounts the BSP's embedded `LUMP_PAKFILE` ZIP archive using `m_SearchPaths.AddToTail()` (`filesystem/basefilesystem.cpp:932`).
   - Because `LUMP_PAKFILE` sits at the **tail** of the `GAME` search path while `tf/custom/*.vpk` sits near the **head**, files placed in our custom VPK override BSP-packed textures, models, and water materials across every modern Casual map (`koth_suijin`, `pl_embargo`, `pl_patagonia`, `pl_citadel`, `pl_pier`, etc.).

---

## 3. Package 1: Ultra 0-BP Null Cosmetics, Festivizers & Gibs

**Target**: `tf2fps_01_nohats_ultra` — `10,966` null MDLs (`179` festivizers, `109` gibs) + `2,465` zero-solid PHYs; preserves `9` gameplay wearables + `56` Scout/Demo shoe-hiding cosmetics.

### Why Standard "No-Hats" Packs Leave FPS on the Table

In TF2, every equipped hat, badge, misc, festivizer, and gib is a separate client entity (`C_TFWearable` / `C_BaseAnimating`) parented to a player with `EF_BONEMERGE`. Even if a naive no-hats mod blanks out a cosmetic's triangles, Source **still** executes:

1. **`CBoneMergeCache::UpdateCache()`** (`game/client/bone_merge_cache.cpp:40-95`): matches every bone name in the cosmetic against the parent player via `Studio_BoneIndexByName()` (`line 83`) and flags those bones with `BONE_USED_BY_BONE_MERGE`, forcing the player to evaluate extra bones every frame.
2. **`C_BaseAnimating::SetupBones()`** (`game/client/c_baseanimating.cpp:2918`): allocates pose arrays, runs `StandardBlendingRules()`, `MaintainSequenceTransitions()`, and `BuildTransformations()`.
3. **Shadow registration & VPhysics collision solids** (for dropped hats/gibs).

### Anatomy of the Ultra 0-BP Null MDL (`build_ultra_zero_bp_template`)

Instead of shipping empty meshes, `build_pack.py` constructs a single minimal binary `studiohdr_t` template and stamps each cosmetic's original checksum (`buf[8:12]`) and internal model name (`buf[12:76]`) into it:

| Binary Struct & Offset | Patched Value | Engine Effect (`tf2_src`) |
|---|---|---|
| `studiohdr_t::hull_min..view_bbmax` (`+104`, `12f`) | All `0.0` | Collapses `flBloatSize` inside `CalcRenderableWorldSpaceAABB_Fast()` (`game/client/clientleafsystem.cpp:405-427`), directly recovering **`0.020 ms/f`** in `CClientLeafSystem::PreRender` |
| `studiohdr_t::flags` (`+152`) | `STUDIOHDR_FLAGS_STATIC_PROP \| STUDIOHDR_FLAGS_DO_NOT_CAST_SHADOWS` (`0x00020010`) | `SetupBones()` (`c_baseanimating.cpp:2918-2921`) short-circuits to a single `MatrixCopy(parentTransform, bone[0])`! `modelloader.cpp:2936` disables shadow casting! |
| `studiohdr_t::numhitboxsets` (`+172`) | `0` | Zero hitbox allocations/queries |
| `studiohdr_t::numtextures`, `numcdtextures`, `numskinref`, `numskinfamilies`, `numbodyparts` (`+204, +212, +220, +224, +232`) | All `0` | `numbodyparts == 0` early-exits `DrawModelSetup()` (`engine/l_studio.cpp:2387`), `DrawModelShadowSetup()` (`engine/l_studio.cpp:3206`), and `LoadHardwareData()` (`datacache/mdlcache.cpp:1525`) — **zero** meshes, **zero** hardware vertex loads, **zero** material binds |
| `mstudiobone_t[0]` name string | `"__null__"` | `Studio_BoneIndexByName()` (`bone_merge_cache.cpp:83`) returns `-1` → `m_MergedBones` is **empty**; cosmetic never drags extra bones onto the parent player and unlocks `r_lod 2..6` bone reductions! |
| `mstudioanimdesc_t` (`+8, +16, +20`) | `fps = 0.0`, `numframes = 1`, `nummovements = 0` | Zero animation advancement |
| `mstudioseqdesc_t` (`+12, +32, +104`) | `(flags & ~STUDIO_LOOPING) \| STUDIO_SNAP`, zero bboxes & fade times | Kills sequence looping and transition queues |
| `.phy` file (`ZERO_SOLID_PHY`) | `16` bytes (`<iiii`: `16, 0, 0, 0`) | 0 VPhysics convex solids for gibs/props |

**Solo impact**: In isolated A/B testing on `sbmrk24.dem`, Package 1 alone delivered **`+8.1%` (`+45.4 FPS`, `562.89 → 608.25 FPS`)**.

### Fair-Play & Wine-Free Safeguards

- **Gameplay Wearables (`GAMEPLAY_WEARABLE_WHITELIST`, `9` MDLs)**: Never nulled—enemies wearing the Razorback, Darwin's Danger Shield, Cozy Camper, Booties, Bootlegger, or Mantreads remain immediately readable.
- **No Missing Merc Feet + Disguised-Spy Tell (`extract_shoe_hiding_mdls`, `56` MDLs)**: When a Scout or Demoman equips shoe cosmetics, TF2 sets `player_bodygroups` `shoes_socks = 1` or `shoes = 1` on the player model (hiding stock feet so the cosmetic renders in their place). If you blindly null those cosmetics, real Scouts and Demos lose their feet—destroying the classic disguised-Spy missing-feet giveaway. `build_pack.py` parses `tf/scripts/items/items_game.txt`, collects all `56` MDLs that hide `shoes_socks` or `shoes`, and excludes them from Package 1 (instead routing them into Package 2 for safe animation/flex/IK stripping).
- **Wine-Free Gibs**: `models/bots/gibs/` is excluded because `casual-pre-loader` flags paths matching `"bots"` for QuickPrecache (`studiomdl.exe` under Wine).

---

## 4. Package 2: Player/Weapon MDLs, Bodygroup Locks, `$no_draw` & Cheap Water

**Target**: `tf2fps_02_players_weapons_materials` — `726` patched MDLs + `1,524` VMTs (`223` player bodies keeping `spy_invis`, `57` `$no_draw` overrides, `47` BSP cheap water VMTs).

> **Why MDLs and VMTs are co-packaged in Package 2**: `casual-pre-loader`'s `mdl_relocate.py` only rewrites a `.mdl`'s material directory into `materials/console/` if the corresponding `.vmt` files exist in the staging tree. Keeping player/weapon/buildable MDLs together with their stripped VMTs guarantees every relocated model binds its stripped material natively under `sv_pure 1`.

### 4.1 Binary MDL Optimization (`patch_player_weapon_mdl`)

Applied across all player rigs, `models/workshop/player/animations/*`, weapons, buildables, and the `65` preserved gameplay/shoe wearables:

1. **Zero Facial Flexes (`6,540` cleared)**: Zeroes `numflexdesc` (`+260`), `numflexcontrollers` (`+268`), `numflexrules` (`+276`), and `nummouths` (`+292`), eliminating CPU morph-target evaluation on every merc face.
2. **Zero Jiggle & Procedural Bones (`108` jiggle + `12` procedural cleared)**: Clears `BONE_ALWAYS_PROCEDURAL` (`0x00000004`) and zeroes `proctype`/`procindex` (`mstudiobone_t + 160`), bypassing `CalcProceduralBone()` (`public/bone_setup.cpp:4943`) for spring-physics coat tails, straps, and weapon attachments.
3. **Zero Player IK Chains (`184` cleared — Eliminates Foot-Ground BSP Raycasts)**: Zeroes `studiohdr_t::numikchains` (`+284`) on player/animation MDLs. In `game/client/c_baseanimating.cpp:2937-2986`:
   ```cpp
   if ( !m_pIk && hdr->numikchains() > 0 && !(m_EntClientFlags & ENTCLIENTFLAG_DONTUSEIK) )
       m_pIk = new CIKContext;
   ```
   When `m_pIk` is allocated, `CalculateIKLocks()` (`c_baseanimating.cpp:2428-2510`) executes **up to 3 `enginetrace->TraceRay()` BSP ground raycasts per foot target per player every frame**! With `numikchains == 0`, `m_pIk` stays `NULL` permanently—eliminating both IK solving and per-frame foot raycasts.
4. **`STUDIO_SNAP` on All `11,023` Sequences (Killing `MaintainSequenceTransitions`, `-0.0205 ms/f`)**:
   - Every `mstudioseqdesc_t` gets `flags |= STUDIO_SNAP` (`0x0002`, `public/studio.h:2973`), plus `fadeintime = 0.0`, `fadeouttime = 0.0`, `numikrules = 0`, `numiklocks = 0`.
   - Look at `CSequenceTransitioner::CheckForSequenceChange()` (`game/shared/sequence_Transitioner.cpp:43-47`):
     ```cpp
     if ((seqdesc.flags & STUDIO_SNAP) || !bInterpolate )
     {
         // remove all entries
         m_animationQueue.RemoveAll();
     }
     ```
   - Without `STUDIO_SNAP`, every time a player switches between running, jumping, reloading, and shooting, `MaintainSequenceTransitions()` (`c_baseanimating.cpp:1852-1868`) keeps older sequences in `m_animationQueue` and calls `boneSetup.AccumulatePose()` multiple extra times per player per frame. Setting `STUDIO_SNAP` flushes the queue immediately (recovering **`0.0205 ms/f`** on `sbmrk24.dem`) so each merc blends only its active sequence.
5. **Dead Bone Bitmask Trimming (`95` bones cleared — `StandardBlendingRules` `-7.4%`)**:
   - On `C_BaseAnimating::SetupBones()` (`c_baseanimating.cpp:2911`), Source accumulates `boneMask |= m_iPrevBoneMask`. Even at `r_lod 6`, attached `c_model` weapons request `BONE_USED_BY_BONE_MERGE` (`0x40000`) and drag `10–15` unused prop/medal/taunt bones per merc into the blend mask (`1,000+` wasted bone blends/frame in 100p).
   - For the 9 base merc MDLs, `build_pack.py` strips `BONE_USED_BY_ATTACHMENT | BONE_USED_BY_BONE_MERGE` from verified-dead bones (`prop_bone*`, `medal_bone*`, `mvm*`, `taunt_effect*`, `bip_dogtag_*`, `prp_helmet*`, `prp_grenade_*`, `prp_legpouch*`, `bip_jacketcollar_*`) **only when** neither `BONE_USED_BY_VERTEX_LOD6` nor `BONE_USED_BY_HITBOX` is set—cutting 100-player `StandardBlendingRules` by **`-7.4%`** (`0.350 → 0.324 ms/f`).
   - **Safety invariant**: `joint_hose*`, `joint_lever`, and `effect_hand_*` are explicitly *not* stripped—removing `medic.mdl`'s hose bones causes Medigun hose vertices to stretch across the map.
6. **`STUDIOHDR_FLAGS_DO_NOT_CAST_SHADOWS`**: OR'd into `studiohdr_t::flags` (`+152`), propagating to `MODELFLAG_STUDIOHDR_DO_NOT_CAST_SHADOWS` (`engine/modelloader.cpp:2936`) so `CClientShadowMgr` skips shadow creation for patched models.

### 4.2 The Dual Bodygroup Lock (`sznameindex + 1` + `base` Bit-Shift)

When Package 1 nulls a head/hat/headphones/dogtags/backpack/grenades cosmetic, TF2's wearable code still tries to hide the player's stock head or hat (e.g. Pyro's gas-mask head disappears when wearing a nulled Pyro head replacement!). Why did a naive `base` shift fail, and how does the dual lock solve it?

Look at `game/shared/animation.cpp:868-935` and `game/shared/tf/tf_player_shared.cpp:13000`:

```cpp
// game/shared/animation.cpp:868-884
void SetBodygroup( CStudioHdr *pstudiohdr, int& body, int iGroup, int iValue ) {
    mstudiobodyparts_t *pbodypart = pstudiohdr->pBodypart( iGroup );
    int iCurrent = (body / pbodypart->base) % pbodypart->nummodels;
    body = (body - (iCurrent * pbodypart->base) + (iValue * pbodypart->base));
}
```

1. **Why shifting `base` alone wasn't enough**: `CTFPlayerShared::RecalculatePlayerBodygroups()` (`tf_player_shared.cpp:13000`) and `CTFWearable` (`econ_wearable.cpp:250`, `econ_entity.cpp:2013`) run **client-side**! They call `FindBodygroupByName("head")` (`animation.cpp:917`), get the group index, and pass it to `SetBodygroup()`, which multiplies `1 * pbodypart->base` using our *shifted* `base` and writes it right back into `m_nBody`, hiding Pyro's head anyway!
2. **Why you can't just zero `nummodels`**: Changing `nummodels` breaks the 1:1 structural match between `.mdl` and Valve's `.dx90.vtx` vertex index table, corrupting rendering.
3. **Why you can't overwrite the `"head"` string bytes in place**: In `pyro.mdl`, the compiler deduplicated strings—`mstudiobodyparts_t` `"head"` **shares the exact same 5 bytes** in the string table as `mstudioattachment_t[0]` (`"head"`, used for head attachments/particles)!
4. **The exact fix (`11` bodygroups locked across the 9 mercs)**:
   - Advance `mstudiobodyparts_t::sznameindex` by **`+1`** (`"head"` → `"ead"`, `"hat"` → `"at"`, `"headphones"` → `"eadphones"`, etc.) **without mutating a single byte of the string table**. Pyro's `"head"` attachment stays 100% intact, while client-side `FindBodygroupByName("head")` returns `-1`.
   - Simultaneously shift `mstudiobodyparts_t::base` to `1 << (24 + k)` (keeping `nummodels` untouched) so any raw server-replicated `m_nBody < 2^24` still evaluates `(body / base) % nummodels == 0` (stock mesh 0!).
   - **`medic_backpack` and `shoes`/`shoes_socks` are intentionally NOT locked**: leaving `medic_backpack` unlocked lets the Quick-Fix and Vaccinator backpacks hide Medic's stock backpack without clipping; leaving `shoes`/`shoes_socks` unlocked preserves the disguised-Spy missing-feet giveaway.

### 4.3 VMT Stripping, `$no_draw 1` vs. `$alpha 0`, and BSP Cheap Water

- **Player & Model VMT Stripping (`+36.7 FPS` / `+6.5%` solo)**: Strips `$phong*`, `$bumpmap`, `$envmap*`, `$rimlight*`, `$lightwarptexture`, `$detail*`, `$sheenpassenabled`, and unnecessary `Proxies` blocks. In Source, material proxies run synchronously on the main thread before every drawcall and invalidate queued material binds; stripping them alone jumped `sbmrk24.dem` from `562.89 → 599.56 FPS` (`exp-18`). On all `223` third-person player body VMTs, `strip_player_body_vmt_keep_spy_invis()` strips 5 of 6 proxies while strictly retaining `$cloakPassEnabled` + `spy_invis`.
- **Why `$no_draw 1` beats `$alpha 0` (57 effect/sprite overrides)**:
  - Many TF2 full-screen overlays (`imcookin`, `jarate_overlay*`, `bleed_overlay*`, `gas_overlay*`, `invuln_overlay_*`, `stealth_overlay*`, `dodge_overlay`, `milk_screen`, `water_warp*`) use the `Refract` shader, which forces a full **2560×1440 framebuffer copy (`UpdateRefractTexture`)** every frame they are active!
  - If you replace them with `UnlitGeneric` + `$alpha 0`, `CRender::ViewDrawFade()` (`engine/gl_rmain.cpp:936`) overrides material alpha via `pFadeMaterial->AlphaModulate(...)`, turning your screen solid white!
  - Setting **`$no_draw 1`** sets `MATERIAL_VAR_NO_DRAW`. Inside `CMaterial::DrawElements()` (`materialsystem/cmaterial.cpp:3065-3069`):
    ```cpp
    if ((GetMaterialVarFlags() & MATERIAL_VAR_NO_DRAW) == 0)
    {
        ShaderSystem()->DrawElements( ... );
    }
    ```
    Source skips `DrawElements()` entirely—zero refraction copy, zero pixels shaded, immune to `AlphaModulate`. We use this for full-screen status overlays, legacy HL2 muzzleflashes (`effects/muzzleflash1..4`), volumetric doorway cones (`light_cone01`, `spotlight_single*`), blinding lamp halos (`sprites/light_glow03`, `sprites/glow02`), ambient map smoke (`smokelit_nofade*`, `smoke2lit.vmt` — **strictly preserving `effects/smoke/smokelit.vmt`** for Spy `disguise.pcf`), and `pl_embargo`'s 12 decorative particle VMTs (`materials/effects/embargo/*`: casino chips, ocean shore foam, jacuzzi splashes, paint goop).
- **Stock & BSP `$forcecheap 1` Water (`47` BSP water VMTs)**:
  - Scans every installed `.bsp`'s `LUMP_PAKFILE` for `"Water"`-shader materials (`water_salvador_1.vmt`, `water_icelake.vmt`, `lazarus_water001/002`, `water_megaton`, `water_pier2`, etc.), strips `Proxies`, `$refracttexture`, `$reflecttexture`, and `$forceexpensive`, injects `"$forcecheap" "1"`, and replaces any BSP-only `$normalmap`/`$dudvmap` reference with stock Valve water VTFs (`water/tfwater001_normal` / `water/tfwater001_dudv`) so VGUI preloading hits zero missing-VTF errors before the map mounts.

---

## 5. Package 3: DMX Binary Particle Compiler & Garbage Collector

**Target**: `tf2fps_03_clean_comp_particles` — `135` DMX-GC'd `.pcf` files (`26.03 MB → 7.19 MB`, `0/135` VPK overflows, `disguise.pcf` & `error.pcf` untouched).

### DMX `binary 2` (PCF 1) Format & Why Garbage Collection Is Required

Valve `.pcf` files are serialized DMX `binary 2` graphs:

```text
[ASCII Header\0] -> [u16 string_count][strings...] -> [u32 element_count]
  -> [element headers: (u16 type_idx, cstr name, 16B GUID) * N]
  -> [element attribute tables: (u32 attr_count, (u16 name_idx, u8 atype, value)...) * N]
```

Because `casual-pre-loader` patches `.pcf` files **in-place** inside Valve's `tf2_misc_*.vpk` (keeping VPK entry offsets intact), every modified `.pcf` **must satisfy `len(patched) <= len(original)`**. Simply emptying an operator list without garbage collection leaves orphaned operator elements and dead strings in the file—and adding even one new attribute can overflow the VPK slot.

`build_pack.py` implements a full **mark-and-sweep garbage collector (`gc_pcf`)** starting from root element `0`, remapping every `AT_ELEMENT` and `AT_ELEMENT_ARRAY` index and compacting the string table. Result: `26.03 MB → 7.19 MB` with **`0` overflows across all 135 PCFs**.

### The Raw-Pointer Persistence Trap (`CParticleCollection::IsFinished`)

You cannot blindly blank every particle system to `emitters = []`. Look at `particles/particles.cpp:2478-2505`:

```cpp
bool CParticleCollection::IsFinished( void ) {
    if ( !m_pDef ) return true;
    if ( m_nParticleFlags & PCFLAGS_FIRST_FRAME ) return false;
    if ( m_nActiveParticles ) return false;
    if ( m_bDormant ) return false;
    for ( int i = 0; i < nEmitterCount; i++ )
        if ( m_pDef->m_Emitters[i]->MayCreateMoreParticles(...) )
            return false;
    ...
    return true;
}
```

- **Instant-retire clutter (`85` PCFs: unusuals, taunts, killstreaks, sparks, blood, shell ejection, weather, map smoke)**: Setting `emitters = []`, `renderers = []`, `operators = []`, `children = []` makes `IsFinished()` return `true` on frame 2, so Source immediately destroys and unlinks the particle collection—**zero ongoing per-frame simulation cost**.
- **Raw-pointer persistent effects (`7` clutter PCFs + persistent combat children matching `RAW_PTR_PERSISTENT_TOKENS`: `medicgun`, `speechbubbles`, `teleported_fx`, `burningplayer`, `flamethrower`, `crit`, `soldierbuff`, `flag_particles`, `powerups`, `class_fx`, etc.)**: Certain TF2 gameplay entities store a raw `CNewParticleEffect*` pointer assuming the effect lives until the entity explicitly stops it; if `IsFinished()` returns `true` prematurely, the entity either re-spawns it every single frame or risks dangling-pointer state! For these, `_make_noop_pcf(..., persistent_safe=True)` injects a single dummy emitter:
  - `functionName = "emit_continuously"`, `emission_rate = 1e-6`, `emission_duration = 0.0`, with zero renderers/operators.
  - `MayCreateMoreParticles()` stays `true` (keeping the handle valid), `1e-6` emits ~0 particles per 11 days, and simulation cost drops to practically zero.

### Surgical Clean-Comp Combat Optimization (`43` Combat PCFs — `+10.1%` / `+56.7 FPS` Solo!)

In isolated testing on `sbmrk24.dem` (`exp-17`), Package 3 alone delivered **`+10.1%` (`+56.7 FPS`, `562.89 → 619.56 FPS`)**, cut max frametime from `8.08 → 4.84 ms`, and slashed `CalcAttachments` from **`31.9 → 8.6 calls/frame`**.

For gameplay-critical PCFs (rockets, stickies, medibeams, tracers, crits, explosions, Pyro flames, burning), `_optimize_clean_comp_pcf()` keeps tactical readability while removing CPU hogs and visual clutter:

- **Strips expensive CPU operators (`EXPENSIVE_FUNCS`)**: `Collision via traces`, `Prevent passing through static part of world`, `Velocity Noise`, `Noise Vector`, `Noise Scalar`, `Position on Model Random`, `Movement Lock to Bone`, `Cull relative to model`, `Color Light from Control Point`.
  - **The Valve 52-Ray Switch Fallthrough Bug (`particles/builtin_constraints.cpp:492-533`)**: `"Collision via traces"` (`C_OP_WorldTraceConstraint`) calls `CWorldCollideContextData::CalculatePlanes()`, where Valve accidentally omitted a `break;` statement and explicitly left it unfixed:
    ```cpp
    case COLLISION_MODE_PER_FRAME_PLANESET:
    {
        // Fires 26 TraceLine BSP raycasts (3x3x3 - 1 directions)
        for (int i=-1; i<=1; i++) for (int j=-1; j<=1; j++) for (int k=-1; k<=1; k++)
            if (i || j || k) SetBaseTrace(nIndexOut++, rayStart, 1000.0 * Vector(i,j,k), ...);
    }
    // Long missing break. Added to Source2 in change 700053.
    // It's a bug, but changing it now could cause regressions, so
    // leaving it for now until someone decides it's worth fixing.
    case COLLISION_MODE_USE_NEAREST_TRACE:
    {
        // Falls straight through and fires 26 MORE TraceLine raycasts (52 total!),
        // completely overwriting all 26 results from the first loop!
    }
    ```
    Stripping `"Collision via traces"` kills that entire wasted 52-ray BSP trace burst!
- **Engine fast-paths**: Sets `Sort particles = 0`, raises `maximum time step` to `0.1`, disables `Visibility Proxy Input Control Point Number` (`-1`), nulls `Refract`/`distortion`/`warpring` particle materials, caps `max_particles <= 8`, `emission_rate <= 15.0`, `num_to_emit <= 2`, and clamps bounding boxes to `±64`.
- **DmeParticleChild wrapper resolution for Cleanmaxx combat visibility**:
  - In DMX PCFs, parent systems reference children indirectly through `DmeParticleChild` wrapper elements (`child -> target_idx`). `_child_info()` resolves both wrappers and direct definitions so pruning actually hits target names/materials:
    - **Explosions (`explosion.pcf`, `drg_cowmangler.pcf`)**: Prunes smoke, dustup, debris, confetti, and bubbles; prioritizes crisp `0.06–0.16 s` coreflash/shockwave cues (`max_particles <= 4`, `0.55×` scale).
    - **Pyro flames (`flamethrower.pcf`, `drg_pyro.pcf`)**: Nulls Dragon's Fury smoke/drips/warp; scales active flames to `0.55×` radius and translucent `alpha 20–38` so you can track targets through flame streams.
    - **Burning players (`burningplayer.pcf`)**: Kills `burningplayer_smoke*` and shrinks `burningplayer_red/blue` embers to `0.30×` radius, `alpha 22–40`, `max_particles 6`, `0.15–0.45 s` lifetime so burning enemies' neon heads stay 100% unobstructed.

---

## 6. Package 4: Quake-Contrast Flat World, Props, Skybox & BSP Pakfiles

**Target**: `tf2fps_04_flat_world_props` — `9,637` stripped VMTs (`+6,631` BSP, `149` stock+BSP grime `$no_draw` overlays) + `7,522` Quake-muted `136`-byte `4×4` DXT1 VTFs (`+4,766` BSP, `113` matte dark-slate `#1C202A` sky faces).

### Exact 136-Byte VTF v7.4 `4×4` DXT1 Binary Layout (`make_flat_1x1_vtf`)

Why generate a **`4×4` DXT1 v7.4 VTF with 3 mipmaps** (`136` bytes) instead of a `1×1` uncompressed RGBA8888 VTF?
- DXT1 is hardware-compressed (`8 bytes` per `4×4` block) and universally accepted across every `mat_picmip` level (`-10` to `4`) in 64-bit Linux TF2 + DXVK without mip-chain rejection or format-conversion fallbacks.
- Byte-for-byte layout matching Valve's `vtex.exe`:
  - `0..79` (`80 B`): VTF v7.4 fixed header (`width=4, height=4, highResFmt=13 [DXT1], mips=3, lowResFmt=13 [DXT1], lw=4, lh=4, numResources=3`).
  - `80..103` (`24 B`): 3-entry resource directory (`\x01\0\0\0` low-res @ `104`, `\x30\0\0\0` high-res @ `112`, `CRC\x02` inline CRC32 of pixel data).
  - `104..111` (`8 B`): `4×4` DXT1 low-res thumbnail (`<HHI`: `c565, c565, 0`).
  - `112..135` (`24 B`): 3 high-res mip levels stored smallest-first (`1×1` + `2×2` + `4×4`, `3 × 8 B`).

### Quake-Contrast Palette & Matte Dark-Slate Skybox

1. **Quake-Contrast Desaturation (`desaturate_quake_world`)**:
   - Reads each original VTF's average sRGB directly from its `1×1` smallest mipmap (`extract_vtf_avg_color`), converts RGB → HLS, scales saturation to **`22%`** (`s * 0.22`), and maps luminance linearly into **`[0.16, 0.62]`** (`0.16 + l * 0.46`).
   - Result: maps retain subtle RED/BLU base identity and architectural depth cues while eliminating high-frequency brick noise and blinding snow/terracotta glare—making bright neon players pop cleanly on every map.
2. **Matte Dark-Slate Skybox (`#1C202A`) — Why `skybox/*.vmt` Is Never Rewritten**:
   - `materialsystem/stdshaders/sky_hdr_dx9.cpp:25,65` binds `$hdrbasetexture` when running HDR; stripping keys from `skybox/*.vmt` can crash `Sky_HDR_DX9` or produce missing skies.
   - Instead, Package 4 leaves all `skybox/*.vmt` files untouched and flattens the `113` stock LDR skybox face VTFs (`sky_*{up,dn,lf,rt,ft,bk}.vtf`) to uniform matte `#1C202A` (`r_fastsky 1`-style contrast for tracking rocket-jumping Soldiers and Demos).

### 3-Pass Coverage Across Stock VPKs & All 243 Installed `.bsp` Maps

- **Pass A (Stock Opaque VMTs)**: Strips `$bumpmap*`, `$ssbump`, `$envmap*`, `$detail*`, `$blendmodulatetexture`, `$parallaxmap*`, `$phong*`, `$rimlight*`, `$lightwarptexture`, and `Proxies` on opaque world & `models/props*` VMTs. Any VTF referenced by *any* `$translucent`, `$alphatest`, `$decal`, `$additive`, `glass/`, `signs/`, `overlays/`, `decals/`, or `effects/` VMT is added to `protected_vtfs` so fences, grates, glass, foliage, and signs are never turned opaque.
- **Pass B (Stock VTFs Referenced by BSPs)**: Flattens remaining opaque stock world/prop VTFs directly from `tf2_textures_dir.vpk` (covering BSPs that define custom VMTs pointing at Valve's stock VTFs), plus selectively `$no_draw`-blanks cosmetic grime/stain/blood/crack/poster VMTs under `materials/overlays/` while keeping `OVERLAY_KEEP_TOKS` (capture zones, cart start, arrows, stripes, tracks, vents, doors).
- **Pass C (All 243 Installed `.bsp` `LUMP_PAKFILE`s)**:
  - Exploiting `basefilesystem.cpp:932` (custom VPK beats BSP `LUMP_PAKFILE`), Pass C scans every `.bsp` in `tf/maps/`, flattens all opaque world materials **and** all custom BSP model directories (`models/custom/`, `models/propper/`, `models/applejack/`, `models/premuda/`, `models/rumford/`, `models/venice/`, etc., excluding `BSP_MODEL_SKIP_DIRS`: players, weapons, buildables, items, flags, payloads, effects), and blanks pure-cosmetic BSP overlays (`embargo/overlays/*` pinups, `casino/overlays/*` playing cards, graffiti, dartboards, leaf piles).
  - **Preload Checkerboard Prevention**: Because VGUI preloads materials on the Main Menu *before* any `.bsp` is mounted, a custom BSP VMT referencing a VTF that only lives inside a `.bsp` would load as pink/black checkerboard! Pass C avoids this completely by **flattening VTFs first** and **only emitting a BSP VMT when every `$basetexture`/`$basetexture2` it references exists in `written_vtfs` or stock `tf2_textures_dir.vpk`** (and its braces are balanced).

---

## 7. Package 5: Lean `technohud` — Two Deep VGUI2 Engine Fixes

**Target**: `!00_tf2fps_lean_technohud` (the `!00_` prefix sorts lexicographically ahead of `technohud` in `tf/custom/`, making it a clean non-destructive override).

### 7.1 The 1440p `CTFTeamStatus::PerformLayout()` 14 ms Mid-Match Hitch

Live 2026 EU Casual profiling on `pl_patagonia` and `pl_citadel` uncovered recurring **`12–14.4 ms` frametime spikes** (`4,168` `ApplySchemeSettings` calls in 60 seconds, `5.1–5.3 ms` self time, `7.0–7.6 ms` inside `InternalThinkTraverse`). Binary-searching HUD files isolated it to a single element: `TeamStatus` (`resource/ui/hudmatchstatus_base.res`).

#### Root Cause in `tf2_src`

In `game/client/tf/tf_teamstatus.cpp:435-458`:

```cpp
// Compute scaled pixel width per player panel:
int nNewWide = iTeamCount <= 6 ? m_iMaxSize
    : ( iMaxExpand - ( iGap * ( iTeamCount - 1 ) ) ) / iTeamCount;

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

And in `vgui2/src/Scheme.cpp:1121-1137` (`proH = 480`, so at **2560×1440**, `scale = 1440 / 480 = 3.0`):

```cpp
int CSchemeManager::GetProportionalNormalizedValue_( ..., int scaledValue ) {
    float scale = (float)rootTall / (float)proH; // 3.0 at 1440p
    return (int)( scaledValue / scale );         // INTEGER TRUNCATION!
}
int CSchemeManager::GetProportionalScaledValue_( ..., int normalizedValue ) {
    double scale = (double)rootTall / (double)proH; // 3.0 at 1440p
    return (int)( normalizedValue * scale );
}
```

Watch what happens whenever **`nNewWide % 3 != 0`**:
1. `PerformLayout()` computes e.g. `nNewWide = 37 px` (for 12 players with `technohud`'s `max_expand = 150, 12v12_gap = 1`: `(450 - 3 * 11) / 12 = 34 px`, `34 % 3 = 1`).
2. `GetProportionalNormalizedValueEx(34)` truncates `int(34 / 3.0) = 11`.
3. `ApplySettings()` converts `"wide" "11"` back to scaled pixels: `11 * 3 = 33 px`.
4. Now `m_PlayerPanels[i]->GetWide() == 33 != 34`!
5. **Every subsequent layout pass** sees `34 != 33` and re-executes `ApplySettings()` + `InvalidateLayout(false, true)` across every player panel and all their child elements, triggering a **`~1,376`-call `ApplySchemeSettings` cascade** (`5.1–5.3 ms` self, `12–14.4 ms` frametime hitch)!

#### Why Both Stock `technohud` and Stock Valve HUD Hit This at 1440p

Remember `iMaxExpand` and `iGap` are themselves scaled by `3` from the `.res` file (`M = 3 * max_expand`, `G = 3 * gap`), and `iGap = RemapValClamped(iTeamCount, 6, 12, 3*g6, 3*g12)`. Because `M` is already a multiple of `3`, `nNewWide = (M - iGap*(N-1)) // N` is divisible by `3` if and only if the quotient lands on a multiple of `3`:

| Team Size `N` | Stock Valve (`133 / 4 / 1`) `nNewWide` (`% 3`) | Stock `technohud` (`150 / 1 / 1`) `nNewWide` (`% 3`) | **Stack v10 (`181 / 4 / 1`) `nNewWide` (`% 3`)** |
|---:|---|---|---|
| `1..6` (`max_size`) | `57 px` (`0` OK) | `57 px` (`0` OK) | **`57 px` (`0` OK)** |
| `7` | `48 px` (`0` OK) | `61 px` (**`1` HITCH**) | **`69 px` (`0` OK)** |
| `8` | `42 px` (`0` OK) | `53 px` (**`2` HITCH**) | **`60 px` (`0` OK)** |
| `9` | `38 px` (**`2` HITCH**) | `47 px` (**`2` HITCH**) | **`54 px` (`0` OK)** |
| `10` | `34 px` (**`1` HITCH**) | `42 px` (`0` OK) | **`48 px` (`0` OK)** |
| `11` | `32 px` (**`2` HITCH**) | `38 px` (**`2` HITCH**) | **`45 px` (`0` OK)** |
| `12` | `30 px` (`0` OK) | `34 px` (**`1` HITCH**) | **`42 px` (`0` OK)** |
| `13` | `27 px` (`0` OK) | `31 px` (**`1` HITCH**) | **`39 px` (`0` OK)** |
| `14` | `25 px` (**`1` HITCH**) | `29 px` (**`2` HITCH**) | **`36 px` (`0` OK)** |
| `15` | `23 px` (**`2` HITCH**) | `27 px` (`0` OK) | **`33 px` (`0` OK)** |

Stock `technohud` mismatched on **5 of 6** Casual team sizes (`7, 8, 9, 11, 12`)—and even Valve's default HUD mismatches on `9, 10, 11` (plus `14, 15`)! Setting `team1_max_expand "181"`, `team2_max_expand "181"`, `6v6_gap "4"`, `12v12_gap "1"` guarantees **`nNewWide % 3 == 0` for EVERY team size 1v1 through 15v15 at 2560×1440**.

- **Measured result**: Max frametime dropped **`-59.1%`** on `pl_patagonia` (`14.36 → 5.87 ms`), **`-50.2%`** on `pl_citadel` (`12.68 → 6.31 ms`), and **`-30.1%`** on `swift.dem` (`12.15 → 8.49 ms`), lifting 0.1% lows by **`+25.9` to `+39.8 FPS`** (pushing `swift.dem`'s 0.1% low to **`392.9 FPS`**—above 360 Hz even at the 0.1% tail!).
- **Other resolutions**: At 1080p (`scale = 1080 / 480 = 2.25`), the same rounding check applies whenever `int(int(nNewWide / 2.25) * 2.25) != nNewWide`; you can plug any screen height into the exact `Scheme.cpp` formula above to find a zero-mismatch `(max_expand, 6v6_gap, 12v12_gap)` triple for your monitor.

### 7.2 Zero-Refract `pin_to_sibling` Sniper No-Scope (Works Even on `sv_pure 2`)

Normally, trying to move `HudScope` off-screen via `xpos`/`ypos` in `scripts/hudlayout.res` fails because `CHudScope::ApplySchemeSettings()` (`game/client/tf/tf_hud_scope.cpp:362`) explicitly resets its bounds to fullscreen:

```cpp
GetHudSize(screenWide, screenTall);
SetBounds(0, 0, screenWide, screenTall);
```

And simply replacing the scope texture with a transparent VMT still calls `CHudScope::Paint()` (`tf_hud_scope.cpp:394-397`), which runs **`UpdateRefractTexture()`** (a full 1440p framebuffer copy!) on every zoomed frame and still draws the 16:9 black sidebars with VGUI primitives.

The clean VGUI2 solution exploits the exact execution order in `Panel::PerformApplySchemeSettings()` (`vgui2/vgui_controls/Panel.cpp:4150-4155`):

```cpp
ApplySchemeSettings( pScheme );  // 1. CHudScope resets bounds to (0, 0, W, H)
ApplyOverridableColors();
UpdateSiblingPin();              // 2. Immediately pins HudScope to NoScopeAnchor!
```

By adding a 1×1 `EditablePanel` named `NoScopeAnchor` at `(9999, 9999)` and adding `"pin_to_sibling" "NoScopeAnchor"` to `HudScope`:
1. `VPanel::Solve()` (`vgui2/src/VPanel.cpp:188-221`) shifts `HudScope`'s position to `(9999, 9999)`.
2. Every frame, `Panel::PaintTraverse()` (`vgui2/vgui_controls/Panel.cpp:1176-1180`) checks the clipped screen rectangle:
   ```cpp
   ipanel()->GetClipRect( vpanel, clipRect[0], clipRect[1], clipRect[2], clipRect[3] );
   if ( ( clipRect[2] <= clipRect[0] ) || ( clipRect[3] <= clipRect[1] ) )
       repaint = false;
   ```
3. `repaint` becomes `false`, so **`CHudScope::Paint()` is never called at all**—eliminating the black circle, 16:9 sidebars, **and** `UpdateRefractTexture()`, while leaving `HudScopeCharge` (the separate charge-meter element) 100% intact. Because it is pure `.res`, it works even on `sv_pure 2`.

### 7.3 HUD Animations & Heavy Subpanels

Package 5 also clears looping pulse animations in `hudanimations_th.txt` (`HudHealthBonusPulseLoop`, `HudHealthDyingPulseLoop`, `HudLowAmmoPulseLoop`, `HudMedicChargedLoop`, `DamagedPlayer`, `HitMarker`) and disables `12` hidden/decorative `technohud` subpanels (`FrontParticlePanel`, `RoundSignModel`, `MatchDoors`, `ClassModelPanel`, duplicate text drop-shadows).

---

## 8. Package 6: Single-Bind DXT5 Quake Brightskins & Exact UV Rasterization

**Target**: `tf2fps_06_quake_brightskins` — `191` single-bind VMTs (`161` player VMTs across all 9 classes + `30` neon projectiles & buildings) + `20` tiny VTFs (`8` × `160 B` solid DXT5, `2` × `136 B` solid DXT1 Uber, `10` × `128×128` triangle-exact 2-tone DXT5).

Pre-prefixed directly under `materials/console/` so it is **100% `sv_pure 1` native** (zero VGUI preload required) and can be toggled on/off independently in `casual-pre-loader` without touching Package 2.

### 8.1 Single-Bind DXT5 Alpha Self-Illum (`+3.84 FPS` over `$selfillummask`)

To make mercs pop cleanly in dark hallways without looking completely flat/unshaded, we want **Hybrid Quake Glow**: ~80% self-illuminated + 20% half-Lambert 3D shading (and 90% on stickies/pipes).

- **Naive approach (Stack v8)**: Use a DXT1 `$basetexture` + a separate `$selfillummask` VTF → forces **2 texture binds** per player drawcall. Measured cost on `swift.dem`: **`-3.84 FPS`** (`842.64` vs `846.48 FPS`).
- **Single-bind DXT5 approach (Stack v8.1+)**: In Source's `VertexLitGeneric`, when `"$selfillum" "1"` is set *without* `$selfillummask`, the pixel shader reads the self-illumination mask directly from **`$basetexture`'s alpha channel**!
- `make_flat_1x1_dxt5_vtf()` encodes a `160`-byte `4×4` DXT5 VTF (`TEXTUREFLAGS_EIGHTBITALPHA`) with uniform alpha **`204`** (`204 / 255 = 0.80` linear glow on players/buildings) or **`230`** (`0.90` on stickies/pipes). Zero second texture bind—recovering the full `+3.84 FPS`.

### 8.2 Exact `.dx90.vtx` + `.vvd` + `.mdl` Triangle UV Rasterization for 2-Tone Heads

Four classes (Heavy, Demoman, Medic, Spy) already assign a dedicated `_head` material to their head mesh. The other five classes—**Pyro** (`head`), **Soldier** (`hat`), **Engineer** (`hat`), **Scout** (`hat`, `headphones`), and **Sniper** (`hat`)—pack their headgear/gas-mask directly into **material 0** alongside the body!

To give *all 9 classes* crisp blazing gold (RED `#FFEC20`) / ice-cyan (BLU `#C0FFFF`) heads with zero color bleeding onto collars or shoulders, `build_bodypart_uv_mask()` parses TF2's actual binary geometry:

1. **VVD vertex table**: Applies `mstudiovertex_t` LOD fixup tables (`48`-byte stride, UV `float2` at offset `+40`).
2. **MDL bodyparts & meshes**: Identifies which bodyparts belong to `head_bodyparts` vs. body, filtering to `material == 0`.
3. **`.dx90.vtx` LOD 0 triangle strips & lists**: Decodes `STRIP_IS_TRISTRIP` (`0x02`) and `STRIP_IS_TRILIST` indices into exact vertex UVs and rasterizes every triangle onto separate `128×128` `head_grid` and `body_grid` bitmaps.
4. **2-pixel background-only gutter dilation**: Dilates `head_grid` by 2 texels **strictly into uncovered UV background** (`if not body_grid[y][x]`), eliminating bilinear seam artifacts at UV island edges with zero bleed onto body triangles.
5. **DXT5 encoding & mip pyramid**: `make_two_tone_dxt5_vtf()` enforces `c0 > c1` (required so DXT stays in 4-color opaque interpolation mode rather than 3-color + 1-bit punch-through), embeds `alpha = 204` into every DXT5 block, sets `TEXTUREFLAGS_CLAMPS | TEXTUREFLAGS_CLAMPT | TEXTUREFLAGS_NOLOD | TEXTUREFLAGS_EIGHTBITALPHA`, and writes the full mip pyramid smallest-first.

### 8.3 ÜberCharge Flashing & Zero-Proxy Neon Projectiles/Buildings

- **ÜberCharge VMTs**: Use bright white-tinted team colors (`#FFD6E0` RED / `#D4F2FF` BLU) with `$selfIllumFresnel 1` and the exact stock `InvulnLevel` → `LessOrEqual` → `Sine` → `Equals` proxy chain driving `$selfillumfresnelminmaxexp[1]`, so fading Ubers flash unmistakably.
- **Neon Projectiles & Buildings (`30` VMTs)**: Zero-proxy `VertexLitGeneric` (`90%`-lit Stickybombs across all 4 variants, Demoman Pipes / Iron Bomber / Loose Cannon balls; `80%`-lit Sentries, Mini-Sentries, Dispensers, Teleporters, Toolboxes), while leaving Wrangler shields, Dispenser screens, and teleporter direction arrows untouched.

---

## 9. Console Variables (`autoexec_fps_overrides.cfg`) by Engine Subsystem

Every ConVar in `dist/autoexec_fps_overrides.cfg` is verified **non-cheat** in `tf2_src` and targets a specific CPU or visual-clarity bottleneck:

| Subsystem | Key ConVars | Exact Engine Mechanism (`tf2_src`) & Measured Impact |
|---|---|---|
| **Dual-Pass Water Elimination** | `alias cheap_water_override cheap_water_full`, `r_WaterDrawReflection 0`, `r_WaterDrawRefraction 0`, `r_waterforceexpensive 0`, `r_waterforcereflectentities 0`, `tf_water_resolution 32`, `r_cheapwaterstart 0`, `r_cheapwaterend 0.1` | `CAboveWaterView::Draw()` (`game/client/viewrender.cpp:5764-5791`) submits a full second reflection/refraction scene pass (`2.00×` `DrawWorld`/`DrawOpaqueRenderables` into a 2048×2048 RT). On `koth_suijin`, killing `water=ultra` cut scene passes from `1.82× → 1.00×`, dropped `Mat_ThreadedEndframe` spikes from `7.38 → 0.22 ms`, and lifted 0.1% lows **`+42.3%`**! |
| **$O(N^2)$ Eye Lookat & Facial Anim** | `tf_clientsideeye_lookats 0`, `r_flex 0`, `flex_rules 0`, `flex_smooth 0`, `r_teeth 0`, `r_eyes 0`, `r_eyemove 0`, `blink_duration 0`, `phonemesnap 0`, **`anim_3wayblend 1`** | `C_TFPlayer::UpdateLookAt()` (`game/client/tf/c_tf_player.cpp:6626`) runs an $O(N^2)$ player-vs-player loop to point pupils at nearby teammates/enemies—huge on 24p/100p servers. `anim_3wayblend 1` (`public/bone_setup.cpp:2073-2090`) uses 3-way barycentric blending (3 `CalcAnimation` calls) instead of 4-way bilinear (4 `CalcAnimation` + 3 `BlendBones` calls). |
| **Audio Room-DSP Raycasts** | `dsp_room 0`, `dsp_automatic 0`, `dsp_water 0`, `dsp_slow_cpu 1`, `dsp_enhance_stereo 0` | `dsp_room` is `FCVAR_DEMO` (NOT cheat!). Setting it to `0` makes `DSP_CheckDspAutoEnabled()` (`engine/audio/private/snd_dsp.cpp:6165`) return `false`, short-circuiting `DAS_CheckNewRoomDSP()` (`engine/audio/private/snd_dma.cpp:4082-4114`) and eliminating **`~183,079` `BoxTrace` spatial raycasts** per demo with zero effect on stereo positioning or audio latency. |
| **Shadow & Flashlight Culling** | `r_shadows 0`, `r_shadowrendertotexture 0`, `r_shadowmaxrendered 0`, `cl_blobbyshadows 1`, `r_flashlightdepthtexture 0`, `r_flashlightmodels 0`, `r_flashlightnodraw 1`, `r_flashlightupdatedepth 0`, `r_flashlightrenderworld 0`, `r_flashlightrendermodels 0`, `r_flashlightrender 0`, `r_flashlightculldepth 0` | `cl_blobbyshadows 1` activates `WillParentRenderBlobbyShadow()` (`game/client/clientshadowmgr.cpp:2824-2839`), skipping separate shadows for child renderables. The `r_flashlight*` flags (`engine/shadowmgr.cpp:116-123`) are non-cheat and disable projected-texture depth/render hooks. |
| **Lightcache, Occlusion & LOD** | `r_worldlights 0`, `r_worldlightmin 999999`, `r_ambientboost 0`, `r_lightaverage 0`, `r_maxdlights 0`, `r_occlusion 0`, `r_fastzreject 0`, `r_fastzrejectdisp 0`, `r_rootlod 2`, `r_staticprop_lod 4`, `r_lod 6` | `r_worldlightmin 999999` (`engine/lightcache.cpp:875,976`, unbounded non-cheat) skips world-light intensity scoring and `TraceRay` visibility tests in `AddStaticLighting`. `r_lod 6` (unbounded `sv_cheats 0`) drops players to their lowest skeleton LOD—cutting blended bones **Pyro `38→26`, Medic `39→20`, Heavy `23→17`, Scout `31→23`** (`+10.5 FPS` avg / `+20` 0.1% low vs `r_lod 2`; optional toggle). `r_occlusion 0` saves `0.030 ms/f` (`+1.5%` solo) by disabling CPU software occlusion tests (`COcclusionSystem::IsOccluded`), and `r_fastzreject 0` removes an extra world Z-prepass when GPU load is ~30%. |
| **Detail Props, Ropes & Flat Shading** | `alias detail_props_override detail_props_none`, `r_drawdetailprops 0`, `cl_phys_props_enable 0`, `r_propsmaxdist 0`, `lod_TransitionDist -1`, `rope_* 0`, `mat_bumpmap 0`, `mat_specular 0`, `mat_phong 0`, `mat_reducefillrate 1`, `mat_disable_fancy_blending 1` | **100-player `pl_thundermountain` discovery**: `pl_barnblitz` has no grass detail props, so `mastercomfig`'s `run_game_overrides` silently running `detail_props_override → detail_props_full` (`r_drawdetailprops 1; cl_detaildist 8592`) on every class spawn went unnoticed until `pl_thundermountain` triggered **`181,000,000` `CDetailObjectSystem::EnumerateLeaf` calls (`3,331/frame`, `game/client/detailobjectsystem.cpp:2710`)**, burning **`0.545 ms/f` (`20.8%` of the entire frame!)**. Aliasing `detail_props_override` eliminates all `0.545 ms/f` cleanly, alongside physics props, ropes, and global bump/specular/phong passes. |
| **Cleanmaxx Clarity & Decals** | `r_renderoverlayfragment 0`, `r_decals 0`, `mp_decals 0`, `r_drawmodeldecals 0`, `r_drawbatchdecals 0`, `r_decalstaticprops 0`, `pyro_vignette 0`, `pyro_dof 0`, `mat_colorcorrection 0`, `mat_motion_blur_enabled 0`, `r_dynamic 0`, `muzzleflash_light 0`, `r_drawflecks 0`, `cl_ejectbrass 0`, `cl_show_splashes 0`, `cl_burninggibs 0`, `tf_particles_disable_weather 1`, `cl_notifications_show_ingame 0`, `tf_contract_* 0`, `cl_disablehtmlmotd 1`, `hud_achievement_count 0` | Kills `DispInfo_DrawDecals`, `info_overlay` map grime (optional: set `r_renderoverlayfragment 1` if you want cap-zone floor lines—Pack 4 still blanks stains/posters selectively!), dynamic muzzle lights, brass/flecks/splashes/weather, and contract/notification HUD overhead. |

---

## 10. Dead Ends, Source Myths & Lessons Learned

Reading `tf2_src` and running paired `--vprof` A/B benchmarks disproved several common TF2 optimization myths and revealed subtle pitfalls worth documenting:

1. **Myth: "`anim_3wayblend 0` boosts FPS."**
   - **Fact**: In `public/bone_setup.cpp:2073-2090`, `!anim_3wayblend.GetBool()` executes **4** `CalcAnimation()` + **3** `BlendBones()` calls (bilinear interpolation), whereas `anim_3wayblend 1` executes **3** `CalcAnimation()` calls (barycentric triangle interpolation). **`anim_3wayblend 1` is strictly faster.**
2. **Myth: "`r_threaded_client_shadow_manager 1` multithreads shadows."**
   - **Fact**: In `game/client/clientshadowmgr.cpp:4008`, Valve literally commented it out:
     ```cpp
     m_bThreaded = false;//( r_threaded_client_shadow_manager.GetBool() && g_pThreadPool->NumIdleThreads() );
     ```
     The ConVar is a complete no-op.
3. **Myth: "`r_shadows 0` completely stops `CClientShadowMgr` CPU work."**
   - **Fact**: `CClientShadowMgr::ComputeShadowTextures()` checks `r_shadows == 0` (`clientshadowmgr.cpp:4005`), **but** `CClientShadowMgr::PreRender()` (`line 2871`) and `UpdateShadow()` (`line 3080`) still execute bookkeeping for tracked shadows. That is why setting `STUDIOHDR_FLAGS_DO_NOT_CAST_SHADOWS` in MDLs + `cl_blobbyshadows 1` still saves measurable CPU time.
4. **Pitfall: Using `$alpha 0` to hide full-screen status overlays.**
   - **Fact**: `CRender::ViewDrawFade()` (`engine/gl_rmain.cpp:936`) calls `pFadeMaterial->AlphaModulate(...)`, overriding `$alpha 0` and blinding the screen solid white. Always use **`$no_draw 1`** (`materialsystem/cmaterial.cpp:3065`) on `UnlitGeneric`.
5. **Pitfall: Shifting `mstudiobodyparts_t::base` alone to prevent headless Pyros.**
   - **Fact**: Client-side `RecalculatePlayerBodygroups()` calls `FindBodygroupByName("head")` and writes `1 * base` into `m_nBody` regardless of `base`. And mutating the `"head"` string bytes breaks `pyro.mdl`'s shared attachment[0]. Advancing `sznameindex += 1` + shifting `base` fixes both cleanly.
6. **Pitfall: Rewriting `skybox/*.vmt` to strip keys.**
   - **Fact**: `Sky_HDR_DX9` (`materialsystem/stdshaders/sky_hdr_dx9.cpp:65`) relies on `$hdrbasetexture`; modifying sky VMTs causes crashes/broken skies. Flatten skybox VTFs only.
7. **Pitfall: Separate `$selfillummask` texture on brightskin players.**
   - **Fact**: Doubling texture binds per player drawcall cost **`-3.84 FPS`** on `swift.dem`. Packing the glow weight into DXT5 `$basetexture` alpha yields the exact same visual look with 1 bind.
8. **Pitfall: Leaving `water=ultra` or `props=ultra` in `mastercomfig`'s `modules.cfg` without locking override aliases.**
   - **Fact**: `mastercomfig`'s `run_game_overrides` re-executes `cheap_water_override` and `detail_props_override` on map load/class spawn, silently stomping `autoexec.cfg`—cutting 0.1% lows by `42%` on `koth_suijin` (`CAboveWaterView`) and costing `0.545 ms/f` (`20.8%` of the frame) on `pl_thundermountain` (`CDetailObjectSystem::EnumerateLeaf`) unless both aliases are locked in `overrides/autoexec.cfg`.
9. **Myth: "Lowering resolution or `mat_picmip` fixes TF2 FPS on modern GPUs."**
   - **Fact**: Dropping `mat_viewportscale 0.25` (1/16th pixel count!) gained only **`+0.6%`** (`562.89 → 566.22 FPS`, `exp-01`), and `mat_picmip 0` (`exp-04`), `phong=off` (`exp-06`), decorative props (`exp-13`), and soundscripts (`exp-14`) all measured `<0.8%` / noise. TF2 is ~99% CPU-bound on modern GPUs.
10. **Myth: "More `-threads` or `mat_queue_mode 0` improves TF2 frame pacing."**
    - **Fact**: Setting `-threads 6` + `r_queued_*` on baseline **regressed** FPS by **`-1.7%`** (`562.89 → 553.29 FPS`, `exp-02`) from worker-thread contention. Meanwhile `mat_queue_mode 0` lost **`-171.7 FPS`** vs `mat_queue_mode 2` (`1,640.72` vs `1,812.37 FPS`, `exp-41`)—confirming `mat_queue_mode 2` is essential.
11. **Pitfall: Changing `mstudiobodyparts_t::nummodels` inside `.mdl` files.**
    - **Fact**: Setting `nummodels = 1` without regenerating matching `.dx90.vtx` files crashes `studiorender.so` (`exp-30f`). Keep `nummodels` untouched and use `sznameindex + 1` + `base` shift instead.
12. **Rejected Trade-off: `mat_forcehardwaresync 0`.**
    - **Fact**: Allowing the CPU to queue buffered frames ahead of the GPU can inflate average FPS slightly (`+3.9 FPS` in `exp-05`), but adds input-to-photon latency. Never enabled in this pack.

---

## 11. Benchmarking Methodology, Isolated Ablations & VPROF Breakdown

All numbers in [`README.md`](README.md) were measured on **Gentoo Linux (`x86_64`, Ryzen 7 7800X3D, RX 9070 XT)** at native **2560×1440** with `mat_forcehardwaresync 1` and real low-latency PipeWire audio mixing, using [`tf2bench`](https://github.com/Naxeron/tf2bench):

- **Paired `--vprof` A/B runs**: Used during discovery to pinpoint exact C++ function self-time, call counts, and peak spikes (`_Host_RunFrame`, `ApplySchemeSettings`, `Mat_ThreadedEndframe`, `MaintainSequenceTransitions`, `CAboveWaterView`, `DAS_CheckNewRoomDSP`).
- **2-pass un-instrumented live-install runs**: Used for final headline FPS/frametime verification without VPROF instrumentation overhead.
- **Demo suite**:
  - `sbmrk24.dem` (`pl_barnblitz`, 24p benchmark baseline)
  - `sbmrk.dem` (`pl_thundermountain`, 100p extreme CPU stress test)
  - `suijin.dem` (`koth_suijin`, live 2026 EU Casual worst-case PVS + water)
  - `swift.dem` (`pl_swiftwater_final1`, live 2026 EU Casual 24p Payload)
  - Live 2026 EU Casual "boss" windows (60 s worst-case teamfights): `pl_embargo`, `pl_patagonia`, `pl_citadel`

### Isolated Per-Module Ablation (`sbmrk24.dem`, Native 1440p, `mat_forcehardwaresync 1`)

Each layer tested **individually** over the already-optimized `mastercomfig 9.100.1` baseline (`exp-00`), before combining them into the daily-driver stack:

| Exp | Isolated Layer Tested | Avg FPS | vs Base | 1% Low | 0.1% Low | p99 ms | Max ms |
|---|---|---:|---:|---:|---:|---:|---:|
| `exp-00` | Optimized `mastercomfig 9.100.1` baseline | `562.89` | — | `296.4` | `241.4` | `3.07` | `8.08` |
| `exp-01` | `mat_viewportscale 0.25` (1/16th pixels — CPU-bound proof) | `566.22` | `+0.6%` | `296.8` | `240.4` | `3.05` | `8.00` |
| `exp-02` | `-threads 6`, `r_queued_*`, `r_dopixelvisibility 0` | `553.29` | **`-1.7%`** | `292.3` | `236.7` | `3.12` | `8.26` |
| `exp-03` | `r_occlusion 0` solo | `571.38` | `+1.5%` | `298.6` | `238.9` | `3.03` | `8.08` |
| `exp-19` | Zero-Flex + Zero-Jiggle Player/Weapon MDLs solo | `575.54` | `+2.3%` | `301.4` | `245.1` | `3.02` | `8.19` |
| `exp-18` | Stripped Model/Player VMTs (keeping `spy_invis`) solo | `599.56` | **`+6.5%`** | `323.8` | `257.3` | `2.81` | `7.98` |
| `exp-08` | Ultra 0-BP Null Cosmetics solo | `608.25` | **`+8.1%`** | `334.0` | `265.9` | `2.74` | `7.83` |
| `exp-17` | Clean-Comp DMX-GC'd Particles solo | `619.56` | **`+10.1%`** | `333.4` | `278.4` | `2.76` | **`4.84`** |
| `exp-21` | Combined Daily-Driver Stack v2 | `736.38` | `+30.8%` | `421.9` | `354.6` | `2.18` | `3.73` |
| `compare` | Combined Daily-Driver Stack v3 (3-pair randomized A/B) | `816.79` | `+44.8%` | `457.6` | `370.0` | `1.99` | `3.69` |
| `exp-57` | Combined Daily-Driver Stack v5 (2-pass mean) | **`850.77`** | **`+50.8%`** | **`485.3`** | **`395.8`** | **`1.88`** | **`3.73`** |

### VPROF Main-Thread Budget Breakdown (`CEngine::Frame`, `ms/frame` on `sbmrk24.dem`)

| Engine Scope (`ms` / real frame) | Baseline | Daily v3 | WR v5 (`1,812 FPS`) | WR v10 (`2,131 FPS`) | Total Cut |
|---|---:|---:|---:|---:|---:|
| **Total `CEngine::Frame`** | **`1.617`** | `1.131` | `0.489` | **`0.422`** | **`-73.9%`** |
| `CViewRender::RenderView` (inc) | `0.625` | `0.418` | `0.140` | **`0.130`** | **`-79.2%`** |
| `C_BaseAnimating::SetupBones` (inc) | `0.362` | `0.199` | `0.000` | **`0.000`** | **`-100%`** |
| `ParticleMgr()->Simulate` (inc) | `0.202` | `0.055` | `0.023` | **`0.002`** | **`-99.0%`** |
| `UpdateClientSideAnimations` (inc) | `0.118` | `0.104` | `0.077` | **`0.070`** | **`-40.7%`** |
| `Client SimulateEntities` (inc) | `0.095` | `0.088` | `0.071` | **`0.057`** | **`-40.0%`** |
| `VGui_DrawHud` (inc) | `0.081` | `0.042` | `0.016` | **`0.015`** | **`-81.5%`** |
| `CClientLeafSystem::PreRender` (self) | `0.068` | `0.072` | `0.024` | **`0.023`** | **`-66.2%`** |
| `CEngineVGui::Simulate` (inc) | `0.044` | `0.036` | `0.032` | **`0.026`** | **`-40.9%`** |
| `CClientShadowMgr::PreRender` (self) | `0.035` | `0.028` | `0.020` | **`0.019`** | **`-45.7%`** |
| `COcclusionSystem::IsOccluded` (self) | `0.030` | `0.000` | `0.000` | **`0.000`** | **`-100%`** |

### Key Daily-Driver Milestones Across Iterations

| Stack Version | Headline Engineering Change | Verified Impact |
|---|---|---|
| **Baseline** (`mastercomfig 9.100.1`) | Config-only optimization | `sbmrk24.dem`: `564.16 FPS` avg, `294.2` 1% low, `238.6` 0.1% low, `8.21 ms` max |
| **Stack v1–v5** | Ultra 0-BP no-hats, 0-IK/flex/jiggle MDLs, DMX-GC'd PCFs, stock flat world/props, `STUDIO_SNAP`, `DAS_CheckNewRoomDSP` off, `r_lod 6`, lean `technohud` | `sbmrk24.dem`: **`850.77 FPS`** (`+50.8%`), **`485.3`** 1% low (`+65%`), **`395.8`** 0.1% low (`+66%`), `3.73 ms` max (`-54%`) |
| **Stack v6** | Locked `detail_props_override` (killing `181M` grass calls), `tf_clientsideeye_lookats 0`, dead-bone `BONE_USED_BY_BONE_MERGE` trimming (`-7.4%` `StandardBlendingRules`), `anim_3wayblend 1`, `r_worldlightmin` | 100p `sbmrk.dem`: `+110.57 FPS` (`+35.4%` vprof A/B) → **`467.76 FPS`** avg un-instrumented (above 360 Hz in a 100-player server!) |
| **Stack v7** | Dual-pass `CAboveWaterView` killed, BSP `LUMP_PAKFILE` Pass C across 243 maps, 50% VGUI preload dedup, Medic hose fix | `suijin.dem`: **`+42.3%`** 0.1% low (`212.5 → 302.3` vprof), `843.88 FPS` un-instrumented (`492.4` 1% low) |
| **Stack v8 / v8.1** | `sznameindex+1` Pyro-head bodygroup fix, Quake brightskins + triangle-exact 2-tone heads + single-bind DXT5 alpha self-illum | `swift.dem`: `+3.84 FPS` recovery over 2-bind `$selfillummask` (`846.48 FPS` avg) |
| **Stack v9** | Zero-refract `pin_to_sibling` Sniper No-Scope, `$no_draw 1` overlays/glare, surgical zero-smoke explosions / translucent Pyro flames / minimal burning embers, Quake-muted world + matte skybox, neon stickies/pipes/buildings | Zero regression (`845.84 FPS` avg, `353.1` 0.1% low on `swift.dem`) with massive visual clarity upgrade |
| **Stack v10** | **1440p `CTFTeamStatus` `181/4/1` zero-hitch geometry fix**, full BSP custom-model flattening (`+981` VMTs), `47` BSP `$forcecheap 1` water VMTs, ambient smoke & `pl_embargo` `$no_draw`, `r_flashlight*` cull | **`pl_patagonia` max `-59.1%`** (`14.36 → 5.87 ms`), **`pl_citadel` max `-50.2%`** (`12.68 → 6.31 ms`), **`swift.dem` 0.1% low `+39.8 FPS` → `392.9 FPS`** (above 360 Hz even at the 0.1% tail!) |

---

## 12. Bonus: How Far Can `sv_cheats 0` Go? The `2,198 FPS` Theoretical Ceiling

> **Research-only note**: None of the extreme unplayable tricks below are shipped in `tf2-daily-fps-pack`. We ran a separate `sv_cheats 0` "world-record ceiling" study alongside the daily-driver work specifically to map Source's absolute main-thread floor—and several of its safe discoveries (`STUDIO_SNAP`, clearing `STUDIO_LOOPING`, `r_worldlightmin`, `cl_blobbyshadows 1`, `r_fastzreject 0`, `dsp_room 0`, `$no_draw 1` clean overrides) were backported directly into the playable daily-driver pack.

Using an unmodified TF2 binary with `sv_cheats 0` and real-time MangoHud frame capture on the same 7800X3D + RX 9070 XT:

| Ceiling Tier (`sv_cheats 0`) | Resolution | Benchmark | Avg FPS | 1% Low | 0.1% Low | p99 ms |
|---|---|---|---:|---:|---:|---:|
| **Baseline (`mastercomfig 9.100.1`)** | `2560×1440` | `sbmrk24.dem` (24p) | `564.16` | `294.2` | `238.6` | `3.08` |
| **WR Tier 1 (Native Fullscreen 1440p)** | `2560×1440` | `sbmrk24.dem` (24p) | **`1,548.52`** (`2.74×`) | `876.4` | `685.6` | `1.02` |
| **WR Tier 2 (Standard 4:3 `640×480`)** | `640×480` | `sbmrk24.dem` (24p) | **`1,605.49`** (`2.85×`) | `891.4` | `691.9` | `0.99` |
| **WR Tier 3 (v11c 2-Pass Peak)** | `1×1440` | `sbmrk24.dem` (24p) | **`2,194.83`** *(peak `2,198.31`, `3.90×`)* | **`1,196.8`** *(peak `1,202.8`)* | **`862.0`** *(peak `867.3`)* | **`0.72`** |
| **WR Tier 3 (v11c 100-Player Peak)** | `1×1440` | `sbmrk.dem` (100p) | **`1,160.13`** | **`520.7`** | **`376.1`** | **`1.60`** |

Five extra Source Engine mechanics uncovered at the ceiling:

1. **Spatial-Partition & Interpolation-Array Elimination (`c_baseanimating.cpp:1165, 1261-1284`)**:
   - `C_BaseAnimating::OnNewModel()` sets `EFL_USE_PARTITION_WHEN_NOT_SOLID` whenever `hdr->GetNumAttachments() != 0` (`c_baseanimating.cpp:1165`), keeping non-solid models in the spatial partition tree every frame. Zeroing `numlocalattachments` (`+240`), `numlocalposeparameters` (`+300`), `numbonecontrollers` (`+164`), and `keyvaluesize` (`+316`, skipping `DelayedInitModelEffects()` KeyValues parsing at `c_baseanimating.cpp:1273-1284`) across all `14,682` MDLs cut 100-player `Client Thinks` by **`-34%`** (`0.099 → 0.065 ms/f`) and added **`+113.8 FPS`** on 24p.
2. **In-Place 0-BP + `STUDIO_ACTIVITY` Model Collapse**:
   - Setting `STUDIO_ACTIVITY | STUDIO_SNAP` (`public/studio.h:2984`, skipping runtime activity lookups at `public/studio.cpp:1650`), `fps = 0.0`, and `STATIC_PROP` across player models dropped `SetupBones` from `0.203 → 0.000 ms/f` (`-100%`) while preserving multi-sequence weapon/buildable tables to cut console error spam by `99.4%`.
3. **Zero-Persistence Particle Extinction**:
   - Retiring all 136 PCFs (`emitters = []`, `initial_particles = 0`) dropped `CParticleMSG::UpdateNewEffects` to `0.000 ms/f` (`0.0` simulated particles/frame).
4. **Narrow-Frustum Aspect Culling (`-windowed -noborder -w 1 -h 1440` + `fov_desired 20`)**:
   - TF2's `ScaleFOVByWidthRatio()` (`game/client/view.cpp:1000`) scales horizontal FOV by aspect ratio without a 640px clamp, collapsing horizontal FOV to `0.056°` and cutting `CViewRender::RenderView` from `0.625 → 0.130 ms/f` (`+580 FPS` over native 1440p).
5. **Thread-Pool Pruning & 7800X3D `prefcore` Affinity**:
   - Once bones/particles/models are zeroed, `-threads 1`, `r_threaded_particles 0`, `r_queued_* 0`, `studio_queue_mode 0`, and `dxvk.numCompilerThreads=1` eliminate idle worker futex wakeups while keeping `mat_queue_mode 2`. Pinning to the top-4 AMD `prefcore` physical cores (`taskset -c 1,3,5,7`) + `MESA_VK_WSI_PRESENT_MODE=mailbox` (`+49 FPS` in windowed non-direct-scanout mode) hit the **`2,198.31 FPS`** peak (`0.422 ms/f` main thread).
