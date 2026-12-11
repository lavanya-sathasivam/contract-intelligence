# Phase 4 Risk Intelligence — M4 Risk Assessment, Evidence, and Review APIs

**Status:** Implemented and verified on 2026-12-10. No commit or push was performed.
**Basis:** Approved M1 taxonomy/rules (`risk-taxonomy/1.0`, `risk-rules/1.0`) and approved M2 data/provenance design. The M3 risk engine and persistence lifecycle are reused unchanged; M4 adds the HTTP/read/review surface only.
**Database head:** `0012_risk_intelligence` (M3 migration; M4 introduces no schema migration).

> Provisional severity is a **review priority** attached to a deterministic rule finding. Confidence describes the **deterministic match strength** (`strong`/`moderate`). There is **no aggregate numerical contract risk score**, weighted rank, or implied legal-impact rating anywhere in these APIs.

---

## 1. Scope

M4 exposes the approved M3 risk assessments to the application:

- execute an assessment for a version's current eligible clause analysis;
- return the existing completed assessment on an implicit repeat (idempotency);
- support an explicit rerun that supersedes the previous completed assessment only after success;
- prevent duplicate in-flight executions;
- expose assessment status/history, detail, findings, source evidence, and append-only lawyer review events;
- validate the full contract → version → assessment → finding → evidence/review ownership chain;
- return safe, consistent errors without leaking persistence or engine internals.

M4 does **not** add risk rules, taxonomy/ruleset changes, LLM use, authentication/authorization, database columns/tables, or changes to Phase 3 clause behavior.

---

## 2. Endpoint inventory

All routes are under FastAPI's `/api` prefix. IDs are positive integers.

| Method | Path | Purpose | Success |
|---|---|---|---|
| `POST` | `/contracts/{contract_id}/versions/{version_id}/risk-assessments?rerun=false` | Run, or return the current completed assessment. `rerun=true` explicitly creates a new assessment and supersedes the old one after success. | `200` status read |
| `GET` | `/contracts/{contract_id}/versions/{version_id}/risk-assessments` | Current status plus full assessment history for the version. | `200` status read |
| `GET` | `/contracts/{contract_id}/versions/{version_id}/risk-assessments/{assessment_id}` | Assessment provenance/detail and current/historical flag. | `200` assessment read |
| `GET` | `.../risk-assessments/{assessment_id}/findings` | All findings for the assessment, ordered by finding ID, each with evidence and review history. | `200` finding list |
| `GET` | `.../findings/{finding_id}` | One finding with evidence and review history. | `200` finding read |
| `GET` | `.../findings/{finding_id}/evidence` | All evidence fragments for the finding in persisted evidence order. | `200` evidence list |
| `GET` | `.../findings/{finding_id}/evidence/{evidence_id}` | One evidence fragment after full ownership validation. | `200` evidence read |
| `GET` | `.../findings/{finding_id}/reviews` | Append-only review history; latest event is the current decision. | `200` review read |
| `POST` | `.../findings/{finding_id}/reviews` | Append `confirmed`, `dismissed`, or `needs_more_context` with an optional annotation. Only the current completed assessment is writable. | `201` review read |

There are no `PUT`, `PATCH`, or `DELETE` review endpoints. Review history is only appended.

### 2.1 Execution semantics

`POST .../risk-assessments` delegates to the approved `create_risk_assessment` service, so M3 guarantees are preserved:

- the version row is locked with `SELECT ... FOR UPDATE`;
- only the latest completed, current-extraction, current-ruleset, non-stale clause analysis is eligible;
- a `PROCESSING` row is committed before execution;
- findings and evidence commit atomically with successful completion;
- the previous completed assessment is marked `SUPERSEDED` only after the new assessment succeeds;
- on failure, partial findings/evidence roll back and a retained `FAILED` row carries only `GENERIC_FAILURE_DETAIL`.

M4 behavior:

| Situation | Response |
|---|---|
| No completed extraction, no current completed clause analysis, or no current extraction | `409` with the service's eligibility message; no risk row is created |
| A `PROCESSING` row already exists for the current input tuple | `409` `"Risk assessment is in progress."`; no duplicate row |
| Current completed assessment exists and `rerun=false` | `200`, same assessment ID; no new row |
| Explicit rerun succeeds | `200`, new completed assessment; previous becomes `superseded` |
| Explicit rerun fails | `422` with generic failure detail; previous completed assessment remains current; failed attempt remains visible in history |
| Contract/version mismatch | `404` `"Contract version not found for this contract."` |

The read-only currency helper `current_eligible_analysis` was added to `risk_service.py`. It mirrors the M3 eligibility query without creating or mutating any row; the M3 lifecycle itself is unchanged.

### 2.2 Currency and history

"Current" is derived, not stored:

1. assessment status must be `completed`;
2. its clause analysis must be the current eligible analysis used by M3;
3. its `clause_analysis_id` must match that analysis;
4. its taxonomy/ruleset versions must match the running constants;
5. it must be the latest completed assessment for the same input tuple (ID ordering).

History contains every assessment row for the version, newest first. A row that is not current is `is_current: false` even when its persisted status is still `completed` (for example, after a newer clause analysis exists but no new risk run has been made). A row superseded by a successful rerun has persisted status `superseded`.

`assessment_history` exposes `finding_count`, which is a transparent count for listing. It is not a score or weight.

### 2.3 Evidence guarantees

Evidence is read from persisted M3 rows only. M4 does not recompute or trim excerpts:

- `start_char`/`end_char` are zero-based Unicode **code-point** offsets into the original `ContractExtractionBlock.text`;
- the range is half-open `[start_char, end_char)`;
- `excerpt` is the exact persisted slice; the API does not re-slice or normalize it;
- `page_number` is inherited from the source block (nullable for DOCX blocks);
- `source_block_id`, `source_block_index`, `source_extraction_id`, and clause provenance are returned alongside the fragment;
- for evidence in the finding's own clause, persisted `source_clause_id` is `null`; `effective_clause_id` resolves to the finding's clause;
- for cross-clause evidence, `source_clause_id` is the cited clause and `effective_clause_id` equals it.

A Unicode regression test uses an emoji prefix and verifies `excerpt == block_text[start_char:end_char]` with code-point lengths, including PostgreSQL text storage.

### 2.4 Review semantics

- Decisions are exactly `confirmed`, `dismissed`, and `needs_more_context`; anything else is `422`.
- `annotation` is optional; if supplied it must not be whitespace-only and is capped at 5,000 characters. Annotations are returned exactly as supplied.
- There is no reviewer identity field, and `extra="forbid"` rejects attempts to inject fields such as `reviewer` or `reviewed_by` (`422`).
- The latest decision is the highest-ID event; earlier events are never updated or deleted.
- New events are accepted only for findings of the current completed assessment. A superseded assessment, or a completed assessment that is no longer current, returns `409` `"Historical risk assessments are read-only."`
- Non-completed assessments return `409` `"Only a completed risk assessment can be reviewed."`
- Review appends lock the version row with `SELECT ... FOR UPDATE`, serializing them against concurrent reruns.
- Persistence failures return `422` `"The risk review could not be saved safely."`

Reads of historical findings, evidence, and review history remain available.

---

## 3. Schemas

All request/response bodies are Pydantic models in `backend/app/schemas.py`.

| Schema | Used by | Key fields |
|---|---|---|
| `ContractVersionRiskAssessmentStatusRead` | `GET`/`POST` status | `contract_id`, `version_id`, `source_extraction_id`, `current_analysis_id`, `current_assessment_id`, `is_current`, latest-attempt fields, `assessment_history` |
| `ContractRiskAssessmentSummaryRead` | History items | provenance, status, timestamps, generic `failure_detail`, `finding_count`, `is_current` |
| `ContractRiskAssessmentRead` | Assessment detail | same provenance fields as the summary |
| `ContractRiskFindingRead` | Finding list/detail | clause provenance/text, rule/category/explanation, `matched_conditions`, `provisional_severity`, `confidence`, `uncertainty_codes`, fingerprint, `evidence`, `latest_review`, `review_count`, `review_history` |
| `ContractRiskEvidenceRead` | Evidence list/item and embedded evidence | exact offsets/excerpt, source block/page, explicit/effective clause provenance, condition code |
| `ContractRiskReviewInput` | Review `POST` | `decision` (enum), optional `annotation`; unknown fields forbidden |
| `ContractRiskReviewEventRead` | Review history | `id`, `finding_id`, `assessment_id`, `decision`, `annotation`, `created_at` (no identity) |
| `ContractRiskFindingReviewsRead` | Review `GET`/`POST` | ownership IDs, latest decision/annotation, full `history` |

No `score`, `risk_score`, `aggregate_score`, or rank field exists. A regression test walks all nested response keys to enforce this.

---

## 4. Ownership and error model

The service validates each level before returning data or accepting a review:

| Level | Validation | Failure |
|---|---|---|
| Contract/version | `ContractVersion.id = version_id AND ContractVersion.contract_id = contract_id` | `404` |
| Assessment | assessment belongs to that version | `404` `"Risk assessment not found for this version."` |
| Finding | finding belongs to that assessment | `404` `"Risk finding not found for this assessment."` |
| Evidence | evidence belongs to that finding **and** assessment, and is fetched through the validated version | `404` `"Risk evidence not found for this finding."` |
| Review | finding/assessment chain is validated and must be current completed | `404` for missing ownership; `409` for historical/incomplete |
| Review input | enum and strict field validation | `422` |

Safe error behavior:

- execution failures return only the generic persisted detail, never exception text or stack traces;
- review persistence failures return a generic message;
- not-found messages do not reveal whether a record exists in another contract/version;
- all errors use FastAPI's established `{"detail": "..."}` shape.

---

## 5. Files

### Added

- `backend/app/risk_routes.py` — nine M4 endpoints; HTTP validation and schema serialization only.
- `backend/app/risk_intelligence_service.py` — currency derivation, ownership chaining, findings/evidence/reviews reads, append-only review creation with locking.
- `backend/tests/test_risk_api.py` — 12 SQLite API tests.
- `docs/phase-4-risk-intelligence-m4.md` — this document.

### Modified

- `backend/app/schemas.py` — M4 request/response models (no database schema change).
- `backend/app/risk_service.py` — read-only `current_eligible_analysis` helper; M3 execution/supersession/failure behavior unchanged.
- `backend/app/main.py` — includes the M4 router.
- `backend/tests/test_postgres_integration.py` — one PostgreSQL M4 API workflow test appended; existing M3 tests and user changes preserved.

### Unchanged

- `backend/app/models/risk.py`, `backend/app/risk_engine.py`, and Alembic migration `0012_risk_intelligence.py` — no M4 schema/model/rule changes.
- All Phase 3 routes, schemas, models, and behavior.

---

## 6. Verification

### 6.1 SQLite suite

Command:

```powershell
.venv\Scripts\python.exe -m pytest -q --disable-warnings
```

Result: **241 passed, 5 skipped, 2 warnings** (5 PostgreSQL tests skipped because `RUN_POSTGRES_INTEGRATION` was not set in that run). The 12 M4 API tests all passed; the M3 lifecycle/evidence regressions and all Phase 3 tests also passed.

Targeted M4 result: **12 passed**.

M4 test coverage:

1. execution creation, status shape, and implicit-repeat idempotency;
2. rejection without a current completed clause analysis;
3. cross-contract/version ownership on execution and reads;
4. explicit rerun supersession and historical readability;
5. derived currency when a newer clause analysis exists (older completed assessment becomes historical);
6. `PROCESSING` duplicate prevention;
7. findings plus exact Unicode offsets/excerpts/page/clause provenance, list/detail/single-evidence retrieval;
8. evidence belonging to a different finding is rejected;
9. append-only review creation, latest-decision derivation, optional annotation, invalid decisions, injected reviewer identity rejection, blank annotation rejection;
10. historical review rejection while historical reads remain available;
11. retained `FAILED` attempt, generic error, empty failed findings, and successful recovery;
12. missing resources and absence of any aggregate score field.

Migration test result (`test_risk_migration.py`): **2 passed** (upgrade/downgrade verification on SQLite).

### 6.2 PostgreSQL suite

The configured local PostgreSQL schema was behind at revision `0005_text_normalization_quality`. Alembic was run to head; it applied `0006` through `0012_risk_intelligence` transactionally. No `.env` content was printed or edited; the application's `Settings` loader supplied the URL to Alembic.

Command:

```powershell
$env:RUN_POSTGRES_INTEGRATION='1'
.venv\Scripts\python.exe -m pytest backend\tests\test_postgres_integration.py -q --disable-warnings
```

Result: **5 passed, 2 warnings** (6.65 s). This includes the existing Phase 3 workflows, M3 risk lifecycle/evidence test, and the new M4 API workflow covering execution, findings, Unicode evidence on PostgreSQL, review append, rerun supersession, and historical review rejection.

### 6.3 Migration verification

- No new M4 migration was required; M4 adds no database schema.
- The approved M3 migration `0012_risk_intelligence` applies cleanly after `0011_clause_lawyer_review` on PostgreSQL.
- Existing SQLite migration upgrade/downgrade tests pass.
- Alembic head after verification: `0012_risk_intelligence`.

---

## 7. Security, limitations, and known gaps

- **No authentication or per-user authorization exists in the project.** Ownership is referential (contract/version/assessment/finding/evidence), not user ownership. Do not describe these APIs as access-controlled until auth is introduced.
- **No aggregate score is intentionally provided.** Clients must not synthesize a weighted contract rating from severities or counts. Transparent counts/grouping for listing are allowed by M2 D8.
- **No reviewer identity is stored or invented.** Auditability is limited to decision, annotation, and server timestamp.
- **No pagination/filtering/sorting server-side.** Findings and history are returned in full, ordered lists. M5 performs presentation-only grouping/filtering/sorting/searching client-side.
- **Execution is synchronous** in the request thread, inherited from M3; large documents may produce long requests. Polling the status endpoint exposes the retained `PROCESSING`/`FAILED` attempts.
- **Historical retention/purge policy remains open** (M2 D10). M4 only guarantees that historical records remain readable and review-locked.
- **Reads of findings/history do not require a current clause analysis.** This is intentional so superseded/historical assessments remain inspectable.
- **Evidence retrieval intentionally returns only the persisted excerpt**, not the entire source block, to avoid widening the API surface. The offsets allow a later M5 viewer to locate the excerpt in the document.
- **Two deprecation warnings** from the installed FastAPI/Starlette/httpx stack are reported by pytest; they are not caused by M4 code.
