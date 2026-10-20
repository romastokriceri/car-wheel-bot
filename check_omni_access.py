"""List OmniRoute models and make one tiny chat probe per provider namespace.

Run from the project root with the bot virtualenv:
    .venv/bin/python app/check_omni_access.py

Use --models-only for a free catalog check without chat requests.
"""
from __future__ import annotations

import argparse
import os
import re
from pathlib import Path

from dotenv import dotenv_values
from openai import OpenAI


def _settings() -> tuple[str, str]:
    values = {}
    for path in (Path(".env"), Path("app/.env")):
        if path.is_file():
            values.update({k: v for k, v in dotenv_values(path).items() if v is not None})
    base_url = os.environ.get(
        "OMNIROUTER_BASE_URL", values.get("OMNIROUTER_BASE_URL", "https://omnirouter.li/v1")
    ).strip().rstrip("/")
    api_key = os.environ.get("OMNIROUTER_API_KEY", values.get("OMNIROUTER_API_KEY", "")).strip()
    return base_url, api_key


def _provider(model_id: str) -> str:
    return model_id.split("/", 1)[0] if "/" in model_id else "(без префікса)"


def _safe_error(exc: Exception) -> str:
    detail = re.sub(r"sk-[A-Za-z0-9_-]{8,}", "sk-[REDACTED]", str(exc))
    detail = re.sub(r"Bearer\s+\S+", "Bearer [REDACTED]", detail, flags=re.I)
    return detail[:240].replace("\n", " ")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models-only", action="store_true", help="Only list account-visible models; send no chat probes")
    parser.add_argument("--max-providers", type=int, default=12, help="Maximum provider namespaces to probe (default: 12)")
    args = parser.parse_args()

    base_url, api_key = _settings()
    if not api_key:
        print("OMNIROUTER_API_KEY is missing in environment/.env")
        return 2
    print(f"OmniRoute endpoint: {base_url}")

    client = OpenAI(api_key=api_key, base_url=base_url, timeout=12, max_retries=0)
    try:
        catalog = list(client.models.list().data)
    except Exception as exc:
        print(f"GET /models failed: {_safe_error(exc)}")
        return 1

    model_ids = sorted({str(entry.id) for entry in catalog if getattr(entry, "id", None)})
    print(f"Account-visible models: {len(model_ids)}")
    for model_id in model_ids:
        print(f"  {_provider(model_id)}\t{model_id}")
    if args.models_only:
        return 0
    if not model_ids:
        print("No models returned; cannot probe providers from this account catalog.")
        return 1

    representatives: dict[str, str] = {}
    for model_id in model_ids:
        representatives.setdefault(_provider(model_id), model_id)
    selected = list(representatives.items())[:max(1, args.max_providers)]
    if len(representatives) > len(selected):
        print(f"Probing {len(selected)} of {len(representatives)} provider namespaces; use --max-providers to raise the limit.")

    for provider, model_id in selected:
        try:
            response = client.chat.completions.create(
                model=model_id,
                messages=[{"role": "user", "content": "Reply only OK."}],
                max_tokens=2,
                temperature=0,
                timeout=12,
            )
            text = (response.choices[0].message.content or "").replace("\n", " ")[:70]
            print(f"PASS\t{provider}\t{model_id}\t{text}")
        except Exception as exc:
            status = getattr(exc, "status_code", None)
            status_label = f"HTTP {status}" if status else type(exc).__name__
            print(f"FAIL\t{provider}\t{model_id}\t{status_label}: {_safe_error(exc)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
