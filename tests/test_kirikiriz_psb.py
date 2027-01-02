"""Synthetic unit tests for KiriKiriZ PSB v3 (`.scn`) + `syslangtext_*.ini` adapter."""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

from vn_forge.adapters import KiriKiriZPsbAdapter, get_adapter, run_roundtrip_test
from vn_forge.adapters.kirikiriz_psb import (
    PsbV3Doc,
    _encode_int_array,
    decode_kirikiri_text,
)


def _build_synthetic_psb_v3() -> bytes:
    """Build a minimal valid PSB v3 binary with a name trie for keys:
    'name', 'scenes', 'selects', 'text', 'texts'."""
    # Construct a minimal double-array trie for keys sorted cleanly
    keys = ["name", "scenes", "selects", "text", "texts"]
    # Build simple trie nodes: node 0 is root
    children: dict[int, dict[int, int]] = {0: {}}
    next_id = 1
    end_nodes: list[int] = []
    for k in keys:
        node = 0
        for b in k.encode("utf-8"):
            if b not in children[node]:
                children[node][b] = next_id
                children[next_id] = {}
                next_id += 1
            node = children[node][b]
        # Terminator NUL transition (byte 0)
        term = next_id
        children[node][0] = term
        children[term] = {}
        next_id += 1
        end_nodes.append(term)

    # Place nodes into offsets/tree arrays so child = offsets[parent] + byte and tree[child] = parent
    max_slot = 4096
    used = [False] * max_slot
    used[0] = True
    offsets = [0] * max_slot
    tree = [0] * max_slot
    node_to_slot = {0: 0}

    for nid in range(next_id):
        slot = node_to_slot[nid]
        cmap = children[nid]
        if not cmap:
            continue
        # Find base offset where slot+b is free for all b in cmap
        base = 1
        while any(used[base + b] for b in cmap):
            base += 1
        offsets[slot] = base
        for b, child_nid in cmap.items():
            cslot = base + b
            used[cslot] = True
            tree[cslot] = slot
            node_to_slot[child_nid] = cslot

    highest = max(i for i, u in enumerate(used) if u) + 1
    offsets = offsets[:highest]
    tree = tree[:highest]
    tails = [node_to_slot[en] for en in end_nodes]
    names_blob = _encode_int_array(offsets) + _encode_int_array(tree) + _encode_int_array(tails)

    # Build minimal PSB v3 file with empty entries, then populate via PsbV3Doc.serialize()
    off_names = 44
    off_entries = off_names + len(names_blob)
    entries_blob = b"\x01"  # None root placeholder
    off_strings = off_entries + len(entries_blob)
    str_offs_blob = _encode_int_array([])
    off_string_data = off_strings + len(str_offs_blob)
    off_chunk_offsets = off_string_data
    empty_ia = _encode_int_array([])
    off_chunk_lengths = off_chunk_offsets + len(empty_ia)
    off_chunk_data = off_chunk_lengths + len(empty_ia)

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
    seed = (
        struct.pack("<4sHH", b"PSB\x00", 3, 0)
        + hdr_body
        + struct.pack("<I", csum)
        + names_blob
        + entries_blob
        + str_offs_blob
        + empty_ia
        + empty_ia
    )

    doc = PsbV3Doc(seed)
    assert doc.names == keys
    doc.root = {
        "name": "demo.txt",
        "scenes": [
            {
                "texts": [
                    ["翠", [["Sui", '"Hello!"', 8], ["翠", "“你好！”", 4]]],
                    [None, [[None, "100\\% clear.", 11, "100% clear.", "100% clear."]]],
                ],
                "selects": [
                    {"text": "Go home"},
                ],
            }
        ],
    }
    return doc.serialize()


def _encode_krkr_mode1(text: str) -> bytes:
    out = bytearray(b"\xfe\xfe\x01\xff\xfe")
    for ch in text:
        c = ord(ch)
        swapped = ((c & 0xAAAA) >> 1) | ((c & 0x5555) << 1)
        out.extend(struct.pack("<H", swapped))
    return bytes(out)


def test_kirikiriz_psb_extract_roundtrip_and_inject(tmp_path: Path) -> None:
    src = tmp_path / "unpacked"
    (src / "scn").mkdir(parents=True)
    (src / "system").mkdir(parents=True)

    scn_bytes = _build_synthetic_psb_v3()
    (src / "scn" / "demo.txt.scn").write_bytes(scn_bytes)

    ini_plain = "# comment\r\n!section system\r\nTitleCaption\t\tDemo Title\r\nttsdata_PrimLangID\t09\r\n"
    (src / "system" / "syslangtext_en.ini").write_bytes(_encode_krkr_mode1(ini_plain))

    adapter = get_adapter("builtin:kirikiriz_psb")
    assert isinstance(adapter, KiriKiriZPsbAdapter)

    # 1. Round-trip parity gate
    rt = run_roundtrip_test(adapter, src, project_id="demo-psb")
    assert rt["passed"] is True
    assert rt["entries_extracted"] == 5  # 2 dialogues + 1 choice + 1 syslang + 1 speaker

    # 2. Translate & re-inject with Spanish diacritics
    doc, _ = adapter.extract(src, project_id="demo-psb")
    for e in doc.entries:
        if e.original == '"Hello!"':
            e.translation = '"¡Hola!"'
        elif e.original == "100\\% clear.":
            e.translation = "100\\% ¡claro!"
        elif e.original == "Go home":
            e.translation = "Ir a casa"
        elif e.original == "Demo Title":
            e.translation = "Título de Prueba"
        elif e.original == "Sui":
            e.translation = "Sui"

    out = tmp_path / "reinjected"
    info = adapter.inject(src, out, doc)
    assert info["files_written"] == 2

    reloaded = PsbV3Doc((out / "scn" / "demo.txt.scn").read_bytes())
    t0 = reloaded.root["scenes"][0]["texts"][0][1][0]
    t1 = reloaded.root["scenes"][0]["texts"][1][1][0]
    assert t0[0] == "Sui"
    assert t0[1] == '"¡Hola!"'
    assert t0[2] == len('"¡Hola!"')
    assert t1[1] == "100\\% ¡claro!"
    assert t1[3] == "100% ¡claro!"
    assert t1[4] == "100% ¡claro!"
    # Chinese slot untouched
    assert reloaded.root["scenes"][0]["texts"][0][1][1][1] == "“你好！”"
    assert reloaded.root["scenes"][0]["selects"][0]["text"] == "Ir a casa"

    ini_out = decode_kirikiri_text((out / "system" / "syslangtext_en.ini").read_bytes())
    assert "TitleCaption\t\tTítulo de Prueba" in ini_out
    assert "ttsdata_PrimLangID\t09" in ini_out
