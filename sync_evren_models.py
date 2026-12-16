#!/usr/bin/env python3
"""Refresh the `evren` provider model list in opencode's opencode.json
from the EVREN LLM gateway /v1/models catalog.

Key is read from EVREN_LLM_API_KEY, loaded from ~/.config/evren/keys.env
(never stored in this repo). Existing non-evren providers/settings are kept.
Writes atomically and keeps the last N backups.
"""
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
    caps = m.get("capabilities") or {}
    entry = {"name": f'{m["id"]} (Evren)'}
    lim = {}
    if m.get("context_length"):
        lim["context"] = m["context_length"]
    if m.get("default_max_output_tokens"):
        lim["output"] = m["default_max_output_tokens"]
    if lim:
        entry["limit"] = lim
    if caps.get("tools"):
        entry["tool_call"] = True
    if caps.get("thinking"):
        entry["reasoning"] = True
    input_mods = []
    mods = m.get("modalities") or []
    if "text" in mods:
        input_mods.append("text")
    if caps.get("vision") or "image" in mods:
        input_mods.append("image")
    if caps.get("video") or "video" in mods:
        input_mods.append("video")
    if caps.get("audio") or "audio" in mods:
        input_mods.append("audio")
    if input_mods:
        entry["modalities"] = {"input": input_mods, "output": ["text"]}
    if caps.get("reasoning_effort_values"):
        entry["reasoning_effort"] = caps["reasoning_effort_values"]
    return entry


def prune_backups(cfg):
    import glob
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
