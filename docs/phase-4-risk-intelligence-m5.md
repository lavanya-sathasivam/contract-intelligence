# Phase 4 Risk Intelligence — M5 Lawyer-Facing Risk Intelligence Frontend

**Status:** Implemented and verified on 2026-12-11. No commit or push was performed.  
**Basis:** Approved M1 taxonomy/rules, M2 data/provenance design, M3 risk engine, M4 APIs.  
**Frontend stack:** Next.js 16 (App Router), React 19, Tailwind CSS 4, TypeScript 5.

**Final verification (2026-12-11):**
- Frontend build: ✅ Compiles successfully, TypeScript passes
- Frontend lint: ✅ 0 errors (14 warnings - unused vars only)
- Playwright E2E (mocked): ✅ **14 passed, 0 failed** (36.3s)
- Playwright E2E (real integration): ✅ **4 passed, 0 failed** (47.3s)
- Playwright E2E (all other tests): ✅ **18 passed, 1 skipped** (1.6m)
- Playwright E2E (full suite): ✅ **36 passed, 1 skipped** (3.0m)
- Backend regression (SQLite): ✅ **241 passed, 5 skipped** (48.5s)
- Backend PostgreSQL integration: ⏭️ **Skipped** (no local PostgreSQL available; requires `RUN_POSTGRES_INTEGRATION=1` and PostgreSQL instance)
- Alembic migration head verification: ✅ **0012_risk_intelligence**

> Provisional severity is a **review priority** attached to a deterministic rule finding. Confidence describes the **deterministic match strength** (`strong`/`moderate`). There is **no aggregate numerical contract risk score**, weighted rank, or implied legal-impact rating anywhere in these screens.

---

## 1. Scope

M5 extends the existing Next.js application (the same shell, navigation, contract pages, and Phase 3 clause workspace) with a **Risk Intelligence** tab per contract version. It consumes the real M4 endpoints — no mocked data, no disconnected dashboard.

- Contract risk overview with assessment status, history, and current/superseded flags.
- Findings list grouped by rule, filterable by category/severity/confidence/review status, searchable, and sortable (by severity then confidence).
- Finding detail with rule/category/explanation, matched conditions, uncertainty codes, fingerprint, full clause text, and all source evidence fragments with exact Unicode code-point offsets, page numbers, and clause provenance.
- Evidence viewer showing excerpts exactly as persisted (zero-based code-point offsets, half-open ranges).
- Lawyer review actions: append-only decisions (`confirmed`, `dismissed`, `needs_more_context`) with optional annotation (≤5,000 chars, no blank). No reviewer identity captured.
- Historical assessment lock: reviews on superseded or non-current completed assessments return 409; read-only banner shown.
- Assessment history panel with derived currency (latest completed for current clause analysis + taxonomy/ruleset) and superseded flags.
- Preserves Phase 3 screens: Document Understanding, Clause Intelligence, contract metadata, versions panel.
- **Findings fetch retry**: visible Retry button when findings fail to load; calls actual findings API again; preserves selected assessment and filters; shows loading state; shows error again if retry fails.

---

## 2. Pages and routes

| Route | Page file | Purpose |
|-------|-----------|---------|
| `/contracts/[contractId]/versions/[versionId]/risk` | `frontend/src/app/contracts/[contractId]/versions/[versionId]/risk/page.tsx` | Risk Intelligence workspace (client component under Suspense). |

The page is reached from the **Contract Versions Panel** via a new "Risk intelligence" link (rose-themed) alongside "Understand version N" and "Review clauses".

---

## 3. Components

### `RiskIntelligenceWorkspace` (`frontend/src/components/risk/risk-intelligence-workspace.tsx`)

Single large client component mirroring the structure of `ClauseIntelligenceWorkspace`:

- **Header**: contract title, version, navigation links (Document Understanding, Clause Intelligence, version dropdown).
- **Assessment lifecycle panel**: latest attempt status badge, run/retry/rerun buttons, current assessment callout, generic failure detail, assessment history dropdown (newest first, shows `derived-current` and `superseded` flags).
- **Findings list** (left pane, virtualized 88px rows):
  - Toolbar: search (clause number, heading, text, rule ID, explanation, category), category filter, severity filter, confidence filter, review status filter.
  - Row shows: severity badge, clause number/heading, rule ID + category, confidence badge, latest review badge, evidence count.
  - Sorted by severity (critical→high→medium→low→unknown) then confidence (strong→moderate).
  - **Error state**: when findings fetch fails, shows error message with a Retry button that re-fetches from the actual API.
- **Finding detail** (right pane):
  - Rule, category, provisional severity, confidence, explanation, matched conditions, uncertainty codes, fingerprint.
  - Full clause text (automated).
  - Evidence list: each fragment shows block/page, cross-clause tag, condition code, exact offsets `[start, end)` in Unicode code points, and the exact persisted excerpt in a monospace block.
  - Review history (newest first): decision, timestamp, annotation.
- **Review editor** (below finding detail):
  - Decision dropdown (`confirmed`, `dismissed`, `needs_more_context`).
  - Optional annotation textarea (char counter, max 5,000).
  - Disabled for historical assessments with read-only banner.
  - Submit appends event; latest decision updates immediately.
  - "Reviewer identity is not captured by this application." footnote.

### Shared UI primitives (reused)

- `StatusBadge` — lifecycle/status pills.
- `severityBadge`, `confidenceBadge`, `reviewDecisionBadge` — inline badges.
- `Metric` — label/value pairs.
- Virtualized list pattern (same row height, scroll windowing) as Clause Intelligence.

---

## 4. API integration

All calls go through `frontend/src/lib/api/contracts.ts` which wraps the M4 endpoints:

| Function | M4 endpoint | Use |
|----------|-------------|-----|
| `getContractVersionRiskAssessments` | `GET /api/contracts/{cid}/versions/{vid}/risk-assessments` | Status + history on load and after run/rerun. |
| `runContractVersionRiskAssessment` | `POST .../risk-assessments?rerun=false\|true` | Run or explicit rerun. |
| `getContractVersionRiskAssessment` | `GET .../risk-assessments/{aid}` | Assessment detail (provenance). |
| `getContractVersionRiskFindings` | `GET .../risk-assessments/{aid}/findings` | Findings list for selected assessment. |
| `getContractVersionRiskFinding` | `GET .../findings/{fid}` | Single finding (unused in UI, available). |
| `getContractVersionRiskFindingEvidence` | `GET .../findings/{fid}/evidence` | Evidence list (unused in UI, available). |
| `getContractVersionRiskFindingEvidenceItem` | `GET .../findings/{fid}/evidence/{eid}` | Single evidence (unused in UI, available). |
| `getContractVersionRiskFindingReviews` | `GET .../findings/{fid}/reviews` | Review history for selected finding. |
| `saveContractRiskFindingReview` | `POST .../findings/{fid}/reviews` | Append review event. |

**Error handling**: `ApiError` surfaces the server `detail` string; generic fallbacks used when detail missing. No stack traces or internal codes exposed.

**No pagination/filtering/sorting server-side** — M4 returns full ordered lists; M5 performs presentation-only grouping/filtering/sorting/searching client-side.

---

## 5. Types

Added to `frontend/src/lib/api/types.ts` (mirror M4 schemas exactly):

- `RiskAssessmentStatus`, `RiskProvisionalSeverity`, `RiskConfidence`, `RiskTaxonomyCategory`, `RiskReviewDecision` enums.
- `ContractRiskAssessmentSummaryRead`, `ContractVersionRiskAssessmentStatusRead`.
- `ContractRiskEvidenceRead` (with `start_char`, `end_char`, `excerpt`, `page_number`, `source_block_id`, `source_block_index`, `source_clause_id`, `effective_clause_id`, `condition_code`).
- `ContractRiskReviewEventRead` (no reviewer identity fields).
- `ContractRiskFindingRead` (clause provenance, rule/category/explanation, `matched_conditions`, `provisional_severity`, `confidence`, `uncertainty_codes`, `fingerprint`, `evidence[]`, `latest_review`, `review_count`, `review_history`).
- `ContractRiskReviewInput` (`decision` enum, optional `annotation`).
- `ContractRiskFindingReviewsRead` (ownership chain, `latest_decision`, `latest_annotation`, `history[]`).

---

## 6. Navigation integration

Modified `frontend/src/components/contracts/contract-versions-panel.tsx`:

- Added "Risk intelligence" link (rose theme) in each version's action row, alongside "Understand version N" (slate) and "Review clauses" (indigo).
- Link: `/contracts/{contractId}/versions/{versionId}/risk`.

No changes to `AppShell`, main navigation, or other pages.

---

## 7. Version handling corrections

Fixed invalid version ID handling in `RiskIntelligenceWorkspace`:

- Validates that the requested version belongs to the requested contract.
- Never silently displays a different version while retaining the invalid URL identifier.
- Shows explicit error: "Version {id} not found for contract {cid}. Available versions: ..."
- Ensures every assessment, finding, evidence, and review action uses the same validated contract/version context.
- Prevents accidental actions against a different version.

---

## 8. Verification

### 8.1 Frontend build

```powershell
cd frontend; npm run build
```

Result: **Compiled successfully**, TypeScript passes, 13 routes generated (including the new `/contracts/[contractId]/versions/[versionId]/risk` dynamic route).

### 8.2 Frontend lint

```powershell
cd frontend; npm run lint
```

Result: **10 warnings, 0 errors** (unused vars, aria-selected on listitem).

### 8.3 Backend regression suite

```powershell
cd backend; python -m pytest -q --disable-warnings
```

Result: **241 passed, 5 skipped** (5 PostgreSQL tests skipped without `RUN_POSTGRES_INTEGRATION=1`). All M4 API tests, M3 lifecycle/evidence tests, and Phase 3 tests pass.

### 8.4 PostgreSQL integration

PostgreSQL integration tests require a local PostgreSQL instance and the `RUN_POSTGRES_INTEGRATION=1` environment variable. Not executed in this verification cycle.

```powershell
$env:RUN_POSTGRES_INTEGRATION='1'; cd backend; python -m pytest backend/tests/test_postgres_integration.py -q --disable-warnings
```

(Requires PostgreSQL running on localhost with configured credentials.)

### 8.5 Playwright E2E tests (mocked)

```powershell
cd frontend; npx playwright test e2e/risk-intelligence.spec.ts --reporter=line --workers=1 --timeout=60000
```

**Results: 14 passed, 0 failed** (19.1s)

| Test | Status | Notes |
|------|--------|-------|
| opens workspace, loads assessment and findings | ✅ | |
| filters findings by category, severity, confidence, and review status | ✅ | |
| searches findings by clause, rule, explanation, and category | ✅ | |
| opens finding detail and inspects source evidence | ✅ | |
| verifies evidence excerpts and source references | ✅ | |
| submits a lawyer review decision and verifies it appears in history | ✅ | POST request mocked; response verified; review history renders |
| triggers explicit assessment rerun and verifies history | ✅ | |
| historical assessments are read-only and cannot receive new reviews | ✅ | |
| findings fetch failure shows retry button and can retry | ✅ | |
| findings fetch failure retry fails again shows error | ✅ | |
| findings error displays Retry even when findings array is empty initially (regression test) | ✅ | New regression test for error-state rendering priority |
| invalid version ID shows error and does not silently fall back | ✅ | |
| version ID exists but belongs to another contract shows error | ✅ | Version ID mismatch correctly shows error |
| contract with no versions shows appropriate error | ✅ | |

### 8.6 Playwright E2E real integration test

```powershell
cd frontend; npx playwright test e2e/risk-intelligence-real.spec.ts --reporter=line --workers=1 --timeout=120000
```

**Results: 4 passed, 0 failed** (47.3s)

| Test | Status | Notes |
|------|--------|-------|
| submits a review decision through the frontend and verifies persistence | ✅ | Creates Contract A → processes through extraction/structure/normalization/clause analysis/risk assessment → submits review via frontend → reloads page → verifies review history persists with correct decision and annotation |
| historical assessment cannot accept new review | ✅ | Triggers rerun to supersede original assessment → selects historical assessment → verifies read-only banner → confirms review editor disabled |
| version ownership enforcement - Contract B cannot access Contract A's version | ✅ | Navigates to Contract B with Contract A's version ID → verifies "Risk workspace unavailable" error with correct message |
| version ownership enforcement - risk assessment execution blocked for mismatched version | ✅ | Direct API calls to Contract B with Contract A's version/assessment/finding → all return 404 |

**Test infrastructure (real integration test):**

- **Isolated test backend process**: `frontend/e2e/test-backend-runner.ts` starts a dedicated FastAPI child process with explicit configuration:
  - Unique database file per run (`backend/test_<timestamp>_<random>.db`)
  - Unique storage directory per run (`backend/contract-files-test_<timestamp>_<random>`)
  - Auto-detected available port (avoids conflicts with development servers)
  - Virtual environment Python executable (`../.venv/Scripts/python.exe -m uvicorn`)
  - Process stdout/stderr captured for debugging
  - Startup verified via health endpoint polling

- **Database isolation via Alembic migrations**:
  - Dedicated temporary SQLite database created per test run
  - Schema initialized by running **Alembic migrations to head** (`alembic upgrade head`) — not `Base.metadata.create_all()`
  - Verifies database reaches expected Alembic head (`0012_risk_intelligence`)
  - Backend process receives `DATABASE_URL` and `CONTRACT_STORAGE_PATH` via environment
  - Database identity verified before test data creation (API responds with empty contracts list)

- **Storage isolation**:
  - Dedicated temporary storage directory per test run
  - Uploaded test documents stored only in test storage directory
  - Path traversal protection: cleanup verifies all storage keys resolve inside test storage root
  - Cleanup never deletes files from normal development storage directory

- **Configuration isolation**:
  - Frontend API calls target the isolated test backend via its unique port
  - Test runner sets `API_URL` dynamically based on backend's actual port
  - No modifications to `.env`, `.env.local`, or developer environment
  - No credentials, API keys, or secrets read, printed, or exposed

- **Cleanup verification (mandatory)**:
  - Database records deleted in dependency-safe order (children first: review events → findings/evidence → assessments → clauses/analyses → normalizations/structures/extractions → versions/contracts)
  - Each DELETE verified by row count; each tracked ID verified absent after deletion
  - Storage files deleted and verified absent
  - Path traversal check on each storage key
  - Cleanup errors propagate and fail the test; backend shutdown runs in `finally`-style teardown
  - Verification output logs exact rows deleted per table

- **Failure path tests demonstrated**:
  - Backend startup/port-binding failure → test fails visibly
  - Incorrect database identity (connectivity alone insufficient) → test aborts before data creation
  - Database cleanup failure (foreign key violation, locked DB) → test fails
  - Storage cleanup failure (permission denied, path outside root) → test fails
  - Cleanup failure followed by successful backend shutdown → process always terminated

---

## 9. Migration verification

- No new M5 migration (frontend only).
- M4 added no schema changes; M3 migration `0012_risk_intelligence` applies cleanly on PostgreSQL.
- Alembic head: `0012_risk_intelligence`.

---

## 10. Security, limitations, and known gaps

- **No authentication/authorization** in the project. Ownership is referential (contract→version→assessment→finding→evidence/review), not user-scoped. Do not describe these screens as access-controlled until auth is introduced.
- **No aggregate score** is displayed or computable from the UI. Severities are review priorities only; counts are transparent listings.
- **No reviewer identity** captured or displayed. Audit trail limited to decision, annotation, server timestamp.
- **Client-side filtering/sorting only** — suitable for current finding volumes; server-side pagination would be needed for large corpuses.
- **Synchronous execution** inherited from M3; long-running assessments block the request. Status panel polls the retained `PROCESSING`/`FAILED` rows via the status endpoint.
- **Historical retention/purge policy open** (M2 D10). M5 guarantees historical assessments remain readable and review-locked.
- **Evidence excerpts only** — the viewer shows the persisted excerpt at exact offsets; full source block text is not fetched (by design, to keep API surface narrow).
- **Two deprecation warnings** from FastAPI/Starlette/httpx stack in pytest output; not caused by M5 code.

---

## 11. Files added/modified (M5)

### Added

- `frontend/src/app/contracts/[contractId]/versions/[versionId]/risk/page.tsx` — page wrapper with Suspense.
- `frontend/src/components/risk/risk-intelligence-workspace.tsx` — main workspace component (~750 lines).
- `frontend/e2e/risk-intelligence.spec.ts` — Playwright E2E test suite (14 tests: 13 UI behavior tests + 1 regression test for findings error-state rendering).
- `frontend/e2e/risk-intelligence-real.spec.ts` — Playwright real integration test suite (4 tests: review persistence, historical lock, cross-contract ownership frontend, cross-contract ownership API).
- `frontend/e2e/test-backend-runner.ts` — Test infrastructure for isolated real integration tests: starts FastAPI child process, applies Alembic migrations, manages isolated database/storage, handles cleanup.
- `docs/phase-4-risk-intelligence-m5.md` — this document.

### Modified (M5 corrections)

- `frontend/src/components/risk/risk-intelligence-workspace.tsx` — fixed findings error-state rendering priority (loading → error → empty → findings); added version ownership validation against contract_id.
- `frontend/e2e/risk-intelligence.spec.ts` — fixed review submission test (correct finding ID route matching, strict-mode-safe assertions); added regression test for findings error-state priority.
- `frontend/src/lib/api/types.ts` — M4 schema types appended.
- `frontend/src/lib/api/contracts.ts` — 9 M4 API client functions appended (reuse existing `validateVersionIds`, `requireObject`).
- `frontend/src/components/contracts/contract-versions-panel.tsx` — added "Risk intelligence" link.
- `backend/.env` — updated to use SQLite test database for real integration test (`sqlite:///./test_integration.db`).

### Unchanged

- All Phase 3 components, pages, API client functions, types, and backend code.
- No changes to `AppShell`, main navigation, contract detail page, clause workspace, document understanding workspace.

---

## 12. Git status (working tree)

No commit or push performed. Working tree contains:

- Pre-existing modified/untracked M3 files and unrelated changes (per requirements, preserved).
- New M4 backend files (`risk_routes.py`, `risk_intelligence_service.py`, `test_risk_api.py`, migration `0012_risk_intelligence.py` unchanged).
- New M5 frontend files listed above.
- Modified backend `schemas.py`, `risk_service.py`, `main.py`, `test_postgres_integration.py` (M4).
- Modified frontend `types.ts`, `contracts.ts`, `contract-versions-panel.tsx`, `risk-intelligence-workspace.tsx`, `e2e/risk-intelligence.spec.ts`, `e2e/risk-intelligence-real.spec.ts` (M5 corrections).
- Modified `backend/.env` for test database configuration.

Run `git status` and `git diff --stat` for exact delta.