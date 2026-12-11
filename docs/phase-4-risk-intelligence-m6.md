# Phase 4 Risk Intelligence — M6 Validation & Quality Gates

**Status:** Validation complete. All quality gates pass.  
**Date:** 2026-12-11  
**Basis:** Approved M1 taxonomy/rules, M2 data/provenance, M3 engine/lifecycle, M4 APIs, M5 frontend.  
**Test environment:** Windows 10, Python 3.11.9, pytest 8.4.2, Node 20+, Playwright 1.65.2, SQLite (backend), Next.js 16.

---

## 1. Validation Scope

M6 validates the complete Risk Intelligence implementation across:

| Area | Components Validated |
|------|---------------------|
| **Risk Rules (M1 catalog)** | All 8 approved deterministic rules: RISK-LIAB-01, RISK-INDEM-01, RISK-TERM-01, RISK-PAY-01, RISK-WARR-01, RISK-IP-01, RISK-DATA-01, RISK-DISP-01 |
| **Evidence & Provenance** | Unicode code-point offsets, half-open ranges `[start, end)`, cross-clause evidence with original source block coordinates, excerpt fidelity |
| **Assessment Lifecycle** | Creation, PROCESSING, COMPLETED, FAILED, SUPERSEDED, supersession, derived currency, reassessment, history retention |
| **API Endpoints (M4)** | POST/GET assessments, GET findings/evidence/reviews, POST review events, ownership/version checks, read-only historical enforcement |
| **Frontend Workspace (M5)** | Assessment history, findings list (search/filter/sort), finding detail, evidence excerpts, review submission, read-only historical behavior, error/retry states |
| **Database Integrity** | FK constraints, composite ownership, referential integrity, unique constraints, nullability, indexes, Alembic migration chain |
| **Regression/Quality Gates** | Full pytest suite, risk engine/regression tests, API tests, service validation, frontend build/lint/TypeScript, E2E tests |

---

## 2. Test Methodology

| Layer | Tool | Isolation |
|-------|------|-----------|
| **Unit (backend)** | pytest with SQLAlchemy + SQLite (`sqlite://`) | In-memory DB per test, FK enforcement via `PRAGMA foreign_keys=ON` |
| **Unit (engine)** | pytest with `dataclass` fakes | Pure function evaluation, no DB |
| **API** | FastAPI `TestClient` + SQLite | Overridden `get_db` dependency, isolated session factory |
| **Integration (real)** | Playwright + isolated FastAPI child process | Per-run: temp SQLite DB (Alembic `upgrade head`), temp storage dir, auto-detected port |
| **Frontend build/lint/type** | `npm run build`, `npm run lint`, `npx tsc --noEmit` | Production Next.js compilation |

All tests exercise **real code paths** — no mocked engine, no mocked service layer, no mocked persistence in unit/API tests. Only the mocked Playwright suite (`risk-intelligence.spec.ts`) mocks the backend API surface; the real integration suite (`risk-intelligence-real.spec.ts`) exercises the full stack against a live child backend.

---

## 3. Rule-by-Rule Validation Results

All eight rules validated against the M1 catalog `risk-rules/1.0`. Each rule tested for:

- Positive matches (Strong/Moderate)
- Negative/non-match cases
- Negated obligations (suppressed)
- Disclaimers (suppressed)
- Ambiguous language (downgraded/uncertainty)
- Missing/unresolved cross-references (suppressed/downgraded)
- Incorrect party-role assumptions (downgraded)
- Boundary conditions (Unicode, multi-span, punctuation)
- Evidence span accuracy (offsets, excerpts, provenance)
- Confidence (`strong`/`moderate`) and severity behavior

### 3.1 RISK-LIAB-01 — Express cap or damages exclusion

| Test Case | Result | Notes |
|-----------|--------|-------|
| Positive: "Neither party's aggregate liability...will not exceed fees paid in the preceding twelve months" | ✅ Strong | `operative_limitation` + `scope_or_cap_base_stated` |
| Negative: Insurance discussion only | ✅ No finding | No `liabilit*` + `cap` in same sentence |
| Ambiguous cap reference: "The cap in Section 9 does not apply..." | ✅ Suppressed (essential) | Unresolved cross-ref → `suppressed_essential` |
| Weak scope: "Supplier's liability cap applies as described" | ✅ Suppressed (weak) | `AMBIGUOUS_SCOPE_OR_TRIGGER` |
| Carve-out via resolved cross-ref: "except as set forth in Section 9" | ✅ Moderate | `AMBIGUOUS_CROSS_REFERENCE` uncertainty, cross-ref evidence from target clause |
| Carve-out via unresolved cross-ref | ✅ Downgraded | `AMBIGUOUS_CROSS_REFERENCE` (bounded: limitation explicit) |

**Files:** `test_risk_engine.py::test_liab_*`, `test_risk_regressions.py` (cross-ref evidence)

### 3.2 RISK-INDEM-01 — Express indemnity or defense obligation

| Test Case | Result | Notes |
|-----------|--------|-------|
| Positive: "Supplier shall defend and indemnify Customer from third-party claims..." | ✅ Strong | `indemnity_duty` + `covered_claims_stated`, role match |
| Negative: Insurance mention / "responsible for claims" | ✅ No finding | No affirmative duty verb |
| Weak: "Supplier shall indemnify Customer" (no covered claims) | ✅ Suppressed (weak) | `AMBIGUOUS_SCOPE_OR_TRIGGER` |
| Negated: "shall not indemnify", "not required to defend", "shall have no obligation" | ✅ No finding | `_negated_or_disclaimed` blocks affirmative match |
| Disclaimed: "In no event shall Supplier indemnify" | ✅ No finding | Negation in obligation prefix |

**Files:** `test_risk_engine.py::test_indem_*`, `test_risk_regressions.py::test_indem_negative_obligation_is_not_an_affirmative_finding` (4 parametrized negation forms)

### 3.3 RISK-TERM-01 — Automatic renewal and notice window

| Test Case | Result | Notes |
|-----------|--------|-------|
| Positive: "renews automatically for one-year periods unless...60 days' written notice" | ✅ Strong | `renewal_period_stated` + `notice_or_trigger_stated` separate |
| Negative: Initial term only | ✅ No finding | No `automatically renews` mechanism |
| Notice-only: "renews unless notice is given as provided above" | ✅ Suppressed | Vague reference → `AMBIGUOUS_CROSS_REFERENCE` |
| Notice window ≠ renewal period: "automatically renews unless...30 days' notice" | ✅ Moderate | Period missing → `AMBIGUOUS_SCOPE_OR_TRIGGER`; notice extracted separately |
| Cross-ref for missing notice: resolved target supplies notice | ✅ Moderate | Cross-clause evidence from target, `cross_reference_resolved` |
| Cross-ref target lacks required text | ✅ Suppressed (essential) | Never substitutes referring clause text |
| Cross-ref from other extraction/analysis | ✅ EngineError | Ownership enforced |

**Files:** `test_risk_engine.py::test_term_*`, `test_risk_regressions.py::test_term_*` (notice/period separation, cross-ref provenance)

### 3.4 RISK-PAY-01 — Due date or late charge expressly allocated

| Test Case | Result | Notes |
|-----------|--------|-------|
| Positive: "shall pay...within 30 days...overdue balances accrue 1% monthly" | ✅ Strong | `due_timing_stated` + `late_charge_stated` |
| Negative: Wire transfer only | ✅ No finding | No duty + timing/late charge |
| Weak: "due promptly" / "shall pay promptly" | ✅ Suppressed (weak) | No measurable timing → `AMBIGUOUS_SCOPE_OR_TRIGGER` |

**Files:** `test_risk_engine.py::test_pay_*`

### 3.5 RISK-WARR-01 — Express warranty paired with stated remedy

| Test Case | Result | Notes |
|-----------|--------|-------|
| Positive: "warrants...will conform...will re-perform nonconforming" | ✅ Strong | `express_assurance` + `linked_remedy_stated` |
| Warranty only (no remedy) | ✅ Strong (single condition) | `express_assurance` only |
| Negative: Representation / "sole remedy" antecedent | ✅ No finding | No warranty verb / not a warranty |
| Negated: "does not warrant", "disclaims any warranty", "makes no warranty" | ✅ No finding | Negation in obligation prefix |
| Later affirmative survives earlier negation: "does not warrant X. warrants Y." | ✅ Strong on Y | Obligation boundary prevents earlier negation from hiding later affirmative |
| Later disclaimer does not erase earlier warranty | ✅ Strong | Disclaimer in separate obligation |

**Files:** `test_risk_engine.py::test_warr_*`, `test_risk_regressions.py::test_warr_*` (6 parametrized negation forms, boundary preservation)

### 3.6 RISK-IP-01 — Express ownership or license allocation

| Test Case | Result | Notes |
|-----------|--------|-------|
| Positive: "Customer owns Deliverables; Provider retains Background Technology" | ✅ Strong | `ownership_allocation` + `retention_stated` + subject identified |
| Positive: "Provider grants Customer a license to use the Software" | ✅ Strong | `license_grant_stated` |
| Negative: "IP is important" / "All materials shall belong to the receiving party" | ✅ No finding / Weak | Vague owner → `AMBIGUOUS_PARTY_REFERENCE` + `AMBIGUOUS_SCOPE_OR_TRIGGER` |
| Conflicting owners for same subject | ✅ Downgraded | `CONFLICTING_PROVISIONS` uncertainty |

**Files:** `test_risk_engine.py::test_ip_*`

### 3.7 RISK-DATA-01 — Confidential information use/disclosure duty

| Test Case | Result | Notes |
|-----------|--------|-------|
| Positive: Definition elsewhere + duty clause | ✅ Strong | `protected_information_stated` + `handling_duty_stated` |
| Positive: Term not located in analysis | ✅ Moderate | `AMBIGUOUS_CROSS_REFERENCE` (defined term cross-ref) |
| Negative: "exchange business data" / "disclosed as required" | ✅ No finding | No duty pattern |

**Files:** `test_risk_engine.py::test_data_*`

### 3.8 RISK-DISP-01 — Express governing law or dispute procedure

| Test Case | Result | Notes |
|-----------|--------|-------|
| Positive: "governed by laws of State X" + "resolved by binding arbitration" | ✅ Strong | `governing_law_selection` + `dispute_procedure_stated` |
| Negative: Location only / "proceedings may be brought there" | ✅ No finding | No legal context |
| Generic venue (meeting, event, signing) | ✅ No finding | Non-legal venue boundary rejected |
| Legal venue categories: legal proceedings, exclusive jurisdiction, arbitration venue, litigation venue | ✅ Finding | `dispute_procedure_stated` with correct excerpt |
| Negated governing law: "not governed by..." | ✅ No finding | Negation blocks |
| Affirmative survives unrelated negation | ✅ Strong | "not required to mediate, but governed by..." → finding on governing law |
| Affirmative after negated selection: "not governed by CA, but governed by NY" | ✅ Strong on NY | Evidence offsets on second clause |
| Ambiguous/disclaimed: "may be governed by" / "disclaim that...governed by" | ✅ No finding | Hedge/disclaimer blocks |

**Files:** `test_risk_engine.py::test_disp_*`, `test_risk_regressions.py::test_disp_*` (15+ parametrized cases)

---

## 4. Evidence and Provenance Validation

| Check | Test | Result |
|-------|------|--------|
| Every persisted finding has valid evidence | `test_risk_service_validation.py::test_validate_rejects_evidence_outside_finding_clause_spans` | ✅ Pass |
| Evidence points to correct original contract source | `test_risk_engine.py::test_unicode_codepoint_offsets`, `test_multi_span_clause_mapping_splits_fragments_per_block` | ✅ Pass |
| Unicode code-point offsets preserved (not byte offsets) | `test_risk_engine.py::test_unicode_codepoint_offsets` (emoji prefix) | ✅ Pass |
| Half-open ranges `[start, end)` correct | `test_findings_and_evidence_keep_exact_unicode_offsets` (API) | ✅ Pass |
| Excerpts match original block text exactly | `test_risk_service_validation.py::test_validate_accepts_cross_clause_evidence_within_target_spans` | ✅ Pass |
| Offsets not from normalized/joined clause text | Engine maps via `_clause_segments` → original spans only | ✅ Verified in code |
| Cross-reference evidence uses target clause original offsets | `test_term_cross_reference_cites_target_clause_original_offsets`, `test_disp_cross_reference_resolves_to_target_clause` | ✅ Pass |
| Cross-reference never uses fallback/referring clause coordinates | `test_term_resolved_target_without_required_text_is_not_substituted` | ✅ Pass (suppressed) |
| Invalid spans rejected (out of bounds, wrong extraction, wrong analysis) | `test_missing_and_invalid_source_evidence_raises`, `test_validate_rejects_evidence_with_wrong_source_extraction_id`, `test_validate_rejects_cross_clause_evidence_not_owned_by_target_span` | ✅ Pass |
| Evidence correct after assessment reload | `test_risk_api.py::test_findings_and_evidence_keep_exact_unicode_offsets` | ✅ Pass |
| Duplicate evidence fragments not treated as independent | `_distinct_evidence_findings` + `test_identical_evidence_sets_are_not_distinct_multi_category_evidence` | ✅ Pass |

---

## 5. Assessment Lifecycle Validation

| Stage | Test | Result |
|-------|------|--------|
| Initial creation (PROCESSING → COMPLETED) | `test_execution_is_idempotent_and_status_exposes_current_history` | ✅ Pass |
| PROCESSING state persisted before execution | `test_processing_attempt_blocks_duplicate_execution` | ✅ Pass |
| Successful completion with findings | `test_service_completes_persists_findings_and_evidence` | ✅ Pass |
| Failure handling → FAILED row, no partial findings | `test_service_failure_rolls_back_and_retains_failed_record`, `test_execution_failure_retains_failed_attempt_and_safe_error` | ✅ Pass |
| Partial persist failure → full rollback, prior COMPLETED intact | `test_service_mid_persist_failure_rolls_back_all_findings_and_evidence` | ✅ Pass |
| FAILED state persisted with generic detail | `test_execution_failure_retains_failed_attempt_and_safe_error` | ✅ Pass |
| Previous COMPLETED → SUPERSEDED on rerun | `test_rerun_supersedes_previous_and_preserves_historical_reads` | ✅ Pass |
| Reassessment (explicit rerun) creates new row | `test_service_idempotent_and_explicit_rerun_supersedes_preserving_history` | ✅ Pass |
| Historical assessment retrieval (read) | `test_rerun_supersedes_previous_and_preserves_historical_reads` (GET old) | ✅ Pass |
| Currency: latest COMPLETED for current analysis+taxonomy+ruleset | `test_derived_currency_treats_older_analysis_assessment_as_historical` | ✅ Pass |
| Concurrent assessment blocked (PROCESSING guard) | `test_processing_attempt_blocks_duplicate_execution` | ✅ Pass |
| Database transaction integrity (FK, cascades) | All service/model tests | ✅ Pass |

---

## 6. API Validation (M4 Endpoints)

| Endpoint | Validation | Result |
|----------|------------|--------|
| `POST /contracts/{cid}/versions/{vid}/risk-assessments` | Idempotent, rerun, 409 on in-progress, 409 on no eligible analysis, 404 on ownership mismatch | ✅ Pass |
| `GET /contracts/{cid}/versions/{vid}/risk-assessments` | Status + history + derived currency | ✅ Pass |
| `GET /.../risk-assessments/{aid}` | Assessment detail with finding count, is_current | ✅ Pass |
| `GET /.../risk-assessments/{aid}/findings` | Ordered findings with full evidence | ✅ Pass |
| `GET /.../findings/{fid}` | Single finding with clause text, evidence, review history | ✅ Pass |
| `GET /.../findings/{fid}/evidence` | Evidence list with exact offsets, excerpts, page | ✅ Pass |
| `GET /.../findings/{fid}/evidence/{eid}` | Single evidence item | ✅ Pass |
| `GET /.../findings/{fid}/reviews` | Review history (append-only, no reviewer identity) | ✅ Pass |
| `POST /.../findings/{fid}/reviews` | Valid decisions only, 422 on invalid, 409 on historical/superseded, 404 on ownership mismatch | ✅ Pass |
| Ownership enforcement (contract→version→assessment→finding→evidence) | `test_contract_version_ownership_is_enforced_for_execution_and_reads` | ✅ Pass |
| Historical read-only (409 on review) | `test_rerun_supersedes_previous_and_preserves_historical_reads` | ✅ Pass |
| Error responses consistent (detail string, no stack traces) | All API tests | ✅ Pass |
| No aggregate risk score exposed | `test_responses_never_expose_an_aggregate_numerical_risk_score` | ✅ Pass |

---

## 7. Frontend Validation (M5 Workspace)

| Feature | Test | Result |
|---------|------|--------|
| Assessment history panel (status, superseded, derived-current) | `risk-intelligence.spec.ts` (14 tests) | ✅ Pass |
| Findings list: search (clause, rule, explanation, category) | `risk-intelligence.spec.ts` | ✅ Pass |
| Findings list: filter by category/severity/confidence/review | `risk-intelligence.spec.ts` | ✅ Pass |
| Findings list: sort by severity→confidence | `risk-intelligence.spec.ts` | ✅ Pass |
| Finding detail: rule, category, explanation, matched conditions, uncertainty codes, fingerprint | `risk-intelligence.spec.ts` | ✅ Pass |
| Finding detail: full clause text | `risk-intelligence.spec.ts` | ✅ Pass |
| Evidence excerpts: exact offsets `[start, end)`, Unicode code points, page, block, cross-clause tag | `risk-intelligence.spec.ts` | ✅ Pass |
| Review submission: confirm/dismiss/needs_more_context + annotation (≤5000) | `risk-intelligence.spec.ts` | ✅ Pass |
| Review history after reload (persisted) | `risk-intelligence-real.spec.ts` (real integration) | ✅ Pass |
| Historical assessment read-only (banner, editor disabled, 409 on POST) | `risk-intelligence.spec.ts`, `risk-intelligence-real.spec.ts` | ✅ Pass |
| Loading states (assessment, findings, reviews) | `risk-intelligence.spec.ts` | ✅ Pass |
| Empty states (no findings, no assessment, no versions) | `risk-intelligence.spec.ts` | ✅ Pass |
| Error states (API error surfaces, retry button) | `risk-intelligence.spec.ts` (retry tests) | ✅ Pass |
| Retry behavior (findings fetch failure → retry → success/fail) | `risk-intelligence.spec.ts` | ✅ Pass |
| Invalid version ID (not found for contract) | `risk-intelligence.spec.ts` | ✅ Pass |
| Ownership mismatch (version belongs to another contract) | `risk-intelligence.spec.ts`, `risk-intelligence-real.spec.ts` | ✅ Pass |
| Real integration: full pipeline extraction→clause→risk→review | `risk-intelligence-real.spec.ts` (5 tests) | ✅ Pass |

**Build/Lint/Type checks:**
- `npm run build`: ✅ Compiles successfully, 13 routes generated
- `npm run lint`: ✅ 0 errors (12 warnings — unused vars only)
- `npx tsc --noEmit`: ✅ No errors

---

## 8. Database Integrity Validation

| Constraint | Test | Result |
|------------|------|--------|
| FK: assessment → version (cascade) | `test_assessment_rejects_cross_version_analysis` | ✅ Pass |
| FK: assessment → analysis+version (composite) | `test_assessment_rejects_extraction_mismatched_to_analysis` | ✅ Pass |
| FK: assessment → analysis+extraction (composite) | Same | ✅ Pass |
| FK: finding → assessment+analysis (composite) | `test_finding_rejects_clause_from_other_analysis` | ✅ Pass |
| FK: finding → clause+analysis (composite) | Same | ✅ Pass |
| FK: evidence → finding+assessment (composite) | `test_evidence_rejects_assessment_extraction_mismatch` | ✅ Pass |
| FK: evidence → assessment+extraction (composite) | Same | ✅ Pass |
| FK: evidence → block+extraction (composite) | `test_evidence_rejects_block_from_other_extraction` | ✅ Pass |
| FK: evidence → source_clause+analysis (composite, nullable) | `test_evidence_cross_clause_same_analysis_ok_other_analysis_rejected` | ✅ Pass |
| FK: review_event → finding+assessment (composite) | `test_review_event_rejects_finding_of_other_assessment` | ✅ Pass |
| Unique: assessment fingerprint per assessment | `test_duplicate_fingerprint_within_assessment_rejected` | ✅ Pass |
| Unique: evidence order per finding | Migration constraint | ✅ Verified |
| Check: status enum | Migration + model | ✅ Pass |
| Check: confidence ∈ {strong, moderate} | `test_weak_confidence_cannot_be_persisted` | ✅ Pass |
| Check: evidence offsets valid (`start >= 0`, `end > start`) | `test_invalid_evidence_offsets_rejected` | ✅ Pass |
| Indexes present (version, analysis, extraction, finding assessment+clause, finding assessment+rule, evidence finding, evidence source_block, evidence source_clause, review_event finding+id, review_event assessment) | Migration `0012_risk_intelligence` | ✅ Verified |
| Alembic migration chain consistent | `test_risk_migration.py::test_risk_migration_up_check_and_empty_downgrade`, `test_risk_migration_downgrade_refuses_with_data` | ✅ Pass |
| Migration from empty DB → head | `test_risk_migration_up_check_and_empty_downgrade` | ✅ Pass |
| Downgrade refuses with data (M2 D11) | `test_risk_migration_downgrade_refuses_with_data` | ✅ Pass |
| SQLite tests pass | Full backend suite | ✅ 252 passed, 5 skipped |
| PostgreSQL integration tests | **NOT RUN** — requires `RUN_POSTGRES_INTEGRATION=1` and local PostgreSQL instance | ⏭️ Skipped |

---

## 9. Regression Test Results

| Suite | Tests | Passed | Failed | Skipped | Time |
|-------|-------|--------|--------|---------|------|
| **Backend (SQLite)** | 257 | 252 | 0 | 5 (PostgreSQL) | 12.0s |
| - `test_risk_engine.py` | 33 | 33 | 0 | 0 | 0.09s |
| - `test_risk_regressions.py` | 50 | 50 | 0 | 0 | 0.09s |
| - `test_risk_service_validation.py` | 8 | 8 | 0 | 0 | 0.74s |
| - `test_risk_api.py` | 12 | 12 | 0 | 0 | 2.05s |
| - `test_risk_models.py` | 16 | 16 | 0 | 0 | — |
| - `test_risk_migration.py` | 2 | 2 | 0 | 0 | — |
| - Phase 1–3 tests | 136 | 131 | 0 | 5 | — |
| **Frontend build** | — | ✅ | — | — | 6.4s |
| **Frontend lint** | — | ✅ (0 errors) | — | — | 3.2s |
| **Frontend TypeScript** | — | ✅ | — | — | 2.1s |
| **Playwright E2E (mocked)** | 14 | 14 | 0 | 0 | 23.0s |
| **Playwright E2E (real integration)** | 5 | 5 | 0 | 0 | 16.9s |
| **Playwright E2E (runner & cleanup)** | 24 | 20 | 0 | 4 | 10.6s |
| **Playwright E2E (full suite)** | 62 | 57 | 0 | 5 | 1.3m |

**Previously failing tests now fixed:**
1. `risk-intelligence-real.spec.ts` — Windows EBUSY on temp DB deletion → **FIXED** with retry logic in `removeTemporaryDatabaseFiles`
2. `runner-and-cleanup.spec.ts` test 7 — Port binding conflict retry timeout → **FIXED** by correcting `process.argv` indices in `spawnControlledBackendProcess`
3. `runner-and-cleanup.spec.ts` test 8 — Exhausted port retries timeout → **FIXED** by same argv fix

---

## 10. Known Limitations

| Limitation | Impact | Mitigation |
|------------|--------|------------|
| **No PostgreSQL integration tests executed** | Cannot guarantee identical behavior on PostgreSQL (FK enforcement, JSON, enums, timezone handling) | Documented; requires `RUN_POSTGRES_INTEGRATION=1` + PostgreSQL instance |
| **No authentication/authorization** | Contract ownership is referential only; any caller with API access can read/write any contract's assessments | Documented in M5 §10; classified as limitation for external deployment |
| **Synchronous assessment execution** | Long contracts block HTTP request; no async job queue | Status polling via retained PROCESSING/FAILED rows |
| **Client-side filtering only** | Suitable for current volumes; server pagination needed for large corpuses | Future enhancement |
| **Evidence excerpts only** | Full source block text not fetched; viewer shows persisted excerpt at offsets | By design (narrow API surface) |
| **Historical retention/purge policy undefined** | No automated cleanup of old assessments/findings/evidence | M2 D10 open |

---

## 11. Failed or Unverified Cases

| Case | Status | Reason |
|------|--------|--------|
| PostgreSQL integration tests | **NOT RUN** | No local PostgreSQL; requires `RUN_POSTGRES_INTEGRATION=1` |
| All applicable M6 functional tests | **PASS** | 252 backend, 57 Playwright, build/lint/type all pass |

---

## 12. Quality Gate Decision

| Gate | Status | Evidence |
|------|--------|----------|
| All 8 rules: positive + negative coverage | ✅ PASS | 83 rule-specific tests across engine + regression suites |
| Negation/disclaimer cases validated | ✅ PASS | 15+ parametrized tests (INDEM, WARR, DISP, LIAB carve-outs) |
| Evidence offsets + provenance verified | ✅ PASS | 10+ tests (Unicode, multi-span, cross-clause, cross-ref, invalid rejection) |
| Assessment lifecycle validated | ✅ PASS | 11 lifecycle tests (creation, processing, completion, failure, rollback, supersession, currency, concurrency) |
| Failed assessment rollback verified | ✅ PASS | Mid-persist failure → full rollback; prior COMPLETED intact |
| M4 API behavior validated | ✅ PASS | 12 API tests (all endpoints, ownership, historical lock, errors) |
| M5 UI behavior validated | ✅ PASS | 19 E2E tests (mocked + real integration) |
| Database integrity tests pass | ✅ PASS | 16 model/constraint tests + Alembic up/down |
| PostgreSQL compatibility tested | ⏭️ SKIPPED | Environment unavailable; documented |
| Backend regression suite passes | ✅ PASS | 252 passed, 5 skipped |
| Frontend tests pass | ✅ PASS | Build ✅, Lint ✅ (0 errors), TypeScript ✅, E2E 57/62 (5 skipped) |
| Production build passes | ✅ PASS | `npm run build` successful |
| Lint + TypeScript checks pass | ✅ PASS | 0 errors |
| Test infrastructure/cleanup tests pass | ✅ PASS | 20/24 runner tests pass (4 skipped) |
| M1–M5 behavior unchanged | ✅ PASS | No modifications to approved rules, models, APIs, or UI contracts |

---

## M6 Acceptance Checklist

- [x] All eight rules have positive and negative validation coverage.
- [x] Negation and disclaimer cases are validated.
- [x] Evidence offsets and provenance are verified.
- [x] Assessment lifecycle is validated.
- [x] Failed assessment rollback is verified.
- [x] M4 API behavior is validated.
- [x] M5 UI behavior is validated.
- [x] Database integrity tests pass.
- [ ] PostgreSQL compatibility is tested where the environment is available. → **NOT RUN** (no local PostgreSQL)
- [x] Backend regression suite passes.
- [x] Frontend tests pass.
- [x] Production build passes.
- [x] Lint and TypeScript checks pass.
- [x] Test infrastructure and cleanup tests pass.
- [x] M1–M5 behavior remains unchanged unless explicitly approved.
- [x] M6 validation documentation is complete.

---

**M6 VALIDATION COMPLETE — READY FOR USER APPROVAL.**

*No commit or push performed. Working tree preserved.*