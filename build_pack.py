#!/usr/bin/env python3
"""Standalone pure-Python builder for TF2 Casual Daily-Driver Stack v12 (casual-pre-loader ready).

Zero third-party dependencies (Python 3.11+ stdlib only). Every binary patch and ConVar is backed
by exact Source Engine (`tf2_src` / `source-sdk-2013`) citations, instrumented custom `client.so`
per-stage/HUD/particle/model X-ray traces, and isolated `tf2bench` ablations against vanilla
`mastercomfig 9.100.1 low` (see `OPTIMIZATIONS.md`).

Generates self-contained addon folders and ready-to-import `.zip` archives under `dist/`:

  1. tf2fps_01_nohats_ultra               (Addon: 0-BP/0-bbox/__null__/STATIC_PROP/0-fps/0-aux-headers cosmetics,
                                           festivizers, gibs; preserves gameplay wearables & Scout/Demo shoe cosmetics)
  2. tf2fps_02_players_weapons_materials  (Addon: co-packaged 0-IK/flex/proc-bone + STUDIO_SNAP + dead-bone-trimmed +
                                           CBoneMergeCache 0x0007ff00-escalation-fixed [w/ synced pLinearBones] +
                                           1-bone identity STATIC_PROP w_model MDLs + locked stock bodygroups +
                                           stripped VMTs keeping spy_invis & Uber InvulnLevel Fresnel flashing +
                                           $no_draw overlays/glare/smoke/BSP-clutter + $forcecheap 1 stock & BSP water)
  3. tf2fps_03_clean_comp_particles       (Particles: 135 DMX-GC'd PCFs, 0 VPK overflows, disguise.pcf untouched
                                           for casual-pre-loader anti-cheat compatibility; instant-retire
                                           speechbubbles/teleported_fx + surgical combat-PCF clutter retirement
                                           [killstreak_t*, achieved, taunt_*, cart_flashinglight*, speech_mediccall*] +
                                           fixed medicgun_beam.pcf RED/BLU/Dispenser beams; zero-smoke explosions)
  4. tf2fps_04_flat_world_props           (Addon: CleanTF2+-style Quake-contrast muted flat world & static props,
                                           matte dark-slate skybox, selective stock+BSP grime removal & BSP-packed
                                           map/custom-model textures using 136-byte 4x4 DXT1 VTFs + stripped VMTs)
  5a. !00_tf2fps_stock_hud_fixes          (HUD override for Stock Valve HUD: resolution-adaptive CTFTeamStatus
                                           zero-hitch + constant-width 10/11/12p Casual fix + zero-refract No-Scope &
                                           off-screen HudWeaponSelection [hud_fastswitch 1] + 0x0 FreezePanel itempanel
                                           [kills 300-400us spikes] + hidden RankUp* labels)
  5b. !00_tf2fps_lean_technohud           (HUD override for technohud: all Stock HUD fixes + stripped looping animations,
                                           invisible alpha=0 HitMarker disabled, and all heavy/duplicate shadow panels)
  6. tf2fps_06_quake_brightskins          (Optional Addon: Quake High-Contrast Team Neon + Hybrid 80% DXT5 alpha
                                           self-illum brightskins across all 9 classes w/ triangle-exact 2-tone heads,
                                           working Uber Fresnel fade-flashing, plus neon Stickies/Pipes/Buildings)
  7. modules_fps_overrides.cfg            (Audited mastercomfig modules.cfg overrides beyond preset `low`, locking
                                           run_game_overrides and lifting the default fpscap=400 ceiling)
  8. autoexec_fps_overrides.cfg           (Minimal, zero-config-dump ConVar deltas that mastercomfig modules do not
                                           expose or set to inverted values)
  9. launch_options.txt                   (C++/binary-verified Steam launch options for Linux Vulkan & Windows DX9,
                                           minus dead/placebo flags)

100% Wine-free: 0 QuickPrecache triggers across all packages.
Re-run `python3 build_pack.py` after any Valve TF2 update to regenerate fresh packs.
"""

from __future__ import annotations

import argparse
import colorsys
import json
import re
import shutil
import struct
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path

# ---------------------------------------------------------------------------
# Minimal read-only VPK v1/v2 reader (stdlib only)
# ---------------------------------------------------------------------------

VPK_SIGNATURE = 0x55AA1234


class VpkReader:
    def __init__(self, dir_vpk: Path) -> None:
        self.dir_vpk = dir_vpk
        stem = dir_vpk.name
        if not stem.endswith("_dir.vpk"):
            raise ValueError(f"Expected *_dir.vpk, got {dir_vpk}")
        self._prefix = dir_vpk.parent / stem[:-8]
        self._entries: dict[str, tuple[int, int, int, bytes]] = {}
        self._archive_handles: dict[int, object] = {}
        self._parse_directory()

    def _read_cstr(self, buf: bytes, pos: int) -> tuple[str, int]:
        end = buf.index(b"\0", pos)
        return buf[pos:end].decode("utf-8", errors="replace"), end + 1

    def _parse_directory(self) -> None:
        raw = self.dir_vpk.read_bytes()
        sig, ver, tree_size = struct.unpack_from("<III", raw, 0)
        if sig != VPK_SIGNATURE or ver not in (1, 2):
            raise ValueError(f"Unsupported VPK header in {self.dir_vpk}")
        header_len = 12 if ver == 1 else 28
        pos = header_len
        tree_end = header_len + tree_size
        data_base = tree_end
        while pos < tree_end:
            ext, pos = self._read_cstr(raw, pos)
            if not ext:
                break
            while pos < tree_end:
                directory, pos = self._read_cstr(raw, pos)
                if not directory:
                    break
                while pos < tree_end:
                    name, pos = self._read_cstr(raw, pos)
                    if not name:
                        break
                    _crc, preload_bytes, arch_idx, entry_off, entry_len, term = struct.unpack_from("<IHHIIH", raw, pos)
                    pos += 18
                    if term != 0xFFFF:
                        raise ValueError(f"Corrupt VPK entry terminator for {directory}/{name}.{ext}")
                    preload = raw[pos:pos + preload_bytes]
                    pos += preload_bytes
                    rel_dir = "" if directory == " " else f"{directory}/"
                    rel_ext = "" if ext == " " else f".{ext}"
                    full = f"{rel_dir}{name}{rel_ext}".lower()
                    actual_off = (data_base + entry_off) if arch_idx == 0x7FFF else entry_off
                    self._entries[full] = (arch_idx, actual_off, entry_len, preload)

    def names(self) -> list[str]:
        return list(self._entries.keys())

    def has(self, rel_path: str) -> bool:
        return rel_path.lower() in self._entries

    def read(self, rel_path: str) -> bytes:
        arch_idx, off, length, preload = self._entries[rel_path.lower()]
        if length == 0:
            return preload
        fh = self._archive_handles.get(arch_idx)
        if fh is None:
            path = self.dir_vpk if arch_idx == 0x7FFF else Path(f"{self._prefix}_{arch_idx:03d}.vpk")
            fh = path.open("rb")
            self._archive_handles[arch_idx] = fh
        fh.seek(off)
        return preload + fh.read(length)

    def read_text(self, rel_path: str) -> str:
        return self.read(rel_path).decode("utf-8", errors="replace")

    def close(self) -> None:
        for fh in self._archive_handles.values():
            fh.close()
        self._archive_handles.clear()


# ---------------------------------------------------------------------------
# Pure-Python VTF average-color extractor & 1x1 flat VTF v7.2 encoder
# ---------------------------------------------------------------------------

TEXTUREFLAGS_NORMAL = 0x00000080
TEXTUREFLAGS_ONEBITALPHA = 0x00001000
TEXTUREFLAGS_EIGHTBITALPHA = 0x00002000
TEXTUREFLAGS_ENVMAP = 0x00004000
TEXTUREFLAGS_RENDERTARGET = 0x00008000
TEXTUREFLAGS_DEPTHRENDERTARGET = 0x00010000


def _decode_rgb565(c: int) -> tuple[int, int, int]:
    return (((c >> 11) & 31) * 255 // 31, ((c >> 5) & 63) * 255 // 63, (c & 31) * 255 // 31)


def vtf_is_flattenable_opaque(
    raw: bytes, *, allow_alpha_mask: bool = False, allow_normal_flag: bool = False
) -> bool:
    """True if VTF is a normal 2D non-cubemap texture safe to flatten."""
    if len(raw) < 64 or raw[:4] != b"VTF\0":
        return False
    _vmaj, _vmin, _hsz, _w, _h, flags, frames = struct.unpack_from("<IIIHHIH", raw, 4)
    if frames > 1:
        return False  # keep animated textures (e.g. screens/scrolls) untouched
    disallowed = TEXTUREFLAGS_ENVMAP | TEXTUREFLAGS_RENDERTARGET | TEXTUREFLAGS_DEPTHRENDERTARGET
    if not allow_normal_flag:
        disallowed |= TEXTUREFLAGS_NORMAL
    if not allow_alpha_mask:
        disallowed |= TEXTUREFLAGS_ONEBITALPHA | TEXTUREFLAGS_EIGHTBITALPHA
    if flags & disallowed:
        return False
    return True


def vtf_has_alpha_flags(raw: bytes) -> bool:
    """True if VTF header advertises ONEBITALPHA or EIGHTBITALPHA."""
    if len(raw) < 64 or raw[:4] != b"VTF\0":
        return True
    flags = struct.unpack_from("<I", raw, 20)[0]
    return bool(flags & (TEXTUREFLAGS_ONEBITALPHA | TEXTUREFLAGS_EIGHTBITALPHA))


def _encode_rgb565(r: int, g: int, b: int) -> int:
    return ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)


# Quake-contrast matte dark-slate skybox color (r_fastsky 1 aesthetic: neon RED/BLU jumpers pop cleanly)
QUAKE_SKYBOX_RGB = (28, 32, 42)
QUAKE_SKYBOX_REFL = tuple((c / 255.0) ** 2.2 for c in QUAKE_SKYBOX_RGB)


def desaturate_quake_world(r: int, g: int, b: int) -> tuple[int, int, int, tuple[float, float, float]]:
    """Transform a world/prop average sRGB color into a Quake-contrast muted palette:
    keeps ~22% saturation (subtle RED/BLU base identity) and maps luminance cleanly into [0.16, 0.62]
    so bright neon mercs & gold/ice-cyan heads pop off every wall, floor, and snowbank with zero glare."""
    h, l, s = colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)
    s_new = s * 0.22
    l_new = 0.16 + l * 0.46
    rf, gf, bf = colorsys.hls_to_rgb(h, l_new, s_new)
    r2 = min(255, max(0, round(rf * 255.0)))
    g2 = min(255, max(0, round(gf * 255.0)))
    b2 = min(255, max(0, round(bf * 255.0)))
    refl = ((r2 / 255.0) ** 2.2, (g2 / 255.0) ** 2.2, (b2 / 255.0) ** 2.2)
    return (r2, g2, b2, refl)


# Zero-draw VMT for invisible overrides (status overlays, legacy muzzleflashes, volumetric glare, grime):
# $no_draw 1 skips ShaderSystem()->DrawElements() in CMaterial::DrawMesh (cmaterial.cpp:3065),
# stays non-Refract (skips UpdateRefractTexture 1440p copies!), and remains invisible even when
# CRender::ViewDrawFade() calls AlphaModulate(1.0) (gl_rmain.cpp:936).
NO_DRAW_VMT = (
    '"UnlitGeneric"\n'
    "{\n"
    '\t"$basetexture" "vgui/white"\n'
    '\t"$no_draw" "1"\n'
    '\t"$translucent" "1"\n'
    '\t"$alpha" "0"\n'
    "}\n"
)


def extract_vtf_avg_color(raw: bytes) -> tuple[int, int, int, tuple[float, float, float]]:
    """Extract average sRGB (r, g, b) from the smallest 1x1 mipmap (or linear->sRGB reflectivity fallback)."""
    vmaj, vmin, hsz, _w, _h, _flags = struct.unpack_from("<IIIHHI", raw, 4)
    refl = struct.unpack_from("<3f", raw, 32)
    (hfmt,) = struct.unpack_from("<i", raw, 52)

    img_off = hsz
    if (vmaj, vmin) >= (7, 3) and len(raw) >= 80:
        (nres,) = struct.unpack_from("<I", raw, 68)
        for i in range(min(nres, 32)):
            rpos = 80 + i * 8
            if rpos + 8 > len(raw):
                break
            tag = raw[rpos:rpos + 3]
            (off,) = struct.unpack_from("<I", raw, rpos + 4)
            if tag == b"\x30\x00\x00":
                img_off = off
                break
    else:
        lfmt, lw, lh = struct.unpack_from("<iBB", raw, 57)
        if lfmt != -1 and lw > 0 and lh > 0:
            bw = max(1, (lw + 3) // 4)
            bh = max(1, (lh + 3) // 4)
            img_off = hsz + bw * bh * 8

    if img_off < len(raw):
        if hfmt == 13 and img_off + 8 <= len(raw):  # DXT1
            c0, c1 = struct.unpack_from("<HH", raw, img_off)
            r0, g0, b0 = _decode_rgb565(c0)
            r1, g1, b1 = _decode_rgb565(c1)
            return ((r0 + r1) // 2, (g0 + g1) // 2, (b0 + b1) // 2, refl)
        if hfmt == 15 and img_off + 16 <= len(raw):  # DXT5
            c0, c1 = struct.unpack_from("<HH", raw, img_off + 8)
            r0, g0, b0 = _decode_rgb565(c0)
            r1, g1, b1 = _decode_rgb565(c1)
            return ((r0 + r1) // 2, (g0 + g1) // 2, (b0 + b1) // 2, refl)
        if hfmt in (0, 1, 2, 3, 12) and img_off + 3 <= len(raw):
            b0, b1, b2 = raw[img_off], raw[img_off + 1], raw[img_off + 2]
            if hfmt in (3, 12):  # BGR888 / BGRA8888
                return (b2, b1, b0, refl)
            return (b0, b1, b2, refl)

    sr = min(255, max(0, round((max(0.0, min(1.0, refl[0])) ** (1.0 / 2.2)) * 255)))
    sg = min(255, max(0, round((max(0.0, min(1.0, refl[1])) ** (1.0 / 2.2)) * 255)))
    sb = min(255, max(0, round((max(0.0, min(1.0, refl[2])) ** (1.0 / 2.2)) * 255)))
    return (sr, sg, sb, refl)


def make_flat_1x1_vtf(r: int, g: int, b: int, refl: tuple[float, float, float]) -> bytes:
    """Encode a 136-byte exact Valve VTF v7.4 4x4 DXT1 texture (3 mips, low-res thumb, CRC).

    Matches Valve's vtex.exe v7.4 binary layout byte-for-byte so Linux 64-bit TF2 & DXVK
    load every flat texture cleanly at all mat_picmip levels.
    """
    c565 = _encode_rgb565(r, g, b)
    dxt1_block = struct.pack("<HHI", c565, c565, 0)  # solid 4x4 DXT1 color block (8 bytes)
    lowres = dxt1_block                              # 4x4 low-res thumbnail (8 bytes)
    highres = dxt1_block * 3                         # 3 mips: 1x1 (8B) + 2x2 (8B) + 4x4 (8B) = 24 bytes
    crc = zlib.crc32(lowres + highres) & 0xFFFFFFFF

    # VTF 7.4 fixed header (80 bytes) + 3-entry resource directory (24 bytes) = headerSize 104:
    # 0..16:  "VTF\0", ver=(7, 4), headerSize=104
    # 16..28: width=4, height=4, flags=0, frames=1, firstFrame=0
    # 28..48: pad(4), reflectivity(3f), pad(4)
    # 48..65: bumpScale=1.0, highResFmt=13(DXT1), mips=3, lowResFmt=13(DXT1), lw=4, lh=4, depth=1
    # 65..80: pad(3), numResources=3, pad(8)
    fixed = struct.pack(
        "<4sIIIHHIHH4x3f4xfiBiBBH3xI8x",
        b"VTF\0", 7, 4, 104,
        4, 4, 0,
        1, 0,
        refl[0], refl[1], refl[2],
        1.0, 13, 3, 13, 4, 4, 1,
        3,
    )
    resdir = struct.pack(
        "<4sI4sI4sI",
        b"\x01\x00\x00\x00", 104,   # VTF_LEGACY_RSRC_LOW_RES_IMAGE at offset 104
        b"\x30\x00\x00\x00", 112,   # VTF_LEGACY_RSRC_IMAGE at offset 112
        b"CRC\x02", crc,            # VTF_RSRC_CRC (RSRCF_HAS_NO_DATA_CHUNK=0x02)
    )
    assert len(fixed) == 80 and len(resdir) == 24
    return fixed + resdir + lowres + highres


TEXTUREFLAGS_POINTSAMPLE = 0x00000001
TEXTUREFLAGS_CLAMPS = 0x00000004
TEXTUREFLAGS_CLAMPT = 0x00000008
TEXTUREFLAGS_NOMIP = 0x00000100
TEXTUREFLAGS_NOLOD = 0x00000200


def make_flat_1x1_bgra_vtf(
    r: int,
    g: int,
    b: int,
    alpha: int,
    refl: tuple[float, float, float],
    thumb_rgb: tuple[int, int, int] | None = None,
    flags: int = (
        TEXTUREFLAGS_POINTSAMPLE
        | TEXTUREFLAGS_CLAMPS
        | TEXTUREFLAGS_CLAMPT
        | TEXTUREFLAGS_NOMIP
        | TEXTUREFLAGS_NOLOD
        | TEXTUREFLAGS_EIGHTBITALPHA
    ),
) -> bytes:
    """Encode a 196-byte exact Valve VTF v7.4 4x4 BGRA8888 texture (3 mips, low-res thumb, CRC).

    Used for stock RGBS compressed HDR skybox textures ($hdrcompressedTexture, sky_hdr_dx9.cpp:226-235).
    """
    tr, tg, tb = thumb_rgb if thumb_rgb is not None else (r, g, b)
    c565 = _encode_rgb565(tr, tg, tb)
    lowres = struct.pack("<HHI", c565, c565, 0)  # 4x4 DXT1 low-res thumbnail (8 bytes)
    px = bytes((b, g, r, alpha))
    # 3 mips smallest-first: 1x1 (4B) + 2x2 (16B) + 4x4 (64B) = 84 bytes
    highres = px * (1 + 4 + 16)
    crc = zlib.crc32(lowres + highres) & 0xFFFFFFFF

    fixed = struct.pack(
        "<4sIIIHHIHH4x3f4xfiBiBBH3xI8x",
        b"VTF\0", 7, 4, 104,
        4, 4, flags,
        1, 0,
        refl[0], refl[1], refl[2],
        1.0, 12, 3, 13, 4, 4, 1,
        3,
    )
    resdir = struct.pack(
        "<4sI4sI4sI",
        b"\x01\x00\x00\x00", 104,
        b"\x30\x00\x00\x00", 112,
        b"CRC\x02", crc,
    )
    assert len(fixed) == 80 and len(resdir) == 24
    return fixed + resdir + lowres + highres


def make_flat_1x1_dxt5_vtf(
    r: int,
    g: int,
    b: int,
    alpha: int,
    refl: tuple[float, float, float],
    flags: int = TEXTUREFLAGS_EIGHTBITALPHA,
) -> bytes:
    """Encode a 160-byte exact Valve VTF v7.4 4x4 DXT5 texture with uniform alpha (for single-bind $selfillum)."""
    c565 = _encode_rgb565(r, g, b)
    dxt1_color = struct.pack("<HHI", c565, c565, 0)
    dxt5_block = struct.pack("<BB6s", alpha, alpha, b"\x00" * 6) + dxt1_color  # 16 bytes
    lowres = dxt1_color         # 4x4 DXT1 low-res thumbnail (8 bytes)
    highres = dxt5_block * 3    # 3 mips: 1x1 (16B) + 2x2 (16B) + 4x4 (16B) = 48 bytes
    crc = zlib.crc32(lowres + highres) & 0xFFFFFFFF

    fixed = struct.pack(
        "<4sIIIHHIHH4x3f4xfiBiBBH3xI8x",
        b"VTF\0", 7, 4, 104,
        4, 4, flags,
        1, 0,
        refl[0], refl[1], refl[2],
        1.0, 15, 3, 13, 4, 4, 1,
        3,
    )
    resdir = struct.pack(
        "<4sI4sI4sI",
        b"\x01\x00\x00\x00", 104,
        b"\x30\x00\x00\x00", 112,
        b"CRC\x02", crc,
    )
    assert len(fixed) == 80 and len(resdir) == 24
    return fixed + resdir + lowres + highres


def _seg_intersects_box(
    x0: float, y0: float, x1: float, y1: float, bx0: float, by0: float, bx1: float, by1: float
) -> bool:
    """Liang-Barsky segment-AABB intersection test."""
    dx, dy = x1 - x0, y1 - y0
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, x0 - bx0), (dx, bx1 - x0), (-dy, y0 - by0), (dy, by1 - y0)):
        if p == 0.0:
            if q < 0.0:
                return False
        else:
            r = q / p
            if p < 0.0:
                if r > t1:
                    return False
                if r > t0:
                    t0 = r
            else:
                if r < t0:
                    return False
                if r < t1:
                    t1 = r
    return t0 <= t1


def _tri_intersects_box(
    x0: float, y0: float, x1: float, y1: float, x2: float, y2: float,
    bx0: float, by0: float, bx1: float, by1: float,
) -> bool:
    """Exact triangle-AABB intersection test for conservative UV texel rasterization."""
    if (bx0 <= x0 <= bx1 and by0 <= y0 <= by1) or (bx0 <= x1 <= bx1 and by0 <= y1 <= by1) or (bx0 <= x2 <= bx1 and by0 <= y2 <= by1):
        return True
    for cx, cy in ((bx0, by0), (bx1, by0), (bx0, by1), (bx1, by1)):
        w0 = (x1 - cx) * (y2 - cy) - (x2 - cx) * (y1 - cy)
        w1 = (x2 - cx) * (y0 - cy) - (x0 - cx) * (y2 - cy)
        w2 = (x0 - cx) * (y1 - cy) - (x1 - cx) * (y0 - cy)
        if (w0 >= 0.0 and w1 >= 0.0 and w2 >= 0.0) or (w0 <= 0.0 and w1 <= 0.0 and w2 <= 0.0):
            return True
    return (
        _seg_intersects_box(x0, y0, x1, y1, bx0, by0, bx1, by1)
        or _seg_intersects_box(x1, y1, x2, y2, bx0, by0, bx1, by1)
        or _seg_intersects_box(x2, y2, x0, y0, bx0, by0, bx1, by1)
    )


def build_bodypart_uv_mask(
    misc: VpkReader,
    cls: str,
    head_bodyparts: set[str],
    width: int = 512,
    height: int = 256,
) -> tuple[list[list[int]], list[list[int]]]:
    """Compute conservative body-priority [height][width] masks (head_mask, body_grid) across ALL LODs
    (0..6) and ALL submodels from <cls>.mdl + .vvd + .dx90.vtx.

    All 5 two-tone TF2 classes use 2:1 (2048x1024 / 1024x512) UV sheets and render at LOD 2..6 under
    `r_rootlod 2; r_lod -1`. Rasterizing every LOD & submodel conservatively and letting body triangles
    strictly beat head triangles (paired with POINTSAMPLE + NOMIP) guarantees zero head-colored specks
    on bodies at every distance and LOD (including Engineer's LOD 3..6 thigh triangle)."""
    mdl = misc.read(f"models/player/{cls}.mdl")
    vvd = misc.read(f"models/player/{cls}.vvd")
    vtx = misc.read(f"models/player/{cls}.dx90.vtx")

    vvd_hdr = struct.unpack_from("<iiii8iiii", vvd, 0)
    num_fixups, fixup_start, vert_start = vvd_hdr[12], vvd_hdr[13], vvd_hdr[14]
    if num_fixups > 0:
        verts = bytearray()
        for i in range(num_fixups):
            lod, src_v, num_v = struct.unpack_from("<iii", vvd, fixup_start + i * 12)
            if lod >= 0:
                verts.extend(vvd[vert_start + src_v * 48 : vert_start + (src_v + num_v) * 48])
    else:
        verts = vvd[vert_start:]

    head_grid = [[0] * width for _ in range(height)]
    body_grid = [[0] * width for _ in range(height)]

    def _norm_uv(u: float) -> float:
        return u if 0.0 <= u <= 1.0 else (u % 1.0)

    def _raster_tri_conservative(
        grid: list[list[int]], u0: float, v0: float, u1: float, v1: float, u2: float, v2: float, pad: float = 0.05
    ) -> None:
        x0, y0 = _norm_uv(u0) * width, _norm_uv(v0) * height
        x1, y1 = _norm_uv(u1) * width, _norm_uv(v1) * height
        x2, y2 = _norm_uv(u2) * width, _norm_uv(v2) * height
        minx = max(0, int(min(x0, x1, x2) - pad))
        maxx = min(width - 1, int(max(x0, x1, x2) + pad))
        miny = max(0, int(min(y0, y1, y2) - pad))
        maxy = min(height - 1, int(max(y0, y1, y2) + pad))
        for py in range(miny, maxy + 1):
            row = grid[py]
            by0, by1 = py - pad, py + 1.0 + pad
            for px in range(minx, maxx + 1):
                if row[px]:
                    continue
                if _tri_intersects_box(x0, y0, x1, y1, x2, y2, px - pad, by0, px + 1.0 + pad, by1):
                    row[px] = 1

    _vtx_nbp, vtx_bpoff = struct.unpack_from("<ii", vtx, 28)
    numbp, bpidx = struct.unpack_from("<2i", mdl, 232)
    for bi in range(numbp):
        boff = bpidx + bi * 16
        szname, numm, _base, modelidx = struct.unpack_from("<4i", mdl, boff)
        bname = mdl[boff + szname : mdl.find(b"\x00", boff + szname)].decode("latin1").lower()
        tgt = head_grid if bname in head_bodyparts else body_grid

        vboff = vtx_bpoff + bi * 8
        vnumm, vmoff_rel = struct.unpack_from("<ii", vtx, vboff)
        for smi in range(min(numm, vnumm)):
            moff = boff + modelidx + smi * 148
            nummeshes, meshidx, _numverts, vertidx = struct.unpack_from("<4i", mdl, moff + 72)
            if nummeshes <= 0:
                continue
            model_vbase = vertidx // 48

            vmoff = vboff + vmoff_rel + smi * 8
            vnumlods, vlod_rel = struct.unpack_from("<ii", vtx, vmoff)
            for lod_i in range(vnumlods):
                vlod = vmoff + vlod_rel + lod_i * 12
                vnummeshes, vmesh_rel = struct.unpack_from("<ii", vtx, vlod)
                for mi in range(min(nummeshes, vnummeshes)):
                    mdl_m = moff + meshidx + mi * 116
                    mat, _model_m, _m_nverts, mesh_voff = struct.unpack_from("<4i", mdl, mdl_m)
                    if mat != 0:
                        continue  # only UV-map meshes using material 0 (body texture)
                    vmesh = vlod + vmesh_rel + mi * 9
                    numsg, sgoff_rel = struct.unpack_from("<ii", vtx, vmesh)
                    for sgi in range(numsg):
                        sg = vmesh + sgoff_rel + sgi * 25
                        _nv, voff_sg, _ni, ioff_sg, nstrips, strip_rel = struct.unpack_from("<6i", vtx, sg)
                        for si in range(nstrips):
                            st = sg + strip_rel + si * 27
                            snidx, sioff, _snv, _svo, _snb, sflags = struct.unpack_from("<4iHB", vtx, st)

                            def _uv(k_idx: int) -> tuple[float, float]:
                                vidx = struct.unpack_from("<H", vtx, sg + ioff_sg + (sioff + k_idx) * 2)[0]
                                orig_vid = struct.unpack_from("<H", vtx, sg + voff_sg + vidx * 9 + 4)[0]
                                gv = model_vbase + mesh_voff + orig_vid
                                return struct.unpack_from("<2f", verts, gv * 48 + 40)

                            if sflags & 0x02:  # STRIP_IS_TRISTRIP
                                for k in range(snidx - 2):
                                    u0, v0 = _uv(k)
                                    u1, v1 = _uv(k + 1)
                                    u2, v2 = _uv(k + 2)
                                    _raster_tri_conservative(tgt, u0, v0, u1, v1, u2, v2)
                            else:  # STRIP_IS_TRILIST
                                for k in range(0, snidx - 2, 3):
                                    u0, v0 = _uv(k)
                                    u1, v1 = _uv(k + 1)
                                    u2, v2 = _uv(k + 2)
                                    _raster_tri_conservative(tgt, u0, v0, u1, v1, u2, v2)

    # Dilate head island by 1px strictly into uncovered UV background pixels that are NOT adjacent to body_grid
    body_guard = [[0] * width for _ in range(height)]
    for y in range(height):
        for x in range(width):
            if body_grid[y][x]:
                for dy in (-1, 0, 1):
                    ny = y + dy
                    if 0 <= ny < height:
                        row = body_guard[ny]
                        for dx in (-1, 0, 1):
                            nx = x + dx
                            if 0 <= nx < width:
                                row[nx] = 1

    padded = [row[:] for row in head_grid]
    for y in range(height):
        for x in range(width):
            if head_grid[y][x] or body_guard[y][x]:
                continue
            if (
                (x > 0 and head_grid[y][x - 1])
                or (x + 1 < width and head_grid[y][x + 1])
                or (y > 0 and head_grid[y - 1][x])
                or (y + 1 < height and head_grid[y + 1][x])
            ):
                padded[y][x] = 1

    # Strict Body-Always-Wins: never allow any texel touched by a body triangle (any LOD/submodel) to be head-colored
    head_mask = [[1 if (padded[y][x] and not body_grid[y][x]) else 0 for x in range(width)] for y in range(height)]
    return head_mask, body_grid


def make_two_tone_dxt5_vtf(
    head_mask: list[list[int]],
    body_grid: list[list[int]],
    color_body: tuple[int, int, int],
    color_head: tuple[int, int, int],
    alpha: int = 204,
    flags: int = (
        TEXTUREFLAGS_POINTSAMPLE
        | TEXTUREFLAGS_CLAMPS
        | TEXTUREFLAGS_CLAMPT
        | TEXTUREFLAGS_NOMIP
        | TEXTUREFLAGS_NOLOD
        | TEXTUREFLAGS_EIGHTBITALPHA
    ),
) -> bytes:
    """Encode a rectangular power-of-2 two-tone DXT5 VTF v7.4 with uniform alpha, POINTSAMPLE + NOMIP + NOLOD,
    and Valve-compliant smallest-first body-guarded mip chain (zero bilinear or mipmap head->body bleed)."""
    height = len(head_mask)
    width = len(head_mask[0])
    assert width >= 4 and (width & (width - 1)) == 0
    assert height >= 4 and (height & (height - 1)) == 0

    c_body = _encode_rgb565(*color_body)
    c_head = _encode_rgb565(*color_head)
    # DXT1/DXT5 4-color opaque color mode requires c0 > c1; flip mask if needed so c0 > c1 always holds
    if c_body > c_head:
        c0, c1, flip = c_body, c_head, False
    elif c_head > c_body:
        c0, c1, flip = c_head, c_body, True
    else:
        c0, c1, flip = c_body, c_body, False

    dxt5_alpha = struct.pack("<BB6s", alpha, alpha, b"\x00" * 6)

    def _encode_mip(grid: list[list[int]], *, dxt5: bool) -> bytes:
        gh = len(grid)
        gw = len(grid[0])
        out = bytearray()
        bw = max(1, gw // 4)
        bh = max(1, gh // 4)
        idx_body = 0 if not flip else (0 if c0 == c1 else 1)
        idx_head = 0 if c0 == c1 else (1 if not flip else 0)
        for by in range(bh):
            for bx in range(bw):
                bits = 0
                for ly in range(4):
                    py = min(gh - 1, by * 4 + ly)
                    row = grid[py]
                    for lx in range(4):
                        px = min(gw - 1, bx * 4 + lx)
                        bits |= (idx_head if row[px] else idx_body) << (2 * (ly * 4 + lx))
                if dxt5:
                    out.extend(dxt5_alpha)
                out.extend(struct.pack("<HHI", c0, c1, bits))
        return bytes(out)

    # Build full Valve-compliant mip chain down to 1x1 (vtf.cpp:408,1094 & imageformat.cpp:253)
    # with strict body-priority downsampling (even legacy lower mips never bleed head onto body).
    mips_grids: list[list[list[int]]] = [head_mask]
    cur_h = head_mask
    cur_b = body_grid
    cw, ch = width, height
    while cw > 1 or ch > 1:
        nw = max(1, cw // 2)
        nh = max(1, ch // 2)
        nxt_b = [[0] * nw for _ in range(nh)]
        nxt_h = [[0] * nw for _ in range(nh)]
        for y in range(nh):
            y0 = min(ch - 1, 2 * y)
            y1 = min(ch - 1, 2 * y + 1)
            for x in range(nw):
                x0 = min(cw - 1, 2 * x)
                x1 = min(cw - 1, 2 * x + 1)
                if cur_b[y0][x0] or cur_b[y0][x1] or cur_b[y1][x0] or cur_b[y1][x1]:
                    nxt_b[y][x] = 1
                elif cur_h[y0][x0] or cur_h[y0][x1] or cur_h[y1][x0] or cur_h[y1][x1]:
                    nxt_h[y][x] = 1
        mips_grids.append(nxt_h)
        cur_h, cur_b, cw, ch = nxt_h, nxt_b, nw, nh

    # VTF stores smallest mip first (1x1 -> ... -> width x height); lowres thumb stays 4x4 DXT1 (8B)
    highres = b"".join(_encode_mip(g, dxt5=True) for g in reversed(mips_grids))
    lowres = _encode_mip(mips_grids[-3], dxt5=False)
    crc = zlib.crc32(lowres + highres) & 0xFFFFFFFF
    refl = (
        (color_body[0] / 255.0) ** 2.2,
        (color_body[1] / 255.0) ** 2.2,
        (color_body[2] / 255.0) ** 2.2,
    )
    fixed = struct.pack(
        "<4sIIIHHIHH4x3f4xfiBiBBH3xI8x",
        b"VTF\0", 7, 4, 104,
        width, height, flags,
        1, 0,
        refl[0], refl[1], refl[2],
        1.0, 15, len(mips_grids), 13, 4, 4, 1,
        3,
    )
    resdir = struct.pack(
        "<4sI4sI4sI",
        b"\x01\x00\x00\x00", 104,
        b"\x30\x00\x00\x00", 112,
        b"CRC\x02", crc,
    )
    assert len(fixed) == 80 and len(resdir) == 24
    return fixed + resdir + lowres + highres


# ---------------------------------------------------------------------------
# Byte-exact DMX binary v2 (PCF 1) parser, optimizer, GC, and encoder
# ---------------------------------------------------------------------------

AT_ELEMENT = 1
AT_INT = 2
AT_FLOAT = 3
AT_BOOL = 4
AT_STRING = 5
AT_VOID = 6
AT_OBJECTID = 7
AT_COLOR = 8
AT_VECTOR2 = 9
AT_VECTOR3 = 10
AT_VECTOR4 = 11
AT_QANGLE = 12
AT_QUATERNION = 13
AT_VMATRIX = 14
AT_FIRST_ARRAY = 15
AT_ELEMENT_ARRAY = 15

_FIXED_FORMATS = {
    AT_ELEMENT: ("<i", 4),
    AT_INT: ("<i", 4),
    AT_FLOAT: ("<f", 4),
    AT_BOOL: ("<B", 1),
    AT_OBJECTID: ("16s", 16),
    AT_COLOR: ("4B", 4),
    AT_VECTOR2: ("<2f", 8),
    AT_VECTOR3: ("<3f", 12),
    AT_VECTOR4: ("<4f", 16),
    AT_QANGLE: ("<3f", 12),
    AT_QUATERNION: ("<4f", 16),
    AT_VMATRIX: ("<16f", 64),
}


@dataclass
class PcfElement:
    type_idx: int
    name: bytes
    guid: bytes
    attrs: list[tuple[int, int, object]] = field(default_factory=list)


@dataclass
class PcfDoc:
    header: bytes
    strings: list[bytes]
    elements: list[PcfElement]

    def string_index(self, s: bytes) -> int:
        try:
            return self.strings.index(s)
        except ValueError:
            self.strings.append(s)
            return len(self.strings) - 1

    def type_of(self, el: PcfElement) -> bytes:
        return self.strings[el.type_idx]


def _read_cstr(data: bytes, pos: int) -> tuple[bytes, int]:
    end = data.index(b"\0", pos)
    return data[pos:end], end + 1


def _read_val(data: bytes, pos: int, atype: int):
    if atype == AT_STRING:
        return _read_cstr(data, pos)
    if atype == AT_VOID:
        (n,) = struct.unpack_from("<I", data, pos)
        pos += 4
        return data[pos:pos + n], pos + n
    fmt, size = _FIXED_FORMATS[atype]
    val = struct.unpack_from(fmt, data, pos)
    return (val[0] if len(val) == 1 else val), pos + size


def _write_val(out: list[bytes], atype: int, val) -> None:
    if atype == AT_STRING:
        out.append(val + b"\0")
        return
    if atype == AT_VOID:
        out.append(struct.pack("<I", len(val)))
        out.append(val)
        return
    fmt, _size = _FIXED_FORMATS[atype]
    if isinstance(val, tuple):
        out.append(struct.pack(fmt, *val))
    else:
        out.append(struct.pack(fmt, val))


def parse_pcf(data: bytes) -> PcfDoc:
    hdr_end = data.index(b"\0") + 1
    header = data[:hdr_end]
    pos = hdr_end
    (str_count,) = struct.unpack_from("<H", data, pos)
    pos += 2
    strings: list[bytes] = []
    for _ in range(str_count):
        s, pos = _read_cstr(data, pos)
        strings.append(s)
    (el_count,) = struct.unpack_from("<I", data, pos)
    pos += 4
    elements: list[PcfElement] = []
    for _ in range(el_count):
        (type_idx,) = struct.unpack_from("<H", data, pos)
        pos += 2
        name, pos = _read_cstr(data, pos)
        guid = data[pos:pos + 16]
        pos += 16
        elements.append(PcfElement(type_idx, name, guid))
    for el in elements:
        (attr_count,) = struct.unpack_from("<I", data, pos)
        pos += 4
        for _ in range(attr_count):
            name_idx, atype = struct.unpack_from("<HB", data, pos)
            pos += 3
            if atype >= AT_FIRST_ARRAY:
                base = atype - AT_FIRST_ARRAY + 1
                (count,) = struct.unpack_from("<I", data, pos)
                pos += 4
                items = []
                for _ in range(count):
                    v, pos = _read_val(data, pos, base)
                    items.append(v)
                el.attrs.append((name_idx, atype, items))
            else:
                v, pos = _read_val(data, pos, atype)
                el.attrs.append((name_idx, atype, v))
    return PcfDoc(header, strings, elements)


def encode_pcf(doc: PcfDoc) -> bytes:
    out: list[bytes] = [doc.header, struct.pack("<H", len(doc.strings))]
    for s in doc.strings:
        out.append(s + b"\0")
    out.append(struct.pack("<I", len(doc.elements)))
    for el in doc.elements:
        out.append(struct.pack("<H", el.type_idx))
        out.append(el.name + b"\0")
        out.append(el.guid)
    for el in doc.elements:
        out.append(struct.pack("<I", len(el.attrs)))
        for name_idx, atype, val in el.attrs:
            out.append(struct.pack("<HB", name_idx, atype))
            if atype >= AT_FIRST_ARRAY:
                base = atype - AT_FIRST_ARRAY + 1
                out.append(struct.pack("<I", len(val)))
                for item in val:
                    _write_val(out, base, item)
            else:
                _write_val(out, atype, val)
    return b"".join(out)


def _attr_map(doc: PcfDoc, el: PcfElement) -> dict[bytes, tuple[int, int, object]]:
    return {doc.strings[nidx]: (i, atype, val) for i, (nidx, atype, val) in enumerate(el.attrs)}


def _set_attr(doc: PcfDoc, el: PcfElement, name: bytes, atype: int, val) -> None:
    am = _attr_map(doc, el)
    if name in am:
        idx, _ot, _ov = am[name]
        nidx = el.attrs[idx][0]
        el.attrs[idx] = (nidx, atype, val)
    else:
        el.attrs.append((doc.string_index(name), atype, val))


def gc_pcf(doc: PcfDoc) -> PcfDoc:
    """Garbage-collect unreachable DMX elements & unused strings so every PCF fits cleanly inside VPK."""
    if not doc.elements:
        return doc
    reachable: set[int] = set()
    stack = [0]
    while stack:
        idx = stack.pop()
        if idx in reachable or idx < 0 or idx >= len(doc.elements):
            continue
        reachable.add(idx)
        for _nidx, atype, val in doc.elements[idx].attrs:
            if atype == AT_ELEMENT and isinstance(val, int) and val >= 0:
                stack.append(val)
            elif atype == AT_ELEMENT_ARRAY and isinstance(val, list):
                for child in val:
                    if isinstance(child, int) and child >= 0:
                        stack.append(child)
    old_to_new = {old: new for new, old in enumerate(sorted(reachable))}
    new_strings: list[bytes] = []
    str_map: dict[bytes, int] = {}

    def intern(s: bytes) -> int:
        i = str_map.get(s)
        if i is None:
            i = len(new_strings)
            new_strings.append(s)
            str_map[s] = i
        return i

    new_elements: list[PcfElement] = []
    for old in sorted(reachable):
        el = doc.elements[old]
        new_attrs = []
        for nidx, atype, val in el.attrs:
            nnidx = intern(doc.strings[nidx])
            if atype == AT_ELEMENT:
                val = old_to_new.get(val, -1) if val >= 0 else val
            elif atype == AT_ELEMENT_ARRAY:
                val = [old_to_new.get(c, -1) if c >= 0 else c for c in val]
            new_attrs.append((nnidx, atype, val))
        new_elements.append(PcfElement(
            type_idx=intern(doc.strings[el.type_idx]),
            name=el.name,
            guid=el.guid,
            attrs=new_attrs,
        ))
    return PcfDoc(header=doc.header, strings=new_strings, elements=new_elements)


def _make_noop_pcf(doc: PcfDoc, *, persistent_safe: bool) -> PcfDoc:
    emit_el_idx: int | None = None
    if persistent_safe:
        op_type = doc.string_index(b"DmeParticleOperator")
        emit_el_idx = len(doc.elements)
        doc.elements.append(PcfElement(
            type_idx=op_type,
            name=b"emit_noop",
            guid=b"\x01" * 16,
            attrs=[
                (doc.string_index(b"functionName"), AT_STRING, b"emit_continuously"),
                (doc.string_index(b"emission_rate"), AT_FLOAT, 1e-6),
                (doc.string_index(b"emission_duration"), AT_FLOAT, 0.0),
            ],
        ))
    for el in doc.elements:
        if doc.type_of(el) != b"DmeParticleSystemDefinition":
            continue
        _set_attr(doc, el, b"max_particles", AT_INT, 1)
        _set_attr(doc, el, b"initial_particles", AT_INT, 0)
        _set_attr(doc, el, b"material", AT_STRING, b"vgui/white")
        _set_attr(doc, el, b"Sort particles", AT_BOOL, 0)
        _set_attr(doc, el, b"renderers", AT_ELEMENT_ARRAY, [])
        _set_attr(doc, el, b"operators", AT_ELEMENT_ARRAY, [])
        _set_attr(doc, el, b"initializers", AT_ELEMENT_ARRAY, [])
        _set_attr(doc, el, b"emitters", AT_ELEMENT_ARRAY, [emit_el_idx] if emit_el_idx is not None else [])
        _set_attr(doc, el, b"children", AT_ELEMENT_ARRAY, [])
        _set_attr(doc, el, b"forces", AT_ELEMENT_ARRAY, [])
        _set_attr(doc, el, b"constraints", AT_ELEMENT_ARRAY, [])
        _set_attr(doc, el, b"cull_radius", AT_FLOAT, 0.0)
        _set_attr(doc, el, b"bounding_box_min", AT_VECTOR3, (0.0, 0.0, 0.0))
        _set_attr(doc, el, b"bounding_box_max", AT_VECTOR3, (0.0, 0.0, 0.0))
    return doc


EXPENSIVE_FUNCS = {
    b"collision via traces",
    b"prevent passing through static part of world",
    b"velocity noise",
    b"initial velocity noise",            # legacy alias (particles/particles.cpp:74)
    b"noise vector",
    b"vector noise",                      # legacy alias (particles/particles.cpp:89)
    b"noise scalar",
    b"noise",                             # legacy alias (particles/particles.cpp:75)
    b"position on model random",
    b"random position on model",          # legacy alias (particles/particles.cpp:80)
    b"movement lock to bone",
    b"lock to bone",                      # legacy alias (particles/particles.cpp:54)
    b"cull relative to model",
    b"color light from control point",    # matches stock "Color Light From Control Point" case-insensitively
    b"controlpoint_light",                # legacy alias (particles/particles.cpp:42)
}

REFRACT_MATERIAL_SUBSTRINGS = (b"distortion", b"warpring", b"conc_warp", b"refract", b"water_warp")

CLUTTER_PCFS = (
    "unusual", "taunt_fx", "rps.pcf", "stamp_spin", "coin_spin", "rankup",
    "vgui_menu_particles", "speechbubbles", "cig_smoke", "conc_stars", "nemesis",
    "shellejection", "rain_custom", "stormfront", "smoke_blackbillow", "smoke_island_volcano",
    "bombinomicon", "bl_killtaunt", "cinefx", "npc_fx",
    "blood_impact", "blood_trail", "impact_fx", "sparks", "muzzle_flash",
    "rocketbackblast", "rocketjumptrail", "water.pcf", "water_dx80",
    "teleported_fx", "player_recent_teleport", "buildingdamage", "killstreak",
    "firstperson_weapon_fx", "dirty_explode", "bigboom", "harbor_fx", "doomsday_fx", "urban_fx",
    "halloween.pcf", "eyeboss", "scary_ghost", "mvm.pcf", "passtime", "training", "xms",
)

RAW_PTR_PERSISTENT_TOKENS = (
    "medicgun", "teleport_status",
    "bombinomicon", "passtime", "flamethrower_mvm", "rockettrail",
    "crit", "burningplayer", "soldierbuff", "flag_particles",
    "powerups", "flamethrower", "class_fx",
)
# Note: speechbubbles (m_pSaveMeEffect, c_tf_player.cpp:8215) and teleported_fx
# (m_pTeleporterEffect, c_tf_player.cpp:5163) only call ParticleProp()->StopEmission(),
# which checks FindEffect() first (particle_property.cpp:259), so both safely instant-retire!

# Clutter/cosmetic/taunt/muzzle definitions hidden inside otherwise combat-relevant PCFs
# (discovered via instrumented client.so per-particle Update/Simulate traces; all fire-and-forget).
COMBAT_PCF_RETIRE_PREFIXES: dict[str, tuple[str, ...]] = {
    "item_fx.pcf": (
        "unusual_", "superrare_", "superare_", "killstreak_",
        "speech_mediccall", "speech_medichurt", "halopoint", "taunt_flies",
    ),
    "class_fx.pcf": ("killstreak_t", "set_taunt_saharan_spy"),
    "class_fx_dx80.pcf": ("killstreak_t", "set_taunt_saharan_spy"),
    "crit.pcf": ("achieved", "mini_firework"),
    "dxhr_fx.pcf": ("taunt_gasblast_", "dxhr_sniper_muzzleflash", "dxhr_widowmaker_shelleject"),
    "flamethrower.pcf": ("pyrotaunt", "taunt_pyro_gasblast", "muzzle_dragons_fury"),
    "flamethrower_dx80.pcf": ("pyrotaunt", "taunt_pyro_gasblast", "muzzle_dragons_fury"),
    "flamethrower_dx90_slow.pcf": ("pyrotaunt", "taunt_pyro_gasblast", "muzzle_dragons_fury"),
    "flamethrower_high.pcf": ("pyrotaunt", "taunt_pyro_gasblast", "muzzle_dragons_fury"),
    "flag_particles.pcf": ("cart_flashinglight",),
}


EXPLOSION_CLUTTER_TOKENS = (
    "smoke", "dustup", "debris", "bubbles", "flyingembers", "floatieembers",
    "flashup", "confetti", "balloon",
)
EXPLOSION_PREFER_TOKENS = ("coreflash", "shockwave", "ring", "flash_1", "flash")
FLAME_CLUTTER_TOKENS = ("smoke", "drips", "pyro_blast_warp")
BURNING_CLUTTER_TOKENS = ("smoke", "flyingbits", "corpse")


def _zero_particle_def(doc: PcfDoc, el: PcfElement, *, emit_el_idx: int | None = None) -> None:
    _set_attr(doc, el, b"renderers", AT_ELEMENT_ARRAY, [])
    _set_attr(doc, el, b"emitters", AT_ELEMENT_ARRAY, [emit_el_idx] if emit_el_idx is not None else [])
    _set_attr(doc, el, b"operators", AT_ELEMENT_ARRAY, [])
    _set_attr(doc, el, b"initializers", AT_ELEMENT_ARRAY, [])
    _set_attr(doc, el, b"constraints", AT_ELEMENT_ARRAY, [])
    _set_attr(doc, el, b"forces", AT_ELEMENT_ARRAY, [])
    _set_attr(doc, el, b"children", AT_ELEMENT_ARRAY, [])
    _set_attr(doc, el, b"max_particles", AT_INT, 1)
    _set_attr(doc, el, b"initial_particles", AT_INT, 0)
    _set_attr(doc, el, b"material", AT_STRING, b"vgui/white")
    _set_attr(doc, el, b"Sort particles", AT_BOOL, 0)
    _set_attr(doc, el, b"bounding_box_min", AT_VECTOR3, (0.0, 0.0, 0.0))
    _set_attr(doc, el, b"bounding_box_max", AT_VECTOR3, (0.0, 0.0, 0.0))


def _scale_def_ops(
    doc: PcfDoc,
    el: PcfElement,
    scaled_ops: set[int],
    *,
    radius_scale: float | None = None,
    alpha_min_cap: int | None = None,
    alpha_max_cap: int | None = None,
    life_min_cap: float | None = None,
    life_max_cap: float | None = None,
    rate_cap: float | None = None,
    instant_cap: int | None = None,
) -> None:
    """Surgically scale radius/alpha/lifetime/emission attributes on one particle definition's operators."""
    am = _attr_map(doc, el)
    if radius_scale is not None and b"radius" in am:
        rval = am[b"radius"][2]
        if isinstance(rval, float) and rval > 0.0:
            _set_attr(doc, el, b"radius", AT_FLOAT, max(0.5, rval * radius_scale))
    for grp in (b"initializers", b"operators", b"emitters"):
        if grp not in am:
            continue
        for oidx in am[grp][2]:
            if not isinstance(oidx, int) or oidx < 0 or oidx >= len(doc.elements) or oidx in scaled_ops:
                continue
            scaled_ops.add(oidx)
            op = doc.elements[oidx]
            oam = _attr_map(doc, op)
            fn = oam.get(b"functionName", (0, 0, b""))[2]
            if radius_scale is not None:
                for rk in (b"radius_min", b"radius_max", b"radius_start_scale", b"radius_end_scale"):
                    if rk in oam and isinstance(oam[rk][2], float) and oam[rk][2] > 0.0:
                        _set_attr(doc, op, rk, AT_FLOAT, max(0.25, oam[rk][2] * radius_scale))
            if alpha_min_cap is not None and b"alpha_min" in oam:
                av = oam[b"alpha_min"][2]
                if isinstance(av, int) and av > alpha_min_cap:
                    _set_attr(doc, op, b"alpha_min", AT_INT, alpha_min_cap)
                elif isinstance(av, float) and av > alpha_min_cap:
                    _set_attr(doc, op, b"alpha_min", AT_FLOAT, float(alpha_min_cap))
            if alpha_max_cap is not None and b"alpha_max" in oam:
                av = oam[b"alpha_max"][2]
                if isinstance(av, int) and av > alpha_max_cap:
                    _set_attr(doc, op, b"alpha_max", AT_INT, alpha_max_cap)
                elif isinstance(av, float) and av > alpha_max_cap:
                    _set_attr(doc, op, b"alpha_max", AT_FLOAT, float(alpha_max_cap))
            if life_min_cap is not None and b"lifetime_min" in oam:
                lv = oam[b"lifetime_min"][2]
                if isinstance(lv, float) and lv > life_min_cap:
                    _set_attr(doc, op, b"lifetime_min", AT_FLOAT, life_min_cap)
            if life_max_cap is not None and b"lifetime_max" in oam:
                lv = oam[b"lifetime_max"][2]
                if isinstance(lv, float) and lv > life_max_cap:
                    _set_attr(doc, op, b"lifetime_max", AT_FLOAT, life_max_cap)
            if rate_cap is not None and fn == b"emit_continuously" and b"emission_rate" in oam:
                rv = oam[b"emission_rate"][2]
                if isinstance(rv, float) and rv > rate_cap:
                    _set_attr(doc, op, b"emission_rate", AT_FLOAT, rate_cap)
            if instant_cap is not None and fn == b"emit_instantaneously" and b"num_to_emit" in oam:
                cv = oam[b"num_to_emit"][2]
                if isinstance(cv, int) and cv > instant_cap:
                    _set_attr(doc, op, b"num_to_emit", AT_INT, instant_cap)
                elif isinstance(cv, float) and cv > instant_cap:
                    _set_attr(doc, op, b"num_to_emit", AT_FLOAT, float(instant_cap))


def _optimize_clean_comp_pcf(
    doc: PcfDoc,
    *,
    pcf_base: str = "",
    persistent_safe: bool = False,
    max_particles_cap: int = 8,
    max_rate: float = 15.0,
    max_instant: int = 2,
    max_children: int = 1,
    max_bbox_extent: float = 64.0,
) -> PcfDoc:
    is_explosion_pcf = pcf_base in ("explosion.pcf", "drg_cowmangler.pcf")
    is_flame_pcf = pcf_base in ("flamethrower.pcf", "drg_pyro.pcf")
    is_burning_pcf = pcf_base == "burningplayer.pcf"
    is_medigun_pcf = "medicgun" in pcf_base
    MEDIGUN_PREFER_TOKENS = ("trail_stage1", "_trail", "stage1", "healing")

    persist_emit_idx: int | None = None
    if persistent_safe and (is_flame_pcf or is_burning_pcf):
        op_type = doc.string_index(b"DmeParticleOperator")
        persist_emit_idx = len(doc.elements)
        doc.elements.append(PcfElement(
            type_idx=op_type,
            name=b"emit_noop",
            guid=b"\x02" * 16,
            attrs=[
                (doc.string_index(b"functionName"), AT_STRING, b"emit_continuously"),
                (doc.string_index(b"emission_rate"), AT_FLOAT, 1e-6),
                (doc.string_index(b"emission_duration"), AT_FLOAT, 0.0),
            ],
        ))

    def_info: dict[int, tuple[str, str]] = {}
    op_func_by_idx: dict[int, bytes] = {}
    for idx, el in enumerate(doc.elements):
        et = doc.type_of(el)
        if et == b"DmeParticleSystemDefinition":
            am = _attr_map(doc, el)
            mat = am.get(b"material", (0, 0, b""))[2]
            mat_s = mat.decode("ascii", "ignore").lower() if isinstance(mat, bytes) else ""
            def_info[idx] = (el.name.decode("ascii", "ignore").lower(), mat_s)
            continue
        if et != b"DmeParticleOperator":
            continue
        am = _attr_map(doc, el)
        fn = am.get(b"functionName", (0, 0, b""))[2]
        if fn:
            op_func_by_idx[idx] = fn
        if b"Visibility Proxy Input Control Point Number" in am and am[b"Visibility Proxy Input Control Point Number"][2] >= 0:
            _set_attr(doc, el, b"Visibility Proxy Input Control Point Number", AT_INT, -1)
        if fn == b"emit_continuously" and b"emission_rate" in am:
            rate = am[b"emission_rate"][2]
            if isinstance(rate, float) and rate > max_rate:
                _set_attr(doc, el, b"emission_rate", AT_FLOAT, max_rate)
        elif fn == b"emit_instantaneously" and b"num_to_emit" in am:
            cnt = am[b"num_to_emit"][2]
            if isinstance(cnt, int) and cnt > max_instant:
                _set_attr(doc, el, b"num_to_emit", AT_INT, max_instant)
            elif isinstance(cnt, float) and cnt > max_instant:
                _set_attr(doc, el, b"num_to_emit", AT_FLOAT, float(max_instant))

    def _child_info(cidx: int) -> tuple[str, str]:
        """Resolve (name_lower, mat_lower) for either a DmeParticleChild wrapper or direct definition."""
        if not (0 <= cidx < len(doc.elements)):
            return ("", "")
        cel = doc.elements[cidx]
        if doc.type_of(cel) == b"DmeParticleChild":
            cam = _attr_map(doc, cel)
            target = cam.get(b"child", (0, 0, -1))[2]
            if isinstance(target, int) and target in def_info:
                return def_info[target]
            return (cel.name.decode("ascii", "ignore").lower(), "")
        return def_info.get(cidx, ("", ""))

    def _is_clutter_child(cidx: int) -> bool:
        nm, ms = _child_info(cidx)
        if is_explosion_pcf:
            return any(t in nm or t in ms for t in EXPLOSION_CLUTTER_TOKENS)
        if is_flame_pcf:
            return any(t in nm or t in ms for t in FLAME_CLUTTER_TOKENS)
        if is_burning_pcf:
            return any(t in nm or t in ms for t in BURNING_CLUTTER_TOKENS)
        return False

    scaled_ops: set[int] = set()
    for idx, el in enumerate(doc.elements):
        if doc.type_of(el) != b"DmeParticleSystemDefinition":
            continue
        am = _attr_map(doc, el)
        ename, mat_s = def_info.get(idx, ("", ""))
        mat = am.get(b"material", (0, 0, b""))[2]
        if isinstance(mat, bytes) and any(sub in mat.lower() for sub in REFRACT_MATERIAL_SUBSTRINGS):
            _zero_particle_def(doc, el, emit_el_idx=persist_emit_idx)
            continue

        # Surgical Cleanmaxx nulling of explosion smoke/debris/dustup, flame smoke/drips, burning smoke/corpse
        if is_explosion_pcf and any(t in ename or t in mat_s for t in EXPLOSION_CLUTTER_TOKENS) and not am.get(b"children", (0, 0, []))[2]:
            _zero_particle_def(doc, el)
            continue
        if is_flame_pcf and any(t in ename for t in FLAME_CLUTTER_TOKENS):
            _zero_particle_def(doc, el, emit_el_idx=persist_emit_idx)
            continue
        if is_burning_pcf and any(t in ename for t in BURNING_CLUTTER_TOKENS):
            _zero_particle_def(doc, el, emit_el_idx=persist_emit_idx)
            continue

        _set_attr(doc, el, b"Sort particles", AT_BOOL, 0)
        if b"maximum time step" in am and am[b"maximum time step"][2] < 0.1:
            _set_attr(doc, el, b"maximum time step", AT_FLOAT, 0.1)

        for arr_key in (b"constraints", b"operators", b"initializers"):
            if arr_key in am:
                kept = [r for r in am[arr_key][2] if op_func_by_idx.get(r, b"").lower() not in EXPENSIVE_FUNCS]
                if len(kept) != len(am[arr_key][2]):
                    _set_attr(doc, el, arr_key, AT_ELEMENT_ARRAY, kept)

        cur_max = am.get(b"max_particles", (0, 0, 1000))[2]
        eff_max_cap = 16 if (is_medigun_pcf and ("trail" in ename or "stage1" in ename)) else max_particles_cap
        if isinstance(cur_max, int) and cur_max > eff_max_cap:
            _set_attr(doc, el, b"max_particles", AT_INT, eff_max_cap)

        if b"children" in am:
            children = list(am[b"children"][2])
            has_renderers = bool(am.get(b"renderers", (0, 0, []))[2]) and isinstance(cur_max, int) and cur_max > 0
            if children:
                if is_explosion_pcf or is_flame_pcf or is_burning_pcf:
                    children = [c for c in children if not _is_clutter_child(c)]
                    if is_explosion_pcf and children:
                        # Prefer crisp coreflash / shockwave / ring over secondary spark children
                        children.sort(
                            key=lambda c: next(
                                (pi for pi, tok in enumerate(EXPLOSION_PREFER_TOKENS) if tok in _child_info(c)[0]),
                                len(EXPLOSION_PREFER_TOKENS),
                            )
                        )
                elif is_medigun_pcf:
                    # Prefer the actual continuous heal beam (*_trail_stage1 / *_trail) over drips/muzzle/pluses
                    children.sort(
                        key=lambda c: next(
                            (pi for pi, tok in enumerate(MEDIGUN_PREFER_TOKENS) if tok in _child_info(c)[0]),
                            len(MEDIGUN_PREFER_TOKENS),
                        )
                    )
                keep_n = 0 if has_renderers else max_children
                if children[:keep_n] != am[b"children"][2]:
                    _set_attr(doc, el, b"children", AT_ELEMENT_ARRAY, children[:keep_n])

        # Surgical radius/alpha/lifetime tightening for explosions, Pyro flames, and burning players
        if is_explosion_pcf and any(t in ename for t in ("coreflash", "flash_1", "shockwave", "ring", "impact_normal_child_flash")):
            if isinstance(am.get(b"max_particles", (0, 0, 0))[2], int) and am.get(b"max_particles", (0, 0, 0))[2] > 4:
                _set_attr(doc, el, b"max_particles", AT_INT, 4)
            _scale_def_ops(doc, el, scaled_ops, radius_scale=0.55, life_min_cap=0.06, life_max_cap=0.16, instant_cap=2)
        elif is_flame_pcf and any(t in ename for t in ("flame", "phlo_stream", "fireball")):
            _scale_def_ops(doc, el, scaled_ops, radius_scale=0.55, alpha_min_cap=20, alpha_max_cap=38)
        elif is_burning_pcf and any(t in ename for t in ("burningplayer_red", "burningplayer_blue", "burningplayer_glow")):
            if isinstance(am.get(b"max_particles", (0, 0, 0))[2], int) and am.get(b"max_particles", (0, 0, 0))[2] > 6:
                _set_attr(doc, el, b"max_particles", AT_INT, 6)
            _scale_def_ops(
                doc, el, scaled_ops,
                radius_scale=0.30, alpha_min_cap=22, alpha_max_cap=40,
                life_min_cap=0.15, life_max_cap=0.45, rate_cap=10.0,
            )

        for bkey in (b"bounding_box_min", b"bounding_box_max"):
            bval = am.get(bkey, (0, 0, None))[2]
            if isinstance(bval, tuple) and len(bval) == 3:
                clamped = tuple(max(-max_bbox_extent, min(max_bbox_extent, v)) for v in bval)
                if clamped != bval:
                    _set_attr(doc, el, bkey, AT_VECTOR3, clamped)
    return doc


# ---------------------------------------------------------------------------
# MDL / PHY / VMT / HUD transforms
# ---------------------------------------------------------------------------

BONE_SIZE = 216
ANIM_SIZE = 100
SEQ_SIZE = 212
STUDIO_PROC_JIGGLE = 5
STUDIO_LOOPING = 0x0001
STUDIO_SNAP = 0x0002
BONE_ALWAYS_PROCEDURAL = 0x00000004
BONE_USED_BY_HITBOX = 0x00000100
BONE_USED_BY_ATTACHMENT = 0x00000200
BONE_USED_BY_VERTEX_LOD6 = 0x00010000
BONE_USED_BY_BONE_MERGE = 0x00040000
STUDIOHDR_FLAGS_STATIC_PROP = 0x00000010
STUDIOHDR_FLAGS_DO_NOT_CAST_SHADOWS = 0x00020000

# Dead cosmetic/taunt/medal/prop bones on player MDLs (never used by hitboxes, weapons, shoes, or LOD6).
# Clearing BONE_USED_BY_BONE_MERGE | BONE_USED_BY_ATTACHMENT stops c_model weapons from forcing
# 10-15 dead bones per merc to blend on top of r_lod 6 in StandardBlendingRules (m_iPrevBoneMask).
DEAD_PLAYER_BONE_PREFIXES = (
    "prop_bone",
    "medal_bone",
    "mvm",
    "taunt_effect",
    "bip_dogtag_",
    "prp_helmet",
    "prp_grenade_",
    "prp_legpouch",
    "bip_jacketcollar_",
)

# Stock Valve CBoneMergeCache::UpdateCache() (bone_merge_cache.cpp:95-99) escalates a parent
# merc's entire SetupBones mask to BONE_USED_BY_ANYTHING (0x0007FF00) whenever ANY bone-merged
# weapon/wearable matches a parent bone lacking BONE_USED_BY_BONE_MERGE! Every bone below is
# ALREADY active at 0x00041300 (hitbox/attachment/LOD2-6 vertices) on its merc MDL, so adding
# BONE_USED_BY_BONE_MERGE adds 0 extra bones while preventing +30..+55 bone escalations!
MERC_BONE_MERGE_FIXES: dict[str, set[str]] = {
    "medic": {"prp_hippouch_0_b"},            # Vaccinator c_medigun_defensepack.mdl (92 -> 50 bones!)
    "pyro": {"prp_fueltank", "effect_hand_r"},  # Thermal Thruster c_rocketpack.mdl (76 -> 46 bones!)
    "soldier": {"handle_bone"},               # Cow Mangler c_drg_cowmangler.mdl (86 -> 31 bones!)
    "scout": {"hlp_forearm_l", "hlp_forearm_r"},  # xms_scout_elf_sneakers*.mdl (78 -> 39 bones!)
    "demo": {"bip_crotchflap_0", "bip_hippouch_0"},  # dec15_shin_shredders.mdl (prevents +40-bone escalation!)
    "engineer": {"effect_hand_l", "effect_hand_r"},  # Gunslinger effect_hand attachments
}
UNLINK_FINGER_PREFIXES = ("bip_thumb_", "bip_index_", "bip_middle_", "bip_ring_", "bip_pinky_")
ZERO_SOLID_PHY = struct.pack("<iiii", 16, 0, 0, 0)

# Functional gameplay wearables living under /player/items/ — NEVER null these so
# enemy loadouts (Razorback, Danger Shield, Cozy Camper, Booties, Bootlegger, Mantreads) remain visible!
GAMEPLAY_WEARABLE_WHITELIST = {
    "models/workshop/player/items/demo/demo_booties/demo_booties.mdl",
    "models/player/items/demo/demo_booties.mdl",
    "models/workshop/player/items/demo/pegleg/pegleg.mdl",
    "models/workshop/player/items/soldier/mantreads/mantreads.mdl",
    "models/player/items/sniper/knife_shield.mdl",
    "models/workshop/player/items/sniper/croc_shield/croc_shield.mdl",
    "models/player/items/sniper/croc_shield.mdl",
    "models/workshop/player/items/sniper/xms_sniper_commandobackpack/xms_sniper_commandobackpack.mdl",
    "models/player/items/sniper/xms_sniper_commandobackpack.mdl",
}

# Player bodyparts that cosmetics hide (setting submodel 1 = blank mesh).
# Note: CTFPlayerShared::RecalculatePlayerBodygroups() runs CLIENT-SIDE and looks up bodygroups
# by name (FindBodygroupByName) before calling SetBodygroup()! So shifting base alone still lets
# client-side SetBodygroup hide Pyro's head (1 * base -> blank submodel 1!).
# Fix: advance mstudiobodyparts_t::sznameindex by +1 ("head" -> "ead", "hat" -> "at", etc.) WITHOUT
# touching the string table bytes (pyro.mdl shares the "head" string bytes with attachment[0]!)
# PLUS shift base to 1 << (24 + k) (leaving nummodels untouched so .mdl == .dx90.vtx!).
# NOTE: shoes_socks & shoes are intentionally NOT locked here (we preserve the 56 Scout/Demo shoe
# cosmetics so real mercs keep feet while keeping the disguised-Spy missing-feet tell!).
# medic_backpack is also NOT locked so Quick-Fix & Vaccinator backpacks never clip with stock backpack.
LOCK_TO_STOCK_BODYGROUPS = {
    "head",
    "hat",
    "headphones",
    "dogtags",
    "backpack",
    "grenades",
}


def extract_shoe_hiding_mdls(tf_dir: Path, all_mdls: set[str]) -> set[str]:
    """Return Scout/Demo cosmetic MDLs that set player_bodygroups shoes_socks=1 or shoes=1."""
    ig_path = tf_dir / "scripts/items/items_game.txt"
    if not ig_path.is_file():
        return set()
    ig = ig_path.read_text(encoding="utf-8", errors="replace")
    items_start = ig.find('\n\t"items"\n')
    if items_start < 0:
        return set()
    items_end = ig.find('\n\t"attributes"\n', items_start)
    chunk = ig[items_start:items_end if items_end > 0 else len(ig)]

    matched: set[str] = set()
    depth = 0
    cur_start: int | None = None
    in_str = False
    for i, ch in enumerate(chunk):
        if ch == '"' and (i == 0 or chunk[i - 1] != "\\"):
            in_str = not in_str
        elif not in_str:
            if ch == "{":
                depth += 1
                if depth == 2:
                    cur_start = i
            elif ch == "}":
                if depth == 2 and cur_start is not None:
                    blk = chunk[cur_start:i + 1]
                    m = re.search(r'"player_bodygroups"\s*\{([^}]*)\}', blk)
                    if m:
                        bgs = {km.group(1).lower() for km in re.finditer(r'"([^"]+)"\s+"1"', m.group(1))}
                        if bgs & {"shoes_socks", "shoes"}:
                            for p in re.findall(r'"(models/[^"]+\.mdl)"', blk, re.I):
                                p_norm = p.lower().replace("\\", "/")
                                if "%s" in p_norm:
                                    # Only Scout (shoes_socks) and Demo (shoes) have shoe bodygroups.
                                    for cls in ("scout", "demo", "demoman"):
                                        cand = p_norm.replace("%s", cls)
                                        if cand in all_mdls:
                                            matched.add(cand)
                                elif p_norm in all_mdls:
                                    matched.add(p_norm)
                    cur_start = None
                depth -= 1
    return matched


def build_ultra_zero_bp_template(template_mdl: bytes) -> bytes:
    """Build 0-BP, 0-texture, 0-cdtexture, 0-hitboxset, 0-bbox, 0-fps, STUDIO_SNAP, __null__-bone, STATIC_PROP MDL."""
    buf = bytearray(template_mdl)
    struct.pack_into("<12f", buf, 104, *([0.0] * 12))
    struct.pack_into("<i", buf, 152, STUDIOHDR_FLAGS_STATIC_PROP | STUDIOHDR_FLAGS_DO_NOT_CAST_SHADOWS)
    struct.pack_into("<i", buf, 164, 0)  # numbonecontrollers
    struct.pack_into("<i", buf, 172, 0)  # numhitboxsets
    nanim, animidx = struct.unpack_from("<2i", buf, 180)
    if nanim > 0 and animidx > 0 and animidx + nanim * ANIM_SIZE <= len(buf):
        for i in range(nanim):
            aoff = animidx + i * ANIM_SIZE
            struct.pack_into("<f", buf, aoff + 8, 0.0)   # fps = 0.0f
            struct.pack_into("<i", buf, aoff + 16, 1)    # numframes = 1
            struct.pack_into("<i", buf, aoff + 20, 0)    # nummovements = 0
    nseq, seqidx = struct.unpack_from("<2i", buf, 188)
    if nseq > 0 and seqidx > 0 and seqidx + nseq * SEQ_SIZE <= len(buf):
        for i in range(nseq):
            soff = seqidx + i * SEQ_SIZE
            sflags = struct.unpack_from("<i", buf, soff + 12)[0]
            struct.pack_into("<i", buf, soff + 12, (sflags & ~STUDIO_LOOPING) | STUDIO_SNAP)
            struct.pack_into("<6f", buf, soff + 32, *([0.0] * 6))
            struct.pack_into("<2f", buf, soff + 104, 0.0, 0.0)
    for zoff in (204, 212, 220, 224, 232, 240, 248, 260, 268, 276, 284, 292, 300, 316, 320, 336):
        if zoff + 4 <= len(buf):
            struct.pack_into("<i", buf, zoff, 0)
    nbones, boneidx = struct.unpack_from("<2i", buf, 156)
    if nbones > 0 and boneidx > 0:
        (name_off,) = struct.unpack_from("<i", buf, boneidx)
        pos = boneidx + name_off
        end = buf.find(b"\x00", pos)
        if end > pos:
            old_len = end - pos
            buf[pos:end] = b"__null__"[:old_len].ljust(old_len, b"_")
    return bytes(buf)


def stamp_ultra_mdl(ultra_template: bytes, orig_mdl: bytes) -> bytes:
    """Copy original checksum + internal name (bytes 8..76) onto the ultra 0-BP template."""
    buf = bytearray(ultra_template)
    if len(orig_mdl) >= 76:
        buf[8:12] = orig_mdl[8:12]
        buf[12:76] = orig_mdl[12:76]
    return bytes(buf)


def _linear_bone_flags_offset(buf: bytearray, nbones: int) -> int | None:
    """Return byte offset of mstudiolinearbone_t::flags[0] if studiohdr2 has linear bones, else None."""
    if len(buf) < 404:
        return None
    (sh2_idx,) = struct.unpack_from("<i", buf, 400)
    if not (0 < sh2_idx <= len(buf) - 20):
        return None
    (lin_rel,) = struct.unpack_from("<i", buf, sh2_idx + 16)
    if lin_rel <= 0:
        return None
    lin_off = sh2_idx + lin_rel
    if not (0 < lin_off <= len(buf) - 8):
        return None
    lin_nb, flags_rel = struct.unpack_from("<2i", buf, lin_off)
    if lin_nb != nbones or flags_rel <= 0:
        return None
    flags_off = lin_off + flags_rel
    if flags_off + nbones * 4 > len(buf):
        return None
    return flags_off


def patch_player_weapon_mdl(
    raw: bytes,
    *,
    strip_ik: bool,
    lock_stock_bodygroups: bool = False,
    snap_sequences: bool = True,
    strip_all_proc_bones: bool = True,
    strip_taunt_prop_att_bones: bool = False,
    add_bonemerge_bones: set[str] | None = None,
    unlink_zero_flag_bones: bool = False,
    unlink_finger_bones: bool = False,
    allow_static_prop_1bone: bool = False,
) -> tuple[bytes, int, int, int, int, int, int, int]:
    """Zero flexes, procedural/jiggle bones, IK chains, taunt prop_bone* attachments,
    STUDIO_SNAP + 0 fadein/fadeout/ikrules/iklocks (kills MaintainSequenceTransitions),
    fix CBoneMergeCache BONE_USED_BY_ANYTHING escalations (syncing mstudiolinearbone_t),
    optional stock head/hat/backpack bodygroup base-shift, & DO_NOT_CAST_SHADOWS."""
    if len(raw) < 356 or raw[:4] != b"IDST":
        return raw, 0, 0, 0, 0, 0, 0, 0
    buf = bytearray(raw)
    nflexdesc, _fdi, nflexctrl, _fci, nflexrules, _fri = struct.unpack_from("<6i", buf, 260)
    (nmouths,) = struct.unpack_from("<i", buf, 292)
    flex_cleared = 0
    if nflexdesc or nflexctrl or nflexrules or nmouths:
        struct.pack_into("<i", buf, 260, 0)
        struct.pack_into("<i", buf, 268, 0)
        struct.pack_into("<i", buf, 276, 0)
        struct.pack_into("<i", buf, 292, 0)
        flex_cleared = nflexdesc + nflexctrl + nflexrules

    nbones, boneidx = struct.unpack_from("<2i", buf, 156)
    lin_flags_off = _linear_bone_flags_offset(buf, nbones) if nbones > 0 else None
    jiggles_cleared = 0
    proc_cleared = 0
    att_bones_cleared = 0
    merge_fixes = 0
    if nbones > 0 and boneidx > 0 and boneidx + nbones * BONE_SIZE <= len(buf):
        for i in range(nbones):
            off = boneidx + i * BONE_SIZE
            name_off = struct.unpack_from("<i", buf, off)[0]
            flags, proctype, _procindex = struct.unpack_from("<3i", buf, off + 160)
            new_bflags = flags
            if proctype == STUDIO_PROC_JIGGLE:
                new_bflags &= ~BONE_ALWAYS_PROCEDURAL
                struct.pack_into("<3i", buf, off + 160, new_bflags, 0, 0)
                jiggles_cleared += 1
            elif strip_all_proc_bones and proctype != 0:
                new_bflags &= ~BONE_ALWAYS_PROCEDURAL
                struct.pack_into("<3i", buf, off + 160, new_bflags, 0, 0)
                proc_cleared += 1

            end = buf.find(b"\0", off + name_off)
            bname = buf[off + name_off:end].decode("ascii", "ignore").lower() if end > off + name_off else ""

            if strip_taunt_prop_att_bones and (new_bflags & (BONE_USED_BY_ATTACHMENT | BONE_USED_BY_BONE_MERGE)):
                if not (new_bflags & (BONE_USED_BY_VERTEX_LOD6 | BONE_USED_BY_HITBOX)):
                    if bname.startswith(DEAD_PLAYER_BONE_PREFIXES):
                        new_bflags &= ~(BONE_USED_BY_ATTACHMENT | BONE_USED_BY_BONE_MERGE)
                        att_bones_cleared += 1

            if add_bonemerge_bones and bname in add_bonemerge_bones and not (new_bflags & BONE_USED_BY_BONE_MERGE):
                new_bflags |= BONE_USED_BY_BONE_MERGE
                merge_fixes += 1

            if new_bflags != flags:
                struct.pack_into("<i", buf, off + 160, new_bflags)
            if lin_flags_off is not None:
                cur_lin = struct.unpack_from("<i", buf, lin_flags_off + i * 4)[0]
                if cur_lin != new_bflags:
                    struct.pack_into("<i", buf, lin_flags_off + i * 4, new_bflags)
                    merge_fixes += 1

            # Unlink unused dead bones on 3P weapons/wearables (advance sznameindex + 1 without
            # mutating string table bytes -> Studio_BoneIndexByName returns -1 -> zero escalation!)
            if len(bname) >= 2 and (
                (unlink_zero_flag_bones and new_bflags == 0)
                or (unlink_finger_bones and bname.startswith(UNLINK_FINGER_PREFIXES))
            ):
                struct.pack_into("<i", buf, off, name_off + 1)
                merge_fixes += 1

    ik_cleared = 0
    if strip_ik:
        (nik,) = struct.unpack_from("<i", buf, 284)
        if nik > 0:
            struct.pack_into("<i", buf, 284, 0)
            ik_cleared = nik

    seqs_snapped = 0
    if snap_sequences:
        nseq, seqidx = struct.unpack_from("<2i", buf, 188)
        if nseq > 0 and seqidx > 0 and seqidx + nseq * SEQ_SIZE <= len(buf):
            for i in range(nseq):
                off = seqidx + i * SEQ_SIZE
                sflags = struct.unpack_from("<i", buf, off + 12)[0]
                fi, fo = struct.unpack_from("<2f", buf, off + 104)
                nikr, _nauto = struct.unpack_from("<2i", buf, off + 144)
                (nikl,) = struct.unpack_from("<i", buf, off + 164)
                new_sflags = sflags | STUDIO_SNAP
                if new_sflags != sflags or fi != 0.0 or fo != 0.0 or nikr != 0 or nikl != 0:
                    struct.pack_into("<i", buf, off + 12, new_sflags)
                    struct.pack_into("<2f", buf, off + 104, 0.0, 0.0)
                    struct.pack_into("<i", buf, off + 144, 0)
                    struct.pack_into("<i", buf, off + 164, 0)
                    seqs_snapped += 1

    bg_locked = 0
    if lock_stock_bodygroups:
        nbp, bpidx = struct.unpack_from("<2i", buf, 232)
        if nbp > 0 and bpidx > 0 and bpidx + nbp * 16 <= len(buf):
            for i in range(nbp):
                off = bpidx + i * 16
                name_off, nummodels, _base, modelidx = struct.unpack_from("<4i", buf, off)
                end = buf.find(b"\0", off + name_off)
                if end <= off + name_off:
                    continue
                pname = buf[off + name_off:end].decode("ascii", "ignore").lower()
                if pname in LOCK_TO_STOCK_BODYGROUPS and nummodels > 1:
                    moff = off + modelidx
                    (nmeshes0,) = struct.unpack_from("<i", buf, moff + 72)
                    if nmeshes0 > 0:
                        if len(pname) >= 2:
                            struct.pack_into("<i", buf, off, name_off + 1)
                        struct.pack_into("<i", buf, off + 8, 1 << (24 + bg_locked))
                        bg_locked += 1

    (flags,) = struct.unpack_from("<i", buf, 152)
    new_flags = flags | STUDIOHDR_FLAGS_DO_NOT_CAST_SHADOWS
    # Fast-path 1-bone identity static non-merged w_model projectiles via STUDIOHDR_FLAGS_STATIC_PROP
    if allow_static_prop_1bone and nbones == 1 and not (new_flags & STUDIOHDR_FLAGS_STATIC_PROP):
        nanim, animidx = struct.unpack_from("<2i", buf, 180)
        nseq, _seqidx = struct.unpack_from("<2i", buf, 188)
        if nanim == 1 and nseq == 1 and animidx > 0 and animidx + ANIM_SIZE <= len(buf) and boneidx > 0:
            (nf0,) = struct.unpack_from("<i", buf, animidx + 16)
            px, py, pz = struct.unpack_from("<3f", buf, boneidx + 32)
            qx, qy, qz, qw = struct.unpack_from("<4f", buf, boneidx + 44)
            if (
                nf0 == 1
                and abs(px) < 1e-3 and abs(py) < 1e-3 and abs(pz) < 1e-3
                and abs(qx) < 1e-3 and abs(qy) < 1e-3 and abs(qz) < 1e-3 and abs(abs(qw) - 1.0) < 1e-3
            ):
                new_flags |= STUDIOHDR_FLAGS_STATIC_PROP
    changed = bool(
        flex_cleared or jiggles_cleared or proc_cleared or att_bones_cleared or merge_fixes
        or ik_cleared or seqs_snapped or bg_locked or new_flags != flags
    )
    if new_flags != flags:
        struct.pack_into("<i", buf, 152, new_flags)
    return (
        (bytes(buf) if changed else raw),
        flex_cleared, jiggles_cleared, ik_cleared, bg_locked,
        seqs_snapped, proc_cleared, att_bones_cleared + merge_fixes,
    )


def prepend_mdl_material_dir(raw: bytes, extra_dir: str) -> bytes:
    """Append a new material search directory at index 0 of studiohdr_t::cdtextures without moving any existing data.

    Used for projectile MDLs that share a weapon's material directory (e.g., Air Strike's w_rocket_airstrike.mdl)
    or omit their own directory (w_drg_ball.mdl): vanilla installs fall straight through to the original dir,
    while optional Package 6 brightskins can override the projectile cleanly without affecting the held weapon.
    """
    buf = bytearray(raw)
    numtexdir, texdiridx = struct.unpack_from("<2i", buf, 212)
    orig_offsets = list(struct.unpack_from(f"<{numtexdir}i", buf, texdiridx))
    buf.extend(b"\x00" * ((-len(buf)) & 3))
    new_str_off = len(buf)
    buf.extend(extra_dir.encode("ascii") + b"\x00")
    buf.extend(b"\x00" * ((-len(buf)) & 3))
    new_table_off = len(buf)
    buf.extend(struct.pack(f"<{numtexdir + 1}i", new_str_off, *orig_offsets))
    struct.pack_into("<i", buf, 76, len(buf))
    struct.pack_into("<2i", buf, 212, numtexdir + 1, new_table_off)
    return bytes(buf)


def _strip_proxies_block(text: str) -> tuple[str, bool]:
    out: list[str] = []
    i = 0
    n = len(text)
    changed = False
    while i < n:
        m = re.search(r'(?i)"?proxies"?\s*\{', text[i:])
        if not m:
            out.append(text[i:])
            break
        start = i + m.start()
        brace = i + m.end() - 1
        out.append(text[i:start])
        depth = 0
        j = brace
        while j < n:
            ch = text[j]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    j += 1
                    break
            j += 1
        changed = True
        i = j
    return "".join(out), changed


def _strip_vmt_keys(text: str, keys: tuple[str, ...]) -> tuple[str, bool]:
    changed = False
    kept: list[str] = []
    for line in text.splitlines(keepends=True):
        low = line.strip().lower()
        if any(low.startswith(f'"{k}"') or low.startswith(f"{k} ") or low.startswith(f"{k}\t") for k in keys):
            changed = True
            continue
        kept.append(line)
    return "".join(kept), changed


STRIP_KEYS_CASUAL_MODELS = (
    "$sheenpassenabled", "$cloakpassenabled",
    "$phong", "$phongboost", "$phongexponent", "$phongexponenttexture", "$phongfresnelranges",
    "$basemapalphaphongmask", "$rimlight", "$rimlightexponent", "$rimlightboost",
    "$bumpmap", "$ssbump", "$envmap", "$envmaptint", "$envmapmask", "$lightwarptexture",
    "$detail", "$detailscale", "$detailblendfactor", "$detailblendmode",
)

STRIP_KEYS_PLAYER_BODIES = (
    "$sheenpassenabled",
    "$phong", "$phongboost", "$phongexponent", "$phongexponenttexture", "$phongfresnelranges",
    "$basemapalphaphongmask", "$rimlight", "$rimlightexponent", "$rimlightboost",
    "$bumpmap", "$envmap", "$envmaptint", "$envmapmask", "$lightwarptexture",
    "$detail", "$detailscale", "$detailblendfactor", "$detailblendmode",
)

STRIP_KEYS_FLAT_WORLD_PROPS = (
    "$bumpmap", "$bumpmap2", "$ssbump", "$envmap", "$envmaptint", "$envmapmask",
    "$envmapsaturation", "$envmapcontrast", "$normalmapalphaenvmapmask",
    "$basealphaenvmapmask", "$detail", "$detailscale", "$detailblendfactor", "$detailblendmode",
    "$blendmodulatetexture", "$parallaxmap", "$parallaxmapscale",
    "$phong", "$phongboost", "$phongexponent", "$phongexponenttexture", "$phongfresnelranges",
    "$basemapalphaphongmask", "$rimlight", "$rimlightexponent", "$rimlightboost",
    "$lightwarptexture", "$hdrbasetexture", "$hdrcompressedtexture",
)


STRIP_KEYS_PLAYER_INVUN = (
    "$sheenpassenabled",
    "$phong", "$phongboost", "$phongexponent", "$phongexponenttexture", "$phongfresnelranges",
    "$basemapalphaphongmask", "$rimlight", "$rimlightexponent", "$rimlightboost",
    "$bumpmap", "$envmap", "$envmaptint", "$envmapmask",
    "$detail", "$detailscale", "$detailblendfactor", "$detailblendmode",
)


def strip_player_body_vmt_keep_spy_invis(text: str) -> str:
    """Strip 5/6 proxies + phong/bump/rimlight/detail on player bodies while preserving spy_invis + $cloakPassEnabled."""
    no_proxies, _ = _strip_proxies_block(text)
    cleaned, _ = _strip_vmt_keys(no_proxies, STRIP_KEYS_PLAYER_BODIES)
    idx = cleaned.rfind("}")
    if idx < 0:
        return text
    minimal_proxy = '\n\t"Proxies"\n\t{\n\t\t"spy_invis"\n\t\t{\n\t\t}\n\t}\n'
    return cleaned[:idx] + minimal_proxy + cleaned[idx:]


def strip_player_invun_vmt_keep_flash(text: str) -> str:
    """Strip bumpmap/envmap/phong/rimlight/AnimatedTexture on Uber VMTs while keeping $lightwarptexture
    (required by vertexlitgeneric_dx9_helper.cpp:670,694 so SELFILLUMFRESNEL actually executes even under
    mat_bumpmap 0; mat_phong 0!) and the minimal spy_invis + InvulnLevel fade-out flashing proxies."""
    no_proxies, _ = _strip_proxies_block(text)
    cleaned, _ = _strip_vmt_keys(no_proxies, STRIP_KEYS_PLAYER_INVUN)
    idx = cleaned.rfind("}")
    if idx < 0:
        return text
    uber_proxy = (
        '\n\t"Proxies"\n'
        '\t{\n'
        '\t\t"spy_invis"\n'
        '\t\t{\n'
        '\t\t}\n'
        '\t\t"InvulnLevel"\n'
        '\t\t{\n'
        '\t\t\t"resultVar" "$invulnlevel"\n'
        '\t\t}\n'
        '\t\t"LessOrEqual"\n'
        '\t\t{\n'
        '\t\t\t"srcVar1" "$invulnlevel"\n'
        '\t\t\t"srcVar2" "$half"\n'
        '\t\t\t"lessEqualVar" "$invulnfmaxfading"\n'
        '\t\t\t"greaterVar" "$invulnfmaxfull"\n'
        '\t\t\t"resultVar" "$invulnfmaxoutput"\n'
        '\t\t}\n'
        '\t\t"Sine"\n'
        '\t\t{\n'
        '\t\t\t"resultVar" "$invulnfmax"\n'
        '\t\t\t"sineperiod" ".3"\n'
        '\t\t\t"sinemin" "$invulnfmaxoutput"\n'
        '\t\t\t"sinemax" "18"\n'
        '\t\t}\n'
        '\t\t"Equals"\n'
        '\t\t{\n'
        '\t\t\t"srcVar1" "$invulnfmax"\n'
        '\t\t\t"resultVar" "$selfillumfresnelminmaxexp[1]"\n'
        '\t\t}\n'
        '\t}\n'
    )
    return cleaned[:idx] + uber_proxy + cleaned[idx:]


def _vmt_shader(text: str) -> str:
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("//"):
            continue
        return s.split()[0].strip('"').lower()
    return ""


def _extract_vmt_tex_refs(text: str) -> list[str]:
    refs: list[str] = []
    for m in re.finditer(r'(?i)"?\$(?:basetexture|basetexture2)"?\s+"?([^"\s\}]+)"?', text):
        p = m.group(1).strip().replace("\\", "/").lstrip("/").lower()
        if p.endswith(".vtf"):
            p = p[:-4]
        if p:
            refs.append(p)
    return refs


def _find_vdf_block_spans(text: str, block_name: str) -> list[tuple[int, int, int]]:
    """Return [(header_start, open_brace_idx, close_brace_idx)] for every VDF block named `block_name`
    at ANY nesting depth, respecting quoted strings and `//` line comments."""
    spans: list[tuple[int, int, int]] = []
    # Match quoted `"Name"` or bare `Name` at start of a line (ignoring `//` commented lines)
    hdr_re = re.compile(
        r'(?im)^([ \t]*)(?:"' + re.escape(block_name) + r'"|' + re.escape(block_name) + r')'
        r'(?:[ \t]+\[\$[^\]]+\])?[ \t]*(?://[^\n]*)?\r?\n?[ \t]*\{'
    )
    n = len(text)
    search_pos = 0
    while search_pos < n:
        m = hdr_re.search(text, search_pos)
        if not m:
            break
        open_idx = m.end() - 1
        depth = 0
        in_str = False
        i = open_idx
        close_idx = -1
        while i < n:
            ch = text[i]
            if not in_str and ch == "/" and i + 1 < n and text[i + 1] == "/":
                nl = text.find("\n", i)
                if nl < 0:
                    break
                i = nl + 1
                continue
            if ch == '"' and (i == 0 or text[i - 1] != "\\"):
                in_str = not in_str
            elif not in_str:
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        close_idx = i
                        break
            i += 1
        if close_idx < 0:
            break
        spans.append((m.start(), open_idx, close_idx))
        search_pos = close_idx + 1
    return spans


def _disable_vdf_blocks(text: str, block_names: tuple[str, ...]) -> tuple[str, int]:
    """Depth-independent VDF block disabler: sets visible/enabled/wide/tall to 0 (inserting
    visible/enabled=0 if omitted) across all matching blocks regardless of tab nesting."""
    out = text
    hits = 0
    for name in block_names:
        spans = _find_vdf_block_spans(out, name)
        if not spans:
            continue
        for _hdr_start, open_idx, close_idx in reversed(spans):
            body = out[open_idx + 1 : close_idx]
            has_vis = bool(re.search(r'(?i)"visible"\s+"[^"]*"', body))
            has_ena = bool(re.search(r'(?i)"enabled"\s+"[^"]*"', body))
            body = re.sub(r'(?i)("visible"\s+)"[^"]*"', r'\g<1>"0"', body)
            body = re.sub(r'(?i)("enabled"\s+)"[^"]*"', r'\g<1>"0"', body)
            body = re.sub(r'(?i)("wide"\s+)"[^"]*"', r'\g<1>"0"', body)
            body = re.sub(r'(?i)("tall"\s+)"[^"]*"', r'\g<1>"0"', body)
            extra = ""
            if not has_vis:
                extra += '\n\t\t"visible" "0"'
            if not has_ena:
                extra += '\n\t\t"enabled" "0"'
            if extra:
                body = body.rstrip(" \t") + extra + "\n\t"
            out = out[: open_idx + 1] + body + out[close_idx:]
            hits += 1
    return out, hits


def _override_vdf_block(text: str, block_name: str, new_body: str) -> tuple[str, bool]:
    """Replace the inner body of the first VDF block named `block_name`."""
    spans = _find_vdf_block_spans(text, block_name)
    if not spans:
        return text, False
    _hdr_start, open_idx, close_idx = spans[0]
    return text[: open_idx + 1] + new_body + text[close_idx:], True


NOSCOPE_ANCHOR_VDF = (
    "\tNoScopeAnchor\n"
    "\t{\n"
    '\t\t"ControlName" "EditablePanel"\n'
    '\t\t"fieldName"   "NoScopeAnchor"\n'
    '\t\t"xpos"        "9999"\n'
    '\t\t"ypos"        "9999"\n'
    '\t\t"wide"        "1"\n'
    '\t\t"tall"        "1"\n'
    '\t\t"visible"     "1"\n'
    '\t\t"enabled"     "1"\n'
    "\t}\n\n"
)


def _pin_hudlayout_offscreen(text: str, panel_names: tuple[str, ...]) -> tuple[str, int]:
    """Insert a single off-screen NoScopeAnchor before the earliest matched hudlayout panel,
    and pin every matched panel to it (survives C++ ApplySchemeSettings SetBounds resets)."""
    matches: list[tuple[int, int, int, str]] = []
    for pname in panel_names:
        spans = _find_vdf_block_spans(text, pname)
        if spans:
            hs, oi, ci = spans[0]
            matches.append((hs, oi, ci, pname))
    if not matches:
        return text, 0
    matches.sort(key=lambda t: t[0])
    first_hdr = matches[0][0]
    pin_lines = (
        '\n\t\t"pin_to_sibling" "NoScopeAnchor"'
        '\n\t\t"pin_corner_to_sibling" "PIN_TOPLEFT"'
        '\n\t\t"pin_to_sibling_corner" "PIN_TOPLEFT"\n\t'
    )
    out = text
    has_anchor = "NoScopeAnchor" in out
    # Apply pin injections from bottom to top so earlier indices remain valid
    for _hs, _oi, ci, _pname in reversed(matches):
        out = out[:ci].rstrip(" \t") + pin_lines + out[ci:]
    # Insert NoScopeAnchor once right before the earliest matched panel
    if not has_anchor:
        out = out[:first_hdr] + NOSCOPE_ANCHOR_VDF + out[first_hdr:]
    return out, len(matches)


@dataclass(frozen=True)
class TeamStatusGeometry:
    screen_height: int
    max_size: int
    max_expand: int
    gap_6v6: int
    gap_12v12: int
    hitches: tuple[int, ...]
    width_12p: int
    constant_10_12: bool


def _f32(val: float) -> float:
    return struct.unpack("<f", struct.pack("<f", val))[0]


def _vgui_scaled_val(root_tall: int, norm_val: int) -> int:
    # vgui2/src/Scheme.cpp:1121-1129: double scale = (double)rootTall / 480.0; return (int)(norm * scale);
    return int(norm_val * (float(root_tall) / 480.0))


def _vgui_norm_val(root_tall: int, scaled_val: int) -> int:
    # vgui2/src/Scheme.cpp:1131-1137: float scale = (float)rootTall / 480.0f; return (int)(scaled / scale);
    scale = _f32(_f32(float(root_tall)) / _f32(480.0))
    return int(_f32(_f32(float(scaled_val)) / scale))


def _vgui_is_fixed_point(root_tall: int, px: int) -> bool:
    return _vgui_scaled_val(root_tall, _vgui_norm_val(root_tall, px)) == px


def _eval_teamstatus_geom(
    root_tall: int, max_size: int, max_expand: int, gap_6v6: int, gap_12v12: int
) -> tuple[list[int], dict[int, int]]:
    """Mirror CTFTeamStatus::PerformLayout() (tf_teamstatus.cpp:425-458) for N=1..14."""
    i_max_expand = _vgui_scaled_val(root_tall, max_expand)
    i_gap6 = _vgui_scaled_val(root_tall, gap_6v6)
    i_gap12 = _vgui_scaled_val(root_tall, gap_12v12)
    i_max_size = _vgui_scaled_val(root_tall, max_size)
    widths: dict[int, int] = {}
    hitches: list[int] = []
    for n in range(1, 15):
        if n <= 6:
            nw = i_max_size
        else:
            t = _f32(max(0.0, min(1.0, _f32(_f32(float(n - 6)) / _f32(6.0)))))
            ig = int(_f32(_f32(float(i_gap6)) + _f32(_f32(float(i_gap12 - i_gap6)) * t)))
            nw = (i_max_expand - (ig * (n - 1))) // n
        widths[n] = nw
        if not _vgui_is_fixed_point(root_tall, nw):
            hitches.append(n)
    return hitches, widths


def solve_teamstatus_geometry(screen_height: int) -> TeamStatusGeometry:
    """Compute CTFTeamStatus (max_size, max_expand, 6v6_gap, 12v12_gap) for any display height.

    Minimizes VGUI2 proportional-rounding mismatches (`nNewWide != GetWide()`, tf_teamstatus.cpp:452)
    and keeps player-panel width constant across Casual 10/11/12-player teams to avoid join/leave
    ApplySchemeSettings spikes. Preserves exact Stack v12 (19 / 169 / 10 / 1) at 1440p.
    """
    h_def, w_def = _eval_teamstatus_geom(screen_height, 19, 169, 10, 1)
    if not h_def and w_def[10] == w_def[11] == w_def[12] and w_def[7] <= w_def[6]:
        return TeamStatusGeometry(
            screen_height=screen_height,
            max_size=19,
            max_expand=169,
            gap_6v6=10,
            gap_12v12=1,
            hitches=(),
            width_12p=w_def[12],
            constant_10_12=True,
        )

    ms_candidates = sorted(
        [ms for ms in range(14, 25) if _vgui_is_fixed_point(screen_height, _vgui_scaled_val(screen_height, ms))],
        key=lambda ms: (abs(ms - 19), ms < 19),
    ) or [19]

    best_geom: TeamStatusGeometry | None = None
    best_key: tuple | None = None
    min_12_px = _vgui_scaled_val(screen_height, 10)
    for ms in ms_candidates[:4]:
        w6 = _vgui_scaled_val(screen_height, ms)
        for me in range(120, 210):
            for g12 in range(0, 6):
                for g6 in range(max(1, g12), 28):
                    h, w = _eval_teamstatus_geom(screen_height, ms, me, g6, g12)
                    if w[12] < min_12_px or w[7] > w6:
                        continue
                    if any(w[n + 1] > w[n] for n in range(6, 14)):
                        continue
                    h_1_6 = sum(1 for n in range(1, 7) if n in h)
                    h_10_12 = sum(1 for n in (10, 11, 12) if n in h)
                    h_7_12 = sum(1 for n in range(7, 13) if n in h)
                    h_13_14 = sum(1 for n in (13, 14) if n in h)
                    trans_10_12 = int(w[10] != w[11]) + int(w[11] != w[12])
                    trans_9_12 = int(w[9] != w[10]) + trans_10_12
                    key = (
                        h_10_12,
                        h_1_6,
                        trans_10_12,
                        h_7_12,
                        h_13_14,
                        trans_9_12,
                        g12 == 0,
                        abs(ms - 19),
                        abs(me - 169) + abs(g6 - 10) + abs(g12 - 1),
                    )
                    if best_key is None or key < best_key:
                        best_key = key
                        best_geom = TeamStatusGeometry(
                            screen_height=screen_height,
                            max_size=ms,
                            max_expand=me,
                            gap_6v6=g6,
                            gap_12v12=g12,
                            hitches=tuple(h),
                            width_12p=w[12],
                            constant_10_12=(trans_10_12 == 0),
                        )
    if best_geom is not None:
        return best_geom
    return TeamStatusGeometry(
        screen_height=screen_height,
        max_size=19,
        max_expand=169,
        gap_6v6=10,
        gap_12v12=1,
        hitches=tuple(h_def),
        width_12p=w_def[12],
        constant_10_12=(w_def[10] == w_def[11] == w_def[12]),
    )


def _patch_teamstatus_geometry(text: str, geom: TeamStatusGeometry) -> tuple[str, bool]:
    """Patch TeamStatus proportional geometry keys inside the TeamStatus VDF block."""
    def _sub_block(segment: str) -> str:
        seg = re.sub(r'("max_size"\s+)"\d+"', rf'\g<1>"{geom.max_size}"', segment)
        seg = re.sub(r'("6v6_gap"\s+)"\d+"', rf'\g<1>"{geom.gap_6v6}"', seg)
        seg = re.sub(r'("12v12_gap"\s+)"\d+"', rf'\g<1>"{geom.gap_12v12}"', seg)
        seg = re.sub(r'("team[12]_max_expand"\s+)"\d+"', rf'\g<1>"{geom.max_expand}"', seg)
        return seg

    spans = _find_vdf_block_spans(text, "TeamStatus")
    if spans:
        out = text
        for _hs, oi, ci in reversed(spans):
            out = out[:oi] + _sub_block(out[oi:ci + 1]) + out[ci + 1:]
        return out, out != text
    out = _sub_block(text)
    return out, out != text


def detect_screen_height(tf_dir: Path) -> tuple[int, str]:
    """Auto-detect TF2 vertical screen resolution from local videoconfig files (fallback 1440)."""
    candidates = (
        (tf_dir / "videoconfig_linux.cfg", r'(?i)"ScreenHeight"\s+"(\d+)"'),
        (tf_dir / "videoconfig.cfg", r'(?i)"ScreenHeight"\s+"(\d+)"'),
        (tf_dir / "cfg" / "video.txt", r'(?i)"setting\.defaultresheight"\s+"(\d+)"'),
    )
    for cfg_path, pat in candidates:
        if cfg_path.is_file():
            try:
                m = re.search(pat, cfg_path.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
            if m:
                h = int(m.group(1))
                if 480 <= h <= 4320:
                    return h, cfg_path.name
    return 1440, "default"


# ---------------------------------------------------------------------------
# Packaging helpers
# ---------------------------------------------------------------------------

def detect_tf_dir() -> Path:
    candidates = [
        Path.home() / ".var/app/com.valvesoftware.Steam/.local/share/Steam/steamapps/common/Team Fortress 2/tf",
        Path.home() / ".local/share/Steam/steamapps/common/Team Fortress 2/tf",
        Path.home() / ".steam/steam/steamapps/common/Team Fortress 2/tf",
    ]
    for c in candidates:
        if (c / "tf2_misc_dir.vpk").is_file():
            return c
    raise FileNotFoundError("Could not auto-detect TF2 `tf/` directory; pass --tf-dir PATH.")


def clean_dir(path: Path) -> Path:
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True, exist_ok=True)
    return path


def write_mod_json(folder: Path, *, addon_name: str, mod_type: str, description: str, contents: list[str]) -> None:
    payload = {
        "addon_name": addon_name,
        "type": mod_type,
        "description": description,
        "contents": contents,
    }
    (folder / "mod.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def zip_folder(folder: Path, zip_path: Path) -> None:
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for p in sorted(folder.rglob("*")):
            if p.is_file():
                zf.write(p, arcname=f"{folder.name}/{p.relative_to(folder).as_posix()}")


# ---------------------------------------------------------------------------
# Main builder
# ---------------------------------------------------------------------------

NON_WORLD_MATERIAL_ROOTS = {
    "models", "vgui", "hud", "backpack", "console", "effects", "particles", "particle",
    "sprites", "skybox", "patterns", "tools", "editor", "debug", "dev", "correction",
    "hlmv", "replay", "temp", "voice", "decals", "overlays", "signs", "overviews", "logo",
    "glass", "cubemaps", "detail", "maps", "cable",
}

STOCK_EXTRA_WORLD_MODEL_DIRS = {
    "hybridphysx", "soldier_statue", "lilchewchew", "thundermountain_fx",
    "custom", "pl_hoodoo", "ol",
}


def build_all(
    tf_dir: Path,
    out_dir: Path,
    *,
    include_cosmetic_vmts: bool = False,
    make_zips: bool = True,
    backup_pcf_dir: Path | None = None,
    screen_height: int | None = None,
) -> None:
    misc = VpkReader(tf_dir / "tf2_misc_dir.vpk")
    tex = VpkReader(tf_dir / "tf2_textures_dir.vpk")
    hl2_misc_p = tf_dir.parent / "hl2" / "hl2_misc_dir.vpk"
    hl2_tex_p = tf_dir.parent / "hl2" / "hl2_textures_dir.vpk"
    hl2_misc = VpkReader(hl2_misc_p) if hl2_misc_p.is_file() else None
    hl2_tex = VpkReader(hl2_tex_p) if hl2_tex_p.is_file() else None
    try:
        all_names = misc.names()
        all_tex = tex.names()
        out_dir.mkdir(parents=True, exist_ok=True)

        # -------------------------------------------------------------------
        # Package 1: tf2fps_01_nohats_ultra (preserves gameplay wearables & shoe-hiding cosmetics!)
        # -------------------------------------------------------------------
        p1 = clean_dir(out_dir / "tf2fps_01_nohats_ultra")
        ultra_template = build_ultra_zero_bp_template(misc.read("models/player/items/pyro/pyro_hat.mdl"))
        all_mdl_set = {n for n in all_names if n.endswith(".mdl")}
        shoe_mdls = extract_shoe_hiding_mdls(tf_dir, all_mdl_set)
        preserved_mdls = GAMEPLAY_WEARABLE_WHITELIST | shoe_mdls
        cosmetic_prefixes = (
            "models/workshop/player/",
            "models/player/items/",
            "models/workshop_partner/player/",
        )
        extra_ui_mdls = {"models/vgui/versus_doors.mdl"}
        p1_mdls = p1_phys = p1_fest = p1_gibs = p1_kept_gp = p1_kept_shoes = 0
        for name in all_names:
            if name in preserved_mdls:
                if name in GAMEPLAY_WEARABLE_WHITELIST:
                    p1_kept_gp += 1
                else:
                    p1_kept_shoes += 1
                continue
            is_cosmetic = name.startswith(cosmetic_prefixes) and "/items/" in name
            # Never null *_festivizer_projectile.mdl (those are the actual thrown Jarate/Milk/Gas/Guillotine projectiles!)
            is_festivizer = "festivizer" in name and "projectile" not in name and name.endswith(".mdl")
            # Exclude models/bots/gibs/ so casual-pre-loader QuickPrecache ("bots" keyword / Wine studiomdl) is never triggered.
            is_gib = "/gibs/" in name and name.startswith(("models/player/", "models/buildables/"))
            is_ui = name in extra_ui_mdls
            if not (is_cosmetic or is_festivizer or is_gib or is_ui):
                continue
            if name.endswith(".mdl"):
                dst = p1 / name
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(stamp_ultra_mdl(ultra_template, misc.read(name)))
                p1_mdls += 1
                if is_festivizer:
                    p1_fest += 1
                elif is_gib:
                    p1_gibs += 1
            elif name.endswith(".phy"):
                if name[:-4] + ".mdl" in preserved_mdls:
                    continue
                dst = p1 / name
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(ZERO_SOLID_PHY)
                p1_phys += 1
        write_mod_json(
            p1,
            addon_name="TF2 FPS 01 - Ultra 0-BP No-Hats & Gibs",
            mod_type="Model",
            description=(
                "True 0-bodypart, 0-bbox, non-matching-bone, STATIC_PROP null MDLs for cosmetics, "
                "festivizers, and gibs + 0-solid PHYs. Preserves functional gameplay wearables (Razorback, "
                "Danger Shield, Cozy Camper, Booties, Bootlegger, Mantreads) and Scout/Demo shoe-hiding "
                "cosmetics (so real mercs never lose feet while preserving the disguised-Spy tell). Wine-free."
            ),
            contents=[
                f"{p1_mdls} 0-BP null MDLs ({p1_fest} festivizers, {p1_gibs} gibs)",
                f"{p1_phys} 0-solid PHYs",
                f"{p1_kept_gp} gameplay wearables + {p1_kept_shoes} Scout/Demo shoe cosmetics preserved",
            ],
        )
        print(
            f"[1/6 tf2fps_01_nohats_ultra] {p1_mdls} MDLs + {p1_phys} PHYs "
            f"(kept {p1_kept_gp} gameplay wearables + {p1_kept_shoes} Scout/Demo shoe MDLs)"
        )

        # -------------------------------------------------------------------
        # Package 2: tf2fps_02_players_weapons_materials (CO-PACKAGED for mdl_relocate!)
        # -------------------------------------------------------------------
        p2 = clean_dir(out_dir / "tf2fps_02_players_weapons_materials")
        p2_mdls = p2_flex = p2_jiggle = p2_ik = p2_bg = p2_snap = p2_proc = p2_att = 0
        for name in all_names:
            if not name.endswith(".mdl"):
                continue
            is_player = (
                (name.startswith("models/player/") or name.startswith("models/workshop/player/animations/"))
                and "/items/" not in name
                and "/gibs/" not in name
            )
            is_base_merc = name.startswith("models/player/") and name.count("/") == 2 and not name.endswith("_animations.mdl")
            is_weapon = (
                name.startswith(("models/weapons/", "models/workshop/weapons/", "models/workshop_partner/weapons/"))
                and ("festivizer" not in name or "projectile" in name)
            )
            is_buildable = name.startswith("models/buildables/") and "/gibs/" not in name
            is_kept_wearable = name in preserved_mdls
            if not (is_player or is_weapon or is_buildable or is_kept_wearable):
                continue
            orig = misc.read(name)
            merc_cls = Path(name).stem.lower() if is_base_merc else None
            is_3p_attach = (
                (is_weapon or is_kept_wearable)
                and "/v_models/" not in name
                and not name.endswith(("_arms.mdl", "_animations.mdl", "c_engineer_gunslinger.mdl"))
            )
            is_w_model = name.startswith(("models/weapons/w_models/", "models/workshop/weapons/w_models/"))
            patched, fc, jc, ikc, bgc, sn, pr, ab = patch_player_weapon_mdl(
                orig,
                strip_ik=is_player,
                lock_stock_bodygroups=is_base_merc,
                snap_sequences=True,
                strip_all_proc_bones=True,
                strip_taunt_prop_att_bones=is_base_merc,
                add_bonemerge_bones=MERC_BONE_MERGE_FIXES.get(merc_cls) if merc_cls else None,
                unlink_zero_flag_bones=is_3p_attach,
                unlink_finger_bones=name.endswith("/ai_legs.mdl"),
                allow_static_prop_1bone=is_w_model,
            )
            # Prepend dedicated override dirs on projectile MDLs that share a launcher texture or omit their own dir
            # (falls back to 100% vanilla without Package 6; lets Package 6 skin Air Strike rockets & energy balls cleanly!)
            if name == "models/weapons/w_models/w_rocket_airstrike/w_rocket_airstrike.mdl":
                patched = prepend_mdl_material_dir(patched, "models\\weapons\\w_rocket_airstrike\\")
            elif name == "models/weapons/w_models/w_drg_ball.mdl":
                patched = prepend_mdl_material_dir(patched, "models\\weapons\\w_drg_ball\\")
            if patched is not orig:
                dst = p2 / name
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(patched)
                p2_mdls += 1
                p2_flex += fc
                p2_jiggle += jc
                p2_ik += ikc
                p2_bg += bgc
                p2_snap += sn
                p2_proc += pr
                p2_att += ab

        PLAYER_BODY_PREFIXES = tuple(
            f"materials/models/player/{cls}/"
            for cls in ("scout", "soldier", "pyro", "demo", "hvyweapon", "heavy", "engineer", "medic", "sniper", "spy", "hwm")
        )
        COSMETIC_VMT_PREFIXES = (
            "materials/models/player/items/",
            "materials/models/workshop/player/items/",
            "materials/models/workshop_partner/player/items/",
        )
        SPY_FAIR_TOKENS = ("spy", "watch", "cloak", "knife", "revolver", "sapper", "disguise", "invis")

        # Full-screen status overlays (burning, jarate, bleed, gas, uber, cloak, bonk, milk),
        # legacy non-PCF muzzleflash/impact sprites (keeping effects/spark for bullet tracers),
        # blinding volumetric doorway light cones / lamp glare halos,
        # ambient map smoke/steam (NEVER touching effects/smoke/smokelit.vmt used by disguise.pcf!),
        # and decorative BSP particle clutter (pl_embargo casino chips, shore splashes, paint goop) -> $no_draw 1!
        NO_DRAW_EXACT_EFFECTS = {
            "materials/effects/imcookin.vmt",
            "materials/effects/jarate_overlay.vmt",
            "materials/effects/jarate_overlay_dx80.vmt",
            "materials/effects/bleed_overlay.vmt",
            "materials/effects/bleed_overlay_dx80.vmt",
            "materials/effects/gas_overlay.vmt",
            "materials/effects/gas_overlay_dx80.vmt",
            "materials/effects/invuln_overlay_red.vmt",
            "materials/effects/invuln_overlay_red_dx80.vmt",
            "materials/effects/invuln_overlay_blue.vmt",
            "materials/effects/invuln_overlay_blue_dx80.vmt",
            "materials/effects/stealth_overlay.vmt",
            "materials/effects/stealth_overlay_dx80.vmt",
            "materials/effects/dodge_overlay.vmt",
            "materials/effects/milk_screen.vmt",
            "materials/effects/muzzleflash1.vmt",
            "materials/effects/muzzleflash2.vmt",
            "materials/effects/muzzleflash3.vmt",
            "materials/effects/muzzleflash4.vmt",
            "materials/effects/circle_nocull.vmt",
            "materials/effects/light_cone01.vmt",
            "materials/effects/lightbulb_glow_add.vmt",
            "materials/effects/lightbulb_glow_modulate.vmt",
            "materials/sprites/light_glow03.vmt",
            "materials/sprites/glow02.vmt",
            # Ambient map smoke/steam (disguise.pcf uses effects/smoke/smokelit.vmt — strictly preserved!)
            "materials/effects/smoke/smokelit_nofade.vmt",
            "materials/effects/smoke/smokelit_nofade_darker.vmt",
            "materials/effects/smoke/smokelit_nofade_add.vmt",
            "materials/effects/smokelit2/smoke2lit.vmt",
            # pl_embargo decorative map particle clutter (chips, ocean shore foam, jacuzzi splash, paint goop)
            "materials/effects/embargo/chips_black.vmt",
            "materials/effects/embargo/chips_blue.vmt",
            "materials/effects/embargo/chips_green.vmt",
            "materials/effects/embargo/chips_orange.vmt",
            "materials/effects/embargo/chips_red.vmt",
            "materials/effects/embargo/chips_yellow.vmt",
            "materials/effects/embargo/pbe_paint_splat.vmt",
            "materials/effects/embargo/pbe_paint_spray.vmt",
            "materials/effects/embargo/pbe_paint_spray_trail.vmt",
            "materials/effects/embargo/shorefx_bg.vmt",
            "materials/effects/embargo/shorefx_fg.vmt",
            "materials/effects/embargo/splash_cluster_nodepthblend.vmt",
        }

        p2_vmts = p2_player_vmts = p2_nodraw = 0
        # Emit $no_draw overrides unconditionally (covers VMTs living in hl2_misc_dir.vpk like muzzleflash1..4.vmt!)
        for name in sorted(NO_DRAW_EXACT_EFFECTS):
            dst = p2 / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(NO_DRAW_VMT, encoding="utf-8")
            p2_vmts += 1
            p2_nodraw += 1

        for name in all_names:
            if not name.endswith(".vmt"):
                continue
            if not name.startswith(("materials/models/", "materials/effects/", "materials/particle/", "materials/water/", "materials/sprites/")):
                continue
            if name.startswith("materials/models/props"):
                continue  # handled by Package 4 (flat props)
            if not include_cosmetic_vmts and name.startswith(COSMETIC_VMT_PREFIXES):
                continue
            if name in NO_DRAW_EXACT_EFFECTS:
                continue

            if name.startswith("materials/effects/spotlight_single"):
                dst = p2 / name
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_text(NO_DRAW_VMT, encoding="utf-8")
                p2_vmts += 1
                p2_nodraw += 1
                continue

            if name.startswith("materials/sprites/"):
                continue

            text = misc.read_text(name)
            tl = text.lower()

            if name.startswith("materials/effects/") and ("refract" in tl or "_rt_refraction" in tl):
                if any(k in name for k in ("distortion", "warpring", "water_warp", "conc_warp")):
                    dst = p2 / name
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.write_text(NO_DRAW_VMT, encoding="utf-8")
                    p2_vmts += 1
                    p2_nodraw += 1
                    continue

            if '"water"' in tl or tl.lstrip().startswith("water"):
                uncommented_w = re.sub(r"//[^\n]*", "", tl)
                if "$forcecheap" not in uncommented_w:
                    dst = p2 / name
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.write_text(re.sub(r"\{", '{\n\t"$forcecheap" "1"\n', text, count=1), encoding="utf-8")
                    p2_vmts += 1
                continue

            if name.startswith(PLAYER_BODY_PREFIXES):
                if "proxies" in tl and ("spy_invis" in tl or "invis" in tl):
                    dst = p2 / name
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    if "invulnlevel" in tl and "$selfillumfresnel" in tl:
                        dst.write_text(strip_player_invun_vmt_keep_flash(text), encoding="utf-8")
                    else:
                        dst.write_text(strip_player_body_vmt_keep_spy_invis(text), encoding="utf-8")
                    p2_vmts += 1
                    p2_player_vmts += 1
                continue

            if name.startswith("materials/models/"):
                if any(tok in name for tok in SPY_FAIR_TOKENS):
                    continue
                t_a, ch1 = _strip_proxies_block(text)
                t_a, ch2 = _strip_vmt_keys(t_a, STRIP_KEYS_CASUAL_MODELS)
                if ch1 or ch2:
                    dst = p2 / name
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.write_text(t_a, encoding="utf-8")
                    p2_vmts += 1

        # Also force $forcecheap 1 & strip Proxies on BSP-packed "Water" shader VMTs
        # (covers modern Casual maps like pl_embargo water_salvador_1, pl_pier, cp_gravelpit_snowy, etc.).
        # Ensure any non-stock $normalmap/$dudvmap falls back to stock Valve water VTFs so MainMenu VGUI
        # preload has zero missing-VTF skips before the BSP is mounted.
        import io as _io_w
        p2_bsp_water = 0
        maps_dir_w = tf_dir / "maps"
        if maps_dir_w.is_dir():
            seen_bsp_water: set[str] = set()
            norm_ref_re = re.compile(r'(?i)("\$(?:normalmap|dudvmap|bumpmap)"\s+")([^"]+)(")')
            for bsp_path in sorted(maps_dir_w.glob("*.bsp")):
                try:
                    with bsp_path.open("rb") as bf:
                        hdr = bf.read(8 + 64 * 16)
                        if len(hdr) < 8 + 41 * 16 or hdr[:4] != b"VBSP":
                            continue
                        pak_off, pak_len = struct.unpack_from("<ii", hdr, 8 + 40 * 16)
                        if pak_len <= 22:
                            continue
                        bf.seek(pak_off)
                        pak_bytes = bf.read(pak_len)
                    with zipfile.ZipFile(_io_w.BytesIO(pak_bytes)) as zf:
                        for info in zf.infolist():
                            nl = info.filename.lower().replace("\\", "/").lstrip("/")
                            if not nl.endswith(".vmt") or nl in seen_bsp_water or nl.startswith("materials/maps/"):
                                continue
                            if not (nl.startswith("materials/water/") or "/water/" in nl):
                                continue
                            if (p2 / nl).exists():
                                continue
                            wtxt = zf.read(info).decode("utf-8", errors="replace")
                            if _vmt_shader(wtxt) != "water":
                                continue
                            seen_bsp_water.add(nl)
                            patched_w, _ = _strip_proxies_block(wtxt)
                            patched_w, _ = _strip_vmt_keys(
                                patched_w, ("$refracttexture", "$reflecttexture", "$forceexpensive"),
                            )
                            def _fix_water_ref(m: re.Match[str]) -> str:
                                key_pre, val, q_end = m.group(1), m.group(2), m.group(3)
                                ref = val.strip().replace("\\", "/").lstrip("/").lower()
                                if ref.endswith(".vtf"):
                                    ref = ref[:-4]
                                if tex.has(f"materials/{ref}.vtf"):
                                    return m.group(0)
                                fallback = "water/tfwater001_dudv" if "dudv" in key_pre.lower() else "water/tfwater001_normal"
                                return f"{key_pre}{fallback}{q_end}"
                            patched_w = norm_ref_re.sub(_fix_water_ref, patched_w)
                            uncommented_bw = re.sub(r"//[^\n]*", "", patched_w.lower())
                            if "$forcecheap" not in uncommented_bw:
                                patched_w = re.sub(r"\{", '{\n\t"$forcecheap" "1"\n', patched_w, count=1)
                            dst = p2 / nl
                            dst.parent.mkdir(parents=True, exist_ok=True)
                            dst.write_text(patched_w, encoding="utf-8")
                            p2_vmts += 1
                            p2_bsp_water += 1
                except Exception:
                    continue

        write_mod_json(
            p2,
            addon_name="TF2 FPS 02 - Zero-IK/Flex/Snap/BoneMerge-Fixed Models, Stock Silhouettes & Stripped VMTs",
            mod_type="Skin",
            description=(
                "Co-packaged player/workshop-anim/weapon/buildable MDLs (zero CPU flexes, zero procedural/jiggle bones, "
                "zero player IK chains, STUDIO_SNAP + zero fadein/fadeout/ikrules/iklocks on all sequences, stripped "
                "taunt prop_bone* attachments, CBoneMergeCache 0x0007ff00-escalation fixes w/ synced pLinearBones for "
                "Vaccinator/Thermal Thruster/Cow Mangler/Elf Sneakers/Shin Shredders/Ludmila/ai_legs, identity 1-bone "
                "STATIC_PROP w_models, and base-shifted stock head/hat/backpack bodygroups matching .dx90.vtx 100%) + "
                "stripped VMTs preserving spy_invis on all 223 player bodies + $no_draw overlays/glare/ambient-smoke/"
                "BSP-clutter + $forcecheap 1 stock & BSP water VMTs."
            ),
            contents=[
                (
                    f"{p2_mdls} MDLs (flex={p2_flex}, jiggle={p2_jiggle}, proc={p2_proc}, ik={p2_ik}, "
                    f"snap_seqs={p2_snap}, bone_fixes={p2_att}, bg_locked={p2_bg})"
                ),
                f"{p2_vmts} stripped VMTs (incl. {p2_player_vmts} player bodies keeping spy_invis, {p2_nodraw} $no_draw, {p2_bsp_water} BSP cheap water)",
            ],
        )
        print(
            f"[2/6 tf2fps_02_players_weapons_materials] {p2_mdls} MDLs "
            f"(bg_locked={p2_bg}, ik={p2_ik}, snap={p2_snap}, proc={p2_proc}, bone_fixes={p2_att}) + "
            f"{p2_vmts} VMTs ({p2_player_vmts} player bodies, {p2_nodraw} $no_draw, {p2_bsp_water} BSP water)"
        )

        # -------------------------------------------------------------------
        # Package 3: tf2fps_03_clean_comp_particles (Tight Casual Particles!)
        # -------------------------------------------------------------------
        p3 = clean_dir(out_dir / "tf2fps_03_clean_comp_particles")
        # If casual-pre-loader has already patched tf2_misc_dir.vpk, read pristine vanilla PCFs
        # from casual-pre-loader/backup/particles/ whenever present so we never double-process!
        if backup_pcf_dir is None:
            backup_pcf_dir = Path(__file__).resolve().parent.parent / "casual-pre-loader" / "backup" / "particles"
        pcfs = [n for n in all_names if n.endswith(".pcf")]
        p3_retire = p3_persist = p3_opt = p3_retired_defs = p3_overflow = p3_from_backup = 0
        tot_orig = tot_new = 0
        for name in pcfs:
            base = Path(name).name.lower()
            # Skip error.pcf & disguise.pcf (casual-pre-loader's update_materials() fair-play guard
            # only copies `material` onto vanilla disguise.pcf, so keep Spy disguise smoke pristine).
            if base in ("disguise.pcf", "error.pcf"):
                continue
            backup_file = backup_pcf_dir / base
            if backup_file.is_file():
                raw = backup_file.read_bytes()
                p3_from_backup += 1
            else:
                raw = misc.read(name)
            needs_persist = any(tok in base for tok in RAW_PTR_PERSISTENT_TOKENS)
            doc = parse_pcf(raw)
            if any(tok in base for tok in CLUTTER_PCFS):
                doc = _make_noop_pcf(doc, persistent_safe=needs_persist)
                if needs_persist:
                    p3_persist += 1
                else:
                    p3_retire += 1
            else:
                doc = _optimize_clean_comp_pcf(doc, pcf_base=base, persistent_safe=needs_persist)
                retire_prefixes = COMBAT_PCF_RETIRE_PREFIXES.get(base)
                if retire_prefixes:
                    for el in doc.elements:
                        if doc.type_of(el) == b"DmeParticleSystemDefinition":
                            ename = el.name.decode("ascii", "ignore").lower()
                            if ename.startswith(retire_prefixes):
                                _zero_particle_def(doc, el)
                                p3_retired_defs += 1
                p3_opt += 1
            enc = encode_pcf(gc_pcf(doc))
            final_bytes = enc if len(enc) <= len(raw) else raw
            if len(final_bytes) > len(raw):
                p3_overflow += 1
            tot_orig += len(raw)
            tot_new += len(final_bytes)
            dst = p3 / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(final_bytes)
        print(
            f"[3/6 tf2fps_03_clean_comp_particles] instant-retire={p3_retire}, persist={p3_persist}, "
            f"combat-opt={p3_opt} (retired_defs={p3_retired_defs}), from_backup={p3_from_backup}, "
            f"size={tot_orig/1e6:.2f}MB->{tot_new/1e6:.2f}MB, overflows={p3_overflow}"
        )

        # -------------------------------------------------------------------
        # Package 4: tf2fps_04_flat_world_props (Complete CleanTF2+ Flat World, Props & Skybox!)
        # -------------------------------------------------------------------
        p4 = clean_dir(out_dir / "tf2fps_04_flat_world_props")
        # Pass A: Identify all opaque world, prop, and skybox VMTs & collect referenced base VTFs.
        # Strip // comments before inspecting $translucent/$alphatest/$decal/$additive (ignoring explicit "0")
        # so solid walls/props with commented-out flags or "water" in their filename still flatten cleanly,
        # while keeping fences, grates, glass, signs, and overlays 100% legit & non-cheat!
        trans_flag_re = re.compile(r'(?i)"?\$(translucent|alphatest|decal|additive)"?\s+"?([^"\s\}]+)"?')
        bump_ref_re = re.compile(r'(?i)"?\$(?:bumpmap|bumpmap2|normalmap|dudvmap)"?\s+"?([^"\s\}]+)"?')
        aux_map_vtf_re = re.compile(
            r"(?i)(?:_bump|_normal|_ssbump|_mask|_ref|_spec|_env|_lightwarp|_phong)(?:_|\d*\.vtf$)"
        )

        def _vmt_is_transparent(vmt_text: str) -> bool:
            clean = re.sub(r"//[^\n]*", "", vmt_text)
            for m in trans_flag_re.finditer(clean):
                if m.group(2).strip().lower() not in ("0", "0.0", "false"):
                    return True
            return False

        def _extract_vmt_bump_refs(vmt_text: str) -> list[str]:
            clean = re.sub(r"//[^\n]*", "", vmt_text)
            out_b: list[str] = []
            for m in bump_ref_re.finditer(clean):
                ref = m.group(1).strip().replace("\\", "/").lstrip("/").lower()
                if ref.endswith(".vtf"):
                    ref = ref[:-4]
                if ref and not ref.startswith("_rt_"):
                    out_b.append(f"materials/{ref}.vtf")
            return out_b

        def _has_stock_vtf(vtf_path: str) -> bool:
            return tex.has(vtf_path) or (hl2_tex is not None and hl2_tex.has(vtf_path))

        def _read_stock_vtf(vtf_path: str) -> bytes:
            return tex.read(vtf_path) if tex.has(vtf_path) else hl2_tex.read(vtf_path)  # type: ignore[union-attr]

        PROTECTED_VTF_PREFIXES = (
            "materials/signs/", "materials/overlays/", "materials/decals/",
            "materials/glass/", "materials/effects/", "materials/water/",
        )
        protected_vtfs: set[str] = set()       # unconditionally protected (graphic overlays/signs/glass/effects)
        trans_ref_vtfs: set[str] = set()       # referenced by translucent/alphatest/decal VMT (only skip if VTF has alpha!)
        bump_ref_vtfs: set[str] = set()        # referenced as $bumpmap/$normalmap/$dudvmap
        opaque_vmt_vtfs: set[str] = set()
        extra_vpk_vtfs: set[str] = set()
        p4_vmts = 0

        for name in all_names:
            if not name.endswith(".vmt"):
                continue
            parts = name.split("/")
            if len(parts) < 3 or parts[0] != "materials":
                continue
            root = parts[1]
            is_prop_mat = root == "models" and len(parts) >= 4 and (
                parts[2].startswith("props") or parts[2] in STOCK_EXTRA_WORLD_MODEL_DIRS
            )
            is_world_mat = root not in NON_WORLD_MATERIAL_ROOTS
            # Do NOT rewrite skybox/*.vmt: Sky_HDR_DX9 crashes if $hdrbasetexture is stripped!
            # Skyboxes flatten cleanly via their 4x4 flat VTFs alone (handled in Pass B).
            if not (is_world_mat or is_prop_mat):
                continue

            text = misc.read_text(name)
            shader = _vmt_shader(text)
            refs = _extract_vmt_tex_refs(text)
            for br in _extract_vmt_bump_refs(text):
                bump_ref_vtfs.add(br)

            is_transparent = (
                "glass" in name
                or "/water/" in name
                or name.startswith("materials/water/")
                or _vmt_is_transparent(text)
            )
            is_special_shader = shader not in (
                "lightmappedgeneric", "worldvertextransition", "vertexlitgeneric", "unlitgeneric",
            )
            if is_transparent or is_special_shader:
                # LightmappedReflective (floor_tile_001a_reflect) and opaque LightmappedGeneric under water/
                # (water_scrolling_solid -> metal/metalchrome002) do not require alpha transparency protection.
                if _vmt_is_transparent(text) or "glass" in name or shader == "water" or (
                    is_special_shader and shader != "lightmappedreflective"
                ):
                    for r in refs:
                        trans_ref_vtfs.add(f"materials/{r}.vtf")
                continue

            # Strip proxies, bumpmaps, envmaps, detail, phong, blendmodulate, hdr sky refs
            patched, _ch1 = _strip_proxies_block(text)
            patched, _ch2 = _strip_vmt_keys(patched, STRIP_KEYS_FLAT_WORLD_PROPS)
            dst = p4 / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(patched, encoding="utf-8")
            p4_vmts += 1
            for r in refs:
                cand = f"materials/{r}.vtf"
                if not cand.startswith(("materials/models/player/", "materials/models/buildables/", "materials/models/weapons/")):
                    opaque_vmt_vtfs.add(cand)

        # Also protect VTFs referenced by translucent/alphatest/decal/sign/overlay/glass/effect VMTs anywhere in tf2_misc_dir.vpk.
        # VTFs residing inside signs/overlays/decals/glass/effects are always protected; opaque world VTFs
        # (like dirtground001.vtf or steeldoor001.vtf with zero alpha flags) are NOT blocked by a decal/vertex-alpha VMT!
        for name in all_names:
            if not name.endswith(".vmt"):
                continue
            text = misc.read_text(name)
            for br in _extract_vmt_bump_refs(text):
                bump_ref_vtfs.add(br)
            is_protected_dir = name.startswith(
                ("materials/signs/", "materials/overlays/", "materials/decals/", "materials/glass/", "materials/effects/")
            )
            if is_protected_dir or _vmt_is_transparent(text):
                for r in _extract_vmt_tex_refs(text):
                    cand = f"materials/{r}.vtf"
                    if cand.startswith(PROTECTED_VTF_PREFIXES):
                        protected_vtfs.add(cand)
                    else:
                        trans_ref_vtfs.add(cand)

        # Pass B: Also flatten ALL remaining opaque world/prop/skybox VTFs directly in tf2_textures_dir.vpk
        # (covers .bsp-embedded VMTs on community & newer Casual maps that reference stock Valve VTFs!)
        for vtf_name in all_tex:
            if not vtf_name.endswith(".vtf"):
                continue
            parts = vtf_name.split("/")
            if len(parts) < 3 or parts[0] != "materials":
                continue
            root = parts[1]
            is_prop_vtf = root == "models" and len(parts) >= 4 and (
                parts[2].startswith("props") or parts[2] in STOCK_EXTRA_WORLD_MODEL_DIRS
            )
            is_sky_vtf = root == "skybox"
            is_world_vtf = root not in NON_WORLD_MATERIAL_ROOTS
            if not (is_world_vtf or is_prop_vtf or is_sky_vtf):
                continue
            if not is_sky_vtf and (
                aux_map_vtf_re.search(vtf_name)
                or any(tok in vtf_name for tok in ("glass", "window", "fence", "grate", "chainlink", "screen", "sign", "decal", "overlay", "/water/"))
            ):
                continue
            if vtf_name not in opaque_vmt_vtfs:
                extra_vpk_vtfs.add(vtf_name)

        # Stock HDR RGBS dark-slate sky color: sky_hdr_dx9.cpp:227 computes 8.0 * (rgb/255) * (a/255) -> exact #1C202A!
        QUAKE_SKYBOX_HDR_RGBS = (16, 21, 39, 4)

        p4_vtfs = p4_sky_vtfs = 0
        written_vtfs: set[str] = set()
        for vtf_name in sorted((opaque_vmt_vtfs | extra_vpk_vtfs) - protected_vtfs):
            if vtf_name.startswith(PROTECTED_VTF_PREFIXES) or not _has_stock_vtf(vtf_name):
                continue
            is_from_opaque_vmt = vtf_name in opaque_vmt_vtfs
            if vtf_name in bump_ref_vtfs:
                continue
            if not is_from_opaque_vmt and aux_map_vtf_re.search(vtf_name):
                continue
            raw_vtf = _read_stock_vtf(vtf_name)
            # Uniform matte dark-slate Quake skybox for stock LDR faces, *side horizons (Dustbowl/Upward/tf2_04/Harvest),
            # and stock RGBS compressed HDR skybox faces (exact #1C202A in both mat_hdr_level 0 and 2!).
            if vtf_name.startswith("materials/skybox/"):
                stem = Path(vtf_name).stem.lower()
                if not stem.startswith("sky_"):
                    continue
                is_side = stem.endswith("side")
                has_sky_vmt = misc.has(f"materials/skybox/{stem}.vmt")
                if "_hdr" not in stem:
                    if (
                        (is_side or (has_sky_vmt and any(stem.endswith(s) for s in ("up", "dn", "lf", "rt", "ft", "bk"))))
                        and vtf_is_flattenable_opaque(raw_vtf, allow_alpha_mask=is_side)
                    ):
                        dst = p4 / vtf_name
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        dst.write_bytes(make_flat_1x1_vtf(*QUAKE_SKYBOX_RGB, QUAKE_SKYBOX_REFL))
                        written_vtfs.add(vtf_name)
                        p4_vtfs += 1
                        p4_sky_vtfs += 1
                else:
                    hfmt = struct.unpack_from("<i", raw_vtf, 52)[0] if len(raw_vtf) >= 64 else -1
                    if hfmt == 12 and (is_side or has_sky_vmt):
                        dst = p4 / vtf_name
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        dst.write_bytes(
                            make_flat_1x1_bgra_vtf(
                                *QUAKE_SKYBOX_HDR_RGBS, QUAKE_SKYBOX_REFL, thumb_rgb=QUAKE_SKYBOX_RGB
                            )
                        )
                        written_vtfs.add(vtf_name)
                        p4_vtfs += 1
                        p4_sky_vtfs += 1
                continue
            # If referenced by any translucent/alphatest/decal VMT, protect ONLY when the VTF actually carries alpha!
            if vtf_name in trans_ref_vtfs and vtf_has_alpha_flags(raw_vtf):
                continue
            # For VTFs proven opaque by their VMT (we stripped $basealphaenvmapmask/$basemapalphaphongmask),
            # allow DXT5 specular-alpha flags and accidental NORMAL flag on diffuse $basetexture.
            if not vtf_is_flattenable_opaque(
                raw_vtf,
                allow_alpha_mask=is_from_opaque_vmt,
                allow_normal_flag=(is_from_opaque_vmt and not aux_map_vtf_re.search(vtf_name)),
            ):
                continue
            r, g, b, _refl = extract_vtf_avg_color(raw_vtf)
            r2, g2, b2, refl2 = desaturate_quake_world(r, g, b)
            flat_vtf = make_flat_1x1_vtf(r2, g2, b2, refl2)
            dst = p4 / vtf_name
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(flat_vtf)
            written_vtfs.add(vtf_name)
            p4_vtfs += 1

        # Selective cosmetic map-grime overlay blanking (keeps capture zones, cart start, arrows, patches, signage!)
        OVERLAY_KEEP_TOKS = (
            "capture", "cart_start", "no_entry", "arrow", "chevron", "stripe", "patch",
            "drain", "hatch", "vent", "rink", "space_numbers", "track_overlay", "rubber_trim", "steeldoor",
        )
        p4_grime_overlays = 0
        for name in all_names:
            if not name.startswith("materials/overlays/") or not name.endswith(".vmt"):
                continue
            if any(tok in name for tok in OVERLAY_KEEP_TOKS):
                continue
            dst = p4 / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(NO_DRAW_VMT, encoding="utf-8")
            p4_vmts += 1
            p4_grime_overlays += 1

        # Pass C: Also flatten ALL opaque BSP world & custom-model VMTs + VTFs packed inside tf/maps/*.bsp LUMP_PAKFILE
        # (plus HL2 shared world VMTs/VTFs directly referenced in BSP LUMP_TEXDATA_STRING_DATA!).
        # Source mounts BSP LUMP_PAKFILE at HEAD via AddMapPackFile (basefilesystem.cpp:1208-1237, modelloader.cpp:3587),
        # so custom VPK materials beat BSP pakfiles when cached into CMaterialSystem::m_MaterialDict on the main menu
        # before the map mounts (FindMaterialEx returns pExistingMaterial at cmaterialsystem.cpp:2798-2801!).
        # IMPORTANT: We flatten VTFs FIRST and ONLY write a BSP VMT if EVERY $basetexture/$basetexture2 it references
        # exists in written_vtfs or stock TF2/HL2 VPKs (and has balanced braces) — preventing missing-texture
        # checkerboards during MainMenu VGUI preload before the BSP is mounted!
        BSP_SKIP_RE = re.compile(
            r"(?i)(?:glass|/water/|waterfall|petal|(?:^|[/_\-])signs?(?:[/_\-\d.]|$)|screen|banner|"
            r"(?:^|[/_\-])decals?(?:[/_\-\d.]|$)|overlays?|"
            r"(?:^|[/_\-])(?:leaf|leaves|vines?|bush(?:es)?|shrubs?|ferns?|ivy|branch(?:es)?|fronds?)(?:[/_\-\d.]|$)|"
            r"fence|grate|chainlink|(?:^|[/_\-])sprites?(?:[/_\-\d.]|$)|"
            r"(?:light|sun|laser)_?beams?|glow|smoke|cobweb|spiderweb|"
            r"(?:barbed|chicken)_?wire|wirefence|fishnet|cargonet|netting|payload|bomb)"
        )
        BSP_MODEL_SKIP_DIRS = {
            "player", "weapons", "buildables", "items", "workshop", "workshop_partner",
            "vgui", "bots", "vsh", "flag", "flags", "effects", "pickups", "cart", "payload",
        }
        BSP_COSMETIC_OVERLAY_DIRS = (
            "materials/embargo/overlays/",
            "materials/casino/overlays/",
        )
        BSP_COSMETIC_OVERLAY_TOKS = (
            "graffiti", "dartboard", "leaf_pile", "maple_leaf", "stain", "dirt", "grime",
            "poster", "crack", "puddle", "litter", "trash", "paper", "blood",
        )
        import io as _io
        bsp_vmts_seen: set[str] = set()
        bsp_vmt_texts: dict[str, str] = {}
        bsp_vtf_sources: dict[str, tuple[Path, int, int, str]] = {}
        bsp_protected_vtfs: set[str] = set(protected_vtfs)
        bsp_trans_ref_vtfs: set[str] = set(trans_ref_vtfs)
        bsp_bump_ref_vtfs: set[str] = set(bump_ref_vtfs)
        hl2_world_vmts_used: set[str] = set()
        maps_dir = tf_dir / "maps"
        if maps_dir.is_dir():
            for bsp_path in sorted(maps_dir.glob("*.bsp")):
                try:
                    with bsp_path.open("rb") as bf:
                        hdr = bf.read(8 + 64 * 16)
                        if len(hdr) < 8 + 44 * 16 or hdr[:4] != b"VBSP":
                            continue
                        pak_off, pak_len = struct.unpack_from("<ii", hdr, 8 + 40 * 16)
                        td_off, td_len = struct.unpack_from("<ii", hdr, 8 + 43 * 16)
                        if hl2_misc is not None and td_len > 0:
                            bf.seek(td_off)
                            for mat in bf.read(td_len).decode("latin1", errors="ignore").split("\x00"):
                                ml = mat.strip().lower().replace("\\", "/").lstrip("/")
                                if not ml:
                                    continue
                                cand_vmt = f"materials/{ml}.vmt"
                                if not misc.has(cand_vmt) and hl2_misc.has(cand_vmt):
                                    hl2_world_vmts_used.add(cand_vmt)
                        if pak_len <= 22:
                            continue
                        bf.seek(pak_off)
                        pak_bytes = bf.read(pak_len)
                    with zipfile.ZipFile(_io.BytesIO(pak_bytes)) as zf:
                        for info in zf.infolist():
                            nl = info.filename.lower().replace("\\", "/").lstrip("/")
                            if not nl.startswith("materials/"):
                                continue
                            parts = nl.split("/")
                            if len(parts) < 3 or parts[1] == "maps":
                                continue
                            if nl.endswith(".vmt"):
                                if nl in bsp_vmts_seen or (p4 / nl).exists():
                                    continue
                                bsp_vmts_seen.add(nl)
                                # Blank pure-cosmetic BSP overlays (posters, playing cards, graffiti, dartboards, leaf piles)
                                is_bsp_cosmetic_overlay = (
                                    nl.startswith(BSP_COSMETIC_OVERLAY_DIRS)
                                    or (
                                        nl.startswith("materials/overlays/")
                                        and any(tok in nl for tok in BSP_COSMETIC_OVERLAY_TOKS)
                                        and not any(tok in nl for tok in OVERLAY_KEEP_TOKS)
                                        and "sign" not in nl
                                        and "door" not in nl
                                    )
                                )
                                if is_bsp_cosmetic_overlay:
                                    dst = p4 / nl
                                    dst.parent.mkdir(parents=True, exist_ok=True)
                                    dst.write_text(NO_DRAW_VMT, encoding="utf-8")
                                    p4_vmts += 1
                                    p4_grime_overlays += 1
                                    continue
                                txt = zf.read(info).decode("utf-8", errors="replace")
                                for br in _extract_vmt_bump_refs(txt):
                                    bsp_bump_ref_vtfs.add(br)
                                if _vmt_is_transparent(txt) or nl.startswith(
                                    ("materials/signs/", "materials/overlays/", "materials/decals/", "materials/glass/", "materials/effects/")
                                ):
                                    for r in _extract_vmt_tex_refs(txt):
                                        cand = f"materials/{r}.vtf"
                                        if cand.startswith(PROTECTED_VTF_PREFIXES):
                                            bsp_protected_vtfs.add(cand)
                                        else:
                                            bsp_trans_ref_vtfs.add(cand)
                                    continue
                                root = parts[1]
                                is_prop = root == "models" and len(parts) >= 4 and parts[2] not in BSP_MODEL_SKIP_DIRS
                                is_world = root not in NON_WORLD_MATERIAL_ROOTS
                                if not (is_world or is_prop):
                                    continue
                                shader = _vmt_shader(txt)
                                if shader not in ("lightmappedgeneric", "worldvertextransition", "vertexlitgeneric", "unlitgeneric") or BSP_SKIP_RE.search(nl):
                                    if shader != "lightmappedreflective":
                                        for r in _extract_vmt_tex_refs(txt):
                                            bsp_trans_ref_vtfs.add(f"materials/{r}.vtf")
                                    continue
                                # Skip malformed community-map VMTs (unbalanced braces or null bytes)
                                uncommented = re.sub(r"//[^\n]*", "", txt)
                                if "\x00" in txt or uncommented.count("{") == 0 or uncommented.count("{") != uncommented.count("}"):
                                    continue
                                bsp_vmt_texts[nl] = txt
                            elif nl.endswith(".vtf"):
                                if nl not in written_vtfs and nl not in bsp_vtf_sources:
                                    bsp_vtf_sources[nl] = (bsp_path, pak_off, pak_len, info.filename)
                except Exception:
                    continue

        # Also pull in opaque HL2 shared world VMTs directly referenced on TF2 maps (dev/reflectivity_*, props/hazardstrip001a, etc.)
        if hl2_misc is not None:
            for nl in sorted(hl2_world_vmts_used):
                if nl in bsp_vmt_texts or (p4 / nl).exists():
                    continue
                if nl.startswith(("materials/signs/", "materials/overlays/", "materials/decals/", "materials/glass/", "materials/effects/", "materials/tools/", "materials/water/", "materials/skybox/")):
                    continue
                if BSP_SKIP_RE.search(nl):
                    continue
                txt = hl2_misc.read_text(nl)
                if _vmt_is_transparent(txt):
                    continue
                shader = _vmt_shader(txt)
                if shader not in ("lightmappedgeneric", "worldvertextransition", "vertexlitgeneric", "unlitgeneric"):
                    continue
                bsp_vmt_texts[nl] = txt

        # Step 1: Collect & flatten referenced BSP / HL2 VTFs first!
        bsp_cand_vtfs: set[str] = set()
        for txt in bsp_vmt_texts.values():
            for r in _extract_vmt_tex_refs(txt):
                cand = f"materials/{r}.vtf"
                if not cand.startswith(("materials/models/player/", "materials/models/buildables/", "materials/models/weapons/", "materials/skybox/")):
                    bsp_cand_vtfs.add(cand)

        by_bsp: dict[tuple[Path, int, int], list[tuple[str, str]]] = {}
        p4_bsp_vtfs = 0
        for vn in sorted((bsp_cand_vtfs - bsp_protected_vtfs) - written_vtfs):
            if vn.startswith(PROTECTED_VTF_PREFIXES) or vn in bsp_bump_ref_vtfs:
                continue
            src_loc = bsp_vtf_sources.get(vn)
            if src_loc is not None:
                by_bsp.setdefault((src_loc[0], src_loc[1], src_loc[2]), []).append((vn, src_loc[3]))
            elif _has_stock_vtf(vn):
                raw_vtf = _read_stock_vtf(vn)
                if vn in bsp_trans_ref_vtfs and vtf_has_alpha_flags(raw_vtf):
                    continue
                if vtf_is_flattenable_opaque(
                    raw_vtf, allow_alpha_mask=True, allow_normal_flag=(not aux_map_vtf_re.search(vn))
                ):
                    r, g, b, _refl = extract_vtf_avg_color(raw_vtf)
                    r2, g2, b2, refl2 = desaturate_quake_world(r, g, b)
                    dst = p4 / vn
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.write_bytes(make_flat_1x1_vtf(r2, g2, b2, refl2))
                    written_vtfs.add(vn)
                    p4_bsp_vtfs += 1

        for (bsp_path, pak_off, pak_len), items in by_bsp.items():
            try:
                with bsp_path.open("rb") as bf:
                    bf.seek(pak_off)
                    pak_bytes = bf.read(pak_len)
                with zipfile.ZipFile(_io.BytesIO(pak_bytes)) as zf:
                    for vn, member in items:
                        raw_vtf = zf.read(member)
                        if vn in bsp_trans_ref_vtfs and vtf_has_alpha_flags(raw_vtf):
                            continue
                        if not vtf_is_flattenable_opaque(
                            raw_vtf, allow_alpha_mask=True, allow_normal_flag=(not aux_map_vtf_re.search(vn))
                        ):
                            continue
                        r, g, b, _refl = extract_vtf_avg_color(raw_vtf)
                        r2, g2, b2, refl2 = desaturate_quake_world(r, g, b)
                        dst = p4 / vn
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        dst.write_bytes(make_flat_1x1_vtf(r2, g2, b2, refl2))
                        written_vtfs.add(vn)
                        p4_bsp_vtfs += 1
            except Exception:
                continue

        # Step 2: ONLY write BSP / HL2 VMTs whose referenced VTFs are ALL guaranteed present outside the BSP!
        p4_bsp_vmts = 0
        for nl, txt in bsp_vmt_texts.items():
            refs = _extract_vmt_tex_refs(txt)
            if not refs:
                continue
            if not all((f"materials/{r}.vtf" in written_vtfs or _has_stock_vtf(f"materials/{r}.vtf")) for r in refs):
                continue
            patched, _ch1 = _strip_proxies_block(txt)
            patched, _ch2 = _strip_vmt_keys(patched, STRIP_KEYS_FLAT_WORLD_PROPS)
            dst = p4 / nl
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(patched, encoding="utf-8")
            p4_bsp_vmts += 1

        p4_vmts += p4_bsp_vmts
        p4_vtfs += p4_bsp_vtfs

        write_mod_json(
            p4,
            addon_name="TF2 FPS 04 - Complete CleanTF2+ Flat World, Props & Skybox",
            mod_type="Texture",
            description=(
                "Quake-contrast CleanTF2+-style flat texture suite covering ALL stock world folders (incl. lights/ & "
                "HL2 shared world textures), ALL stock prop/world-model folders, uniform matte dark-slate LDR & HDR "
                "skyboxes (#1C202A, incl. Dustbowl/Upward/tf2_04/Harvest *side horizons), selective cosmetic grime "
                "overlay blanking, AND BSP-packed custom map/prop textures using 136-byte 4x4 DXT1 VTFs desaturated "
                "to ~22% saturation and [0.16, 0.62] luminance so neon players pop off every surface. Preserves "
                "fences, grates, glass, foliage, signs, and gameplay overlays (zero wallhacks)."
            ),
            contents=[
                f"{p4_vmts} stripped flat/grime VMTs ({p4_bsp_vmts} BSP/HL2, {p4_grime_overlays} grime overlays)",
                f"{p4_vtfs} Quake-muted 4x4 flat VTFs ({p4_bsp_vtfs} BSP/HL2, {p4_sky_vtfs} matte dark-slate LDR+HDR sky faces)",
            ],
        )
        print(
            f"[4/6 tf2fps_04_flat_world_props] {p4_vmts} VMTs (+{p4_bsp_vmts} BSP/HL2, {p4_grime_overlays} grime $no_draw) + "
            f"{p4_vtfs} Quake-muted 4x4 flat VTFs (+{p4_bsp_vtfs} BSP/HL2, {p4_sky_vtfs} dark-slate sky)"
        )

        # -------------------------------------------------------------------
        # Package 5a: !00_tf2fps_stock_hud_fixes (Generic Stock Valve HUD fixes!)
        # -------------------------------------------------------------------
        if screen_height is None:
            resolved_height, height_src = detect_screen_height(tf_dir)
        else:
            resolved_height, height_src = screen_height, "--screen-height"
        ts_geom = solve_teamstatus_geometry(resolved_height)
        ts_tag = f"{ts_geom.max_size}/{ts_geom.max_expand}/{ts_geom.gap_6v6}/{ts_geom.gap_12v12}"
        ts_hitch_note = (
            "0 rounding mismatches for N=1..14"
            if not ts_geom.hitches
            else f"0 mismatches on Casual 10-12p (remaining N={list(ts_geom.hitches)})"
        )

        p5_stock = clean_dir(out_dir / "!00_tf2fps_stock_hud_fixes")
        (p5_stock / "info.vdf").write_text('"tf2fps_stock_hud_fixes"\n{\n\t"ui_version"\t"3"\n}\n', encoding="utf-8")
        FREEZEPANEL_ITEMPANEL_BODY = (
            '\n\t\t"ControlName"\t"CItemModelPanel"\n'
            '\t\t"fieldName"\t\t"itempanel"\n'
            '\t\t"xpos"\t\t\t"9999"\n'
            '\t\t"ypos"\t\t\t"9999"\n'
            '\t\t"zpos"\t\t\t"10"\n'
            '\t\t"wide"\t\t\t"0"\n'
            '\t\t"tall"\t\t\t"0"\n'
            '\t\t"visible"\t\t"0"\n'
            '\t\t"enabled"\t\t"0"\n'
            '\t\t"resize_to_text"\t"0"\n'
            '\t\t"name_only"\t\t"1"\n'
            '\t\t"model_wide"\t"0"\n'
            '\t\t"model_tall"\t"0"\n'
            '\t\t"itemmodelpanel"\n'
            '\t\t{\n'
            '\t\t\t"fieldName"\t\t"itemmodelpanel"\n'
            '\t\t\t"use_item_rendertarget"\t"0"\n'
            '\t\t\t"useparentbg"\t"1"\n'
            '\t\t\t"visible"\t\t"0"\n'
            '\t\t\t"enabled"\t\t"0"\n'
            '\t\t\t"wide"\t\t\t"0"\n'
            '\t\t\t"tall"\t\t\t"0"\n'
            '\t\t}\n'
            '\t\t"ItemLabel"\n'
            '\t\t{\n'
            '\t\t\t"ControlName"\t"Label"\n'
            '\t\t\t"fieldName"\t\t"ItemLabel"\n'
            '\t\t\t"visible"\t\t"0"\n'
            '\t\t\t"enabled"\t\t"0"\n'
            '\t\t\t"wide"\t\t\t"0"\n'
            '\t\t\t"tall"\t\t\t"0"\n'
            '\t\t}\n\t'
        )
        stock_ts_ok = False
        stock_fp_cnt = stock_pins = stock_hits = 0
        if misc.has("resource/ui/hudmatchstatus.res"):
            hms_raw = misc.read_text("resource/ui/hudmatchstatus.res")
            hms_fix, stock_ts_ok = _patch_teamstatus_geometry(hms_raw, ts_geom)
            hms_fix, sh = _disable_vdf_blocks(hms_fix, ("RankUpLabel", "RankUpShadowLabel"))
            stock_hits += sh
            if hms_fix != hms_raw:
                (p5_stock / "resource" / "ui").mkdir(parents=True, exist_ok=True)
                (p5_stock / "resource" / "ui" / "hudmatchstatus.res").write_text(hms_fix, encoding="utf-8")
        if misc.has("scripts/hudlayout.res"):
            shl_raw = misc.read_text("scripts/hudlayout.res")
            shl_fix, stock_pins = _pin_hudlayout_offscreen(shl_raw, ("HudWeaponSelection", "HudScope"))
            if stock_pins > 0:
                (p5_stock / "scripts").mkdir(parents=True, exist_ok=True)
                (p5_stock / "scripts" / "hudlayout.res").write_text(shl_fix, encoding="utf-8")
        for ip_res in ("resource/ui/freezepanel_basic.res", "resource/ui/spectator.res", "resource/ui/spectatortournament.res"):
            if misc.has(ip_res):
                ip_raw = misc.read_text(ip_res)
                ip_fix, ok = _override_vdf_block(ip_raw, "itempanel", FREEZEPANEL_ITEMPANEL_BODY)
                if ok:
                    dst = p5_stock / ip_res
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.write_text(ip_fix, encoding="utf-8")
                    stock_fp_cnt += 1
        write_mod_json(
            p5_stock,
            addon_name="TF2 FPS 05a - Stock Valve HUD Zero-Hitch TeamStatus + No-Scope + FastSwitch/ItemPanel Trim",
            mod_type="Hud",
            description=(
                "Standalone non-destructive VGUI2 override for Stock Valve HUD (works even on sv_pure 2!). "
                f"Adapts CTFTeamStatus geometry for {ts_geom.screen_height}p (from {height_src}) to {ts_tag} "
                f"({ts_hitch_note}, {'constant ' if ts_geom.constant_10_12 else ''}{ts_geom.width_12p}px at 10-12p, "
                "eliminating 5.6-6.0ms Casual join/leave ApplySchemeSettings spikes), pins HudScope (zero-refract "
                "Sniper No-Scope keeping HudScopeCharge) & HudWeaponSelection (assumes hud_fastswitch 1; Engy PDA & "
                "Spy Disguise menus unaffected) off-screen, clamps FreezePanel & Spectator itempanel cards to 0x0 "
                "(eliminating 300-400us VGUI spikes while preserving F-key inspect), and disables invisible alpha=0 "
                "RankUp* labels painted every frame."
            ),
            contents=[
                f"Stock Valve HUD {ts_geom.screen_height}p CTFTeamStatus fix ({ts_tag}, {ts_geom.width_12p}px@12p, patched={stock_ts_ok})",
                f"Off-screen pin_to_sibling (HudScope + HudWeaponSelection, pinned={stock_pins})",
                f"0x0 FreezePanel/Spectator itempanel fix ({stock_fp_cnt} files) + {stock_hits} invisible RankUp* labels disabled",
            ],
        )
        print(
            f"[5a/6 !00_tf2fps_stock_hud_fixes] teamstatus_{ts_geom.screen_height}p({ts_tag}, {ts_geom.width_12p}px@12p, "
            f"hitches={list(ts_geom.hitches)}, src={height_src})={stock_ts_ok}, offscreen_pins={stock_pins}, "
            f"itempanel_0x0={stock_fp_cnt}, disabled={stock_hits}"
        )

        # -------------------------------------------------------------------
        # Package 5b: !00_tf2fps_lean_technohud (HUD overlay for technohud)
        # -------------------------------------------------------------------
        p5 = clean_dir(out_dir / "!00_tf2fps_lean_technohud")
        (p5 / "info.vdf").write_text('"tf2fps_lean_technohud"\n{\n\t"ui_version"\t"3"\n}\n', encoding="utf-8")
        sdir = p5 / "scripts"
        adir = sdir / "animations"
        adir.mkdir(parents=True, exist_ok=True)
        (sdir / "hudanimations_th.txt").write_text(
            "// Stripped looping HUD animations for minimum VGUI CPU overhead\n"
            "event HudHealthBonusPulse {}\n"
            "event HudHealthBonusPulseLoop {}\n"
            "event HudHealthBonusPulseStop {}\n"
            "event HudHealthDyingPulse {}\n"
            "event HudHealthDyingPulseLoop {}\n"
            "event HudHealthDyingPulseStop {}\n"
            "event HudLowAmmoPulse {}\n"
            "event HudLowAmmoPulseLoop {}\n"
            "event HudLowAmmoPulseStop {}\n"
            "event HudMedicCharged {}\n"
            "event HudMedicChargedLoop {}\n"
            "event HudMedicChargedStop {}\n"
            "event TeamStatus_PlayerDead {}\n"
            "event TeamStatus_PlayerAlive {}\n"
            "event DamagedPlayer {}\n"
            "event HitMarker {}\n",
            encoding="utf-8",
        )
        (adir / "hudanimations_crosshairs.txt").write_text("// stripped\n", encoding="utf-8")
        (adir / "hudanimations_hitmarker.txt").write_text("// stripped\n", encoding="utf-8")

        technohud = tf_dir / "custom" / "technohud"
        hud_hits = 0
        th_pins = 0
        th_fp_cnt = 0
        teamstatus_fixed = False
        if technohud.is_dir():
            rdir = p5 / "resource" / "ui"
            rdir.mkdir(parents=True, exist_ok=True)
            patches = [
                ("hudmatchstatus_base.res", (
                    "FrontParticlePanel", "RoundSignModel", "MatchDoors",
                    "CountdownLabelShadow", "RankUpLabel", "RankUpShadowLabel",
                )),
                ("hudplayerclass_base.res", ("ClassModelPanel", "PlayerStatusClassImageBG", "classmodelpanelBG")),
                ("hudammoweapons.res", ("AmmoInClipShadow", "AmmoInReserveShadow", "AmmoNoClipShadow")),
                ("hudplayerhealth_base.res", ("PlayerStatusHealthValue_Shadow", "PlayerStatusMaxHealthValue_Shadow")),
                ("huddemomanpipes.res", ("NumPipesLabelDropshadow",)),
                ("targetid_base.res", ("TargetNameLabelShadow",)),
                ("freezepanelkillerhealth.res", ("PlayerStatusHealthValue_Shadow",)),
                ("spectatorguihealth_base.res", ("PlayerStatusHealthValue_Shadow",)),
                ("spectatortournamentguihealth.res", ("PlayerStatusHealthValue_Shadow",)),
                ("huditemeffectmeter_demoman_base.res", ("ItemEffectMeterCountShadow",)),
                ("huditemeffectmeter_killstreak_base.res", ("ItemEffectMeterIconShadow", "ItemEffectMeterCountShadow")),
                ("customizations/killstreak/huditemeffectmeter_killstreak_top_right.res", (
                    "ItemEffectMeterIconShadow", "ItemEffectMeterCountShadow",
                )),
                ("customizations/crosshair/hitmarker_base.res", ("HitMarker",)),
            ]
            for fname, blocks in patches:
                src = technohud / "resource" / "ui" / fname
                if src.is_file():
                    patched, n = _disable_vdf_blocks(src.read_text(encoding="utf-8", errors="replace"), blocks)
                    # Fix CTFTeamStatus::PerformLayout() proportional-rounding & join/leave spikes
                    # (tf_teamstatus.cpp:452-483) using the resolution-adapted geometry solved for resolved_height.
                    if fname == "hudmatchstatus_base.res":
                        patched, teamstatus_fixed = _patch_teamstatus_geometry(patched, ts_geom)
                    dst = rdir / fname
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.write_text(patched, encoding="utf-8")
                    hud_hits += n

            # Clamp FreezePanel & Spectator itempanel cards to 0x0 while preserving F-key hudinspectpanel.res!
            for th_ip_name in ("freezepanel_basic.res", "spectatortournament.res"):
                src_ip = technohud / "resource" / "ui" / th_ip_name
                if src_ip.is_file():
                    base_lines = [
                        ln.rstrip() for ln in src_ip.read_text(encoding="utf-8", errors="replace").splitlines()
                        if ln.strip().lower().startswith("#base")
                    ]
                    override_txt = (
                        "\n".join(base_lines)
                        + f'\n\n"resource/ui/{th_ip_name}"\n{{\n\t"itempanel"\n\t{{'
                        + FREEZEPANEL_ITEMPANEL_BODY
                        + '}\n}\n'
                    )
                    (rdir / th_ip_name).write_text(override_txt, encoding="utf-8")
                    th_fp_cnt += 1
            spec_src = technohud / "resource" / "ui" / "spectator.res"
            if spec_src.is_file():
                spec_txt = spec_src.read_text(encoding="utf-8", errors="replace")
                last_rbrace = spec_txt.rfind("}")
                if last_rbrace > 0:
                    spec_new = (
                        spec_txt[:last_rbrace].rstrip()
                        + '\n\t"itempanel"\n\t{'
                        + FREEZEPANEL_ITEMPANEL_BODY
                        + '}\n}\n'
                    )
                    (rdir / "spectator.res").write_text(spec_new, encoding="utf-8")
                    th_fp_cnt += 1

            # Zero-Refract Sniper No-Scope + Off-Screen FastSwitch HudWeaponSelection (pure .res, works on sv_pure 2!):
            # Pin both HudWeaponSelection and HudScope to an off-screen EditablePanel sibling at (9999, 9999).
            # Panel::PerformApplySchemeSettings() re-runs UpdateSiblingPin() right AFTER ApplySchemeSettings()
            # calls SetBounds(0, 0, screenWide, screenTall) -> VPanel::Solve() clips them & all children out!
            hl_src = technohud / "scripts" / "hudlayout_base.res"
            if hl_src.is_file():
                hl_txt = hl_src.read_text(encoding="utf-8", errors="replace")
                hl_new, th_pins = _pin_hudlayout_offscreen(hl_txt, ("HudWeaponSelection", "HudScope"))
                if th_pins > 0:
                    (sdir / "hudlayout_base.res").write_text(hl_new, encoding="utf-8")

        write_mod_json(
            p5,
            addon_name="TF2 FPS 05 - Lean technohud Overlay + No-Scope + Zero-Hitch TeamStatus + VGUI Trim",
            mod_type="Hud",
            description=(
                "Non-destructive overlay for technohud (loads ahead of technohud via `!00_` prefix). "
                f"Adapts CTFTeamStatus geometry for {ts_geom.screen_height}p (from {height_src}) to {ts_tag} "
                f"({ts_hitch_note}, {'constant ' if ts_geom.constant_10_12 else ''}{ts_geom.width_12p}px at 10-12p, "
                "killing 5.6-6.0ms ApplySchemeSettings spikes), pins HudScope (zero-refract Sniper No-Scope keeping "
                "HudScopeCharge) and HudWeaponSelection (assumes hud_fastswitch 1; Engy PDA & Spy Disguise menus "
                "untouched) off-screen, clamps FreezePanel's killer itempanel to 0x0 (eliminating 300-400us "
                "death-cam VGUI spikes while preserving F-key inspect), disables invisible alpha=0 HitMarker "
                "& RankUp* labels, and strips looping pulse animations plus all heavy/duplicate text drop-shadows."
            ),
            contents=[
                f"Zero-Hitch {ts_geom.screen_height}p CTFTeamStatus fix ({ts_tag}, {ts_geom.width_12p}px@12p, patched={teamstatus_fixed})",
                f"Off-screen pin_to_sibling (HudScope + HudWeaponSelection, pinned={th_pins})",
                f"0x0 FreezePanel/Spectator itempanel fix ({th_fp_cnt} files) + stripped HUD animations",
                f"{hud_hits} heavy/invisible/duplicate technohud subpanels disabled",
            ],
        )
        print(
            f"[5/6 !00_tf2fps_lean_technohud] teamstatus_{ts_geom.screen_height}p({ts_tag})={teamstatus_fixed}, "
            f"offscreen_pins={th_pins}, itempanel_0x0={th_fp_cnt}, stripped animations + {hud_hits} subpanels disabled"
        )

        # -------------------------------------------------------------------
        # Package 6: tf2fps_06_quake_brightskins (Optional Quake High-Contrast Team Neon!)
        # -------------------------------------------------------------------
        # Pre-prefixed under materials/console/models/player/ so:
        #   - Native sv_pure 1 whitelist (zero VGUI preload needed, 0 MDLs, 100% Wine-free)
        #   - Overrides Package 2's relocated console/models/player/ VMTs cleanly via load order
        #   - Toggleable independently on/off in casual-pre-loader without touching Package 2!
        # Palette: High-Contrast Team Neon + Hybrid Quake Glow (80% self-lit + 20% 3D shading)
        #   RED body=#FF1824, RED head=#FFEC20 (gold), RED accent=#FF6028, RED proj=#FF3814, RED Uber=#FFD6E0
        #   BLU body=#00AEFF, BLU head=#C0FFFF (ice-cyan), BLU accent=#54E0FF, BLU proj=#00E0FF, BLU Uber=#D4F2FF
        #   Neutral projectiles (rockets, sentry rockets, arrows, baseball, jars, cleaver, sapper) = #C4FF20 (90% self-lit)
        #   All 5 shared-UV classes (Scout, Soldier, Pyro, Engineer, Sniper) use 512x256 conservative all-LOD
        #   body-priority POINTSAMPLE+NOMIP+NOLOD 2-tone DXT5 VTFs -> zero head-colored specks on bodies!
        p6 = clean_dir(out_dir / "tf2fps_06_quake_brightskins")
        q_tex_rel = "console/models/player/tf2fps_quake"
        q_tex_dir = p6 / "materials" / q_tex_rel
        q_tex_dir.mkdir(parents=True, exist_ok=True)

        QUAKE_SELF_ILLUM_ALPHA = 204  # linear 0.80 in DXT5 base alpha -> 80% neon glow + 20% 3D shading (1 texture bind!)
        QUAKE_PROJ_ILLUM_ALPHA = 230  # linear 0.90 in DXT5 base alpha -> ultra-visible projectiles & sticky traps!
        QUAKE_PALETTE: dict[str, tuple[int, int, int]] = {
            "red_body": (255, 24, 36),
            "red_head": (255, 236, 32),
            "red_accent": (255, 96, 40),
            "red_proj": (255, 56, 20),
            "red_uber": (255, 214, 224),
            "blue_body": (0, 174, 255),
            "blue_head": (192, 255, 255),
            "blue_accent": (84, 224, 255),
            "blue_proj": (0, 224, 255),
            "blue_uber": (212, 242, 255),
            "neutral_proj": (196, 255, 32),
        }
        p6_vtfs = 0
        for tname, (cr, cg, cb) in QUAKE_PALETTE.items():
            refl = ((cr / 255.0) ** 2.2, (cg / 255.0) ** 2.2, (cb / 255.0) ** 2.2)
            if tname.endswith("_uber"):
                (q_tex_dir / f"{tname}.vtf").write_bytes(make_flat_1x1_vtf(cr, cg, cb, refl))
            elif tname.endswith("_proj"):
                (q_tex_dir / f"{tname}.vtf").write_bytes(
                    make_flat_1x1_dxt5_vtf(cr, cg, cb, QUAKE_PROJ_ILLUM_ALPHA, refl)
                )
            else:
                (q_tex_dir / f"{tname}.vtf").write_bytes(
                    make_flat_1x1_dxt5_vtf(cr, cg, cb, QUAKE_SELF_ILLUM_ALPHA, refl)
                )
            p6_vtfs += 1

        # Build crisp 512x256 conservative all-LOD body-priority POINTSAMPLE+NOMIP+NOLOD 2-tone DXT5 VTFs
        # (with alpha=204 embedded!) for all 5 classes whose head/hat/helmet bodyparts share material 0 with the body.
        TWO_TONE_BODY_CLASSES: dict[str, set[str]] = {
            "scout": {"hat", "headphones"},
            "soldier": {"hat"},
            "pyro": {"head"},
            "engineer": {"hat"},
            "sniper": {"hat"},
        }
        for cls_name, head_bps in TWO_TONE_BODY_CLASSES.items():
            uv_mask, body_grid = build_bodypart_uv_mask(misc, cls_name, head_bps, width=512, height=256)
            (q_tex_dir / f"{cls_name}_red.vtf").write_bytes(
                make_two_tone_dxt5_vtf(
                    uv_mask, body_grid, QUAKE_PALETTE["red_body"], QUAKE_PALETTE["red_head"], alpha=QUAKE_SELF_ILLUM_ALPHA
                )
            )
            (q_tex_dir / f"{cls_name}_blue.vtf").write_bytes(
                make_two_tone_dxt5_vtf(
                    uv_mask, body_grid, QUAKE_PALETTE["blue_body"], QUAKE_PALETTE["blue_head"], alpha=QUAKE_SELF_ILLUM_ALPHA
                )
            )
            p6_vtfs += 2

        def _quake_vmt(tex_key: str) -> str:
            """Single-texture-bind VertexLitGeneric brightskin (80% self-illum embedded in DXT5 alpha!)."""
            return (
                '"VertexLitGeneric"\n'
                "{\n"
                f'\t"$basetexture" "{q_tex_rel}/{tex_key}"\n'
                '\t"$halflambert" "1"\n'
                '\t"$selfillum" "1"\n'
                '\t"$selfillumtint" "[1.05 1.05 1.05]"\n'
                '\t"$cloakPassEnabled" "1"\n'
                '\t"Proxies"\n'
                "\t{\n"
                '\t\t"spy_invis"\n'
                "\t\t{\n"
                "\t\t}\n"
                "\t}\n"
                "}\n"
            )

        def _quake_uber_vmt(tex_key: str) -> str:
            """Unmistakable metallic white-tinted UberCharge with working Fresnel rim & fade-out flashing.
            $lightwarptexture forces bHasDiffuseWarp=true (vertexlitgeneric_dx9_helper.cpp:385,670,694) so
            SELFILLUMFRESNEL + c11 execute even with mat_bumpmap 0 & mat_phong 0, while line 692/1099 skips
            sampling/binding the lightwarp texture itself when $selfIllumFresnel is active."""
            return (
                '"VertexLitGeneric"\n'
                "{\n"
                f'\t"$basetexture" "{q_tex_rel}/{tex_key}"\n'
                f'\t"$lightwarptexture" "{q_tex_rel}/{tex_key}"\n'
                '\t"$halflambert" "1"\n'
                '\t"$selfillum" "1"\n'
                '\t"$selfIllumFresnel" "1"\n'
                '\t"$selfIllumFresnelMinMaxExp" "[0.35 6 2.5]"\n'
                '\t"$selfillumtint" "[1.25 1.25 1.25]"\n'
                '\t"$invulnlevel" "0"\n'
                '\t"$half" "0.5"\n'
                '\t"$invulnfmaxfading" "-10"\n'
                '\t"$invulnfmaxfull" "6"\n'
                '\t"$invulnfmaxoutput" "6"\n'
                '\t"$invulnfmax" "6"\n'
                '\t"$cloakPassEnabled" "1"\n'
                '\t"Proxies"\n'
                "\t{\n"
                '\t\t"spy_invis"\n'
                "\t\t{\n"
                "\t\t}\n"
                '\t\t"InvulnLevel"\n'
                "\t\t{\n"
                '\t\t\t"resultVar" "$invulnlevel"\n'
                "\t\t}\n"
                '\t\t"LessOrEqual"\n'
                "\t\t{\n"
                '\t\t\t"srcVar1" "$invulnlevel"\n'
                '\t\t\t"srcVar2" "$half"\n'
                '\t\t\t"lessEqualVar" "$invulnfmaxfading"\n'
                '\t\t\t"greaterVar" "$invulnfmaxfull"\n'
                '\t\t\t"resultVar" "$invulnfmaxoutput"\n'
                "\t\t}\n"
                '\t\t"Sine"\n'
                "\t\t{\n"
                '\t\t\t"resultVar" "$invulnfmax"\n'
                '\t\t\t"sineperiod" ".3"\n'
                '\t\t\t"sinemin" "$invulnfmaxoutput"\n'
                '\t\t\t"sinemax" "6"\n'
                "\t\t}\n"
                '\t\t"Equals"\n'
                "\t\t{\n"
                '\t\t\t"srcVar1" "$invulnfmax"\n'
                '\t\t\t"resultVar" "$selfillumfresnelminmaxexp[1]"\n'
                "\t\t}\n"
                "\t}\n"
                "}\n"
            )

        # Map every third-person player VMT across all 9 classes (excluding 1P hands/sleeves, gibs, masks, lenses, eyes)
        QUAKE_SKIP_SUBSTRS = (
            "_hands", "_handl", "_handr", "_sleeves", "_gib", "eyeball", "sniper_lens", "mask_",
        )
        p6_vmts = 0
        for name in all_names:
            if not name.endswith(".vmt"):
                continue
            if not name.startswith(PLAYER_BODY_PREFIXES):
                continue
            if "/items/" in name or "/gibs/" in name:
                continue
            stem = Path(name).stem.lower()
            if any(tok in stem for tok in QUAKE_SKIP_SUBSTRS):
                continue

            is_blue = "blue" in stem
            is_red = "red" in stem
            is_invun = "invun" in stem or "invuln" in stem
            is_head = "_head" in stem
            is_accent = ("backpack" in stem) or ("mech_hand" in stem)
            # Determine class dir (materials/models/player/<cls>/...)
            cls_dir = name.split("/")[3] if len(name.split("/")) > 4 else ""

            # Skip un-teamed neutral zombie heads (shared between RED & BLU; keep neutral gold/cyan safe)
            if not is_blue and not is_red:
                if stem == "engineer_mech_hand":
                    is_red = True  # RED Gunslinger arm; BLU uses engineer_mech_hand_blue
                elif is_head and "zombie" in stem:
                    # Shared neutral zombie head — bright gold-white so zombie heads still pop
                    dst = p6 / "materials" / "console" / name.removeprefix("materials/")
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.write_text(_quake_vmt("red_head"), encoding="utf-8")
                    p6_vmts += 1
                    continue
                else:
                    continue

            if is_invun:
                vmt_out = _quake_uber_vmt("blue_uber" if is_blue else "red_uber")
            elif is_head:
                vmt_out = _quake_vmt("blue_head" if is_blue else "red_head")
            elif is_accent:
                vmt_out = _quake_vmt("blue_accent" if is_blue else "red_accent")
            elif cls_dir in TWO_TONE_BODY_CLASSES:
                vmt_out = _quake_vmt(f"{cls_dir}_blue" if is_blue else f"{cls_dir}_red")
            else:
                vmt_out = _quake_vmt("blue_body" if is_blue else "red_body")

            dst = p6 / "materials" / "console" / name.removeprefix("materials/")
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(vmt_out, encoding="utf-8")
            p6_vmts += 1

        # Shared UberCharge materials used by Ubered Medic backpacks & Ubered Spy disguise masks (../../effects/invulnfx_*)
        for inv_vmt, inv_tex in (
            ("materials/models/effects/invulnfx_red.vmt", "red_uber"),
            ("materials/models/effects/invulnfx_blue.vmt", "blue_uber"),
        ):
            if misc.has(inv_vmt):
                dst = p6 / "materials" / "console" / inv_vmt.removeprefix("materials/")
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_text(_quake_uber_vmt(inv_tex), encoding="utf-8")
                p6_vmts += 1

        def _quake_static_vmt(tex_key: str) -> str:
            """Zero-proxy single-texture-bind brightskin for projectiles & Engineer buildings."""
            return (
                '"VertexLitGeneric"\n'
                "{\n"
                f'\t"$basetexture" "{q_tex_rel}/{tex_key}"\n'
                '\t"$halflambert" "1"\n'
                '\t"$selfillum" "1"\n'
                '\t"$selfillumtint" "[1.05 1.05 1.05]"\n'
                "}\n"
            )

        # High-contrast neon coverage for ALL TF2 projectiles (team-colored + neutral) & Engineer buildings/sappers
        # (all MDLs are relocated under console/ by Package 2 -> 100% native sv_pure 1, zero $ignorez!)
        SYNTHETIC_PROJ_VMTS = {
            "materials/models/weapons/w_rocket_airstrike/c_atom_launcher.vmt",
        }
        NEON_PROJ_BUILD_VMTS: dict[str, str] = {
            # Stickybombs (Stock, Scottish Resistance, Sticky Jumper, Quickiebomb Launcher)
            "materials/models/weapons/w_stickybomb/w_stickybomb_red.vmt": "red_proj",
            "materials/models/weapons/w_stickybomb/w_stickybomb_blue.vmt": "blue_proj",
            "materials/models/weapons/w_stickybomb/w_stickybomb_d_red.vmt": "red_proj",
            "materials/models/weapons/w_stickybomb/w_stickybomb_d_blue.vmt": "blue_proj",
            "materials/models/weapons/w_stickybomb/w_stickybomb2_red.vmt": "red_proj",
            "materials/models/weapons/w_stickybomb/w_stickybomb2_blue.vmt": "blue_proj",
            "materials/models/weapons/w_stickybomb/w_stickybomb3_red.vmt": "red_proj",
            "materials/models/weapons/w_stickybomb/w_stickybomb3_blue.vmt": "blue_proj",
            "materials/models/workshop/weapons/c_models/c_kingmaker_sticky/w_kingmaker_stickybomb_red.vmt": "red_proj",
            "materials/models/workshop/weapons/c_models/c_kingmaker_sticky/w_kingmaker_stickybomb_blue.vmt": "blue_proj",
            "materials/models/workshop/weapons/c_models/c_kingmaker_sticky/w_kingmaker_stickybomb_metal_red.vmt": "red_proj",
            "materials/models/workshop/weapons/c_models/c_kingmaker_sticky/w_kingmaker_stickybomb_metal_blue.vmt": "blue_proj",
            # Demoman Pipes (Stock & Loch-n-Load), Iron Bomber, Loose Cannon
            "materials/models/weapons/w_grenade_grenadelauncher/w_grenade_red.vmt": "red_proj",
            "materials/models/weapons/w_grenade_grenadelauncher/w_grenade_blue.vmt": "blue_proj",
            "materials/models/workshop/weapons/c_models/c_quadball/w_quadball_grenade_red.vmt": "red_proj",
            "materials/models/workshop/weapons/c_models/c_quadball/w_quadball_grenade_blue.vmt": "blue_proj",
            "materials/models/weapons/w_cannonball/w_cannonball_red.vmt": "red_proj",
            "materials/models/weapons/w_cannonball/w_cannonball_blue.vmt": "blue_proj",
            # Soldier Rockets (Stock/Original/Direct Hit/Black Box/Liberty/Beggar's/Jumper), Air Strike & Lvl 3 Sentry Rockets
            "materials/models/weapons/w_rocketlauncher/w_rocket01.vmt": "neutral_proj",
            "materials/models/weapons/w_rocket_airstrike/c_atom_launcher.vmt": "neutral_proj",
            "materials/models/buildables/sentry3/4rockets.vmt": "neutral_proj",
            # Pyro Flares (Flare Gun, Detonator, Scorch Shot) & Gas Passer
            "materials/models/weapons/c_items/c_flaregun_shell.vmt": "red_proj",
            "materials/models/weapons/c_items/c_flaregun_shell_blue.vmt": "blue_proj",
            "materials/models/weapons/c_items/c_gascan.vmt": "red_proj",
            "materials/models/weapons/c_items/c_gascan_blu.vmt": "blue_proj",
            # Medic Syringes, Crusader's Crossbow & Festive Crossbow Bolts
            "materials/models/weapons/syringe_projectile/syringe_projectile.vmt": "red_proj",
            "materials/models/weapons/syringe_projectile/syringe_projectile_blue.vmt": "blue_proj",
            "materials/models/weapons/c_items/c_crusaders_crossbow_xmas_proj.vmt": "red_proj",
            "materials/models/weapons/c_items/c_crusaders_crossbow_xmas_proj_blue.vmt": "blue_proj",
            "materials/models/workshop/weapons/c_models/c_crusaders_crossbow/c_crusaders_crossbow_xmas_proj.vmt": "red_proj",
            "materials/models/workshop/weapons/c_models/c_crusaders_crossbow/c_crusaders_crossbow_xmas_proj_blue.vmt": "blue_proj",
            # Engineer Rescue Ranger Bolts
            "materials/models/weapons/w_repair_claw/w_repair_claw_red.vmt": "red_proj",
            "materials/models/weapons/w_repair_claw/w_repair_claw_blue.vmt": "blue_proj",
            # Sniper Huntsman / Fortified Compound Arrows
            "materials/models/weapons/c_items/c_arrow.vmt": "neutral_proj",
            "materials/models/weapons/c_items/c_arrow_xms.vmt": "neutral_proj",
            "materials/models/weapons/w_arrow/w_arrow.vmt": "neutral_proj",
            # Scout Sandman Baseball, Wrap Assassin Bauble & Flying Guillotine
            "materials/models/weapons/v_baseball/baseball_sheet.vmt": "neutral_proj",
            "materials/models/weapons/c_items/c_xms_festive_ornament.vmt": "red_proj",
            "materials/models/weapons/c_items/c_xms_festive_ornament_blue.vmt": "blue_proj",
            "materials/models/workshop_partner/weapons/c_models/c_sd_cleaver/c_sd_cleaver.vmt": "neutral_proj",
            "materials/models/workshop_partner/weapons/c_models/c_sd_cleaver/c_sd_cleaver_bloody.vmt": "neutral_proj",
            "materials/models/weapons/c_items/c_sd_meatcleaver.vmt": "neutral_proj",
            "materials/models/weapons/c_items/c_sd_meatcleaver_bloody.vmt": "neutral_proj",
            # Jarate, Festive Jarate, Mad Milk & Bread Monster Jars (keeps translucent glass intact)
            "materials/models/weapons/c_items/c_urinejar_urine.vmt": "neutral_proj",
            "materials/models/weapons/c_items/c_urinejar_cap.vmt": "neutral_proj",
            "materials/models/weapons/c_items/c_xms_urinejar.vmt": "red_proj",
            "materials/models/weapons/c_items/c_xms_urinejar_blue.vmt": "blue_proj",
            "materials/models/workshop/weapons/c_models/c_madmilk/c_madmilk_liquid.vmt": "neutral_proj",
            "materials/models/weapons/c_items/c_mad_milk_liquid.vmt": "neutral_proj",
            "materials/models/weapons/c_items/c_breadmonster.vmt": "neutral_proj",
            "materials/models/weapons/c_items/c_breadmonster_goo.vmt": "neutral_proj",
            "materials/models/weapons/c_items/c_breadmonster_jar.vmt": "neutral_proj",
            "materials/models/weapons/c_items/c_breadmonster_milk.vmt": "neutral_proj",
            "materials/models/weapons/c_items/c_specimin_jar.vmt": "neutral_proj",
            # Cow Mangler / Pomson / Bison Energy Ball & Grappling Hook
            "materials/models/weapons/w_drg_ball/w_drg_ball.vmt": "neutral_proj",
            "materials/models/weapons/c_items/c_grappling_hook.vmt": "neutral_proj",
            # Engineer Buildings & Placed Sappers (keeps screens, Wrangler shields, blueprints & teleporter direction arrows intact)
            "materials/models/buildables/sentry1/sentry1.vmt": "red_body",
            "materials/models/buildables/sentry1/sentry1_blue.vmt": "blue_body",
            "materials/models/buildables/sentry1/mini_sentry_red.vmt": "red_proj",
            "materials/models/buildables/sentry1/mini_sentry_blue.vmt": "blue_proj",
            "materials/models/buildables/sentry1/mini_sentry_light_red.vmt": "red_head",
            "materials/models/buildables/sentry1/mini_sentry_light_blue.vmt": "blue_head",
            "materials/models/buildables/sentry2/sentry2.vmt": "red_body",
            "materials/models/buildables/sentry2/sentry2_blue.vmt": "blue_body",
            "materials/models/buildables/sentry3/sentry3.vmt": "red_body",
            "materials/models/buildables/sentry3/sentry3_blue.vmt": "blue_body",
            "materials/models/buildables/dispenser/dispenser.vmt": "red_body",
            "materials/models/buildables/dispenser/dispenser_blue.vmt": "blue_body",
            "materials/models/buildables/dispenser/dispenser_upgrades_red.vmt": "red_accent",
            "materials/models/buildables/dispenser/dispenser_upgrades_blue.vmt": "blue_accent",
            "materials/models/buildables/teleporter/teleporter.vmt": "red_body",
            "materials/models/buildables/teleporter/teleporter_blue.vmt": "blue_body",
            "materials/models/buildables/toolbox/toolbox_red.vmt": "red_accent",
            "materials/models/buildables/toolbox/toolbox_blue.vmt": "blue_accent",
            "materials/models/buildables/repair/repair_red.vmt": "red_accent",
            "materials/models/buildables/repair/repair_blue.vmt": "blue_accent",
            "materials/models/buildables/sapper/sapper_deployed.vmt": "neutral_proj",
        }
        p6_proj_build = 0
        for vmt_path, tex_key in NEON_PROJ_BUILD_VMTS.items():
            if not (misc.has(vmt_path) or vmt_path in SYNTHETIC_PROJ_VMTS):
                continue
            dst = p6 / "materials" / "console" / vmt_path.removeprefix("materials/")
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(_quake_static_vmt(tex_key), encoding="utf-8")
            p6_vmts += 1
            p6_proj_build += 1

        write_mod_json(
            p6,
            addon_name="TF2 FPS 06 - Quake High-Contrast Brightskins",
            mod_type="Skin",
            description=(
                "Quake-style High-Contrast Team Neon brightskins with Hybrid Glow (~80% self-lit + 20% 3D shading) "
                "across ALL 9 classes (incl. 512x256 conservative all-LOD body-priority POINTSAMPLE+NOMIP 2-tone heads "
                "for Pyro, Soldier, Engineer, Scout & Sniper — zero head specks on bodies) PLUS 90%-lit neon coverage "
                "for ALL projectiles (Stickybombs incl. Quickiebomb, Pipes/Cannonballs, Rockets/Air Strike/Sentry Rockets, "
                "Flares, Syringes/Crossbow, Rescue Ranger, Arrows, Balls/Baubles/Cleaver, Jars/Milk/Gas) and Engineer "
                "Buildings/Sappers. Pre-prefixed under console/ for native sv_pure 1 support; preserves Spy cloak shimmer, "
                "UberCharge fade flashing (incl. Medic backpack & Spy mask), disguise masks, Sniper sunglasses, and clean "
                "first-person arms. Zero $ignorez; Wine-free."
            ),
            contents=[
                f"{p6_vmts} single-bind brightskin VMTs (all 9 classes + Uber backpack/mask + {p6_proj_build} projectiles & buildings)",
                f"{p6_vtfs} tiny VTFs (9x 160B DXT5 solid + 2x 136B DXT1 Uber + 10x 512x256 POINTSAMPLE+NOMIP DXT5 2-tone)",
            ],
        )
        print(
            f"[6/6 tf2fps_06_quake_brightskins] {p6_vmts} single-bind VMTs "
            f"(incl. {p6_proj_build} neon projectiles/buildings) + {p6_vtfs} DXT5/DXT1 VTFs"
        )

        # -------------------------------------------------------------------
        # Config 1: modules_fps_overrides.cfg (Audited mastercomfig modules!)
        # -------------------------------------------------------------------
        modules_text = (
            "// TF2 Casual Daily-Driver Stack v12 — Audited mastercomfig Module Overrides\n"
            "// Copy or append to: tf/cfg/overrides/modules.cfg (pairs with autoexec_fps_overrides.cfg)\n"
            "//\n"
            "// Runs before overrides/autoexec.cfg (`modules_c; run_modules`) and keeps mastercomfig's\n"
            "// per-class/map-load `run_game_overrides` aliases (`cheap_water_override`, `detail_props_override`,\n"
            "// `shadowlod_override`) locked cleanly regardless of which mastercomfig preset you installed.\n"
            "\n"
            "// --- Verified Upgrades Beyond Vanilla mastercomfig `low` ---\n"
            "// Kills CShadowMgr::RenderShadows (-0.031 ms/f, halving DrawWorld; +18.9 FPS / +3.5% on sbmrk24).\n"
            "shadows=off\n"
            "// Completes info.m_bCheapWater = true (r_WaterDrawRefraction 0, tf_water_resolution 32) AND locks\n"
            "// cheap_water_override to cheap_water_full across class switches (+9.4 FPS / +1.8% on suijin).\n"
            "water=very_low\n"
            "// Sets r_worldlightmin 999999 natively (lightcache.cpp:875,976 — short-circuits TraceRay/VectorNormalize).\n"
            "lighting=very_low\n"
            "// Upgrades cl_particle_batch_mode 1 -> 2 (particle_property.cpp:125 — reuses active PATTACH_CUSTOMORIGIN\n"
            "// particle effects on the same entity instead of allocating duplicate instances).\n"
            "effects=very_low\n"
            "// Freezes killstreak weapon sheen updates (tf_sheen_framerate 0, c_tf_player.cpp:2861).\n"
            "sheens_speed=off\n"
            "// Lifts mastercomfig's default fpscap=400 ceiling (comfig.cfg:451), which otherwise caps daily play\n"
            "// below this pack's 430-890 FPS output.\n"
            "fpscap=unlimited\n"
            "\n"
            "// --- Competitive HUD-Clutter Modules (Zero Gameplay Loss) ---\n"
            "// Disables achievement HUD incl. hud_achievement_count_engineer 0 (tf_hud_achievement_tracker.cpp:15,65-68).\n"
            "hud_achievement=off\n"
            "// Sets tf_contract_competitive_show 0 & tf_contract_progress_show 0.\n"
            "hud_contracts=hide\n"
            "// Sets scr_centertime 0 (hides center-screen server text banners).\n"
            "hud_server_text=off\n"
            "// Skips mastercomfig startup ASCII logo console spam.\n"
            "logo=off\n"
            "\n"
            "// --- Baseline Low-Preset Safety Locks (Makes Pack Preset-Independent) ---\n"
            "// Guarantees identical FPS & run_game_overrides even if mastercomfig was installed with medium/high/ultra.\n"
            "lod=low\n"
            "shading=low\n"
            "phong=off\n"
            "flashlight=off\n"
            "tracers=low\n"
            "post_processing=off\n"
            "color_filter=off\n"
            "pyrovision=low\n"
            "romevision=off\n"
            "motion_blur=off\n"
            "anti_aliasing=off\n"
            "characters=very_low\n"
            "decals=off\n"
            "decals_models=off\n"
            "decals_art=off\n"
            "sprays=off\n"
            "gibs=off\n"
            "props=low\n"
            "ragdolls=off\n"
            "3dsky=off\n"
            "jigglebones=off\n"
            "ropes=off\n"
            "vsync=off\n"
            "hud_player_model=off\n"
            "hud_avatars=off\n"
            "outlines=off\n"
            "sound=low\n"
            "// Keep trilinear filtering and high texture_quality:\n"
            "// - DO NOT use `texture_filter=blocky`: comfig.cfg:392-393 aliases `lightmaps_override` to\n"
            "//   `toggle mat_filterlightmaps` (flipping lightmap filtering 0->1->0 on every class spawn)\n"
            "//   and regressed 1% low by -4.0% / p99 frametime by +6.5% in paired tf2bench A/B tests.\n"
            "// - Pack 4 & Pack 6 already shrink world/prop/player VTFs to 4x4/NOMIP, so `texture_quality=low`\n"
            "//   saves <3 MB VRAM while blurring signs/viewmodels.\n"
            "texture_filter=trilinear\n"
            "texture_quality=high\n"
            "\n"
            "// --- Optional Trade-Off Modules (Commented by Default) ---\n"
            "// Note: netcode (packet_rate/snapshot_buffer/bandwidth), console, killfeed, hud_panels, and voice_chat\n"
            "// are intentionally left untouched.\n"
            "// Disable top Casual portrait bar (+25 FPS avg / +33 FPS 0.1% low on swift.dem; also uncomment\n"
            "// `tf_use_match_hud 0` in autoexec_fps_overrides.cfg so it applies immediately before first spawn):\n"
            "// match_hud=off\n"
            "// Disable text chat completely (saves ~9-10 us/f in HudChat/HudChatHistory):\n"
            "// messages=off\n"
            "// Hide top-screen killstreak banners:\n"
            "// killstreaks=off\n"
        )
        (out_dir / "modules_fps_overrides.cfg").write_text(modules_text, encoding="utf-8")

        # -------------------------------------------------------------------
        # Config 2: autoexec_fps_overrides.cfg (Zero-Config-Dump Stack v12!)
        # -------------------------------------------------------------------
        cfg_text = (
            "// TF2 Casual Daily-Driver Stack v12 — Audited Low-Latency ConVar Overrides\n"
            "// Append to: tf/cfg/overrides/autoexec.cfg (pairs with modules_fps_overrides.cfg!)\n"
            "// Keeps mat_forcehardwaresync 1 (materialsystem/cmaterialsystem.cpp:3490 — min input-to-photon latency).\n"
            "//\n"
            "// ZERO CONFIG-DUMP POLICY: Every line below is a verified delta that mastercomfig modules either\n"
            "// do not expose or set to an inverted/slower value (audited against Source SDK / tf2_src and\n"
            "// measured with tf2bench). Module-owned settings live in modules_fps_overrides.cfg (shadows=off,\n"
            "// water=very_low, lighting=very_low, effects=very_low, sheens_speed=off, fpscap=unlimited, etc.).\n"
            "\n"
            "// --- Verified CPU / Frame-Time Wins Not Covered (or Inverted) by mastercomfig Modules ---\n"
            "// Restores Valve's 3-way barycentric blending (3 CalcAnimation + 2 BlendBones) over characters=very_low's\n"
            "// slower 4-way bilinear `anim_3wayblend 0` (public/bone_setup.cpp:2073-2114; +8.9 FPS / +1.6% on sbmrk24;\n"
            "// FCVAR_REPLICATED on online servers, which already default to 1).\n"
            "anim_3wayblend 1\n"
            "\n"
            "// Disables CPU software occlusion polygon tests (COcclusionSystem::IsOccluded, engine/OcclusionSystem.cpp:2700;\n"
            "// -0.028 ms/f, +6.8 FPS / +1.2% on sbmrk24; no mastercomfig module).\n"
            "r_occlusion 0\n"
            "\n"
            "// Genuinely unbounded static-prop LOD (engine/l_studio.cpp:2803,2818; +5.6 FPS / +1.0% on sbmrk24;\n"
            "// lod=low leaves r_staticprop_lod at -1).\n"
            "r_staticprop_lod 4\n"
            "\n"
            "// Routes bullet impacts from legacy C++ FX_DebrisFlecks/FX_DustImpact/FX_MetalSpark (whose fx_draw*\n"
            "// gates are FCVAR_DEVELOPMENTONLY and ignored in release TF2, c_impact_effects.cpp:50-51) onto\n"
            "// Package 3's already-nulled impact_fx.pcf — skips per-pellet GetColorForSurface() BSP ray traces\n"
            "// and 7-12 legacy dust/spark particle allocations per shot (fx_impact.cpp:211,260-350).\n"
            "cl_new_impact_effects 1\n"
            "\n"
            "// --- Revert Two Inverted Settings in mastercomfig `decals=off` / `flashlight=off` ---\n"
            "// r_drawbatchdecals 0 falls back to slower unbatched R_DrawDecalsAllImmediate (engine/r_decal.cpp:2862-2883).\n"
            "// r_flashlightculldepth 0 disables backface culling of projected-texture occluders (engine/shadowmgr.cpp:1715-1732).\n"
            "r_drawbatchdecals 1\n"
            "r_flashlightculldepth 1\n"
            "\n"
            "// --- Decals Fully Off (decals=off leaves r_decals/mp_decals at 1, still triggering R_DecalAlloc!) ---\n"
            "// Comment out if you want sprays or bullet holes (engine/servermsghandler.cpp:742; +4.1 FPS on sbmrk24).\n"
            "r_decals 0\n"
            "mp_decals 0\n"
            "\n"
            "// --- Clutter / Spectator Item-Panel Toggles With No mastercomfig Module ---\n"
            "// Suppresses in-game notification popups (econ_notifications.cpp:34,770) and skips automatic spectator\n"
            "// item-panel construction while preserving F-key inspect (tf_spectatorgui.cpp:934).\n"
            "cl_notifications_show_ingame 0\n"
            "cl_notifications_max_num_visible 0\n"
            "cl_spec_carrieditems 0\n"
            "\n"
            "// --- Optional Trade-Off Toggles (Commented by Default) ---\n"
            "// Immediate Match HUD disable at startup & in demos (pairs with `match_hud=off` in modules.cfg,\n"
            "// which otherwise defers `tf_use_match_hud 0` until first class spawn; +25 FPS avg on swift.dem):\n"
            "// tf_use_match_hud 0\n"
            "//\n"
            "// Model LOD choice (l_studio.cpp:2308-2353 & 4772-4775): lod=low sets `r_rootlod 2; r_lod -1`,\n"
            "// letting distant mercs drop to LOD 3-6 (+8.9 FPS 0.1% low on Full Stack v11). Note `r_lod 6` is\n"
            "// clamped back to `2` on sv_cheats 0! Uncomment `r_lod 2` only if you prefer +2.5 FPS avg over 0.1% lows:\n"
            "// r_lod 2\n"
        )
        (out_dir / "autoexec_fps_overrides.cfg").write_text(cfg_text, encoding="utf-8")

        # -------------------------------------------------------------------
        # Config 3: launch_options.txt (C++ & Live-Binary Verified Flags!)
        # -------------------------------------------------------------------
        launch_text = (
            "# TF2 Casual Daily-Driver Stack v12 — Verified Steam Launch Options\n"
            "# Every flag below is verified present in live 64-bit TF2 binaries (build 27330496) &\n"
            "# source-sdk-2013 C++, and measured in paired tf2bench FPS & loadtime (-profile) tests.\n"
            "\n"
            "## Linux (Vulkan + casual-pre-loader)\n"
            "-vulkan -novid -nojoy -nosteamcontroller -nohltv -nostartupsound -precachefontchars -softparticlesdefaultoff -particles 1 +exec w/config.cfg\n"
            "\n"
            "## Linux (Vulkan, without casual-pre-loader)\n"
            "-vulkan -novid -nojoy -nosteamcontroller -nohltv -nostartupsound -precachefontchars -softparticlesdefaultoff -particles 1\n"
            "\n"
            "## Windows (DX9 + casual-pre-loader)\n"
            "-novid -nojoy -nosteamcontroller -nohltv -nostartupsound -precachefontchars -softparticlesdefaultoff -particles 1 +exec w/config.cfg\n"
            "\n"
            "## What Each Flag Does\n"
            "- `-vulkan`                  (Linux) Explicit DXVK-native Vulkan backend (shaderapivk.so / imaterialsystem.h:627).\n"
            "- `-novid`                   Skips Valve startup intro video (engine.so).\n"
            "- `-nojoy`                   Disables joystick/gamepad init & polling (inputsystem.so; omit if using a controller).\n"
            "- `-nosteamcontroller`       Disables Steam Controller API init & polling (inputsystem.so; -110 ms SetMode w/ -nojoy).\n"
            "- `-nohltv`                  Skips SourceTV/HLTV server init & memory alloc (engine.so; demos still work normally).\n"
            "- `-nostartupsound`          Skips main-menu startup sound (GameUI.so).\n"
            "- `-precachefontchars`       Pre-rasterizes 11 HUD/scoreboard fonts at startup (client.so / tf_viewport.cpp:266).\n"
            "- `-softparticlesdefaultoff` Disables spritecard depth-feathering from shader init (stdshader_dx9.so / spritecard.cpp:44).\n"
            "- `-particles 1`             Shrinks legacy BeamTrail_t pool 2048 -> 512 (client.so / view_beams.cpp:499).\n"
            "- `+exec w/config.cfg`       Runs casual-pre-loader's sv_pure 1 preload on startup.\n"
            "\n"
            "## Dead / Harmful Launch Flags Deliberately Omitted (64-bit Linux Binary Audit)\n"
            "- Absent from 64-bit Linux TF2 binaries (100% placebo): `-noquicktime`, `-noipx`, `-nocdaudio`,\n"
            "  `-high` (Windows-only), `-heapsize`, `-primarysound`, `-snoforceformat`, `-noff`, `-noaafonts`,\n"
            "  `-small_dh`, `-novsync`.\n"
            "- Measured regression: `-threads N` (-1.7% FPS at `-threads 6`; leave default thread-pool sizing).\n"
        )
        (out_dir / "launch_options.txt").write_text(launch_text, encoding="utf-8")
        print(
            "[configs] wrote modules_fps_overrides.cfg, autoexec_fps_overrides.cfg, and launch_options.txt"
        )

        if make_zips:
            zdir = clean_dir(out_dir / "zips")
            for folder in (p1, p2, p3, p4, p5_stock, p5, p6):
                zpath = zdir / f"{folder.name}.zip"
                zip_folder(folder, zpath)
            print(f"[zips] wrote 7 ready-to-import archives to {zdir}")
    finally:
        misc.close()
        tex.close()
        if hl2_misc is not None:
            hl2_misc.close()
        if hl2_tex is not None:
            hl2_tex.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Build TF2 Casual Daily-Driver Stack v12 packages for casual-pre-loader.")
    parser.add_argument("--tf-dir", type=Path, default=None, help="Path to TF2 tf/ directory (auto-detected if omitted)")
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parent / "dist", help="Output directory")
    parser.add_argument(
        "--backup-pcf-dir",
        type=Path,
        default=None,
        help="Optional directory of pristine stock .pcf backups (auto-detects sibling casual-pre-loader/backup/particles)",
    )
    parser.add_argument(
        "--screen-height",
        type=int,
        default=None,
        help="Target display height in px for CTFTeamStatus proportional geometry (auto-detected from TF2 videoconfig; fallback 1440)",
    )
    parser.add_argument("--include-cosmetic-vmts", action="store_true", help="Also include cosmetic VMTs in package 02")
    parser.add_argument("--no-zips", action="store_true", help="Skip creating .zip archives")
    args = parser.parse_args()

    tf_dir = args.tf_dir if args.tf_dir is not None else detect_tf_dir()
    print(f"Source TF2 dir: {tf_dir}")
    build_all(
        tf_dir,
        args.out,
        include_cosmetic_vmts=args.include_cosmetic_vmts,
        make_zips=not args.no_zips,
        backup_pcf_dir=args.backup_pcf_dir,
        screen_height=args.screen_height,
    )


if __name__ == "__main__":
    main()
