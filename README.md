# evren_catch_up

Keeps opencode's `evren` provider model list in sync with the EVREN LLM gateway catalog.

## What it does
- Calls `GET https://evren-llmapi.ssyz.org.tr/v1/models` with `X-API-Key: $EVREN_LLM_API_KEY`.
- Regenerates `provider.evren.models` in `~/.config/opencode/opencode.json`
  (name, context/output limit, tool_call, reasoning, modalities).
- No-op if the model set did not change; otherwise writes atomically and keeps 5 backups
  (`opencode.json.bak-YYYYMMDD-HHMMSS`).
- Other providers and settings in opencode.json are preserved untouched.

## Secrets
API keys live in `~/.config/evren/keys.env` (mode 600), never in this repo:
- `EVREN_LLM_API_KEY` — LLM generating key used by this script
- `EVREN_PLATFORM_API_KEY`, `EVREN_MODEL_API_KEY`, `EVREN_LLM_CIKARIM_API_KEY`, `XAI_API_KEY`

Open `opencode.json` references the key via `{env:EVREN_LLM_API_KEY}`, which is loaded
from `~/.config/evren/keys.env` in `~/.bashrc.user`.

## Run manually
```bash
./evren-sync-models
```

## Cron (daily 10:30)
```
30 10 * * * ~/repos/evren_catch_up/evren-sync-models >> ~/repos/evren_catch_up/sync.log 2>&1
```

## Docs
- `EVREN_platform_api_reference.md` — full EVREN platform API reference (endpoints, keys, workflows: dataset upload, training, GPU reservation).

## Note
`~/.config/opencode/opencode.jsonc` is the newer v2-schema file (`providers`) and does not
contain an evren provider currently; only `opencode.json` is updated.
