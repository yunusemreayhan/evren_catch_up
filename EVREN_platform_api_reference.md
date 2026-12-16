# EVREN Platform API Reference

Derived 2026-12-16 from the EVREN web bundle (`evren.ssyz.org.tr`), the in-app User Guide, and live probing with the keys in `~/.config/evren/keys.env`.

## 1. Surfaces and base URLs

| Surface | Base URL | Auth header | Used for |
|---|---|---|---|
| Platform REST API | `https://api.ssyz.org.tr/api/v1` | `X-API-Key: <platform key>` (or browser Bearer JWT from Keycloak/e-Devlet SSO) | datasets, models, training, GPU reservations, billing, workspace, forum, etc. |
| LLM Gateway (OpenAI-compatible) | `https://evren-llmapi.ssyz.org.tr/v1` | `Authorization: Bearer <llm key>` or `X-API-Key: <llm key>` | chat/completions, responses, OCR, embeddings, rerank, ASR/TTS, systemone, models, quota, terms |
| Web UI | `https://evren.ssyz.org.tr` | browser SSO (e-Devlet / Keycloak) | portal |
| S3/MinIO | `https://s3.ssyz.org.tr` (presigned URLs returned by API) | presigned URL | dataset file uploads/downloads |
| Realtime | `wss://api.ssyz.org.tr`, `wss://ws.ssyz.org.tr`, `wss://ws.evren.ssyz.org.tr` | session token | notifications, chat, training metrics |

### API key kinds (`/api-keys` shows `kind`)

| Kind | Prefix | Where it works | Verified behaviour |
|---|---|---|---|
| `platform` | `evren_plt_` | `api.ssyz.org.tr/api/v1` via `X-API-Key` — all platform endpoints the account can access | `auth/me`, `datasets`, `reservations`, `training/jobs`, `billing/balance` all 200 |
| `llm_inference` | `evren_llm_` | `evren-llmapi.ssyz.org.tr/v1` via Bearer or `X-API-Key` — LLM gateway only | `/v1/models` 200 on gateway; 401 on platform API |
| `model_inference` | `evren_mdl_` | platform API, but **only** "çıkarım ve model uçlarında" (inference + model endpoints) | `/models`, `/inference/*`, `/public/*` allowed; other paths 403 `Bu anahtar yalnızca çıkarım ve model uçlarında kullanılabilir` |

Notes:
- The platform API does NOT accept the LLM gateway key (`evren_llm_*`); the LLM gateway does NOT accept `evren_plt_`/`evren_mdl_` keys.
- `EVREN_LLM_CIKARIM_API_KEY` in `keys.env` is another `llm_inference` key (`evren_llm__OB4...`) bound to a credit org; works on the gateway identically to `EVREN_LLM_API_KEY`.
- Per-key settings: `PATCH /api-keys/{id}/settings` (`thinking_enabled`), rotate `POST /api-keys/{id}/rotate`, usage `GET /api-keys/{id}/usage`, daily token cap shown there.
- Browser (JWT) calls use `Authorization: Bearer <access_token>`; header `X-Request-ID` accepted for tracing.

## 2. Platform API conventions

- Most responses are enveloped: `{"success": true, "message": "...", "data": ...}`; some list endpoints return the payload directly (`[]`, or `{items, total, facets}` for models/training).
- Errors: `{"success": false, "error": {"code": "...", "message": "...", "details": ..., "request_id": "..."}}`; HTTP 401/403/404/405/422 seen. Validation errors: 422 with `details[].field`.
- Pagination: page-based `{page, page_size}` for reservations/audit; cursor (`limit`, `cursor`, `next_cursor`, max limit 200) for dataset items; offset/limit for records.
- LLM gateway errors use OpenAI format plus `error.evren`; quota headers `x-evren-daily-remaining-tokens`, `X-Evren-Quota-Weight`, `X-Evren-Routed-Model`, `X-Request-Id`.
- Python helper package: `evren-sdk` (`EvrenClient(api_key=...).upload_to_dataset(...)`) does presign/upload/confirm.

## 3. Key workflows

### Upload a dataset (programmatic)
1. `POST /datasets` create dataset (modalite + ad, visibility private/public).
2. `GET /datasets/{owner}/{slug}` → dataset UUID `id`.
3. Upload 3 steps per file (or ZIP import):
   - `POST /datasets/{id}/upload/presign` body `{"files":[{"filename":"a.jpg","sha256_hash":"<sha256>","file_size":123456}]}` → `presigned_urls` (upload_url/object_key), `duplicates`.
   - `PUT <upload_url>` binary bytes.
   - `POST /datasets/{id}/upload/confirm` body `{"items":[{"object_key":"...","sha256_hash":"...","filename":"a.jpg","file_size":123456}]}`.
   - Or labelled archive: `POST /datasets/{id}/import` multipart `file=@etiketli.zip` (+ `deduplicate=true`), supports YOLO/COCO/Pascal VOC auto-detect, streams NDJSON progress (`t:"p"|"d"|"e"|"h"`).
4. Classes: `GET/POST /datasets/{id}/classes`, reorder/merge; labels: `POST /annotations/bulk` (`dataset_id`, `annotations[{data_item_id,class_id,annotation_type,points}]`).
5. Freeze a version: `POST /datasets/{id}/versions` (required before training).
6. Export: `GET /datasets/{id}/export/formats`, `GET /datasets/{id}/export/download?format=YOLO_TXT&version_tag=...` (0.50 CR/call).

### Train a model
- Create project `POST /projects`, attach dataset `POST /projects/{id}/datasets`.
- `POST /training/jobs?project_id=<id>` body (from UI): `architecture`, `compute_tier_id` (14-tier GPU tier config from `GET /configs/registries/compute-tiers`), `hyperparams` (epochs max 1000, batch, imgsz, augmentation...), `is_priority` (+50% cost, priority queue), `use_personal_credit`, plus `dataset_id` or `dataset_version_id`. Dry-run: `POST /training/jobs/dry-run`. Status via `GET /training/jobs/{id}`, metrics, stop, resume, run-manifest.
- Architectures: YOLO26, YOLO11, YOLOv10, YOLOv9, YOLOv8, RT-DETR; tasks detection/segmentation/OBB/pose/classification. Job flow PENDING→EXPORTING→RUNNING→COMPLETED/FAILED/CANCELLED. Billing HOLD→SETTLE/RELEASE.
- Models are created automatically on job completion (`/models`, `/models/{id}/versions`).

### Book a GPU (VM / workspace)
- Training cluster: H200 nodes; reservations are bought in GPU blocks of 8 (8..48), via `POST /reservations` body `{start_at, end_at, gpu_count, billing_org_id}`. Preview with `GET /reservations/cost-preview?gpu_count=&from=&to=`, availability `GET /reservations/availability?from=&to=`, public calendar `GET /public/reservations/calendar`. Cancel preview/terminate: `GET /reservations/{id}/cancel-preview`, `DELETE /reservations/{id}?reason=...`, `POST /reservations/{id}/terminate` (`force`). Early termination refund ~25% default; cancel grace minutes possible. Admin view `GET /admin/reservations`.
- Interactive "VM" (Atölye/workspace notebooks): `GET /workspace/runtime-options`, `GET /workspace/runtimes`, `GET /workspace/runtimes/capacity`, `POST /workspace/runtimes/{id}/ide`, `POST /workspace/runtimes/{id}/stop`; notebooks `GET/POST /workspace/notebooks`, save `PUT /workspace/notebooks/{id}/content`, environments/images/jobs/job-runs/schedules/services under `/workspace/*`. Workspace policy must be accepted first: `GET /workspace/policy/status|text`, `POST /workspace/policy/accept`. Runtimes go through approval flow (`/workspace/runtimes/approvals/...`).

### Inference (platform image models)
- `POST /inference/deploy` (deploy a model version), `GET /inference/deployments?project_id=`, `POST /inference/deployments/{id}/stop`, `POST /inference/predict`, `/inference/predict/batch`, `/inference/predict-from-item`, `/inference/evaluate`, `/inference/warmup`, `GET /inference/model-classes/{model_version_id}`. Pricing 0.001 CR/call. Needs a platform or `model_inference` key.

### LLM gateway endpoints (`https://evren-llmapi.ssyz.org.tr/v1`)
`POST /chat/completions`, `POST /completions` (base models like bilge-9b-base), `POST /responses` (+ `GET/DELETE /responses/{id}`, `GET /responses/{id}/input_items`, `POST /responses/input_tokens` free), `POST /messages` (Anthropic-compatible), `POST /ocr`, `POST /embeddings`, `POST /rerank`, `POST /systemone` (+ `/systemone/batch`), `POST /audio/transcriptions`, `POST /audio/speech`, `POST /moderations` (free), `GET /models`, `GET /models/{model}`, `GET /quota`, `GET /requests/{id}`, `GET /terms/status`, `GET /terms/text`, `POST /terms/accept` (one-time terms gate; 403 `terms_not_accepted` until accepted). OpenAI SDK base_url `.../v1`; Claude Code base_url without `/v1`.
LLM keys are managed per platform kind `llm_inference`; key options include allowed-models list and thinking toggle.

### Billing / credits
- `GET /billing/balance` (balance string e.g. 119 CR, org_id), `/billing/ledger`, `/billing/credit-requests` (POST request more credit), `/billing/earning/*`, `/billing/transfer`, `/billing/withdraw`. Org pools: `/organizations/{id}/balance|ledger|purchase-credits|member-limits`. `GET /public/pricing/estimate`. Welcome bonus 100 CR; daily earning cap 100 CR; earning from annotations/publishing/merge requests etc.

## 4. Other capabilities
- Auto-labelling / smart select: `/data-items/{id}/prelabel`, `auto-label/suggest|apply`, `smart-select/session|segment`.
- Duplicate detection: `/datasets/{id}/duplicates`, `/duplicates/clean`, phash backfill.
- Merge requests for forks: `/datasets/{id}/merge-requests` (+ `/review`, `/merge`, `/diff`, `/close`).
- Discovery: `/universe/search|leaderboard|comments|star`, `/datasets/discovery/search-items`, `/datasets/hub-catalog`.
- Community: `/forum/*`, `/collections`, `/polls`, `/notifications`, `/conversations`, `/announcements`, `/explorer/*` (Kaşif program applications).
- Webhooks: `GET/POST /webhooks`, test `POST /webhooks/{id}/test` or `/webhooks/test-fire`, logs `GET /webhooks/{id}/logs`; triggers: training completed, model created, dataset updated, comment added, merge request; actions: HTTP POST, email, SMS, Slack.
- Realtime: `POST /sse/ticket` for SSE ticket (notifications), WebSocket for chat/training metrics.
- Assistant: `/assistant/sessions`, `/assistant/messages`, `/assistant/vision/analyze`.
- Medical (SYBIL): `/medical/datasets`, `/medical/series`.
- Admin surface (requires admin account): `/admin/*` incl. `/admin/llmapi/*` for gateway registry/pricing/routing/keys/maintenance/quota and `/admin/gpu`, `/admin/infra/*`, `/admin/users`, `/admin/reservations`.

## 5. Open questions / not yet probed
- Which exact endpoint list `model_inference` keys accept (403 message says inference + model; verified `/models`, `/inference/*`, `/public/*`).
- Whether platform keys can have restricted scopes (UI shows only the 3 kinds + allowed model list and thinking toggle for LLM keys).
- Write calls (creating datasets/training/reservations) were not executed to avoid spending credits; payload shapes above come from the UI code.
## Endpoint catalog (all paths relative to `https://api.ssyz.org.tr/api/v1`)

Methods are what the web UI calls; some roles/keys may be rejected per endpoint. `{id}` is a path parameter.

### Kimlik / oturum / profil (16)

| Methods | Path |
|---|---|
| POST | `/auth/dev-login` |
| POST | `/auth/env-handoff` |
| POST | `/auth/local/login` |
| GET, PATCH | `/auth/me` |
| DELETE, POST | `/auth/me/avatar` |
| GET, POST | `/auth/me/deletion` |
| GET, PATCH | `/auth/me/notifications` |
| DELETE, POST | `/auth/me/pins` |
| GET | `/auth/me/tier` |
| POST | `/auth/sso/callback` |
| POST | `/auth/sso/register` |
| GET | `/auth/users` |
| GET | `/auth/users/search` |
| GET | `/auth/users/{id}/public-profile` |
| GET | `/me/contributions` |
| GET | `/me/stats` |

### API anahtarları (6)

| Methods | Path |
|---|---|
| DELETE, GET, PATCH, POST | `/api-keys` |
| GET | `/api-keys/selectable-models` |
| DELETE | `/api-keys/{id}` |
| POST | `/api-keys/{id}/rotate` |
| PATCH | `/api-keys/{id}/settings` |
| GET | `/api-keys/{id}/usage` |

### Veri setleri (etiketleme, üyelik, versiyon, yükleme/import/export) (90)

| Methods | Path |
|---|---|
| POST | `/annotations/bulk` |
| GET | `/annotations/data-items/{id}` |
| DELETE | `/annotations/{id}` |
| POST | `/annotations/{id}/review` |
| POST | `/data-items/{id}/auto-label/apply` |
| POST | `/data-items/{id}/auto-label/suggest` |
| POST | `/data-items/{id}/prelabel` |
| POST | `/data-items/{id}/smart-select/segment` |
| POST | `/data-items/{id}/smart-select/session` |
| DELETE | `/data-items/{id}/smart-select/session/{id}` |
| PATCH | `/data-items/{id}/status` |
| DELETE, GET, PATCH, POST, PUT | `/datasets` |
| GET | `/datasets/discovery/search-items` |
| GET | `/datasets/discovery/search-items/count` |
| GET | `/datasets/hub-catalog` |
| GET | `/datasets/options` |
| GET | `/datasets/upload/extensions` |
| DELETE, GET, PATCH | `/datasets/{id}` |
| GET | `/datasets/{id}/activity` |
| GET | `/datasets/{id}/assignments` |
| POST | `/datasets/{id}/assignments/auto` |
| POST | `/datasets/{id}/assignments/bulk` |
| POST | `/datasets/{id}/auto-split` |
| GET, POST | `/datasets/{id}/classes` |
| PUT | `/datasets/{id}/classes/reorder` |
| DELETE, PATCH | `/datasets/{id}/classes/{id}` |
| POST | `/datasets/{id}/classes/{id}/merge` |
| GET | `/datasets/{id}/contributions` |
| POST | `/datasets/{id}/contributions/review` |
| POST | `/datasets/{id}/discovery-import` |
| GET | `/datasets/{id}/duplicates` |
| POST | `/datasets/{id}/duplicates/clean` |
| GET | `/datasets/{id}/export/download` |
| GET | `/datasets/{id}/export/formats` |
| POST | `/datasets/{id}/health/fix` |
| POST | `/datasets/{id}/import` |
| GET | `/datasets/{id}/items` |
| PATCH | `/datasets/{id}/items/class` |
| POST | `/datasets/{id}/items/delete` |
| GET | `/datasets/{id}/items/nav/at` |
| GET | `/datasets/{id}/items/nav/window` |
| PATCH | `/datasets/{id}/items/null` |
| PATCH | `/datasets/{id}/items/split` |
| GET | `/datasets/{id}/items/{id}/annotations` |
| GET | `/datasets/{id}/labeler-stats` |
| GET | `/datasets/{id}/labeler-stats/{id}` |
| POST | `/datasets/{id}/masks/match` |
| POST | `/datasets/{id}/masks/presign` |
| POST | `/datasets/{id}/masks/process` |
| GET, POST | `/datasets/{id}/members` |
| DELETE, PATCH | `/datasets/{id}/members/{id}` |
| GET, POST | `/datasets/{id}/merge-requests` |
| GET | `/datasets/{id}/merge-requests/files` |
| POST | `/datasets/{id}/merge-requests/files/close` |
| GET | `/datasets/{id}/merge-requests/files/diff` |
| POST | `/datasets/{id}/merge-requests/files/merge` |
| POST | `/datasets/{id}/merge-requests/files/review` |
| GET | `/datasets/{id}/merge-requests/sent` |
| GET | `/datasets/{id}/my-role` |
| POST | `/datasets/{id}/phash/backfill` |
| GET | `/datasets/{id}/records` |
| GET | `/datasets/{id}/records/audio/files/waveform` |
| POST | `/datasets/{id}/records/audio/{id}/cut` |
| PUT | `/datasets/{id}/records/columns/{id}/description` |
| GET | `/datasets/{id}/records/files` |
| PUT | `/datasets/{id}/records/files/classes` |
| POST | `/datasets/{id}/records/files/spans` |
| GET | `/datasets/{id}/records/ingest-status` |
| PUT | `/datasets/{id}/records/label-config` |
| DELETE | `/datasets/{id}/records/labels/files` |
| GET | `/datasets/{id}/records/meta` |
| GET | `/datasets/{id}/records/quality` |
| GET | `/datasets/{id}/records/sources` |
| GET | `/datasets/{id}/records/sources/files/preview` |
| GET, POST | `/datasets/{id}/records/tables` |
| GET | `/datasets/{id}/stats` |
| POST | `/datasets/{id}/thumbnails/backfill` |
| POST | `/datasets/{id}/upload/confirm` |
| POST | `/datasets/{id}/upload/presign` |
| GET, POST | `/datasets/{id}/versions` |
| GET | `/datasets/{id}/versions/diff` |
| DELETE, GET | `/datasets/{id}/versions/{id}` |
| POST | `/datasets/{id}/versions/{id}/export` |
| GET | `/datasets/{id}/versions/{id}/export-url` |
| POST | `/datasets/{id}/versions/{id}/recall` |
| POST | `/datasets/{id}/versions/{id}/rollback` |
| GET | `/datasets/{id}/versions/{id}/splits` |
| GET | `/datasets/{owner}/{slug}` |
| GET | `/tasks` |
| GET | `/tasks/{id}/status` |

### Modeller (versiyon, lineage, yayınlama, fork, star) (36)

| Methods | Path |
|---|---|
| POST | `/inference/deploy` |
| GET | `/inference/deployments` |
| POST | `/inference/deployments/{id}/stop` |
| POST | `/inference/evaluate` |
| GET | `/inference/model-classes/{id}` |
| POST | `/inference/predict` |
| POST | `/inference/predict-from-item` |
| POST | `/inference/predict/batch` |
| POST | `/inference/proxy-image` |
| POST | `/inference/warmup` |
| GET | `/model-lineage/search` |
| GET | `/model-publish/check` |
| POST | `/model-publish/requests` |
| POST | `/model-publish/requests/{id}/cancel` |
| GET | `/model-publish/summary` |
| GET | `/models` |
| GET | `/models/convert/status` |
| GET | `/models/facets` |
| GET, POST | `/models/versions` |
| POST | `/models/versions/{id}/convert` |
| GET, POST | `/models/versions/{id}/lineage` |
| GET | `/models/versions/{id}/lineage/graph` |
| GET | `/models/versions/{id}/metrics` |
| POST | `/models/versions/{id}/recall` |
| DELETE, GET | `/models/{id}` |
| PATCH | `/models/{id}/attribution` |
| PUT | `/models/{id}/card` |
| PATCH | `/models/{id}/description` |
| POST | `/models/{id}/fork` |
| GET | `/models/{id}/lineage/warnings` |
| PATCH | `/models/{id}/rename` |
| POST | `/models/{id}/stage` |
| POST | `/models/{id}/star` |
| GET | `/models/{id}/starred` |
| GET, POST | `/models/{id}/versions` |
| PATCH | `/models/{id}/visibility` |

### Eğitim (jobs, deneyler, kuyruk, reçeteler) (18)

| Methods | Path |
|---|---|
| GET, POST | `/experiments` |
| DELETE, GET, PATCH | `/experiments/{id}` |
| GET | `/experiments/{id}/compare` |
| GET | `/experiments/{id}/runs` |
| DELETE | `/experiments/{id}/runs/{id}` |
| GET | `/training/augmentation/random-item` |
| GET, POST | `/training/jobs` |
| POST | `/training/jobs/bulk-delete` |
| POST | `/training/jobs/dry-run` |
| DELETE, GET | `/training/jobs/{id}` |
| GET | `/training/jobs/{id}/metrics` |
| POST | `/training/jobs/{id}/resume` |
| GET | `/training/jobs/{id}/run-manifest` |
| POST | `/training/jobs/{id}/stop` |
| GET | `/training/queue-detail` |
| GET | `/training/queue-status` |
| POST | `/training/recipes` |
| POST | `/training/recipes/{id}/use` |

### GPU rezervasyon & altyapı (10)

| Methods | Path |
|---|---|
| GET | `/public/infrastructure/gpu-status` |
| GET | `/public/pricing/estimate` |
| GET | `/public/reservations/calendar` |
| GET | `/public/stats` |
| DELETE, GET, POST | `/reservations` |
| GET | `/reservations/availability` |
| GET | `/reservations/cost-preview` |
| DELETE, GET | `/reservations/{id}` |
| GET | `/reservations/{id}/cancel-preview` |
| POST | `/reservations/{id}/terminate` |

### Atölye / notebook / runtime / ortam (workspace) (84)

| Methods | Path |
|---|---|
| GET | `/workspace/admin/egress-rules/meta` |
| DELETE, PATCH | `/workspace/admin/egress-rules/{id}` |
| DELETE, PATCH | `/workspace/admin/images/{id}` |
| POST | `/workspace/admin/images/{id}/download-link` |
| GET | `/workspace/admin/mounts` |
| GET | `/workspace/admin/notebooks` |
| GET | `/workspace/admin/notebooks/{id}` |
| GET | `/workspace/admin/policy/users` |
| POST | `/workspace/admin/policy/users/{id}/warn` |
| GET | `/workspace/admin/scans` |
| POST | `/workspace/admin/scans/{id}/restore` |
| GET | `/workspace/admin/stats` |
| GET, POST | `/workspace/environments` |
| POST | `/workspace/environments/import` |
| POST | `/workspace/environments/shares/resolve` |
| DELETE, PATCH | `/workspace/environments/{id}` |
| POST | `/workspace/environments/{id}/clone` |
| GET | `/workspace/environments/{id}/definition` |
| GET, POST | `/workspace/environments/{id}/shares` |
| DELETE | `/workspace/environments/{id}/shares/{id}` |
| GET | `/workspace/explore/notebooks` |
| GET | `/workspace/images` |
| GET | `/workspace/images/{id}` |
| GET | `/workspace/job-runs` |
| GET | `/workspace/job-runs/{id}` |
| POST | `/workspace/job-runs/{id}/cancel` |
| GET | `/workspace/job-runs/{id}/error` |
| POST | `/workspace/jobs` |
| POST | `/workspace/jobs/{id}/runs` |
| GET | `/workspace/mounts/candidates` |
| GET | `/workspace/notebooks` |
| DELETE, GET, PATCH | `/workspace/notebooks/{id}` |
| GET, POST | `/workspace/notebooks/{id}/comments` |
| DELETE | `/workspace/notebooks/{id}/comments/{id}` |
| PUT | `/workspace/notebooks/{id}/comments/{id}/resolve` |
| PUT | `/workspace/notebooks/{id}/content` |
| POST | `/workspace/notebooks/{id}/duplicate` |
| POST | `/workspace/notebooks/{id}/restore` |
| GET, POST | `/workspace/notebooks/{id}/shares` |
| DELETE | `/workspace/notebooks/{id}/shares/{id}` |
| GET | `/workspace/notebooks/{id}/shares/{id}/access-log` |
| GET, POST | `/workspace/notebooks/{id}/snapshots` |
| GET | `/workspace/notebooks/{id}/snapshots/diff` |
| DELETE, GET | `/workspace/notebooks/{id}/snapshots/{id}` |
| POST | `/workspace/notebooks/{id}/snapshots/{id}/restore` |
| POST | `/workspace/notebooks/{id}/star` |
| PUT | `/workspace/notebooks/{id}/visibility` |
| POST | `/workspace/policy/accept` |
| GET | `/workspace/policy/status` |
| GET | `/workspace/policy/text` |
| POST | `/workspace/publish/datasets` |
| POST | `/workspace/publish/models` |
| GET | `/workspace/publish/targets` |
| GET | `/workspace/publish/{id}` |
| GET | `/workspace/runtime-options` |
| GET | `/workspace/runtimes` |
| GET | `/workspace/runtimes/admin/users` |
| POST | `/workspace/runtimes/admin/users/{id}/restore` |
| POST | `/workspace/runtimes/admin/users/{id}/suspend` |
| GET | `/workspace/runtimes/admin/{id}` |
| POST | `/workspace/runtimes/admin/{id}/stop` |
| POST | `/workspace/runtimes/approvals/{id}` |
| POST | `/workspace/runtimes/approvals/{id}/cancel` |
| GET | `/workspace/runtimes/capacity` |
| GET | `/workspace/runtimes/{id}` |
| POST | `/workspace/runtimes/{id}/environments/{id}/build` |
| POST | `/workspace/runtimes/{id}/ide` |
| GET | `/workspace/runtimes/{id}/mounts` |
| POST | `/workspace/runtimes/{id}/stop` |
| GET, POST | `/workspace/schedules` |
| DELETE, PATCH | `/workspace/schedules/{id}` |
| GET | `/workspace/search` |
| GET | `/workspace/services/options` |
| DELETE | `/workspace/services/{id}` |
| GET | `/workspace/services/{id}/calls` |
| GET | `/workspace/services/{id}/stats` |
| POST | `/workspace/services/{id}/stop` |
| POST | `/workspace/services/{id}/ticket` |
| POST | `/workspace/shares/resolve` |
| GET | `/workspace/snippets` |
| GET | `/workspace/status` |
| POST | `/workspace/templates/builtin/sync` |
| DELETE, GET, PATCH | `/workspace/templates/{id}` |
| POST | `/workspace/templates/{id}/instantiate` |

### LLM platform (portal, kullanım, kota, fleet, presets) (26)

| Methods | Path |
|---|---|
| POST | `/llm-portal/audio/transcriptions` |
| DELETE, GET, PATCH, POST | `/llm-portal/sessions` |
| GET | `/llm-portal/sessions/models` |
| GET | `/llm-portal/sessions/search` |
| DELETE, GET, PATCH | `/llm-portal/sessions/{id}` |
| POST | `/llm-portal/sessions/{id}/active-branch` |
| POST | `/llm-portal/sessions/{id}/archive` |
| POST | `/llm-portal/sessions/{id}/branches` |
| GET, POST | `/llm-portal/sessions/{id}/messages` |
| PATCH | `/llm-portal/sessions/{id}/model` |
| PATCH | `/llm-portal/sessions/{id}/params` |
| GET | `/llm/credit-accounts` |
| GET | `/llm/fleet/summary` |
| GET | `/llm/orgs` |
| GET | `/llm/orgs/{id}/usage` |
| GET | `/llm/orgs/{id}/usage/export` |
| GET | `/llm/portal/config` |
| DELETE, GET, PATCH, POST | `/llm/presets` |
| DELETE, PATCH | `/llm/presets/{id}` |
| POST | `/llm/presets/{id}/use` |
| GET | `/llm/quota` |
| GET | `/llm/usage/daily-quota` |
| GET | `/llm/usage/heatmap` |
| GET | `/llm/usage/history` |
| GET | `/llm/usage/history/export` |
| GET | `/llm/usage/totals` |

### Kredi, fatura, org, ödeme (18)

| Methods | Path |
|---|---|
| GET | `/billing/balance` |
| POST | `/billing/credit-requests` |
| GET | `/billing/earning/blocks` |
| GET | `/billing/earning/history` |
| GET | `/billing/earning/overview` |
| GET | `/billing/ledger` |
| POST | `/billing/transfer` |
| POST | `/billing/withdraw` |
| POST | `/coupons/redeem` |
| DELETE, GET, PATCH, POST, PUT | `/organizations` |
| DELETE, GET, PATCH | `/organizations/{id}` |
| GET | `/organizations/{id}/balance` |
| GET | `/organizations/{id}/ledger` |
| GET | `/organizations/{id}/member-limits` |
| GET, POST | `/organizations/{id}/members` |
| DELETE, PATCH | `/organizations/{id}/members/{id}` |
| PUT | `/organizations/{id}/members/{id}/limit` |
| POST | `/organizations/{id}/purchase-credits` |

### Keşif, forum, koleksiyon, oylama, bildirim, mesaj, duyuru (54)

| Methods | Path |
|---|---|
| GET | `/activity-feed` |
| POST | `/announcements` |
| GET | `/announcements/active` |
| GET | `/announcements/feed` |
| POST | `/announcements/{id}/dismiss` |
| POST | `/announcements/{id}/read` |
| DELETE, GET | `/collections` |
| GET | `/collections/search-targets` |
| GET | `/collections/{id}` |
| DELETE | `/collections/{id}/items/{id}` |
| POST | `/content-reports` |
| GET, PATCH, POST | `/conversations` |
| GET | `/conversations/unread-count` |
| GET | `/conversations/users/search` |
| GET, POST | `/conversations/{id}/messages` |
| PATCH | `/conversations/{id}/read` |
| POST | `/explorer/applications` |
| GET, PUT | `/explorer/applications/me` |
| POST | `/explorer/applications/me/withdraw` |
| POST | `/explorer/popup/dismiss` |
| GET | `/explorer/public-status` |
| POST | `/forum/admin/categories` |
| DELETE, PATCH | `/forum/admin/categories/{id}` |
| GET | `/forum/admin/hidden` |
| GET | `/forum/admin/overview` |
| GET | `/forum/admin/reports` |
| POST | `/forum/admin/reports/{id}/resolve` |
| GET, PATCH | `/forum/admin/settings` |
| GET | `/forum/categories` |
| POST | `/forum/convert-issue` |
| POST | `/forum/convert-issue/{id}` |
| GET | `/forum/stats` |
| GET, PATCH, POST, PUT | `/forum/topics` |
| PATCH | `/forum/topics/{id}` |
| PUT | `/forum/topics/{id}/posts/{id}/hidden` |
| POST | `/forum/uploads/presign` |
| GET | `/mentions/search` |
| GET, PATCH | `/notifications` |
| PATCH | `/notifications/dismiss-all` |
| PATCH | `/notifications/read-all` |
| GET | `/notifications/unread-count` |
| PATCH | `/notifications/{id}/dismiss` |
| PATCH | `/notifications/{id}/read` |
| GET, POST | `/polls` |
| GET | `/polls/banner` |
| GET | `/polls/summary` |
| GET | `/polls/{id}` |
| POST | `/polls/{id}/events` |
| POST | `/polls/{id}/vote` |
| GET, POST | `/universe/comments` |
| GET | `/universe/dataset-facets` |
| GET | `/universe/leaderboard` |
| GET | `/universe/search` |
| POST | `/universe/star` |

### Asistan (RAG / görüntü analizi) (9)

| Methods | Path |
|---|---|
| POST | `/assistant/messages` |
| POST | `/assistant/messages/{id}/feedback` |
| DELETE, GET, PATCH, POST | `/assistant/sessions` |
| DELETE, PATCH | `/assistant/sessions/{id}` |
| GET | `/assistant/sessions/{id}/messages` |
| GET | `/assistant/status` |
| POST | `/assistant/vision/analyze` |
| POST | `/assistant/vision/analyze-batch` |
| POST | `/assistant/vision/analyze/{id}` |

### Webhook & SSE (6)

| Methods | Path |
|---|---|
| POST | `/sse/ticket` |
| DELETE, GET, PATCH, POST | `/webhooks` |
| POST | `/webhooks/test-fire` |
| DELETE, PATCH | `/webhooks/{id}` |
| GET | `/webhooks/{id}/logs` |
| POST | `/webhooks/{id}/test` |

### Medikal veri setleri (SYBIL) (11)

| Methods | Path |
|---|---|
| GET, PUT | `/medical/datasets` |
| GET | `/medical/datasets/{id}/export/sybil` |
| GET, PUT | `/medical/datasets/{id}/patients/files/outcome` |
| POST | `/medical/datasets/{id}/patients/import` |
| GET | `/medical/datasets/{id}/series` |
| POST | `/medical/datasets/{id}/sybil-bundle/import` |
| GET | `/medical/datasets/{id}/sybil-readiness` |
| GET | `/medical/datasets/{id}/sybil-readiness-v2` |
| DELETE, GET | `/medical/series` |
| DELETE, GET | `/medical/series/{id}` |
| GET | `/medical/series/{id}/annotations` |

### Yönetim (admin, llmapi admin, workspace admin) (144)

| Methods | Path |
|---|---|
| GET | `/admin/analytics/dashboard` |
| GET | `/admin/analytics/drilldown` |
| GET | `/admin/announcements/stats` |
| GET | `/admin/anomaly-events` |
| DELETE, GET, POST, PUT | `/admin/anomaly-rules` |
| DELETE, PUT | `/admin/anomaly-rules/{id}` |
| DELETE, GET, POST | `/admin/assistant/rag/documents` |
| DELETE | `/admin/assistant/rag/documents/{id}` |
| GET | `/admin/audit` |
| GET | `/admin/billing/balances` |
| GET | `/admin/billing/dashboard` |
| GET | `/admin/billing/ledger` |
| GET, POST | `/admin/change-requests` |
| POST | `/admin/change-requests/{id}/approve` |
| POST | `/admin/change-requests/{id}/execute` |
| POST | `/admin/change-requests/{id}/submit` |
| GET, PUT | `/admin/configs` |
| GET | `/admin/configs/inventory` |
| PUT | `/admin/configs/{id}` |
| GET, PATCH | `/admin/content-reports` |
| PATCH | `/admin/content-reports/{id}` |
| GET, PATCH | `/admin/credit-requests` |
| PATCH | `/admin/credit-requests/{id}` |
| POST | `/admin/credits/grant` |
| GET, PATCH | `/admin/datasets` |
| PATCH | `/admin/datasets/{id}` |
| GET | `/admin/entities/meta/{id}` |
| DELETE, GET, PATCH, POST | `/admin/entities/{id}` |
| GET, POST, PUT | `/admin/explorer/applications` |
| GET | `/admin/explorer/applications.csv` |
| GET | `/admin/explorer/applications/{id}` |
| PUT | `/admin/explorer/applications/{id}/committee-adjustment` |
| POST | `/admin/explorer/applications/{id}/disqualify` |
| POST | `/admin/explorer/applications/{id}/evidence/{id}` |
| GET, PATCH | `/admin/explorer/cycle` |
| POST | `/admin/explorer/memberships/retry-credits` |
| GET | `/admin/explorer/ranking` |
| POST | `/admin/explorer/selection` |
| POST | `/admin/explorer/selection/confirm` |
| POST | `/admin/explorer/selection/{id}/remove` |
| GET | `/admin/gpu` |
| GET | `/admin/health` |
| GET | `/admin/infra/nodes` |
| GET | `/admin/infra/services` |
| GET | `/admin/lifecycle-rules` |
| POST | `/admin/llmapi/allocations` |
| POST | `/admin/llmapi/allocations/{id}/close` |
| POST | `/admin/llmapi/allocations/{id}/grants` |
| GET | `/admin/llmapi/breakers` |
| POST | `/admin/llmapi/breakers/reset` |
| POST | `/admin/llmapi/breakers/trip` |
| GET | `/admin/llmapi/corpus-dashboard` |
| GET | `/admin/llmapi/corpus-dashboard/recent` |
| GET | `/admin/llmapi/corpus-dashboard/recent/{id}/conversation` |
| POST | `/admin/llmapi/corpus-dashboard/refresh` |
| GET | `/admin/llmapi/dashboard/errors` |
| GET | `/admin/llmapi/dashboard/live` |
| GET | `/admin/llmapi/dashboard/models` |
| GET | `/admin/llmapi/dashboard/prefix-cache` |
| GET | `/admin/llmapi/dashboard/users` |
| GET, PATCH, POST | `/admin/llmapi/endpoints` |
| POST | `/admin/llmapi/endpoints/{id}/drain` |
| PATCH | `/admin/llmapi/endpoints/{id}/weight-priority` |
| GET, PATCH | `/admin/llmapi/guard` |
| GET | `/admin/llmapi/guard/status` |
| POST | `/admin/llmapi/guard/test` |
| GET, PATCH, POST | `/admin/llmapi/keys` |
| PATCH | `/admin/llmapi/keys/{id}/policy` |
| POST | `/admin/llmapi/keys/{id}/revoke` |
| GET, POST | `/admin/llmapi/kvkk` |
| POST | `/admin/llmapi/kvkk/{id}/dry-run` |
| POST | `/admin/llmapi/kvkk/{id}/request-erasure` |
| GET | `/admin/llmapi/live-load` |
| GET | `/admin/llmapi/maintenance` |
| PATCH | `/admin/llmapi/maintenance/public-api` |
| GET, POST | `/admin/llmapi/media` |
| POST | `/admin/llmapi/media/gc-sweep` |
| GET | `/admin/llmapi/media/policy` |
| POST | `/admin/llmapi/media/{id}/force-fail` |
| GET, POST | `/admin/llmapi/pricing` |
| GET, POST | `/admin/llmapi/pricing/{id}` |
| POST | `/admin/llmapi/pricing/{id}/rollback` |
| DELETE, GET, PUT | `/admin/llmapi/priority` |
| DELETE | `/admin/llmapi/priority/{id}` |
| GET, PATCH, POST | `/admin/llmapi/registry` |
| PATCH | `/admin/llmapi/registry/{id}` |
| POST | `/admin/llmapi/registry/{id}/canary/tools` |
| POST | `/admin/llmapi/registry/{id}/deprecate` |
| GET | `/admin/llmapi/requests` |
| GET | `/admin/llmapi/requests/summary` |
| GET | `/admin/llmapi/requests/{id}/content` |
| GET | `/admin/llmapi/rollout/revisions` |
| GET | `/admin/llmapi/rollout/runbook` |
| POST | `/admin/llmapi/routing/preview` |
| GET | `/admin/llmapi/telemetry/outbox` |
| GET, POST | `/admin/llmapi/telemetry/outbox/dead-letter` |
| POST | `/admin/llmapi/telemetry/outbox/dead-letter/{id}/retry` |
| GET | `/admin/model-publish/registry-options` |
| POST | `/admin/model-publish/requests/{id}/approve` |
| POST | `/admin/model-publish/requests/{id}/mark-published` |
| POST | `/admin/model-publish/requests/{id}/reject` |
| POST | `/admin/model-publish/requests/{id}/retire` |
| GET, PATCH | `/admin/models` |
| PATCH | `/admin/models/{id}` |
| GET, PATCH | `/admin/orgs` |
| PATCH | `/admin/orgs/{id}/plan` |
| PATCH | `/admin/orgs/{id}/purchase-settings` |
| DELETE, GET, POST, PUT | `/admin/polls` |
| GET | `/admin/polls/dashboard` |
| DELETE, GET, POST, PUT | `/admin/polls/{id}` |
| GET | `/admin/polls/{id}/analytics` |
| POST | `/admin/polls/{id}/duplicate` |
| GET | `/admin/polls/{id}/export.csv` |
| PUT | `/admin/polls/{id}/outcome` |
| GET | `/admin/projects` |
| GET, POST | `/admin/promotion/campaigns` |
| DELETE, GET, PATCH | `/admin/promotion/campaigns/{id}` |
| POST | `/admin/promotion/campaigns/{id}/coupons` |
| POST | `/admin/promotion/campaigns/{id}/coupons/bulk` |
| POST | `/admin/promotion/campaigns/{id}/end` |
| GET | `/admin/promotion/campaigns/{id}/kpis` |
| POST | `/admin/promotion/campaigns/{id}/pause` |
| POST | `/admin/promotion/campaigns/{id}/publish` |
| GET | `/admin/promotion/campaigns/{id}/redemptions` |
| POST | `/admin/promotion/coupons/{id}/deactivate` |
| DELETE, GET, POST, PUT | `/admin/registries` |
| DELETE, GET, POST, PUT | `/admin/registries/{id}` |
| DELETE, GET, POST | `/admin/reservations` |
| GET | `/admin/reservations/stats` |
| DELETE | `/admin/reservations/{id}` |
| POST | `/admin/reservations/{id}/terminate` |
| DELETE, GET, POST | `/admin/special-users` |
| DELETE | `/admin/special-users/{id}` |
| GET | `/admin/stats` |
| GET, POST | `/admin/training` |
| GET | `/admin/training/jobs` |
| POST | `/admin/training/{id}/cancel` |
| GET | `/admin/training/{id}/detail` |
| POST | `/admin/training/{id}/retry` |
| GET, PATCH, POST, PUT | `/admin/users` |
| PATCH | `/admin/users/{id}` |
| PUT | `/admin/users/{id}/ban` |
| GET | `/admin/users/{id}/detail` |
| POST | `/admin/users/{id}/grant-credits` |

### Public config / kayıt defterleri (4)

| Methods | Path |
|---|---|
| GET | `/configs/public` |
| GET | `/configs/registries/architectures` |
| GET | `/configs/registries/compute-tiers` |
| GET | `/configs/registries/presets` |

### Diğer / kök uçlar (9)

| Methods | Path |
|---|---|
| DELETE, GET, PATCH, POST, PUT | `/projects` |
| DELETE, GET, PATCH | `/projects/{id}` |
| PUT | `/projects/{id}/budget` |
| GET, POST | `/projects/{id}/datasets` |
| DELETE | `/projects/{id}/datasets/{id}` |
| GET, POST | `/projects/{id}/members` |
| DELETE, PATCH | `/projects/{id}/members/{id}` |
| POST | `/v1/chat/completions` |
| POST | `/v1/completions` |
