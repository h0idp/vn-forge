"""Optional OpenAI-compatible API translation worker (DeepSeek, OpenRouter, LM Studio, OpenAI)."""

from __future__ import annotations

import json
import os
import re
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable


def _extract_json_array(text: str) -> list[dict[str, Any]]:
    """Extract a JSON array from raw model output (handles ```json fences)."""
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*(\[.*\])\s*```", cleaned, re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    else:
        start = cleaned.find("[")
        end = cleaned.rfind("]")
        if start != -1 and end != -1 and end > start:
            cleaned = cleaned[start : end + 1]
    parsed = json.loads(cleaned)
    if not isinstance(parsed, list):
        raise ValueError("Model response did not contain a JSON array.")
    return parsed


def translate_batch_via_api(
    batch_path: str | Path,
    shared_prefix_path: str | Path,
    output_path: str | Path | None = None,
    base_url: str | None = None,
    model: str | None = None,
    api_key: str | None = None,
    temperature: float = 0.3,
    timeout_s: int = 180,
) -> dict[str, Any]:
    """Translate a single prepared batch JSON via any OpenAI-compatible `/chat/completions` API.

    Environment fallbacks:
      - `VN_FORGE_API_BASE` (default: `https://api.deepseek.com/v1`)
      - `VN_FORGE_API_MODEL` (default: `deepseek-chat`)
      - `VN_FORGE_API_KEY` or `OPENAI_API_KEY`
    """
    resolved_base = (
        base_url
        or os.environ.get("VN_FORGE_API_BASE")
        or "https://api.deepseek.com/v1"
    ).rstrip("/")
    resolved_model = (
        model
        or os.environ.get("VN_FORGE_API_MODEL")
        or "deepseek-chat"
    )
    resolved_key = (
        api_key
        or os.environ.get("VN_FORGE_API_KEY")
        or os.environ.get("OPENAI_API_KEY")
        or ""
    )

    if not resolved_key and "localhost" not in resolved_base and "127.0.0.1" not in resolved_base:
        raise RuntimeError(
            "No API key provided. Set VN_FORGE_API_KEY / OPENAI_API_KEY or pass api_key explicitly."
        )

    system_prompt = Path(shared_prefix_path).read_text(encoding="utf-8")
    batch_text = Path(batch_path).read_text(encoding="utf-8")

    payload = {
        "model": resolved_model,
        "temperature": temperature,
        "messages": [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": (
                    "Translate the `items` in this visual novel scene batch. "
                    "Use `context_window` only for continuity and `dynamic_glossary` for names/terms. "
                    "Return ONLY the JSON array.\n\n"
                    + batch_text
                ),
            },
        ],
    }

    headers = {
        "Content-Type": "application/json",
        "User-Agent": "vn-forge/0.1.0",
    }
    if resolved_key:
        headers["Authorization"] = f"Bearer {resolved_key}"

    req = urllib.request.Request(
        f"{resolved_base}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )

    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        body = json.loads(resp.read().decode("utf-8"))

    content = body["choices"][0]["message"]["content"]
    translated_items = _extract_json_array(content)

    if output_path is not None:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            json.dumps(translated_items, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    return {
        "ok": True,
        "model": resolved_model,
        "count": len(translated_items),
        "usage": body.get("usage", {}),
        "items": translated_items,
    }


def translate_all_batches_via_api(
    work_dir: str | Path,
    merge_callback: Callable[[str, str], dict[str, Any]],
    completed_batches: list[str] | None = None,
    base_url: str | None = None,
    model: str | None = None,
    api_key: str | None = None,
    temperature: float = 0.3,
    max_retries: int = 3,
    retry_backoff_s: float = 2.0,
    max_batches: int | None = None,
    translate_fn: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run API translation across all pending batches with retries and per-batch checkpointing."""
    wdir = Path(work_dir)
    plan_path = wdir / "batches" / "batch_plan.json"
    prefix_path = wdir / "batches" / "shared_prefix.md"
    if not plan_path.is_file():
        raise FileNotFoundError(f"Batch plan not found: {plan_path}. Run plan_translation_batches first.")

    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    done_set = set(completed_batches or [])
    runner = translate_fn or translate_batch_via_api

    processed: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    skipped = 0

    for batch_info in plan.get("batches", []):
        batch_id = batch_info["batch_id"]
        if batch_id in done_set:
            skipped += 1
            continue
        if max_batches is not None and len(processed) >= max_batches:
            break

        batch_path = wdir / "batches" / f"{batch_id}.json"
        out_path = wdir / "batches" / f"{batch_id}.translated.json"

        last_err: str | None = None
        succeeded = False
        for attempt in range(1, max_retries + 1):
            try:
                res = runner(
                    batch_path=batch_path,
                    shared_prefix_path=prefix_path,
                    output_path=out_path,
                    base_url=base_url,
                    model=model,
                    api_key=api_key,
                    temperature=temperature,
                )
                merge_res = merge_callback(batch_id, str(out_path))
                processed.append(
                    {
                        "batch_id": batch_id,
                        "attempts": attempt,
                        "translated_count": res["count"],
                        "merged": merge_res.get("merged", 0),
                        "flagged": merge_res.get("flagged", 0),
                    }
                )
                succeeded = True
                break
            except Exception as exc:
                last_err = str(exc)
                if attempt < max_retries and retry_backoff_s > 0:
                    time.sleep(retry_backoff_s * attempt)

        if not succeeded:
            failed.append({"batch_id": batch_id, "error": last_err or "unknown error"})

    return {
        "ok": len(failed) == 0,
        "processed_count": len(processed),
        "skipped_already_done": skipped,
        "failed_count": len(failed),
        "processed": processed,
        "failed": failed,
    }
