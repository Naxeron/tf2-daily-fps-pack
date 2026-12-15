# TF2 Casual Daily-Driver FPS Pack (Stack v12)

A stdlib-only Python builder and pre-built asset, HUD, and config pack for **Valve Casual (`sv_pure 1`)**, designed for [`casual-pre-loader`](https://github.com/Naxeron/casual-pre-loader) (Wine-free, zero QuickPrecache).

Every change is verified against Valve's Source Engine C++ ([`tf2_src`](https://github.com/OthmanAba/TeamFortress2/tree/master/tf2_src) / [`source-sdk-2013`](https://github.com/ValveSoftware/source-sdk-2013)) and benchmarked in isolation with [`tf2bench`](https://github.com/Naxeron/tf2bench) — no placebo ConVars and no latency-adding shortcuts.

> **Technical deep dive:** Read [`OPTIMIZATIONS.md`](OPTIMIZATIONS.md) for C++ citations, VPROF & custom `client.so` profiling data, full ablation tables, Stack v11/v12 breakdowns, and ConVars we audited and removed.

## Benchmarks

Measured at native `2560×1440` with `mat_forcehardwaresync 1` and real audio (`snd_mixahead 0.025`) vs. vanilla `mastercomfig 9.100.1 low` (Stack v11 full-stack captures):

| Demo | Vanilla `mc low` | Full Stack | Avg Gain | 1% Low | 0.1% Low | Max Frame |
|---|---:|---:|---:|---:|---:|---:|
| `sbmrk24.dem` (Barnblitz, 24p) | 545 FPS | **832 FPS** | **+52.6%** | 271 → 457 (+69%) | 215 → 354 (+65%) | 9.4 → 8.8 ms |
| `swift.dem` (Swiftwater, live Casual) | 536 FPS | **830 FPS** | **+55.0%** | 320 → 520 (+62%) | 261 → 409 (+57%) | 9.2 → 8.5 ms |
| `suijin.dem` (Suijin, heavy water) | 529 FPS | **819 FPS** | **+55.0%** | 294 → 491 (+67%) | 216 → 366 (+70%) | 10.3 → 5.6 ms |
| `pl_embargo` (60s teamfight) | 500 FPS | **732 FPS** | **+46.2%** | 260 → 388 (+49%) | 193 → 255 (+32%) | 5.9 → 4.3 ms |

**Stack v12** adds another **+1.6% to +2.1% avg FPS** in paired A/B tests (`swift.dem`: 859 → 873 FPS, `sbmrk24.dem`: 874 → 892 FPS, measured with `--mute`), eliminates `5.6–6.0 ms` Casual join/leave HUD spikes (+19.2 FPS 0.1% low with Match HUD enabled), fixes `pLinearBones` & bone-merge skeleton escalations, and restores crisp RED/BLU/Dispenser Medigun beams.

## Packages

Pre-built packages live in `dist/` (and `dist/zips/` for direct import). Solo gains are measured on `sbmrk24.dem` vs. vanilla `mastercomfig low`.

| Package | Install As | Solo Impact | What It Does |
|---|---|---:|---|
| `tf2fps_01_nohats_ultra` | Addon (`Model`) | +55 FPS (+10.1%) | Replaces cosmetics, festivizers, and gibs with zero-bodypart null models while keeping gameplay wearables and shoe-hiding cosmetics intact. |
| `tf2fps_02_players_weapons_materials` | Addon (`Skin`) | +58 FPS (+10.7%) | Patches player/weapon MDLs (no flex/jiggle/IK, dead-bone & bone-merge fixes, stock bodygroup locks), strips heavy VMTs, and forces cheap water (+12 FPS on water maps). |
| `tf2fps_03_clean_comp_particles` | Particles | +76 FPS (+13.9%) | DMX-compiled, garbage-collected PCFs with clutter retired, 52-ray collision bugs fixed, clear Medigun beams, and zero-smoke explosions. |
| `tf2fps_04_flat_world_props` | Addon (`Texture`) | +3 FPS (+0.5%) | Muted Quake-style flat world, props, and dark skybox for target contrast (and lower VRAM load on modest GPUs). |
| `!00_tf2fps_stock_hud_fixes` | `tf/custom/` | Kills HUD spikes | Standalone Stock Valve HUD fixes (`sv_pure 2` safe): resolution-adaptive constant-width Casual TeamStatus, zero-refract Sniper scope, and trimmed invisible/freeze panels. |
| `!00_tf2fps_lean_technohud` | `tf/custom/` | +14 FPS vs. stock | Non-destructive `technohud` override with all Stock HUD fixes plus stripped animations and 26 disabled heavy/shadow subpanels (-56% max spike on `pl_patagonia`). |
| `tf2fps_06_quake_brightskins` | Addon (`Skin`) | 0% (+4.6 on `swift`) | *Optional.* High-contrast team-neon player, projectile, and building skins with working ÜberCharge fade flashing. |
| `modules_fps_overrides.cfg` | `modules.cfg` | +1.0% + uncapped | Audited `mastercomfig` module overrides beyond `low` (`shadows=off`, `water=very_low`, `lighting=very_low`, `effects=very_low`, `sheens_speed=off`, `fpscap=unlimited`, clutter modules, and preset-independent safety locks). |
| `autoexec_fps_overrides.cfg` | `autoexec.cfg` | +36 FPS (+6.5% combined) | Minimal verified ConVar deltas that `mastercomfig` modules don't expose or invert (`anim_3wayblend 1`, `r_occlusion 0`, `r_staticprop_lod 4`, `cl_new_impact_effects 1`, decals off), plus optional toggles. |
| `launch_options.txt` | Steam Launch Options | +1.2% FPS / -116 ms boot | C++/live-binary-verified launch flags (`-vulkan`, `-novid`, `-nojoy`, `-nosteamcontroller`, `-nohltv`, `-nostartupsound`, `-precachefontchars`, `-softparticlesdefaultoff`, `-particles 1`), zero dead/placebo flags. |

## Installation

Requires **`mastercomfig`** (any preset; `modules_fps_overrides.cfg` locks the optimal FPS modules) and **[`casual-pre-loader`](https://github.com/Naxeron/casual-pre-loader)**.

1. **Preloader packages:** Import the archives from `dist/zips/` into `casual-pre-loader` (`tf2fps_01`, `02`, `04`, and optional `06` as **Addons**; `tf2fps_03` as **Particles**) and run **Install**.
2. **HUD fixes:** Copy **either** `dist/!00_tf2fps_stock_hud_fixes` (Stock HUD) **or** `dist/!00_tf2fps_lean_technohud` (`technohud`) into `tf/custom/`.
3. **mastercomfig modules:** Copy or append `dist/modules_fps_overrides.cfg` to `tf/cfg/overrides/modules.cfg`.
4. **ConVars:** Append `dist/autoexec_fps_overrides.cfg` to `tf/cfg/overrides/autoexec.cfg`.
   - *Optional:* Uncomment `match_hud=off` in `modules.cfg` and `tf_use_match_hud 0` in `autoexec.cfg` if you don't use the top Casual portrait bar (+25 FPS avg / +33 FPS 0.1% low on `swift.dem`).
5. **Steam Launch Options:** Copy the appropriate line from `dist/launch_options.txt` into TF2's Steam Launch Options (Linux Vulkan + preloader):
   ```text
   -vulkan -novid -nojoy -nosteamcontroller -nohltv -nostartupsound -precachefontchars -softparticlesdefaultoff -particles 1 +exec w/config.cfg
   ```

## Rebuilding After a TF2 Update

Requires only Python 3 (stdlib-only, no pip packages):

```sh
python3 build_pack.py
```

Common flags:
- `--tf-dir /path/to/tf` — non-default TF2 install path
- `--out /path/to/out` — custom output directory
- `--screen-height 1200` — target display height in px for `CTFTeamStatus` geometry (auto-detected from TF2 videoconfig, fallback `1440`)
- `--include-cosmetic-vmts` — include cosmetic VMTs in Package 2 (only needed if using Package 2 without Package 1)
- `--no-zips` — skip generating `dist/zips/` archives

## Guarantees & Trade-Offs

**Preserved:**
- **Minimum input latency:** `mat_forcehardwaresync 1` stays enabled (no extra queued frames) and real audio mixing stays on.
- **Fair play:** Zero `$ignorez` wallhacks; fences, grates, glass, foliage, payload carts, signs, and gameplay overlays stay intact.
- **Competitive clarity:** Spy cloak shimmer, vanilla `disguise.pcf` smoke, ÜberCharge fade-out flashing (even with bumpmaps/phong off), clear RED/BLU/Dispenser heal beams, and merc feet / disguised-Spy tells all work properly.

**Intentional minor trade-offs:**
- `HudWeaponSelection` is hidden off-screen (assumes `hud_fastswitch 1`; Engineer PDA and Spy Disguise menus stay intact).
- Payload cart / Mini-Sentry flashing light sprites (`cart_flashinglight*`) and 3D overhead Medic-call bubbles (`speech_mediccall*`) are retired (Mini-Sentry beacon/beep and the 2D Medic caller HUD arrow remain intact).
- `autoexec_fps_overrides.cfg` disables decals (`r_decals 0`, `mp_decals 0`); comment those lines out if you want sprays or bullet holes.
