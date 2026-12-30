"""Optional OpenAI-compatible API translation worker (DeepSeek, OpenRouter, LM Studio, OpenAI)."""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

from .batcher import estimate_tokens

NON_RETRYABLE_HTTP_CODES = frozenset({400, 401, 402, 403, 404})


class NonRetryableAPIError(RuntimeError):
    """Fatal API error (e.g. invalid key, billing/402, 401/403/404) that must not be retried."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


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
        raise NonRetryableAPIError(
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

    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_snippet = ""
        try:
            err_snippet = exc.read().decode("utf-8", errors="replace")[:300].strip()
        except Exception:
            pass
        msg = f"HTTP {exc.code} from {resolved_base}: {err_snippet or exc.reason}"
        if exc.code in NON_RETRYABLE_HTTP_CODES:
            raise NonRetryableAPIError(msg, status_code=exc.code) from exc
        raise RuntimeError(msg) from exc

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


def _extract_usage_tokens(res: dict[str, Any], batch_path: Path, out_path: Path) -> int:
    """Read actual total tokens from API usage payload, falling back to local heuristic estimate."""
    usage = res.get("usage") or {}
    if isinstance(usage, dict):
        total = usage.get("total_tokens")
        if isinstance(total, int) and total > 0:
            return total
        p_tok = usage.get("prompt_tokens")
        c_tok = usage.get("completion_tokens")
        if isinstance(p_tok, int) or isinstance(c_tok, int):
            return (p_tok or 0) + (c_tok or 0)
    est = 0
    if batch_path.is_file():
        est += estimate_tokens(batch_path.read_text(encoding="utf-8"))
    if out_path.is_file():
        est += estimate_tokens(out_path.read_text(encoding="utf-8"))
    return est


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
    max_consecutive_failures: int = 3,
    max_token_budget: int | None = None,
    before_batch_callback: Callable[[Path], Any] | None = None,
    translate_fn: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run API translation across pending batches with circuit breaker, token budget, and live context refresh."""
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
    tokens_used = 0
    consecutive_failures = 0
    stopped_reason = "completed"

    for batch_info in plan.get("batches", []):
        batch_id = batch_info["batch_id"]
        if batch_id in done_set:
            skipped += 1
            continue
        if max_batches is not None and len(processed) >= max_batches:
            stopped_reason = "max_batches_reached"
            break
        if max_token_budget is not None and tokens_used >= max_token_budget:
            stopped_reason = "token_budget_exceeded"
            break

        batch_path = wdir / "batches" / f"{batch_id}.json"
        out_path = wdir / "batches" / f"{batch_id}.translated.json"

        if before_batch_callback is not None:
            before_batch_callback(batch_path)

        last_err: str | None = None
        succeeded = False
        fatal_error = False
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
                batch_tokens = _extract_usage_tokens(res, batch_path, out_path)
                tokens_used += batch_tokens
                consecutive_failures = 0
                processed.append(
                    {
                        "batch_id": batch_id,
                        "attempts": attempt,
                        "translated_count": res["count"],
                        "merged": merge_res.get("merged", 0),
                        "flagged": merge_res.get("flagged", 0),
                        "tokens": batch_tokens,
                    }
                )
                succeeded = True
                break
            except NonRetryableAPIError as exc:
                last_err = str(exc)
                fatal_error = True
                break
            except Exception as exc:
                last_err = str(exc)
                if attempt < max_retries and retry_backoff_s > 0:
                    time.sleep(retry_backoff_s * attempt)

        if not succeeded:
            failed.append({"batch_id": batch_id, "error": last_err or "unknown error"})
            consecutive_failures += 1
            if fatal_error:
                stopped_reason = "fatal_api_error"
                break
            if max_consecutive_failures > 0 and consecutive_failures >= max_consecutive_failures:
                stopped_reason = "circuit_breaker_tripped"
                break

    return {
        "ok": len(failed) == 0 and stopped_reason in ("completed", "max_batches_reached"),
        "stopped_reason": stopped_reason,
        "tokens_used": tokens_used,
        "max_token_budget": max_token_budget,
        "processed_count": len(processed),
        "skipped_already_done": skipped,
        "failed_count": len(failed),
        "processed": processed,
        "failed": failed,
    }
