"""Pure-Python PE32/PE32+ `.ico` extractor and ICO -> RGBA decoder for game patcher branding."""

from __future__ import annotations

import struct
import tempfile
import zlib
from pathlib import Path
from typing import Any

RT_ICON = 3
RT_GROUP_ICON = 14
PNG_SIG = b"\x89PNG\r\n\x1a\n"


def _rva_to_offset(rva: int, sections: list[tuple[int, int, int, int]]) -> int | None:
    for vaddr, vsize, raw_ptr, raw_size in sections:
        span = max(vsize, raw_size)
        if vaddr <= rva < vaddr + span:
            off = raw_ptr + (rva - vaddr)
            if off < raw_ptr + raw_size:
                return off
    return None


def _parse_rsrc_entries(data: bytes, rsrc_base: int, dir_offset: int) -> list[tuple[int | str, bool, int]]:
    """Parse an IMAGE_RESOURCE_DIRECTORY and return `(key, is_subdir, child_offset)`."""
    pos = rsrc_base + dir_offset
    if pos < 0 or pos + 16 > len(data):
        return []
    _chars, _ts, _maj, _min, num_named, num_id = struct.unpack_from("<IIHHHH", data, pos)
    total = num_named + num_id
    entries: list[tuple[int | str, bool, int]] = []
    cur = pos + 16
    for _ in range(min(total, 512)):
        if cur + 8 > len(data):
            break
        name_or_id, offset_to_data = struct.unpack_from("<II", data, cur)
        cur += 8
        is_subdir = bool(offset_to_data & 0x80000000)
        child_off = offset_to_data & 0x7FFFFFFF
        if name_or_id & 0x80000000:
            str_off = rsrc_base + (name_or_id & 0x7FFFFFFF)
            if str_off + 2 <= len(data):
                slen = struct.unpack_from("<H", data, str_off)[0]
                raw_name = data[str_off + 2 : str_off + 2 + slen * 2]
                key: int | str = raw_name.decode("utf-16-le", errors="replace")
            else:
                key = ""
        else:
            key = name_or_id
        entries.append((key, is_subdir, child_off))
    return entries


def _read_rsrc_leaf(
    data: bytes,
    rsrc_base: int,
    leaf_offset: int,
    sections: list[tuple[int, int, int, int]],
) -> bytes | None:
    pos = rsrc_base + leaf_offset
    if pos < 0 or pos + 16 > len(data):
        return None
    data_rva, size, _cp, _res = struct.unpack_from("<IIII", data, pos)
    raw_off = _rva_to_offset(data_rva, sections)
    if raw_off is None or raw_off + size > len(data) or size <= 0:
        return None
    return data[raw_off : raw_off + size]


def extract_icon_from_pe(exe_path: str | Path, out_ico_path: str | Path) -> Path | None:
    """Extract the primary Windows `.ico` group from a PE32/PE32+ executable's `.rsrc` section."""
    path = Path(exe_path).resolve()
    if not path.is_file():
        return None
    data = path.read_bytes()
    if len(data) < 0x40 or data[:2] != b"MZ":
        return None

    pe_off = struct.unpack_from("<I", data, 0x3C)[0]
    if pe_off + 24 > len(data) or data[pe_off : pe_off + 4] != b"PE\x00\x00":
        return None

    _machine, num_sections, _ts, _sym, _nsym, opt_size, _chars = struct.unpack_from(
        "<HHIIIHH", data, pe_off + 4
    )
    opt_off = pe_off + 24
    opt_magic = struct.unpack_from("<H", data, opt_off)[0]
    is_pe64 = opt_magic == 0x20B
    dd_off = opt_off + (112 if is_pe64 else 96)
    # DataDirectory[2] = Resource Table
    if dd_off + 24 > opt_off + opt_size:
        return None
    rsrc_rva, rsrc_size = struct.unpack_from("<II", data, dd_off + 16)
    if rsrc_rva == 0 or rsrc_size == 0:
        return None

    sec_off = opt_off + opt_size
    sections: list[tuple[int, int, int, int]] = []
    for i in range(num_sections):
        base = sec_off + i * 40
        if base + 40 > len(data):
            break
        vsize, vaddr, raw_size, raw_ptr = struct.unpack_from("<IIII", data, base + 8)
        sections.append((vaddr, vsize, raw_ptr, raw_size))

    rsrc_base = _rva_to_offset(rsrc_rva, sections)
    if rsrc_base is None:
        return None

    root_entries = _parse_rsrc_entries(data, rsrc_base, 0)
    icon_dir_off: int | None = None
    group_dir_off: int | None = None
    for key, is_sub, off in root_entries:
        if not is_sub:
            continue
        if key == RT_ICON:
            icon_dir_off = off
        elif key == RT_GROUP_ICON:
            group_dir_off = off

    if icon_dir_off is None or group_dir_off is None:
        return None

    # Map RT_ICON id -> raw bytes (take first language leaf)
    icons_by_id: dict[int, bytes] = {}
    for icon_id, is_sub, id_off in _parse_rsrc_entries(data, rsrc_base, icon_dir_off):
        if not is_sub or not isinstance(icon_id, int):
            continue
        langs = _parse_rsrc_entries(data, rsrc_base, id_off)
        for _lang, lang_is_sub, leaf_off in langs:
            if not lang_is_sub:
                blob = _read_rsrc_leaf(data, rsrc_base, leaf_off, sections)
                if blob:
                    icons_by_id[icon_id] = blob
                    break

    if not icons_by_id:
        return None

    # Take first RT_GROUP_ICON entry (main application icon)
    group_blob: bytes | None = None
    for _grp_key, is_sub, grp_off in _parse_rsrc_entries(data, rsrc_base, group_dir_off):
        if not is_sub:
            continue
        for _lang, lang_is_sub, leaf_off in _parse_rsrc_entries(data, rsrc_base, grp_off):
            if not lang_is_sub:
                blob = _read_rsrc_leaf(data, rsrc_base, leaf_off, sections)
                if blob and len(blob) >= 6:
                    group_blob = blob
                    break
        if group_blob:
            break

    if not group_blob:
        return None

    reserved, res_type, count = struct.unpack_from("<HHH", group_blob, 0)
    if reserved != 0 or res_type != 1 or count == 0:
        return None

    frames: list[tuple[int, int, int, int, int, int, bytes]] = []
    pos = 6
    for _ in range(count):
        if pos + 14 > len(group_blob):
            break
        w, h, color_count, res, planes, bit_count, _bytes_in_res, icon_id = struct.unpack_from(
            "<BBBBHHIH", group_blob, pos
        )
        pos += 14
        blob = icons_by_id.get(icon_id)
        if blob:
            frames.append((w, h, color_count, res, planes, bit_count, blob))

    if not frames:
        return None

    # Reconstruct standard .ico file (ICONDIR + ICONDIRENTRY[] + image blobs)
    header = bytearray(struct.pack("<HHH", 0, 1, len(frames)))
    body = bytearray()
    data_offset = 6 + 16 * len(frames)
    for w, h, color_count, res, planes, bit_count, blob in frames:
        header.extend(
            struct.pack(
                "<BBBBHHII",
                w,
                h,
                color_count,
                res,
                planes,
                bit_count,
                len(blob),
                data_offset,
            )
        )
        body.extend(blob)
        data_offset += len(blob)

    out_path = Path(out_ico_path).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(bytes(header) + bytes(body))
    return out_path


def extract_icon_bytes_from_pe(pe_path: str | Path) -> bytes | None:
    """Extract primary PE icon group and return valid `.ico` bytes (or None if absent)."""
    with tempfile.TemporaryDirectory() as td:
        out = extract_icon_from_pe(pe_path, Path(td) / "icon.ico")
        if out is None or not out.is_file():
            return None
        return out.read_bytes()


def _decode_png_rgba(png_bytes: bytes) -> tuple[int, int, bytes] | None:
    """Minimal pure-Python PNG -> RGBA decoder (8-bit RGB/RGBA/indexed/grayscale)."""
    if not png_bytes.startswith(PNG_SIG):
        return None
    pos = 8
    width = height = bit_depth = color_type = 0
    idat = bytearray()
    palette: list[tuple[int, int, int]] = []
    trns: bytes = b""

    while pos + 8 <= len(png_bytes):
        length, ctype = struct.unpack_from(">I4s", png_bytes, pos)
        pos += 8
        chunk = png_bytes[pos : pos + length]
        pos += length + 4  # skip CRC
        if ctype == b"IHDR" and len(chunk) >= 13:
            width, height, bit_depth, color_type, comp, filt, interlace = struct.unpack_from(
                ">IIBBBBB", chunk, 0
            )
            if comp != 0 or filt != 0 or interlace != 0 or bit_depth != 8:
                return None
        elif ctype == b"PLTE":
            for i in range(0, len(chunk) - 2, 3):
                palette.append((chunk[i], chunk[i + 1], chunk[i + 2]))
        elif ctype == b"tRNS":
            trns = chunk
        elif ctype == b"IDAT":
            idat.extend(chunk)
        elif ctype == b"IEND":
            break

    if width <= 0 or height <= 0 or not idat:
        return None

    bpp = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(color_type)
    if bpp is None:
        return None

    try:
        raw = zlib.decompress(bytes(idat))
    except zlib.error:
        return None

    stride = width * bpp
    if len(raw) < height * (stride + 1):
        return None

    def paeth(a: int, b: int, c: int) -> int:
        p = a + b - c
        pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
        if pa <= pb and pa <= pc:
            return a
        return b if pb <= pc else c

    recon = bytearray(height * stride)
    prev_row = bytes(stride)
    idx = 0
    for y in range(height):
        ftype = raw[idx]
        idx += 1
        row = bytearray(raw[idx : idx + stride])
        idx += stride
        if ftype == 1:  # Sub
            for i in range(bpp, stride):
                row[i] = (row[i] + row[i - bpp]) & 0xFF
        elif ftype == 2:  # Up
            for i in range(stride):
                row[i] = (row[i] + prev_row[i]) & 0xFF
        elif ftype == 3:  # Average
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + ((left + prev_row[i]) >> 1)) & 0xFF
        elif ftype == 4:  # Paeth
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                up = prev_row[i]
                up_left = prev_row[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + paeth(left, up, up_left)) & 0xFF
        elif ftype != 0:
            return None
        recon[y * stride : (y + 1) * stride] = row
        prev_row = bytes(row)

    out = bytearray(width * height * 4)
    o = 0
    if color_type == 6:  # RGBA
        return width, height, bytes(recon)
    elif color_type == 2:  # RGB
        for i in range(0, len(recon), 3):
            out[o : o + 4] = bytes((recon[i], recon[i + 1], recon[i + 2], 255))
            o += 4
    elif color_type == 3:  # Indexed
        for pix in recon:
            r, g, b = palette[pix] if pix < len(palette) else (0, 0, 0)
            a = trns[pix] if pix < len(trns) else 255
            out[o : o + 4] = bytes((r, g, b, a))
            o += 4
    elif color_type == 4:  # Gray + Alpha
        for i in range(0, len(recon), 2):
            v, a = recon[i], recon[i + 1]
            out[o : o + 4] = bytes((v, v, v, a))
            o += 4
    elif color_type == 0:  # Gray
        for v in recon:
            out[o : o + 4] = bytes((v, v, v, 255))
            o += 4
    return width, height, bytes(out)


def _decode_dib_rgba(blob: bytes, fallback_w: int, fallback_h: int) -> tuple[int, int, bytes] | None:
    """Decode an uncompressed Windows ICO DIB (32/24/8/4-bit BI_RGB + AND mask) to RGBA."""
    if len(blob) < 40:
        return None
    hdr_size, w, h_double, _planes, bpp, comp, _img_sz, _xp, _yp, clr_used, _imp = struct.unpack_from(
        "<IiiHHIIiiII", blob, 0
    )
    if hdr_size < 40 or comp != 0:
        return None
    width = w if w > 0 else fallback_w
    height = abs(h_double) // 2 if h_double != 0 else fallback_h
    if width <= 0 or height <= 0 or width > 512 or height > 512:
        return None
    top_down = h_double < 0

    palette_count = clr_used if clr_used > 0 else (1 << bpp if bpp <= 8 else 0)
    pal_off = hdr_size
    palette: list[tuple[int, int, int]] = []
    for i in range(palette_count):
        p = pal_off + i * 4
        if p + 4 > len(blob):
            break
        b, g, r, _ = blob[p : p + 4]
        palette.append((r, g, b))

    xor_off = pal_off + palette_count * 4
    xor_stride = ((width * bpp + 31) // 32) * 4
    and_off = xor_off + xor_stride * height
    and_stride = ((width + 31) // 32) * 4

    if xor_off + xor_stride * height > len(blob):
        return None
    has_and = and_off + and_stride * height <= len(blob)

    rgba = bytearray(width * height * 4)
    any_nonzero_alpha = False
    for row_idx in range(height):
        src_y = row_idx if top_down else (height - 1 - row_idx)
        row_off = xor_off + src_y * xor_stride
        and_row_off = and_off + src_y * and_stride
        for x in range(width):
            if bpp == 32:
                p = row_off + x * 4
                b, g, r, a = blob[p : p + 4]
                if a != 0:
                    any_nonzero_alpha = True
            elif bpp == 24:
                p = row_off + x * 3
                b, g, r = blob[p : p + 3]
                a = 255
            elif bpp == 8:
                idx = blob[row_off + x]
                r, g, b = palette[idx] if idx < len(palette) else (0, 0, 0)
                a = 255
            elif bpp == 4:
                byte = blob[row_off + (x >> 1)]
                idx = (byte >> 4) if (x & 1) == 0 else (byte & 0x0F)
                r, g, b = palette[idx] if idx < len(palette) else (0, 0, 0)
                a = 255
            else:
                return None

            if has_and and (bpp != 32):
                mask_bit = (blob[and_row_off + (x >> 3)] >> (7 - (x & 7))) & 1
                if mask_bit:
                    a = 0

            dst = (row_idx * width + x) * 4
            rgba[dst : dst + 4] = bytes((r, g, b, a))

    # Legacy 32-bit icons sometimes leave alpha=0 everywhere and rely on the AND mask
    if bpp == 32 and not any_nonzero_alpha and has_and:
        for row_idx in range(height):
            src_y = row_idx if top_down else (height - 1 - row_idx)
            and_row_off = and_off + src_y * and_stride
            for x in range(width):
                mask_bit = (blob[and_row_off + (x >> 3)] >> (7 - (x & 7))) & 1
                dst = (row_idx * width + x) * 4 + 3
                rgba[dst] = 0 if mask_bit else 255

    return width, height, bytes(rgba)


def ico_to_rgba(ico_path: str | Path) -> tuple[int, int, bytes] | None:
    """Decode the sharpest frame of an `.ico` file into `(width, height, rgba_bytes)`."""
    path = Path(ico_path)
    if not path.is_file():
        return None
    data = path.read_bytes()
    if len(data) < 6:
        return None
    reserved, img_type, count = struct.unpack_from("<HHH", data, 0)
    if reserved != 0 or img_type != 1 or count == 0:
        return None

    candidates: list[tuple[int, int, int, bytes]] = []
    pos = 6
    for _ in range(count):
        if pos + 16 > len(data):
            break
        w_b, h_b, _cc, _res, _planes, bpp, size, off = struct.unpack_from("<BBBBHHII", data, pos)
        pos += 16
        w = 256 if w_b == 0 else w_b
        h = 256 if h_b == 0 else h_b
        if off + size <= len(data) and size > 0:
            blob = data[off : off + size]
            # Score: prefer 32-bit high-res frames (48-256px)
            is_png = 1 if blob.startswith(PNG_SIG) else 0
            score = (min(w, 256) * min(h, 256)) + (bpp * 1000) + (is_png * 50000)
            candidates.append((score, w, h, blob))

    candidates.sort(key=lambda item: item[0], reverse=True)
    for _score, w, h, blob in candidates:
        decoded = _decode_png_rgba(blob) if blob.startswith(PNG_SIG) else _decode_dib_rgba(blob, w, h)
        if decoded is not None:
            return decoded
    return None


def find_primary_game_exe(source_dir: str | Path) -> Path | None:
    """Locate the main game executable inside `source_dir`, ignoring uninstallers/patchers/config tools."""
    root = Path(source_dir)
    if not root.is_dir():
        return None
    ignore_tokens = ("unins", "setup", "install", "patch", "config", "krkrconf", "crash", "redist", "dxsetup")
    exes = [p for p in sorted(root.iterdir()) if p.is_file() and p.suffix.lower() == ".exe"]
    if not exes:
        return None
    preferred = [
        p for p in exes if not any(tok in p.stem.lower() for tok in ignore_tokens)
    ]
    pool = preferred or exes
    # Largest non-ignored executable is almost always the main game engine binary
    pool.sort(key=lambda p: p.stat().st_size, reverse=True)
    return pool[0].resolve()


def resolve_or_extract_game_icon(source_dir: str | Path, cache_ico_path: str | Path) -> dict[str, Any]:
    """Find a loose `.ico` in `source_dir` or extract the embedded PE icon from the primary game `.exe`."""
    root = Path(source_dir)
    if not root.is_dir():
        return {"ico_path": None, "source": None}

    preferred_names = ("icon.ico", "game.ico", "app.ico")
    top_icos = [p for p in sorted(root.iterdir()) if p.is_file() and p.suffix.lower() == ".ico"]
    for name in preferred_names:
        for p in top_icos:
            if p.name.lower() == name:
                return {"ico_path": str(p.resolve()), "source": "loose_ico"}
    if top_icos:
        return {"ico_path": str(top_icos[0].resolve()), "source": "loose_ico"}
    for p in sorted(root.rglob("*.ico")):
        if p.is_file():
            return {"ico_path": str(p.resolve()), "source": "loose_ico"}

    exe = find_primary_game_exe(root)
    if exe is not None:
        extracted = extract_icon_from_pe(exe, cache_ico_path)
        if extracted is not None:
            return {
                "ico_path": str(extracted),
                "source": f"pe_rsrc:{exe.name}",
            }

    return {"ico_path": None, "source": None}
