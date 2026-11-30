"""Check Omni-compatible catalog models against CarWheel Bot's vision workload.

Run from app/ with: python3 check_omni_access.py
The script reads the project-root .env and sends at most one tiny image+JSON
request per selected model. It does not infer provider rotation from namespaces.
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import os
import re
from pathlib import Path

from openai import OpenAI


ROOT = Path(__file__).resolve().parent.parent


def _dotenv(path: Path) -> dict[str, str]:
    """Read the small KEY=value subset used by this project's .env, stdlib only."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def _settings() -> tuple[str, str]:
    # One source of truth, matching app/config.py. Never print the API key.
    values = _dotenv(ROOT / ".env")
    base_url = os.environ.get(
        "OMNIROUTER_BASE_URL", values.get("OMNIROUTER_BASE_URL", "https://omnirouter.li/v1")
    ).strip().rstrip("/")
    api_key = os.environ.get("OMNIROUTER_API_KEY", values.get("OMNIROUTER_API_KEY", "")).strip()
    return base_url, api_key


def _tiny_image() -> str:
    # A tiny valid PNG lets the diagnostic test image input without exposing
    # inventory photos or charging for large image payloads.
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (96, 64), "white")
    ImageDraw.Draw(image).text((8, 22), "205/55 R16", fill="black")
    buf = io.BytesIO()
    image.save(buf, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _error_kind(exc: Exception) -> str:
    status = getattr(exc, "status_code", None)
    message = str(exc).lower()
    if "1010" in message and ("cloudflare" in message or "error code" in message):
        return "CLOUDFLARE 1010: CLIENT SIGNATURE BLOCKED"
    if status == 404 and any(term in message for term in ("retry_after", "reset after", "upstream error")):
        return "TEMPORARY UPSTREAM COOLDOWN (GATEWAY USED HTTP 404)"
    if status == 429:
        return "RATE_LIMIT / RETRY LATER"
    if status in (500, 502, 503, 504) or isinstance(exc, (TimeoutError,)):
        return "TEMPORARY UPSTREAM/GATEWAY ERROR"
    if status == 400:
        if "image-generation" in message or "images/generations" in message:
            return "IMAGE GENERATION MODEL (NOT CHAT/VISION)"
        if "image" in message or "vision" in message or "multimodal" in message:
            return "IMAGE INPUT UNSUPPORTED"
        if "json" in message or "response_format" in message:
            return "JSON MODE UNSUPPORTED"
        return "REQUEST/FEATURE INCOMPATIBILITY"
    if status == 401:
        return "AUTHENTICATION"
    if status == 402:
        return "INSUFFICIENT BALANCE"
    if status == 404:
        return "MODEL ID OR ROUTE NOT FOUND (CHECK RETRY DETAILS)"
    if status and status >= 500:
        return "TEMPORARY SERVER ERROR"
    if status is None:
        return "NETWORK/DNS/TIMEOUT"
    return "CONNECTION/OTHER ERROR"


def _safe_error(exc: Exception, limit: int = 220) -> str:
    detail = re.sub(r"sk-[A-Za-z0-9_-]{8,}", "sk-[REDACTED]", str(exc))
    detail = re.sub(r"Bearer\s+\S+", "Bearer [REDACTED]", detail, flags=re.I)
    return detail[:limit].replace("\n", " ")


def _vision_candidate(model_id: str) -> bool:
    value = model_id.lower()
    # Likely image-capable chat families; exact support is established only by
    # the request below. Exclude obvious image-generation-only endpoints.
    if any(term in value for term in ("flux", "dall-e", "image-generation", "nano-banana", "aihorde/2dn")):
        return False
    return any(term in value for term in (
        "gemini", "vision", "4o", "4.1", "claude", "qwen-vl", "qwen2.5-vl",
        "llava", "pixtral", "molmo", "internvl", "gpt-5", "gpt-4",
    ))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models-only", action="store_true", help="List catalog; do not spend a probe request")
    parser.add_argument("--all", action="store_true", help="Probe every catalog model (can incur many requests)")
    parser.add_argument("--max-models", type=int, default=8, help="Maximum image+JSON probes (default: 8)")
    parser.add_argument("--model", action="append", default=[], help="Probe this exact model ID; repeatable")
    args = parser.parse_args()

    base_url, api_key = _settings()
    if not api_key:
        print("OMNIROUTER_API_KEY is missing in project-root .env/environment")
        return 2
    print(f"API endpoint: {base_url}")
    client = OpenAI(api_key=api_key, base_url=base_url, timeout=25, max_retries=0)
    try:
        catalog = client.models.list().data
    except Exception as exc:
        kind = _error_kind(exc)
        print(f"CATALOG ERROR [{kind}]: {_safe_error(exc)}")
        print("No model conclusions are possible until this endpoint/key catalog request succeeds.")
        return 1

    ids = sorted({
        str(model_id)
        for item in catalog
        if (model_id := (item.get("id") if isinstance(item, dict) else getattr(item, "id", None)))
    })
    print(f"Catalog models visible to this key: {len(ids)}")
    if not ids:
        print("The endpoint returned an empty model catalog.")
        return 1
    for model_id in ids:
        print(f"  {model_id}")
    if args.models_only:
        return 0

    if args.model:
        unknown = [m for m in args.model if m not in ids]
        if unknown:
            print("Requested IDs absent from catalog: " + ", ".join(unknown))
        selected = [m for m in args.model if m in ids]
    elif args.all:
        selected = ids
    else:
        configured = [
            os.environ.get(name, _dotenv(ROOT / ".env").get(name, "")).strip()
            for name in ("VISION_MODEL", "VISION_PRO_MODEL", "VISION_PARSE_MODEL")
        ]
        preferred = [m for m in configured if m in ids]
        preferred.extend(m for m in ids if m.lower().startswith("auto/"))
        preferred.extend(m for m in ids if _vision_candidate(m) and m not in preferred)
        selected = preferred[:max(1, args.max_models)]
        if not selected:
            selected = ids[:max(1, args.max_models)]
            print("No recognizable vision family in IDs; probing first catalog entries as discovery only.")
    if not selected:
        print("No catalog model selected for probing.")
        return 1
    print(f"\nImage + JSON compatibility probe: {len(selected)} model(s), one request each.")

    image_url = _tiny_image()
    successes = 0
    for model_id in selected:
        try:
            response = client.chat.completions.create(
                model=model_id,
                messages=[{
                    "role": "user",
                    "content": [
                        {"type": "text", "text": 'Read the tire size in the image. Return JSON only: {"size":"..."}.'},
                        {"type": "image_url", "image_url": {"url": image_url}},
                    ],
                }],
                response_format={"type": "json_object"},
                max_tokens=128,
                temperature=0,
            )
            content = str(response.choices[0].message.content or "").strip()
            tokens = response.usage.total_tokens if response.usage else None
            finish_reason = response.choices[0].finish_reason
            try:
                parsed = json.loads(content)
                valid_json = isinstance(parsed, dict)
                size = str(parsed.get("size", ""))[:32] if valid_json else ""
            except (ValueError, TypeError):
                valid_json, size = False, ""
            if valid_json and size:
                successes += 1
                suffix = f"size={size!r}"
                if tokens is not None:
                    suffix += f", tokens={tokens}"
                print(f"PASS\t{model_id}\timage+JSON supported\t{suffix}")
            elif valid_json:
                print(f"PARTIAL\t{model_id}\timage+JSON accepted, but OCR did not return the size\t{content[:120]}")
            elif finish_reason == "length":
                print(f"PARTIAL\t{model_id}\toutput truncated by token limit; rerun only this model with a larger cap\t{content[:120]}")
            else:
                print(f"PARTIAL\t{model_id}\trequest succeeded, response not valid JSON object\t{_safe_error(Exception(content or '(empty response)'))}")
        except Exception as exc:
            status = getattr(exc, "status_code", None)
            status_label = f"HTTP {status}" if status else type(exc).__name__
            print(f"{_error_kind(exc)}\t{model_id}\t{status_label}: {_safe_error(exc)}")

    print(f"\nResult: {successes}/{len(selected)} passed image input + JSON mode.")
    print("This validates chat feature compatibility only. Provider failover is a gateway behavior and is not inferred from model ID prefixes.")
    return 0 if successes else 1


if __name__ == "__main__":
    raise SystemExit(main())
