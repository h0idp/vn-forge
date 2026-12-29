"""VNDB Kana API v2 client for seeding character glossaries (names, gender, roles)."""

from __future__ import annotations

import json
import urllib.request
from typing import Any

from .schemas import CharacterEntry, Glossary

VNDB_API_BASE = "https://api.vndb.org/kana"

SEX_MAP = {
    "f": "female",
    "m": "male",
    "b": "nonbinary",
}


def _post_vndb(endpoint: str, payload: dict[str, Any], timeout_s: int = 15) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"{VNDB_API_BASE}/{endpoint}",
        data=data,
        headers={
            "Content-Type": "application/json",
            "User-Agent": "vn-forge/0.1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        return json.loads(resp.read().decode("utf-8"))


def search_vn(query: str, limit: int = 5) -> list[dict[str, Any]]:
    """Search VNDB by title or ID (e.g. `v17` or `Subarashiki Hibi`)."""
    filters = ["id", "=", query] if query.startswith("v") and query[1:].isdigit() else ["search", "=", query]
    res = _post_vndb(
        "vn",
        {
            "filters": filters,
            "fields": "id, title, alttitle, released, olang",
            "results": limit,
        },
    )
    return res.get("results", [])


def fetch_vn_characters(vn_id: str, max_results: int = 100) -> list[CharacterEntry]:
    """Fetch characters for a VNDB ID (e.g. `v17`) and convert to CharacterEntry list."""
    res = _post_vndb(
        "character",
        {
            "filters": ["vn", "=", ["id", "=", vn_id]],
            "fields": "id, name, original, sex, vns.role, vns.id",
            "results": max_results,
        },
    )
    entries: list[CharacterEntry] = []
    for ch in res.get("results", []):
        sex_pair = ch.get("sex") or [None, None]
        raw_sex = sex_pair[0] if isinstance(sex_pair, list) and sex_pair else None
        gender = SEX_MAP.get(raw_sex, "unknown")

        role = ""
        for vn_ref in ch.get("vns", []) or []:
            if vn_ref.get("id") == vn_id:
                role = vn_ref.get("role", "")
                break

        source_name = ch.get("original") or ch.get("name") or ""
        target_name = ch.get("name") or source_name
        if source_name:
            entries.append(
                CharacterEntry(
                    source_name=source_name,
                    target_name=target_name,
                    gender=gender,  # type: ignore[arg-type]
                    role=role,
                )
            )
    return entries


def seed_glossary_from_vndb(
    glossary: Glossary,
    vn_query: str,
) -> dict[str, Any]:
    """Lookup a VN on VNDB and merge discovered characters into `glossary`."""
    matches = search_vn(vn_query, limit=3)
    if not matches:
        return {"found": False, "query": vn_query, "added_characters": 0}

    top = matches[0]
    vn_id = top["id"]
    fetched = fetch_vn_characters(vn_id)
    existing_sources = {c.source_name for c in glossary.characters}

    added = 0
    for ch in fetched:
        if ch.source_name not in existing_sources:
            glossary.characters.append(ch)
            existing_sources.add(ch.source_name)
            added += 1

    return {
        "found": True,
        "vn_id": vn_id,
        "title": top.get("title"),
        "alttitle": top.get("alttitle"),
        "fetched_characters": len(fetched),
        "added_characters": added,
    }
