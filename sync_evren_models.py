#!/usr/bin/env python3
"""Refresh the `evren` provider model list in opencode's opencode.json
from the EVREN LLM gateway /v1/models catalog.

Key is read from EVREN_LLM_API_KEY, loaded from ~/.config/evren/keys.env
(never stored in this repo). Existing non-evren providers/settings are kept.
Writes atomically and keeps the last N backups.

=============================================================================
DO NOT CHANGE THE OUTPUT FORMAT WITHOUT READING THIS (incident 2026-12-16)
=============================================================================
What happened:
  The sync ran at 06:30 UTC and wrote the `evren` models with the gateway
  fields as they were. Some gateway models (embedding, OCR, reranker, vision
  and speech models such as clef, laya, dots-ocr, bilge-embedding-1b,
  qwen3-reranker-8b, voxcpm2, ...) have no `default_max_output_tokens`, so the
  entry had no `limit.output`. opencode 2.1.1 then skipped the WHOLE `evren`
  provider and logged, in ~/.local/share/opencode/log/opencode.log:
      configuration normalization diagnostic ... path=$.provider.evren
      kind=invalid action="skipped malformed recognized value"
  Every request then failed with "Model unavailable: evren/<model>", and
  `opencode models` listed no evren entries at all.

How it was found and fixed:
  Bisecting the model list (one model at a time, with a few seconds wait
  because opencode reloads its config through a file watcher) showed that
  exactly the models without `limit.output` made the provider disappear.
  Fix 1: every model now always has `limit.output`. When the gateway gives no
         value, DEFAULT_OUTPUT_TOKENS is used.
  Fix 2: the model entries use the opencode v2 `capabilities` form
         (tools / input / output / reasoning) instead of the legacy flags
         `tool_call`, `reasoning` and `modalities`. The legacy `reasoning`
         flag is reported as "unsupported legacy setting" and omitted.
  Verified: `opencode models` lists all 18 evren models again, and the log
  shows no normalization diagnostics for $.provider.evren.

Rules for anyone editing this file:
  * Every model MUST have `limit.output`. Keep the default fallback.
  * Do not write `tool_call`, `reasoning` (boolean) or `modalities` keys.
  * After any change run the script, then `opencode models | grep -c '^evren/'`
    (expect the number of gateway models) and check the opencode log for
    `path=$.provider.evren` diagnostics. Wait ~4 s before checking, because
    opencode reloads its config asynchronously.
  * The provider-level keys `npm` and `options` are still accepted (the
    bailian-token-plan-personal provider in the same file uses them too).
=============================================================================
"""
import glob
import json
import os
import shutil
import sys
import tempfile
import time
import urllib.request

API_URL = os.environ.get("EVREN_MODELS_URL", "https://evren-llmapi.ssyz.org.tr/v1/models")
CFG = os.path.expanduser(os.environ.get("OPENCODE_CONFIG", "~/.config/opencode/opencode.json"))
KEYS_ENV = os.path.expanduser(os.environ.get("EVREN_KEYS_ENV", "~/.config/evren/keys.env"))
KEEP_BACKUPS = 5

# opencode 2.1.1 drops the whole provider if one model has no limit.output.
# Gateway models without default_max_output_tokens get this value instead.
DEFAULT_OUTPUT_TOKENS = 4096


def load_key():
    key = os.environ.get("EVREN_LLM_API_KEY")
    if not key and os.path.exists(KEYS_ENV):
        for line in open(KEYS_ENV):
            line = line.strip()
            if line.startswith("EVREN_LLM_API_KEY="):
                key = line.split("=", 1)[1].strip().strip("'\"")
    if not key:
        sys.exit("EVREN_LLM_API_KEY not set and not found in " + KEYS_ENV)
    return key


def fetch_models(key):
    req = urllib.request.Request(API_URL, headers={"X-API-Key": key})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = json.load(r)
    models = data.get("data", [])
    if not models:
        sys.exit("gateway returned no models; config unchanged")
    return models


def build_entry(m):
    """Build one model entry in the opencode v2 format (see module docstring)."""
    caps = m.get("capabilities") or {}
    mods = m.get("modalities") or []

    # limit.output is mandatory for opencode 2.1.1 (see module docstring).
    limit = {"context": m.get("context_length") or 8192,
             "output": m.get("default_max_output_tokens") or DEFAULT_OUTPUT_TOKENS}

    input_mods = ["text"]
    if caps.get("vision") or "image" in mods:
        input_mods.append("image")
    if caps.get("video") or "video" in mods:
        input_mods.append("video")
    if caps.get("audio") or "audio" in mods:
        input_mods.append("audio")

    capabilities = {
        "tools": bool(caps.get("tools")),
        "input": input_mods,
        "output": ["text"],
    }
    if caps.get("thinking"):
        reasoning = {"supported": True}
        if caps.get("reasoning_effort_values"):
            reasoning["effort"] = caps["reasoning_effort_values"]
        capabilities["reasoning"] = reasoning

    return {"name": f'{m["id"]} (Evren)', "limit": limit, "capabilities": capabilities}


def prune_backups(cfg):
    baks = sorted(glob.glob(cfg + ".bak-*"))
    for old in baks[:-KEEP_BACKUPS]:
        try:
            os.remove(old)
        except OSError:
            pass


def main():
    key = load_key()
    models = fetch_models(key)
    with open(CFG) as f:
        cfg = json.load(f)
    out = {m["id"]: build_entry(m) for m in sorted(models, key=lambda x: x["id"])}
    provider = cfg.setdefault("provider", {}).setdefault("evren", {})
    provider.setdefault("npm", "@ai-sdk/openai-compatible")
    provider.setdefault("name", "Evren LLM Gateway")
    provider.setdefault("options", {
        "baseURL": "https://evren-llmapi.ssyz.org.tr/v1",
        "apiKey": "{env:EVREN_LLM_API_KEY}",
    })
    changed = provider.get("models") != out
    if not changed:
        print(f"{time.strftime('%F %T')} evren models unchanged ({len(out)})")
        return
    shutil.copy2(CFG, f"{CFG}.bak-{time.strftime('%Y%m%d-%H%M%S')}")
    provider["models"] = out
    d = os.path.dirname(CFG)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".opencode-json-")
    with os.fdopen(fd, "w") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, CFG)
    prune_backups(CFG)
    print(f"{time.strftime('%F %T')} evren models updated ({len(out)}): {', '.join(out)}")


if __name__ == "__main__":
    main()
