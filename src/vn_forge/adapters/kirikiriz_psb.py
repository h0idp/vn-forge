"""Built-in clean-room KiriKiriZ PSB v3 (`.scn`) + `syslangtext_*.ini` engine adapter.

Supports modern KiriKiriZ / KAGEX visual novels whose compiled scenario scripts use
binary PSB v3 (`PSB\\0`, version 3, unencrypted) containing multi-language `scenes[].texts`
and `scenes[].selects` trees, plus optional KiriKiri `syslangtext_*.ini` UI tables
(plain UTF-8/UTF-16LE or KiriKiri text-crypt mode 1 `0xFE 0xFE 0x01`).

Design guarantees:
- Re-serializes PSB v3 trees with a freshly interned UTF-8 string table so modifying a
  dialogue line can NEVER corrupt shared string IDs used by engine tags or other entries.
- Updates `adler32(header[8:40])` checksum automatically.
- Deduplicates speaker display names into a clean `_speakers.psb` section so every speaker
  name is translated once and applied consistently across all `.scn` files.
- Zero hardcoded game titles, paths, or single-game hacks.
"""

from __future__ import annotations

import re
import shutil
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..schemas import ScriptDocument, ScriptEntry
from .base import EngineAdapter, ExtractionReport

# Numeric / technical syslangtext keys that must never be sent to translation
_SYSLANG_SKIP_KEYS = frozenset(
    {
        "ttsdata_primlangid",
        "ttsdata_dictenabled",
        "ttsconf_voparamleftper",
        "fontdialogembeddedmark",
        "exchviewfilebase",
    }
)


@dataclass(frozen=True)
class PsbFloat32:
    value: float


@dataclass(frozen=True)
class PsbFloat64:
    value: float


@dataclass(frozen=True)
class PsbChunkRef:
    chunk_id: int


@dataclass(frozen=True)
class PsbIntArray:
    values: tuple[int, ...]


def _encode_uint(val: int) -> tuple[int, bytes]:
    if val < 0:
        raise ValueError(f"Expected unsigned int, got {val}")
    if val <= 0xFF:
        return 1, val.to_bytes(1, "little")
    if val <= 0xFFFF:
        return 2, val.to_bytes(2, "little")
    if val <= 0xFFFFFF:
        return 3, val.to_bytes(3, "little")
    return 4, val.to_bytes(4, "little")


def _encode_int_array(values: list[int]) -> bytes:
    cnt = len(values)
    cnt_len, cnt_b = _encode_uint(cnt)
    max_v = max(values) if values else 0
    elem_len, _ = _encode_uint(max_v)
    out = bytearray()
    out.append(0x0C + cnt_len)
    out.extend(cnt_b)
    out.append(0x0C + elem_len)
    for v in values:
        out.extend(v.to_bytes(elem_len, "little"))
    return bytes(out)


def _encode_signed_int(val: int) -> bytes:
    if val == 0:
        return b"\x04"
    for n in range(1, 9):
        lo = -(1 << (8 * n - 1))
        hi = (1 << (8 * n - 1)) - 1
        if lo <= val <= hi:
            return bytes([0x04 + n]) + val.to_bytes(n, "little", signed=True)
    raise ValueError(f"Integer out of 64-bit signed range: {val}")


class PsbV3Doc:
    """Clean-room reader and re-serializer for unencrypted PSB v3 (`.scn`) binaries."""

    def __init__(self, raw: bytes) -> None:
        self.raw = raw
        if len(raw) < 44:
            raise ValueError("File too small to be a valid PSB v3 binary.")
        magic, self.version, self.encrypt, self.header_len = struct.unpack_from("<4sHHI", raw, 0)
        if magic != b"PSB\x00" or self.version != 3 or self.encrypt != 0:
            raise ValueError(
                f"Unsupported PSB header: magic={magic!r}, version={self.version}, encrypt={self.encrypt}"
            )
        (
            self.off_names,
            self.off_strings,
            self.off_string_data,
            self.off_chunk_offsets,
            self.off_chunk_lengths,
            self.off_chunk_data,
            self.off_entries,
            self.checksum,
        ) = struct.unpack_from("<IIIIIIII", raw, 12)
        self.names, self.names_end = self._read_names()
        self.name_to_id = {n: i for i, n in enumerate(self.names)}
        self.names_blob = raw[self.off_names : self.names_end]
        self.strings = self._read_strings()
        self.chunks_blob = raw[self.off_chunk_offsets :]
        self.chunk_len_rel = self.off_chunk_lengths - self.off_chunk_offsets
        self.chunk_data_rel = self.off_chunk_data - self.off_chunk_offsets
        self.root, _ = self._read_val(self.off_entries)

    def _u(self, p: int, n: int) -> tuple[int, int]:
        return int.from_bytes(self.raw[p : p + n], "little", signed=False), p + n

    def _i(self, p: int, n: int) -> tuple[int, int]:
        return int.from_bytes(self.raw[p : p + n], "little", signed=True), p + n

    def _ia(self, p: int) -> tuple[list[int], int]:
        t = self.raw[p]
        p += 1
        cnt, p = self._u(p, t - 0x0C)
        t2 = self.raw[p]
        p += 1
        el = t2 - 0x0C
        out = [
            int.from_bytes(self.raw[p + i * el : p + (i + 1) * el], "little", signed=False)
            for i in range(cnt)
        ]
        return out, p + cnt * el

    def _read_names(self) -> tuple[list[str], int]:
        p = self.off_names
        offs, p = self._ia(p)
        tree, p = self._ia(p)
        tails, p = self._ia(p)
        names: list[str] = []
        for t in tails:
            chars: list[int] = []
            node = tree[t]
            while node != 0:
                prev = tree[node]
                chars.append(node - offs[prev])
                node = prev
            chars.reverse()
            names.append(bytes(chars).decode("utf-8"))
        return names, p

    def _read_strings(self) -> list[str]:
        offs, _ = self._ia(self.off_strings)
        base = self.off_string_data
        return [
            self.raw[base + o : self.raw.index(b"\x00", base + o)].decode("utf-8")
            for o in offs
        ]

    def _read_val(self, p: int) -> tuple[Any, int]:
        t = self.raw[p]
        p += 1
        if t == 0x01:
            return None, p
        if t == 0x02:
            return True, p
        if t == 0x03:
            return False, p
        if t == 0x04:
            return 0, p
        if 0x05 <= t <= 0x0C:
            return self._i(p, t - 0x04)
        if 0x0D <= t <= 0x10:
            arr, e = self._ia(p - 1)
            return PsbIntArray(tuple(arr)), e
        if 0x15 <= t <= 0x18:
            sid, e = self._u(p, t - 0x14)
            return self.strings[sid], e
        if 0x19 <= t <= 0x1C:
            cid, e = self._u(p, t - 0x18)
            return PsbChunkRef(cid), e
        if t == 0x1D:
            return PsbFloat32(0.0), p
        if t == 0x1E:
            return PsbFloat32(struct.unpack_from("<f", self.raw, p)[0]), p + 4
        if t == 0x1F:
            return PsbFloat64(struct.unpack_from("<d", self.raw, p)[0]), p + 8
        if t == 0x20:
            offs, a0 = self._ia(p)
            items: list[Any] = []
            max_end = a0
            for o in offs:
                v, e = self._read_val(a0 + o)
                items.append(v)
                if e > max_end:
                    max_end = e
            return items, max_end
        if t == 0x21:
            kids, p2 = self._ia(p)
            voffs, d0 = self._ia(p2)
            obj: dict[str, Any] = {}
            max_end = d0
            for k, vo in zip(kids, voffs):
                v, e = self._read_val(d0 + vo)
                obj[self.names[k]] = v
                if e > max_end:
                    max_end = e
            return obj, max_end
        raise ValueError(f"Unknown PSB tag 0x{t:02x} at 0x{p - 1:x}")

    def serialize(self) -> bytes:
        str_to_id: dict[str, int] = {}
        str_list: list[str] = []

        def intern_str(s: str) -> int:
            sid = str_to_id.get(s)
            if sid is None:
                sid = len(str_list)
                str_to_id[s] = sid
                str_list.append(s)
            return sid

        def enc_val(v: Any) -> bytes:
            if v is None:
                return b"\x01"
            if isinstance(v, bool):
                return b"\x02" if v else b"\x03"
            if isinstance(v, int):
                return _encode_signed_int(v)
            if isinstance(v, PsbFloat32):
                if v.value == 0.0:
                    return b"\x1d"
                return b"\x1e" + struct.pack("<f", v.value)
            if isinstance(v, PsbFloat64):
                return b"\x1f" + struct.pack("<d", v.value)
            if isinstance(v, float):
                return b"\x1f" + struct.pack("<d", v)
            if isinstance(v, PsbIntArray):
                return _encode_int_array(list(v.values))
            if isinstance(v, PsbChunkRef):
                n, nb = _encode_uint(v.chunk_id)
                return bytes([0x18 + n]) + nb
            if isinstance(v, str):
                sid = intern_str(v)
                n, nb = _encode_uint(sid)
                return bytes([0x14 + n]) + nb
            if isinstance(v, list):
                encoded = [enc_val(it) for it in v]
                offs: list[int] = []
                cur = 0
                for b in encoded:
                    offs.append(cur)
                    cur += len(b)
                return b"\x20" + _encode_int_array(offs) + b"".join(encoded)
            if isinstance(v, dict):
                pairs = sorted(
                    ((self.name_to_id[k], val) for k, val in v.items()),
                    key=lambda x: x[0],
                )
                kids = [k for k, _ in pairs]
                encoded = [enc_val(val) for _, val in pairs]
                offs = []
                cur = 0
                for b in encoded:
                    offs.append(cur)
                    cur += len(b)
                return (
                    b"\x21"
                    + _encode_int_array(kids)
                    + _encode_int_array(offs)
                    + b"".join(encoded)
                )
            raise TypeError(f"Unsupported PSB type: {type(v)}")

        entries_blob = enc_val(self.root)

        str_data = bytearray()
        str_offs: list[int] = []
        for s in str_list:
            str_offs.append(len(str_data))
            str_data.extend(s.encode("utf-8"))
            str_data.append(0)
        str_offs_blob = _encode_int_array(str_offs)

        off_names = 44
        off_entries = off_names + len(self.names_blob)
        off_strings = off_entries + len(entries_blob)
        off_string_data = off_strings + len(str_offs_blob)
        off_chunk_offsets = off_string_data + len(str_data)
        off_chunk_lengths = off_chunk_offsets + self.chunk_len_rel
        off_chunk_data = off_chunk_offsets + self.chunk_data_rel

        hdr_body = struct.pack(
            "<IIIIIIII",
            44,
            off_names,
            off_strings,
            off_string_data,
            off_chunk_offsets,
            off_chunk_lengths,
            off_chunk_data,
            off_entries,
        )
        csum = zlib.adler32(hdr_body) & 0xFFFFFFFF
        header = struct.pack("<4sHH", b"PSB\x00", 3, 0) + hdr_body + struct.pack("<I", csum)
        return (
            header
            + self.names_blob
            + entries_blob
            + str_offs_blob
            + bytes(str_data)
            + self.chunks_blob
        )


def decode_kirikiri_text(raw: bytes) -> str:
    """Decode KiriKiri text files (crypt mode 0/1/2, UTF-16LE BOM, UTF-8, or CP932)."""
    if raw.startswith(b"\xfe\xfe") and len(raw) >= 5:
        mode = raw[2]
        body = raw[5:]
        if mode == 0:
            chars = []
            for i in range(0, len(body) - 1, 2):
                c = struct.unpack_from("<H", body, i)[0]
                if c >= 0x20:
                    c ^= ((c & 0xFE) << 8) | 1
                chars.append(chr(c))
            return "".join(chars)
        if mode == 1:
            chars = []
            for i in range(0, len(body) - 1, 2):
                c = struct.unpack_from("<H", body, i)[0]
                c = ((c & 0xAAAA) >> 1) | ((c & 0x5555) << 1)
                chars.append(chr(c))
            return "".join(chars)
        if mode == 2 and len(raw) >= 21:
            csz, _osz = struct.unpack_from("<QQ", raw, 5)
            return zlib.decompress(raw[21 : 21 + csz]).decode("utf-16-le", errors="replace")
    if raw.startswith(b"\xff\xfe"):
        return raw[2:].decode("utf-16-le", errors="replace")
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", errors="replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp932", errors="replace")


def _extract_syslang_ini(rel_path: str, text: str, start_idx: int) -> list[ScriptEntry]:
    entries: list[ScriptEntry] = []
    idx = start_idx
    section = "default"
    for line_no, raw_line in enumerate(text.splitlines(), 1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("!section"):
            parts = stripped.split(None, 1)
            if len(parts) == 2:
                section = parts[1].strip()
            continue
        if stripped.startswith("!"):
            continue
        m = re.match(r"^(\S+)(\s+)(.+)$", raw_line.rstrip("\r\n"))
        if not m:
            continue
        key, _ws, val = m.group(1), m.group(2), m.group(3)
        if key.lower() in _SYSLANG_SKIP_KEYS:
            continue
        if re.fullmatch(r"[0-9.\-]+", val.strip()):
            continue
        idx += 1
        entries.append(
            ScriptEntry(
                id=f"psb_{idx:06d}",
                file=rel_path,
                line_index=line_no,
                scene=f"syslang:{section}",
                speaker="",
                entry_type="ui",
                original=val,
                metadata={"kind": "syslang_ini", "key": key, "line_no": line_no},
            )
        )
    return entries


def _inject_syslang_ini(text: str, replacements: dict[int, str]) -> bytes:
    lines = text.splitlines()
    out_lines: list[str] = []
    for line_no, raw_line in enumerate(lines, 1):
        if line_no in replacements:
            m = re.match(r"^(\S+)(\s+)(.+)$", raw_line.rstrip("\r\n"))
            if m:
                out_lines.append(f"{m.group(1)}{m.group(2)}{replacements[line_no]}")
                continue
        out_lines.append(raw_line)
    final_text = "\r\n".join(out_lines) + "\r\n"
    return b"\xff\xfe" + final_text.encode("utf-16-le")


class KiriKiriZPsbAdapter(EngineAdapter):
    """Extract and re-inject KiriKiriZ PSB v3 `.scn` scenarios + `syslangtext_en.ini` UI strings."""

    adapter_id = "builtin:kirikiriz_psb"

    def __init__(self, lang_slot: int = 0, syslang_filename: str = "syslangtext_en.ini") -> None:
        self.lang_slot = lang_slot
        self.syslang_filename = syslang_filename.lower()

    def extract(
        self,
        source_dir: str | Path,
        project_id: str,
        source_lang: str = "en",
        target_lang: str = "es-419",
    ) -> tuple[ScriptDocument, ExtractionReport]:
        root = Path(source_dir).resolve()
        report = ExtractionReport(adapter_id=self.adapter_id)
        entries: list[ScriptEntry] = []
        seen_speakers: dict[str, str] = {}  # disp_name -> first internal speaker
        idx = 0

        for path in sorted(root.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(root).as_posix()
            low_name = path.name.lower()

            if path.suffix.lower() == ".scn":
                raw = path.read_bytes()
                if not raw.startswith(b"PSB\x00"):
                    report.files_skipped.append(rel)
                    continue
                psb = PsbV3Doc(raw)
                report.files_read.append(rel)
                scenes = psb.root.get("scenes") if isinstance(psb.root, dict) else None
                if not isinstance(scenes, list):
                    continue
                for si, sc in enumerate(scenes):
                    if not isinstance(sc, dict):
                        continue
                    scene_id = f"{path.stem}#s{si}"
                    texts = sc.get("texts") or []
                    for ti, tx in enumerate(texts):
                        if not isinstance(tx, list) or len(tx) < 2:
                            continue
                        internal_spk = tx[0] if isinstance(tx[0], str) else ""
                        langs = tx[1]
                        if not isinstance(langs, list) or len(langs) <= self.lang_slot:
                            continue
                        slot = langs[self.lang_slot]
                        if not isinstance(slot, list) or len(slot) < 2:
                            continue
                        disp_name = slot[0] if isinstance(slot[0], str) else ""
                        body = slot[1] if isinstance(slot[1], str) else ""
                        if disp_name.strip() and disp_name not in seen_speakers:
                            seen_speakers[disp_name] = internal_spk
                        if not body:
                            continue
                        idx += 1
                        entries.append(
                            ScriptEntry(
                                id=f"psb_{idx:06d}",
                                file=rel,
                                line_index=ti + 1,
                                scene=scene_id,
                                speaker=disp_name.strip() or "",
                                entry_type="dialogue" if disp_name.strip() else "narration",
                                original=body,
                                metadata={
                                    "kind": "psb_text",
                                    "scene_idx": si,
                                    "text_idx": ti,
                                    "lang_slot": self.lang_slot,
                                    "internal_speaker": internal_spk,
                                    "has_plain_copies": len(slot) >= 5,
                                },
                            )
                        )
                    selects = sc.get("selects") or []
                    for qi, sel in enumerate(selects):
                        if not isinstance(sel, dict):
                            continue
                        sel_text = sel.get("text")
                        if not isinstance(sel_text, str) or not sel_text:
                            continue
                        idx += 1
                        entries.append(
                            ScriptEntry(
                                id=f"psb_{idx:06d}",
                                file=rel,
                                line_index=qi + 1,
                                scene=scene_id,
                                speaker="",
                                entry_type="choice",
                                original=sel_text,
                                metadata={
                                    "kind": "psb_select",
                                    "scene_idx": si,
                                    "select_idx": qi,
                                },
                            )
                        )
            elif low_name == self.syslang_filename:
                txt = decode_kirikiri_text(path.read_bytes())
                report.files_read.append(rel)
                ini_entries = _extract_syslang_ini(rel, txt, idx)
                idx += len(ini_entries)
                entries.extend(ini_entries)
            else:
                report.files_skipped.append(rel)

        # Append deduplicated speaker display names so they are translated once and applied everywhere
        for disp_name, internal_spk in sorted(seen_speakers.items()):
            idx += 1
            entries.append(
                ScriptEntry(
                    id=f"psb_{idx:06d}",
                    file="_speakers.psb",
                    line_index=idx,
                    scene="speakers",
                    speaker=internal_spk,
                    entry_type="system",
                    original=disp_name,
                    metadata={
                        "kind": "psb_speaker_name",
                        "source_disp_name": disp_name,
                        "internal_speaker": internal_spk,
                    },
                )
            )

        report.entry_count = len(entries)
        doc = ScriptDocument(
            project_id=project_id,
            engine_id="kirikiri",
            source_lang=source_lang,
            target_lang=target_lang,
            entries=entries,
        )
        return doc, report

    def inject(
        self,
        source_dir: str | Path,
        output_dir: str | Path,
        doc: ScriptDocument,
    ) -> dict[str, Any]:
        src = Path(source_dir).resolve()
        out = Path(output_dir).resolve()
        out.mkdir(parents=True, exist_ok=True)

        # Build speaker display-name replacement map
        speaker_map: dict[str, str] = {}
        by_file: dict[str, list[ScriptEntry]] = {}
        for entry in doc.entries:
            kind = entry.metadata.get("kind")
            if kind == "psb_speaker_name":
                src_name = entry.metadata.get("source_disp_name", entry.original)
                if entry.translation:
                    speaker_map[src_name] = entry.translation
            else:
                by_file.setdefault(entry.file, []).append(entry)

        files_written = 0
        lines_replaced = 0

        for path in sorted(src.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(src).as_posix()
            dest = out / rel
            dest.parent.mkdir(parents=True, exist_ok=True)

            file_entries = by_file.get(rel)
            if path.suffix.lower() == ".scn" and path.read_bytes().startswith(b"PSB\x00"):
                psb = PsbV3Doc(path.read_bytes())
                scenes = psb.root.get("scenes") if isinstance(psb.root, dict) else []

                # Apply translated speaker display names across all texts in this .scn
                if speaker_map and isinstance(scenes, list):
                    for sc in scenes:
                        if not isinstance(sc, dict):
                            continue
                        for tx in sc.get("texts") or []:
                            if not isinstance(tx, list) or len(tx) < 2:
                                continue
                            langs = tx[1]
                            if isinstance(langs, list) and len(langs) > self.lang_slot:
                                slot = langs[self.lang_slot]
                                if isinstance(slot, list) and len(slot) >= 1 and isinstance(slot[0], str):
                                    mapped = speaker_map.get(slot[0])
                                    if mapped is not None and mapped != slot[0]:
                                        slot[0] = mapped

                # Apply translated dialogue & choices
                for entry in file_entries or []:
                    if not entry.translation:
                        continue
                    kind = entry.metadata.get("kind")
                    si = int(entry.metadata["scene_idx"])
                    sc = scenes[si]
                    if kind == "psb_text":
                        ti = int(entry.metadata["text_idx"])
                        slot_idx = int(entry.metadata.get("lang_slot", self.lang_slot))
                        slot = sc["texts"][ti][1][slot_idx]
                        new_text = entry.translation
                        if len(slot) >= 5:
                            escaped = re.sub(r"(?<!\\)#", r"\\#", new_text)
                            escaped = re.sub(r"(?<!\\)%", r"\\%", escaped)
                            plain = escaped.replace("\\#", "#").replace("\\%", "%")
                            slot[1] = escaped
                        else:
                            plain = new_text
                            slot[1] = new_text
                        if len(slot) >= 3 and isinstance(slot[2], int):
                            slot[2] = len(plain)
                        if len(slot) >= 5:
                            if isinstance(slot[3], str):
                                slot[3] = plain
                            if isinstance(slot[4], str):
                                slot[4] = plain
                        lines_replaced += 1
                    elif kind == "psb_select":
                        qi = int(entry.metadata["select_idx"])
                        sc["selects"][qi]["text"] = entry.translation
                        lines_replaced += 1

                dest.write_bytes(psb.serialize())
                files_written += 1
            elif path.name.lower() == self.syslang_filename and file_entries:
                orig_txt = decode_kirikiri_text(path.read_bytes())
                repls: dict[int, str] = {}
                for entry in file_entries:
                    if entry.translation and entry.metadata.get("kind") == "syslang_ini":
                        repls[int(entry.metadata["line_no"])] = entry.translation
                        lines_replaced += 1
                dest.write_bytes(_inject_syslang_ini(orig_txt, repls))
                files_written += 1
            else:
                shutil.copy2(path, dest)

        return {
            "files_written": files_written,
            "lines_replaced": lines_replaced,
            "speakers_mapped": len(speaker_map),
            "output_dir": str(out),
        }
