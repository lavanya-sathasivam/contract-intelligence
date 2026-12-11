# Phase 4 Risk Intelligence — M2 Risk Data and Provenance Design

**Status:** Approved design, incorporating the final architecture corrections (decisions D1–D9, D11, D12 approved; D10 retention/purge policy remains open, §9/§12). Design only — no models, migrations, APIs, or runtime detection are implemented by M2.
**Basis:** Approved M1 specification (`docs/phase-4-risk-intelligence-m1.md`): taxonomy `risk-taxonomy/1.0`, rule catalog `risk-rules/1.0`, eight categories, eight deterministic rules (`RISK-LIAB-01`, `RISK-INDEM-01`, `RISK-TERM-01`, `RISK-PAY-01`, `RISK-WARR-01`, `RISK-IP-01`, `RISK-DATA-01`, `RISK-DISP-01`, each rule version `1.0`).
**Verified head migration:** `0011_clause_lawyer_review` (next migration would be `0012_*`; see §10).

> Provisional severity in this design is a **review priority attached to a rule finding**, never a legal-impact rating. There is **no aggregate numerical contract risk score** anywhere in this design.

---

## 1. Existing architecture findings (verified)

Branch `main` at `de6c376` ("complete clause intelligence and lawyer review"); working tree clean apart from untracked `docs/` (the M1 document). All Phase 3 models live in one file, `backend/app/models/contract.py` (1,023 lines), plus `backend/app/models/client.py` (`Client`) and `backend/app/models/taxonomy.py` (`Category`, `Tag`, `contract_tags`). `Base` is a bare SQLAlchemy `DeclarativeBase` (`backend/app/db/base.py`); `backend/app/models/__init__.py` re-exports every model/enum, and Alembic's `env.py` imports `app.models` so `Base.metadata` picks up new tables automatically if they are exported there. Database is PostgreSQL 16 in production (`compose.yaml`); tests run on SQLite with `PRAGMA foreign_keys=ON` (`backend/tests/test_models.py`), and there is a separate PostgreSQL integration test (`backend/tests/test_postgres_integration.py`). Every schema feature proposed below must therefore work on **both** dialects (the pattern already used by migrations 0006–0011).

### 1.1 Verified entities and relationships

| Entity (Python / table) | Key fields relevant to M2 | Relationships M2 must integrate with |
|---|---|---|
| `Contract` / `contracts` | `id`, `status` (`ContractStatus`) | `versions` (1:N, ordered by `version_number`). No delete endpoint exists. |
| `ContractVersion` / `contract_versions` | `id`, `contract_id` FK (`RESTRICT`), `version_number` unique per contract, `sha256`, `processing_status` (`DocumentProcessingStatus`), `current_extraction_id` FK (`SET NULL`) + deferrable composite owner FK to `(contract_version_extractions.id, contract_version_id)` | `extractions`, `structures`, `normalization`, `quality_assessment`, `clause_analyses` — all `cascade="all, delete-orphan"`. Note: there is **no** `current_clause_analysis_id` pointer; clause-analysis currency is *derived* (see §1.3). |
| `ContractVersionExtraction` / `contract_version_extractions` | `id`, `contract_version_id` FK (`CASCADE`), `extracted_at` (null until done), `error`; unique index `uq_extraction_id_version` on `(id, contract_version_id)` | `blocks` (1:N ordered by `block_index`); `structure`, `normalization`, `quality_assessment` (1:1 backrefs); `clause_analyses` (1:N). Multiple historical extractions per version are retained (migration 0008); a new completed extraction sets `current_extraction_id` and supersedes older clause analyses. |
| `ContractExtractionBlock` / `contract_extraction_blocks` | `id`, `extraction_id` FK (`CASCADE`), `block_index` unique per extraction, `block_type`, `page_number` (**nullable — DOCX blocks have none**), `text` = **original** extracted text; unique index `uq_extraction_block_id_extraction` on `(id, extraction_id)` | `clause_source_spans` (1:N). This is the only text risk evidence may cite. |
| `ContractVersionClauseAnalysis` / `contract_version_clause_analyses` | `id`, `contract_version_id` FK (`CASCADE`), `source_extraction_id` (plain int, composite FK), `source_structure_id`/`source_normalization_id` (nullable, composite FKs), `ruleset_version` `String(32)` (segmentation, currently `"1.1"`, `CLAUSE_SEGMENTATION_RULESET_VERSION`), `classification_ruleset_version` `String(32)` nullable (currently `"1.0"`, `CLAUSE_INTELLIGENCE_RULESET_VERSION`), `status` (`ClauseAnalysisStatus`: `pending/processing/completed/failed/superseded`), `started_at` (non-null), `completed_at` (nullable), `failure_detail` `String(500)` nullable, `classified_at` nullable; unique indexes `uq_clause_analysis_id_version` `(id, contract_version_id)` and `uq_clause_analysis_id_extraction` `(id, source_extraction_id)` | `version`, `source_extraction`, `clauses` (1:N, `cascade delete-orphan`, ordered by `source_order`). **A risk assessment binds to one exact row of this table.** |
| `ContractClause` / `contract_clauses` | `id`, `analysis_id` FK (`CASCADE`), `parent_clause_id` (composite same-analysis FK), `source_order` unique per analysis, `hierarchy_level`, `clause_number`, `heading`, `text` (spans joined with `"\n"`), `category` `String(100)` nullable (**single** value from `ClauseCategory`; ambiguous combined headings become `Unclassified`), `classification_rule`/`classification_evidence`, `boundary_rule`/`boundary_evidence`/`boundary_uncertainty_reason`, `boundary_confidence` Float, `classification_confidence` Float nullable, `uncertain` Bool, `classification_status`, `segment_type` (`clause`/`unassigned`); unique index `uq_clause_id_analysis` `(id, analysis_id)` | `analysis`, `parent`/`children`, `source_spans` (1:N ordered by `span_order`, cascade), `review_events` (1:N ordered by `id`, cascade). **M2 adds no columns here.** |
| `ContractClauseSourceSpan` / `contract_clause_source_spans` | `id`, `clause_id`, `analysis_id`, `source_extraction_id`, `source_block_id` (all plain ints bound by composite FKs), `span_order` unique per clause, `start_char`/`end_char`: **zero-based Unicode code-point offsets into the original `ContractExtractionBlock.text`, half-open `[start, end)`, never normalized-text offsets**; checks `start_char >= 0 AND end_char > start_char`. `page_number` is a read-only `@property` delegating to `source_block.page_number` — **page is derived, not stored** | Composite FKs: `(analysis_id, source_extraction_id) → analyses(id, source_extraction_id)`; `(source_block_id, source_extraction_id) → blocks(id, extraction_id)`; `(clause_id, analysis_id) → clauses(id, analysis_id)`; all `CASCADE`. This is the exact pattern M2 evidence must copy. |
| `ContractClauseReviewEvent` / `contract_clause_review_events` | `id`, `clause_id`, `analysis_id` (composite FK), `review_status` `String(24)` check `reviewed/needs_review`, `corrections` JSON, `changed_fields` JSON list, `created_at` server-default `now()`; **no reviewer identity column exists anywhere** | Append-only: inserted by `POST .../clauses/{id}/reviews`, never updated/deleted by any route; current state is derived by folding history in `backend/app/routes.py`. Blocked (409) when the parent analysis is not current. |

Supporting entities also verified: `ContractVersionStructure`/`ContractStructureElement`, `ContractVersionNormalization`/`ContractNormalizedBlock` (normalized text exists but clause segmentation deliberately runs on **original** block text — `clause_segmentation.py` docstring and `source_normalization_id=None` at creation in routes), `ContractVersionQualityAssessment`/`ContractQualityWarning`, `Client`, `Category`, `Tag`.

### 1.2 Conventions M2 must follow

- **Enums are VARCHAR + CHECK, never native enums:** `Enum(..., native_enum=False, values_callable=[value...], create_constraint=False, length=N)` plus a `CheckConstraint` on the value set (e.g. `ck_clause_analysis_status`). Lowercase snake values.
- **Composite ownership FKs enforce same-parent provenance at the database level** — this is the repository's central integrity mechanism (migrations 0006/0010, tests `test_clause_analysis_rejects_cross_version_extraction`, `test_clause_analysis_rejects_structure_from_another_extraction_of_same_version`). Single-column FKs alone are considered insufficient.
- **Integer autoincrement PKs;** `DateTime(timezone=True)` with `server_default=func.now()`; failure/error text capped at `String(500)` and kept generic (routes store e.g. `"Clause identification could not be completed safely."`, never exception text).
- **JSON (not JSONB)** for structured lists/dicts (`corrections`, `changed_fields`) — portable between SQLite tests and PostgreSQL.
- **Timestamps:** run-style entities use `started_at` (non-null) + `completed_at` (nullable, also stamped on failure) + `failure_detail`; there is no `updated_at` on clause analyses.
- **Synchronous execution:** long-running steps (extraction, segmentation) run inline in the request; a `PROCESSING` row is committed first, results commit atomically, failure rolls back partial rows and commits a `FAILED` row separately. Concurrency guard: latest row `PROCESSING` → HTTP 409; version row locked with `with_for_update()`.
- **IDs in URLs are validated against parents** (contract → version → current extraction → analysis/clause), returning 404/409 on mismatch (`_completed_version_extraction`, `_clause_review_context`).
- Naming is `Contract*`/`ContractVersion*` prefixed, tables snake_case plural, constraint names `uq_…`/`ck_…`/`fk_…`/`ix_…`.

### 1.3 Lifecycle and currency precedents (load-bearing for §5)

- Clause analysis statuses already include `superseded`. When a **new extraction completes**, routes bulk-update every non-superseded analysis for that version with a different extraction to `SUPERSEDED` (routes ~620–628); rows and their clauses/spans/review events are **retained and remain readable as history**, but new reviews are rejected (409, "Superseded clause analyses are read-only").
- "Current" is **derived, never stored**: `_analysis_is_current` / `_clause_status_read` require `status=COMPLETED AND source_extraction_id == version.current_extraction_id AND ruleset_version == current constant AND NOT _result_is_stale(completed_at, extraction.extracted_at)`. Rerun with `retry=false` returns the existing completed analysis if it still matches; `retry=true` creates a **new** row.
- Classification is a separate versioned constant (`classification_ruleset_version`) on the same analysis row, applied by re-running enrichment — a precedent for keeping taxonomy/ruleset versions as separate columns rather than one combined string.

### 1.4 Gaps and conflicts found (not silently resolved)

1. **No `current_*` pointer for clause analyses** (unlike `current_extraction_id`). M2 must not assume one; assessment currency must be derived the same way, or a pointer added (rejected in §4 — would require touching Phase 3 behavior).
2. **Single-category clause model vs M1 multi-category findings.** `ContractClause.category` holds exactly one value and ambiguous cases collapse to `Unclassified`. Risk findings therefore **cannot** hang off the clause's category; each (rule, category) pair is its own finding row (§2.2).
3. **`ContractClause.text` is not offset-addressable.** It is span slices joined with `"\n"`, which inserts characters not present in any block. Any M3 engine matching on clause text must map match positions back through `ContractClauseSourceSpan` rows to block offsets — never persist clause-text indices.
4. **Normalization is not wired into clause analysis** (`source_normalization_id` is always `None` at creation). M2 evidence must cite original blocks only; normalized blocks must not become an evidence source in v1.
5. **No retention/deletion policy exists in code or docs.** Deletes are internal regeneration (`session.delete` of structure/normalization/quality rows) plus `CASCADE` subtree semantics; there is no contract/version DELETE endpoint. §9 therefore documents persistence behavior and lists the policy decisions still owed — no durations are invented.

---

## 2. Approved entities

Python names adapt the brief's names to the verified `Contract…`/`ContractVersion…` convention and the `ContractVersionQualityAssessment` precedent. **Approved (D1):** `ContractVersionRiskAssessment`, `ContractRiskFinding`, `ContractRiskFindingEvidence`, `ContractRiskReviewEvent`, in a new module `backend/app/models/risk.py` (exported from `app/models/__init__.py`, mirroring `client.py`/`taxonomy.py`), not appended to `contract.py`.

| Brief name | Approved model (D1) | Approved table |
|---|---|---|
| RiskAssessment | `ContractVersionRiskAssessment` | `contract_version_risk_assessments` |
| RiskFinding | `ContractRiskFinding` | `contract_risk_findings` |
| RiskFindingEvidence | `ContractRiskFindingEvidence` | `contract_risk_finding_evidence` |
| RiskReviewEvent | `ContractRiskReviewEvent` | `contract_risk_review_events` |

New enums (all `native_enum=False` + CHECK, per §1.2): `RiskAssessmentStatus` (`pending/processing/completed/failed/superseded`), `RiskProvisionalSeverity` (`low/medium/high/critical/unknown`), `RiskConfidence` (`strong/moderate` — see §2.2 on `weak`), `RiskTaxonomyCategory` (stable codes, §7), `RiskReviewDecision` (`confirmed/dismissed/needs_more_context`).

> **No aggregate score (D8):** none of these tables has a score/rank/roll-up column, and M4/M5 must never compute one. **Transparent counts grouped by provisional severity and by review decision are allowed** (consistent with M1); a count is a listing aid, never a weighted sum, rank, or implied contract-level rating.

### 2.1 `ContractVersionRiskAssessment` — `contract_version_risk_assessments`

One row per assessment run; immutable once `completed` except the `completed → superseded` lifecycle transition (§5).

| Field | Type / constraint | Responsibility |
|---|---|---|
| `id` | Integer PK | Identity; also the rerun ordering key (precedent: `order_by(...id.desc())` for "latest"). |
| `contract_version_id` | FK → `contract_versions.id` `CASCADE`, NOT NULL | Exact contract version assessed. Never "the contract" or "latest version". |
| `clause_analysis_id` | Integer, NOT NULL, composite FK (below) | The **exact completed** `ContractVersionClauseAnalysis` consumed. |
| `source_extraction_id` | Integer, NOT NULL, composite FK (below) | Extraction the analysis (and therefore all evidence) belongs to. Redundant with the analysis row by design — this redundancy is what makes composite-FK enforcement possible, exactly as on `ContractClauseSourceSpan`. |
| `taxonomy_version` | `String(32)`, NOT NULL | e.g. `risk-taxonomy/1.0`. Separate from ruleset version (precedent: `ruleset_version` vs `classification_ruleset_version`). |
| `ruleset_version` | `String(32)`, NOT NULL | e.g. `risk-rules/1.0`. The catalog version actually executed. |
| `status` | `RiskAssessmentStatus`, NOT NULL, CHECK over the five values | Lifecycle (§5). |
| `started_at` | `DateTime(tz)`, NOT NULL | mirrors clause-analysis convention; set when the `PROCESSING` row is created. |
| `completed_at` | `DateTime(tz)` nullable | Set on completion **and on failure** (existing precedent); null while pending/processing. |
| `failure_detail` | `String(500)` nullable | Generic safe message only (e.g. `"Risk assessment could not be completed safely."`); no exception text, stack traces, paths, or source content. Null unless `failed`. |

**No `superseded_by_id` column (D2):** there is deliberately no successor pointer or other redundant history state. Assessment history and successor relationships are derived from the assessment records themselves — same input tuple `(contract_version_id, clause_analysis_id, taxonomy_version, ruleset_version)`, ordered by `id` (the repository's existing "latest" derivation). The `superseded` status is the only history marker stored (§5).

Unique indexes (composite, following precedent): `uq_risk_assessment_id_version` on `(id, contract_version_id)`; `uq_risk_assessment_id_extraction` on `(id, source_extraction_id)`; `uq_risk_assessment_id_analysis` on `(id, clause_analysis_id)`. Indexes: `(contract_version_id)`, `(clause_analysis_id)`, `(source_extraction_id)`.

Relationships: `version → risk_assessments`; `clause_analysis → risk_assessments`; `source_extraction → risk_assessments`; `findings` (1:N, cascade, ordered by `id`).

### 2.2 `ContractRiskFinding` — `contract_risk_findings`

One row per (assessment, clause, rule, category) confirmed match. Automated output only — human decisions never write here.

| Field | Type / constraint | Responsibility |
|---|---|---|
| `id` | Integer PK | Identity. |
| `assessment_id` | Integer, NOT NULL, composite FK (below) | Owning assessment. |
| `clause_analysis_id` | Integer, NOT NULL, composite FK (below) | Denormalized from the assessment (as `ContractClauseSourceSpan` denormalizes `analysis_id`); makes the same-analysis guarantee DB-enforceable (§4.2). |
| `clause_id` | Integer, NOT NULL, composite FK (below) | The clause the finding is about; must belong to the assessment's analysis. |
| `rule_id` | `String(32)`, NOT NULL | Stable catalog ID, e.g. `RISK-LIAB-01`. Identity survives rule revisions (M1 §3). |
| `rule_version` | `String(32)`, NOT NULL | e.g. `1.0`; incremented when matching semantics change. Stored per finding so old findings keep their meaning after catalog upgrades. |
| `category` | `RiskTaxonomyCategory` `String(64)`, NOT NULL, CHECK over the 8 codes | Taxonomy category. One category per finding; **multiple categories per clause = multiple findings**, each only where M1's "distinct supporting evidence" rule is met (engine-enforced in M3; DB backstop is the fingerprint unique constraint). |
| `explanation` | `Text`, NOT NULL | Deterministic, template-generated wording stating the observable feature matched — explicitly not a harm/legal conclusion. Frozen at assessment time; later template changes do not rewrite it. |
| `matched_conditions` | JSON list of strings, NOT NULL | Condition codes the rule required and matched (per-rule vocabulary defined by the M3 catalog, e.g. `operative_cap`, `cap_base_stated`). JSON contents cannot be CHECK-enforced portably — validated by the engine and by M6 tests. Never empty for a persisted finding. |
| `provisional_severity` | `RiskProvisionalSeverity`, NOT NULL, CHECK | Review priority. Normally the M1 rule default (LIAB/INDEM/TERM/IP = Medium; PAY/WARR/DATA/DISP = Low); `unknown` only where the engine cannot support a priority — and `unknown` is **not** an ordered fifth level (M1 §2). Stored per finding because defaults may change across ruleset versions. |
| `confidence` | `RiskConfidence`, NOT NULL, CHECK `strong/moderate` | Strength of the deterministic match. **`Weak` is not a stored value (D3, approved):** Weak findings are never persisted — never inserted, never user-facing (M1 decision 3). The DB CHECK makes a Weak row unrepresentable; M3 may count suppressions transiently for validation without persisting them. (Persisting Weak rows and filtering in the API was rejected: a stored Weak row is indistinguishable from a confirmed finding to any future reader of the table.) |
| `uncertainty_codes` | JSON list of strings, NOT NULL (default empty list) | Only codes from M1 §2's closed set: `AMBIGUOUS_PARTY_REFERENCE`, `AMBIGUOUS_SCOPE_OR_TRIGGER`, `AMBIGUOUS_NEGATION_OR_EXCEPTION`, `AMBIGUOUS_CROSS_REFERENCE`, `AMBIGUOUS_COMBINED_PROVISION`, `INCOMPLETE_OR_LOW_QUALITY_SOURCE`, `CONFLICTING_PROVISIONS`, `RULE_BOUNDARY_UNCLEAR`. App-validated against the closed set (§7). Empty for Strong findings with no ambiguity. |
| `fingerprint` | `String(64)`, NOT NULL | SHA-256 hex (precedent: `ContractVersion.sha256` is `String(64)`). Canonical inputs: `rule_id`, `rule_version`, `category`, `clause_id`, and the sorted set of evidence tuples `(source_block_id, start_char, end_char, condition_code)`. Deliberately **excludes** explanation prose, severity, and confidence so equivalent matches within one assessment dedupe to one row; within one assessment those excluded fields are deterministic functions of the included ones. Defined *within-assessment only* (**D4, approved**): fingerprints are assessment-specific; cross-assessment comparison/equivalence is explicitly out of scope (different `clause_id` spaces/rulesets). No comparison key is defined in M2.

Constraints: unique index `uq_risk_finding_assessment_fingerprint` on `(assessment_id, fingerprint)`; unique index `uq_risk_finding_id_assessment` on `(id, assessment_id)` — required as the target of the evidence/review-event composite FKs (§4.3–§4.4); indexes `(assessment_id, clause_id)`, `(assessment_id, rule_id)`. Composite FKs in §4. No `updated_at`, no review-state column — review state is derived from `ContractRiskReviewEvent` (§8).

### 2.3 `ContractRiskFindingEvidence` — `contract_risk_finding_evidence`

One row per evidence fragment; a finding has **one or more** (a finding with zero evidence rows must be impossible — enforced at write time in the assessment transaction, §6; there is no portable DB constraint for "parent has ≥1 child").

| Field | Type / constraint | Responsibility |
|---|---|---|
| `id` | Integer PK | Identity. |
| `finding_id` | Integer, NOT NULL, composite FK (below) | Owning finding. |
| `assessment_id` | Integer, NOT NULL, composite FK (below) | Denormalized from the finding/assessment (as spans denormalize `analysis_id`); pins this row to the owning assessment (§4.3). |
| `clause_analysis_id` | Integer, NOT NULL, composite FK (below) | Denormalized from the assessment; must equal the assessment's (and the finding's) clause analysis. Present even when `source_clause_id` is NULL so the analysis is always pinned (§4.3). |
| `source_clause_id` | Integer, **nullable**, composite FK (below) | Owning clause of this fragment **when it differs from the finding's clause** (cross-reference targets, e.g. a carve-out defined in a referenced section of the same analysis). **`NULL` if and only if the fragment belongs to the finding's own clause** — `NULL` means "the finding's clause", resolved via `finding.clause_id` at read time; it never means "unknown clause". A non-NULL value must be a clause of this same analysis (composite FK makes any other analysis — hence any other extraction/version/contract — impossible, §4.3). |
| `source_extraction_id` | Integer, NOT NULL, composite FK (below) | Must equal the assessment's extraction (enforced by FK, §4.3). |
| `source_block_id` | Integer, NOT NULL, composite FK (below) | Original `ContractExtractionBlock`. |
| `evidence_order` | Integer ≥ 0, NOT NULL, unique per finding | Stable presentation order (mirrors `span_order`). |
| `start_char` / `end_char` | Integer, NOT NULL, CHECK `start_char >= 0 AND end_char > start_char` | Half-open Unicode code-point offsets into the **original block text** — semantics copied verbatim from `ContractClauseSourceSpan` column comments. Never normalized-text offsets, never `ContractClause.text` indices. |
| `excerpt` | `Text`, NOT NULL | Snapshot of `block.text[start_char:end_char]` taken at assessment time, validated for exact equality before insert (§6). Stored so the historical assessment stays readable even if source rows are later purged (§9), and so excerpt drift is detectable. |
| `condition_code` | `String(64)`, NOT NULL | Which matched condition this fragment supports (same per-rule vocabulary as `matched_conditions`). Part of the fingerprint input. |
| *page* | **not a column** | Derived `@property page_number` delegating to `source_block.page_number`, exactly as `ContractClauseSourceSpan.page_number` does. `None` for DOCX. Storing a copy would create a drifting duplicate. |

**Cross-clause behavior (D5, approved and complete):** every evidence row always carries `assessment_id`, `clause_analysis_id`, and `source_extraction_id` (all NOT NULL), so the assessment→analysis→extraction→version chain is pinned on every row regardless of clause. `source_clause_id` is NULL **only** for fragments inside the finding's own clause; for fragments in another clause of the same analysis it names that clause. Because the composite FK `(source_clause_id, clause_analysis_id)` is `MATCH SIMPLE` (default), a NULL `source_clause_id` skips that one FK — which is safe precisely because the other FKs still pin assessment, analysis, extraction, and (via the block FK) the exact source block; the fragment's containment in the finding clause's spans is then an engine responsibility (§4.5, §6.3). A non-NULL `source_clause_id` is fully FK-checked against the same analysis. For fingerprint canonicalization the *effective* clause is `source_clause_id ?? finding.clause_id`.

### 2.4 `ContractRiskReviewEvent` — `contract_risk_review_events`

Mirrors `ContractClauseReviewEvent` structurally; carries a *decision about a finding*, not a correction to automated data.

| Field | Type / constraint | Responsibility |
|---|---|---|
| `id` | Integer PK | Identity; ordering key for "latest decision". |
| `finding_id` | Integer, NOT NULL, composite FK (below) | The finding reviewed. |
| `assessment_id` | Integer, NOT NULL, composite FK (below) | Denormalized like `analysis_id` on clause review events; enables the composite FK that pins event→finding→assessment consistency. |
| `decision` | `RiskReviewDecision` `String(24)`, NOT NULL, CHECK `confirmed/dismissed/needs_more_context` | Reviewer decision. `CHECK` name proposed: `ck_risk_review_event_decision`. |
| `annotation` | `Text` nullable | Optional free-text note. No length invention beyond `Text`. |
| `created_at` | `DateTime(tz)`, server-default `now()`, NOT NULL | Event timestamp. |
| *reviewer identity* | **no column** | Authentication does not exist; identity is never fabricated (M1 §4). If auth arrives later, this table gains a column then — a nullable placeholder now would invite invented values. |

Indexes: `(finding_id, id)`, `(assessment_id)` — mirroring `ix_clause_review_event_clause/analysis`.

---

## 3. Entity-relationship diagram

```mermaid
erDiagram
    CONTRACTS ||--o{ CONTRACT_VERSIONS : "versions"
    CONTRACT_VERSIONS ||--o{ CONTRACT_VERSION_EXTRACTIONS : "extractions (history retained)"
    CONTRACT_VERSION_EXTRACTIONS ||--o{ CONTRACT_EXTRACTION_BLOCKS : "blocks (original text)"
    CONTRACT_VERSIONS ||--o{ CONTRACT_VERSION_CLAUSE_ANALYSES : "clause_analyses"
    CONTRACT_VERSION_CLAUSE_ANALYSES ||--o{ CONTRACT_CLAUSES : "clauses"
    CONTRACT_CLAUSES ||--o{ CONTRACT_CLAUSE_SOURCE_SPANS : "source_spans (original offsets)"
    CONTRACT_CLAUSES ||--o{ CONTRACT_CLAUSE_REVIEW_EVENTS : "clause review (Phase 3, untouched)"

    CONTRACT_VERSIONS ||--o{ CONTRACT_VERSION_RISK_ASSESSMENTS : "risk_assessments"
    CONTRACT_VERSION_CLAUSE_ANALYSES ||--o{ CONTRACT_VERSION_RISK_ASSESSMENTS : "consumes exact analysis"
    CONTRACT_VERSION_EXTRACTIONS ||--o{ CONTRACT_VERSION_RISK_ASSESSMENTS : "source_extraction"
    CONTRACT_VERSION_RISK_ASSESSMENTS ||--o{ CONTRACT_RISK_FINDINGS : "findings"
    CONTRACT_CLAUSES ||--o{ CONTRACT_RISK_FINDINGS : "finding subject clause"
    CONTRACT_RISK_FINDINGS ||--o{ CONTRACT_RISK_FINDING_EVIDENCE : "evidence fragments (1..N)"
    CONTRACT_EXTRACTION_BLOCKS ||--o{ CONTRACT_RISK_FINDING_EVIDENCE : "cites original block"
    CONTRACT_CLAUSES ||--o{ CONTRACT_RISK_FINDING_EVIDENCE : "cross-clause source clause (nullable; NULL = finding clause)"
    CONTRACT_RISK_FINDINGS ||--o{ CONTRACT_RISK_REVIEW_EVENTS : "append-only decisions"
```

There is intentionally **no self-relationship on assessments** (D2): successor/history is derived by ordering assessments of the same input tuple by `id`, never stored.

Cardinality notes: an assessment has **zero or more** findings (a completed assessment with no matches is a valid, stored outcome — absence of findings is result data, distinct from failure); every finding has **one or more** evidence rows; every finding has **zero or more** review events, of which the latest by `id` is the current decision.

---

## 4. Foreign-key, uniqueness, and integrity constraints

All constraints below use the repository's composite-FK pattern so the **database**, not just application code, rejects cross-contract/cross-version/cross-extraction/cross-analysis references. Supporting unique indexes on the parent side must exist first (most already do; new ones are created in the same migration, §10).

### 4.1 `contract_version_risk_assessments`

- FK `contract_version_id → contract_versions.id` (`CASCADE`) — version subtree ownership, consistent with `clause_analyses`.
- Composite FK `fk_risk_assessment_analysis_version`: `(clause_analysis_id, contract_version_id) → contract_version_clause_analyses(id, contract_version_id)` — uses existing `uq_clause_analysis_id_version`. Guarantees the analysis belongs to the assessed version.
- Composite FK `fk_risk_assessment_analysis_extraction`: `(clause_analysis_id, source_extraction_id) → contract_version_clause_analyses(id, source_extraction_id)` — uses existing `uq_clause_analysis_id_extraction`. Guarantees the recorded extraction is the analysis's extraction, transitively pinning version↔extraction↔analysis to one chain.
- **No self-referencing FK (D2):** successor relationships are derived from `(contract_version_id, clause_analysis_id, taxonomy_version, ruleset_version)` + `id` ordering (§5); no pointer column exists to drift or go stale.
- CHECK `ck_risk_assessment_status` over the five lifecycle values; CHECK non-empty `taxonomy_version`/`ruleset_version` is application-validated (no portable non-empty CHECK precedent is used; lengths `String(32)` match existing ruleset columns).
- Unique indexes: `(id, contract_version_id)`, `(id, source_extraction_id)`, `(id, clause_analysis_id)` (§2.1) — required as targets for child composite FKs.

### 4.2 `contract_risk_findings`

Findings carry `assessment_id`, `clause_analysis_id` (denormalized from the assessment, §2.2), and `clause_id`. Column order in every FK below is positional and matches the target unique constraint exactly:

- Composite FK `fk_risk_finding_assessment_analysis`: `(assessment_id, clause_analysis_id) → contract_version_risk_assessments(id, clause_analysis_id)` — target: new unique index `uq_risk_assessment_id_analysis` on assessments `(id, clause_analysis_id)`. Pins `clause_analysis_id` to the owning assessment's analysis.
- Composite FK `fk_risk_finding_clause_analysis`: `(clause_id, clause_analysis_id) → contract_clauses(id, analysis_id)` — target: existing `uq_clause_id_analysis` on clauses `(id, analysis_id)`. Pins the clause to that same analysis.

Together these make "finding's clause belongs to a different analysis than its assessment's" unrepresentable. (Single-column FKs + service checks — the pre-0006 style — remain rejected: the repository deliberately migrated away from it in 0010, and cross-version evidence leakage is the exact failure Phase 3 hardened against.) No denormalized `contract_version_id` is stored on findings; version ownership is reached transitively assessment→analysis→version, and every hop is FK-backed.

- Unique `uq_risk_finding_assessment_fingerprint` on `(assessment_id, fingerprint)` — within-assessment dedupe backstop.
- Unique `uq_risk_finding_id_assessment` on `(id, assessment_id)` — target for evidence/review-event composite FKs (§4.3–§4.4).
- CHECKs: `provisional_severity ∈ (low, medium, high, critical, unknown)`; `confidence ∈ (strong, moderate)` (Weak unrepresentable, §2.2/D3); `category ∈` the eight codes.

### 4.3 `contract_risk_finding_evidence`

Every evidence row carries `finding_id`, `assessment_id`, `clause_analysis_id`, `source_extraction_id`, `source_block_id` (all NOT NULL) and nullable `source_clause_id` (§2.3). All five composite FKs below are mandatory; column order is positional and each target unique constraint is listed with the exact column sequence it must have:

| FK name | Local columns (in order) | Remote table (columns, in order) | Target unique constraint |
|---|---|---|---|
| `fk_risk_evidence_finding_assessment` | `(finding_id, assessment_id)` | `contract_risk_findings(id, assessment_id)` | `uq_risk_finding_id_assessment` — **new**, on findings `(id, assessment_id)` |
| `fk_risk_evidence_assessment_extraction` | `(assessment_id, source_extraction_id)` | `contract_version_risk_assessments(id, source_extraction_id)` | `uq_risk_assessment_id_extraction` — **new**, on assessments `(id, source_extraction_id)` |
| `fk_risk_evidence_assessment_analysis` | `(assessment_id, clause_analysis_id)` | `contract_version_risk_assessments(id, clause_analysis_id)` | `uq_risk_assessment_id_analysis` — **new**, on assessments `(id, clause_analysis_id)` |
| `fk_risk_evidence_block_extraction` | `(source_block_id, source_extraction_id)` | `contract_extraction_blocks(id, extraction_id)` | `uq_extraction_block_id_extraction` — **existing** |
| `fk_risk_evidence_source_clause_analysis` | `(source_clause_id, clause_analysis_id)` | `contract_clauses(id, analysis_id)` | `uq_clause_id_analysis` — **existing**; skipped by SQL `MATCH SIMPLE` semantics only when `source_clause_id IS NULL` (own-clause fragments, §2.3) |

- The first FK pins the fragment to a finding **of this assessment**; the second pins `source_extraction_id` to that assessment's extraction; the fourth pins the cited block to that same extraction. The third pins `clause_analysis_id` to that assessment's analysis; the fifth (when non-NULL) pins `source_clause_id` to a clause **of that analysis**. Chain result: assessment ↔ analysis ↔ extraction ↔ version is one chain (via §4.1), the finding belongs to the same assessment+analysis (§4.2), and the block belongs to the same extraction — **no evidence row can reference a different assessment, extraction, analysis, version, contract, or unrelated clause.** A cross-clause fragment (`source_clause_id` set) can only name a clause of the same analysis; an own-clause fragment (`source_clause_id` NULL) is still pinned by assessment, analysis, extraction, and block.
- Unique `(finding_id, evidence_order)`; CHECK offsets valid (§2.3); page-number positivity is inherited from the block's own CHECK, not restated.

**Column-order verification (all composite FKs in §4):** local sequence ↔ remote sequence ↔ existing/new unique index sequence — §4.1: `(clause_analysis_id, contract_version_id)↔(id, contract_version_id)` [existing `uq_clause_analysis_id_version`], `(clause_analysis_id, source_extraction_id)↔(id, source_extraction_id)` [existing `uq_clause_analysis_id_extraction`]; §4.2: `(assessment_id, clause_analysis_id)↔(id, clause_analysis_id)` [new], `(clause_id, clause_analysis_id)↔(id, analysis_id)` [existing `uq_clause_id_analysis`]; §4.3: table above; §4.4: `(finding_id, assessment_id)↔(id, assessment_id)` [new `uq_risk_finding_id_assessment`]. No FK references a non-unique column set, and no target ordering relies on implicit sorting.

### 4.4 `contract_risk_review_events`

- Composite FK `fk_risk_review_event_finding_assessment`: `(finding_id, assessment_id) → contract_risk_findings(id, assessment_id)`, mirroring `fk_clause_review_event_clause_analysis`. An event can never point at a finding of a different assessment.
- CHECK on `decision` (§2.4).

### 4.5 What the database cannot enforce (application/M3 responsibilities, stated explicitly)

1. Evidence range within the finding clause's spans (or same-analysis cross-reference clause) — spans overlap arbitrarily; validated in the assessment transaction (§6).
2. `end_char ≤ len(block.text)` and `excerpt == block.text[start:end]` — validated at write time (precedent: `ContractClauseSourceSpanInput.validate_original_text` + route checks).
3. "Finding has ≥1 evidence row", "Weak suppressed", "Moderate only when cross-reference ambiguity is bounded and non-essential", "multi-category only on distinct evidence" — engine rules (M3), backstopped only partially by CHECKs/unique constraints.
4. Closed vocabularies inside JSON columns (`matched_conditions`, `uncertainty_codes`, per-rule `condition_code`) — engine validation against the M3 catalog constants; M6 tests pin them.
5. At-most-one non-superseded completed assessment per input tuple — enforced transactionally under a version-row lock (§5), following the existing `PROCESSING → 409` precedent rather than a partial unique index (partial indexes differ between SQLite/PostgreSQL and have no precedent in this codebase).

### 4.6 Delete behavior of the new FKs

`CASCADE` down the risk subtree (assessment → findings → evidence/review events), matching how clause analyses cascade to clauses/spans. Rationale and the tension with "preserve history" are addressed in §9: cascade only fires if a version subtree is deleted, an operation that today has no endpoint.

---

## 5. Assessment lifecycle and rerun/supersession behavior

Statuses: `pending → processing → completed | failed`, plus `completed → superseded`. Transitions are the **only** mutations ever made to a persisted risk row. There is no successor pointer (D2): "the successor of X" is derived as the completed assessment with the greatest `id` for X's input tuple, and X's `superseded` status is set in the transaction that creates that successor (step 5).

1. **Request (M4, designed here).** Resolve contract → version → current extraction (existing `_completed_version_extraction`, locking the version row). Select the candidate clause analysis: latest `COMPLETED` analysis for this version whose `source_extraction_id` is the current extraction and which is not stale — the same derivation as `_analysis_is_current`. If none exists, or the latest analysis is `PROCESSING` (409) / `FAILED` / `SUPERSEDED`, **no assessment row is created at all (D6, approved)** and the caller gets a conflict error. Only the current eligible completed clause analysis can be assessed (D12); historical analyses are never assessed on demand, though their existing assessments remain readable. Rationale: "a failed or incomplete clause analysis must not produce a successful risk assessment" — refusing creation makes a successful assessment from a bad analysis structurally impossible, not just unlikely.
2. **Idempotent rerun guard.** If a `COMPLETED`, non-superseded assessment already exists for the exact tuple `(contract_version_id, clause_analysis_id, taxonomy_version, ruleset_version)` and the request is not an explicit rerun, return it (mirrors clause `retry=false` behavior). If any `PROCESSING` assessment exists for that tuple → 409.
3. **Create** row `status=processing`, `started_at=now`, commit (so concurrent requests see the 409 guard). `pending` exists in the enum for parity with `ClauseAnalysisStatus` and for future queued execution, but v1 synchronous flow enters at `processing`, exactly as clause identification does.
4. **Execute** the M3 engine read-only over the analysis's clauses/spans/blocks. Build findings + evidence in memory; validate every offset/excerpt/page derivation and the ≥1-evidence rule.
5. **Complete atomically.** Insert all findings/evidence, set `status=completed`, `completed_at=now`, `failure_detail=NULL`, and **in the same transaction** mark the previous completed assessment for the same input tuple (if any) `superseded`. No pointer is written (D2): the new row's greater `id` *is* the successor relation, under the version-row lock taken at step 1. Commit once. A crash before commit leaves the prior assessment current and this one absent/failed — never a half-written finding set (same all-or-nothing precedent as clause segment insertion).
6. **Fail safely.** On any engine/validation error: rollback (no findings persist), then in a fresh transaction set `status=failed`, `completed_at=now`, `failure_detail="Risk assessment could not be completed safely."` (generic, `String(500)`). The failed row is retained as an attempt record; it is never "current" and has no findings.
7. **Supersession semantics.** `superseded` means "a newer completed assessment exists for these exact inputs" — nothing else sets it. In particular, when the underlying clause analysis is later superseded (new extraction), existing risk assessments keep `status=completed` (a historical fact about that run) but cease to be *current* by derivation: currency = `status=completed AND clause_analysis is_current AND taxonomy/ruleset match the requested versions`. Currency is computed, mirroring `_clause_status_read`; it is never stored. Previous findings, evidence, and review events remain fully readable.
8. **Reruns never overwrite.** Every rerun is a new row (§2.1). There is no UPDATE path for findings/evidence/explanations under any status.

---

## 6. Evidence-provenance strategy

1. **Source of truth for offsets:** `ContractExtractionBlock.text` of the assessment's extraction. Offsets are zero-based Unicode code points, half-open `[start_char, end_char)` — identical semantics to `ContractClauseSourceSpan` (including emoji/code-point behavior pinned by `test_clause_span_schema_uses_unicode_code_points_and_rejects_out_of_bounds`). Normalized text (`ContractNormalizedBlock.normalized_text`) and `ContractClause.text` indices are **never** used as evidence coordinates (§1.4.3–1.4.4).
2. **Mapping from clause text to block offsets:** the M3 engine matches against clause text only as a search surface, then maps each match position back through the clause's `ContractClauseSourceSpan` rows (span slices are contiguous per block segment; the `"\n"` join characters belong to no span and can never be cited). A match that cannot be mapped through spans yields no evidence fragment and therefore no finding — M1 §4: "If evidence cannot be mapped, do not emit a confirmed finding."
3. **Containment rule (D5, approved):** each evidence fragment must lie within the union of its effective clause's spans — the finding clause's spans when `source_clause_id IS NULL` (own-clause fragment), or the named `source_clause_id` clause's spans when set (cross-reference fragment, `condition_code` in the rule's cross-reference set). Containment is engine-validated (§4.5.1); same-analysis membership of a non-NULL `source_clause_id` is FK-enforced (§4.3). Fragments outside the analysis's extraction are impossible by FK.
4. **Excerpt validation:** before insert, `excerpt` is computed as `block.text[start:end]` and the range is checked against `len(block.text)`; the stored excerpt must equal the freshly sliced text. Stored excerpts are then treated as immutable snapshots (§2.3).
5. **Page:** derived from the block at read time (`page_number` property pattern); `NULL` (DOCX) is displayed as "page unavailable", never fabricated.
6. **Multiple fragments:** a finding such as `RISK-LIAB-01` cites the operative limitation in one fragment (`condition_code=operative_limitation`) and the cap base/carve-out in another — `evidence_order` preserves rule presentation order. Overlapping fragments are permitted (no exclusivity constraint); identical fragments are prevented by the fingerprint (which includes each fragment's coordinates + condition code).
7. **Provenance chain retained per finding:** finding → clause (exact clause row) → analysis → extraction → version → contract, plus block-level citations. Every hop is FK-backed (§4); no finding can be reached whose chain crosses versions.

---

## 7. Taxonomy and ruleset versioning strategy

- **Two independent version strings** on every assessment: `taxonomy_version` (`risk-taxonomy/1.0`) and `ruleset_version` (`risk-rules/1.0`), stored separately because they change independently (precedent: segmentation `ruleset_version` vs `classification_ruleset_version` on one analysis row; constants `CLAUSE_SEGMENTATION_RULESET_VERSION="1.1"`, `CLAUSE_INTELLIGENCE_RULESET_VERSION="1.0"` in code).
- **Category codes:** proposed stable machine codes stored in `contract_risk_findings.category`: `liability_exclusions`, `indemnification`, `termination_renewal`, `payment_financial_terms`, `warranties_remedies`, `intellectual_property`, `confidentiality_data_handling`, `dispute_resolution_governing_law`. Display labels ("Liability & Exclusions", …) live in the M3 catalog keyed by code. **Approved (D7):** stored values are the stable machine codes; labels are presentation-only. This intentionally differs from `ClauseCategory`, whose **values** are display strings stored in `ContractClause.category` — the two vocabularies coexist by decision, because risk codes need stability for fingerprints and API contracts, which display strings (with `&`/spaces) serve poorly. Renaming a label must never require a data migration; changing a code's meaning requires a taxonomy version bump.
- **Rule identity vs version:** `rule_id` is stable forever (`RISK-LIAB-01`); `rule_version` bumps when matching semantics change (its own counter, starting `1.0`); `ruleset_version` bumps when the catalog composition or any rule version changes. Findings store both `rule_id` and `rule_version`, so historical findings keep the exact semantics that produced them even after the catalog moves on. Assessments store `ruleset_version`, so "which catalog produced this" is answerable without the findings.
- **Severity defaults are catalog data, not schema:** M1 defaults (Medium: LIAB, INDEM, TERM, IP; Low: PAY, WARR, DATA, DISP) are copied into each finding at assessment time. Changing a default affects only future assessments.
- **Closed vocabularies in code, pinned by tests:** the eight uncertainty codes (M1 §2), per-rule condition codes, and evidence `condition_code` values are module constants in the M3 engine (precedent: `_CONTEXT_GROUPS`, rule-name strings in clause intelligence). JSON columns hold values from these sets; there is deliberately no lookup table (no `risk_categories`/`risk_rules` tables — the catalog is code-versioned like the clause taxonomy, which is also code, not rows: `ClauseCategory` enum + `clause_intelligence.py`).
- **No in-place catalog edits:** a released ruleset is immutable; corrections ship as a new `ruleset_version`. Old assessments are never recomputed into new versions silently — rerun creates a new assessment (§5).

---

## 8. Review-event immutability strategy

- **Append-only by construction:** `ContractRiskReviewEvent` rows are only ever INSERTed (M4 scope boundary: no update/delete endpoints, no ORM mutation of persisted events — the same posture as `ContractClauseReviewEvent`, which has no mutation route). Current decision for a finding = the event with max `id`; full history is retained and returned ordered by `id`.
- **Separation from automated output:** review events never write to `contract_risk_findings`/`contract_risk_finding_evidence`; there is no `review_status`/`decision` column on findings. A `dismissed` finding still shows its original rule, severity, confidence, explanation, and evidence.
- **No reviewer identity:** no column (§2.4). APIs must not invent one (no `"system"`/`"reviewer"` placeholders).
- **Reviewability gate (D9, approved, mirroring clause reviews):** events may be added only to findings of the **current** completed assessment (derivation in §5.7); findings of historical/superseded assessments are **read-only for new review events** (409 on write) while existing events remain readable.
- **Counts (D8, approved):** M4/M5 may display transparent counts grouped by provisional severity and by current review decision (latest event per finding). Counts must never be combined into an aggregate numerical score, weighted sum, or rank.
- **Immutability vs CASCADE:** the only deletion path is subtree cascade (§9); there is no per-event delete. Application code must treat events as write-once (new decision = new row, never an edit — including to fix a mistaken `annotation`).
- **Concurrency:** two simultaneous events for one finding both persist; "latest by id wins" is deterministic. No optimistic-locking column is proposed (precedent: clause review events rely on insert order under the version lock taken at request start).

---

## 9. Retention and deletion considerations

**Current verified behavior:** no contract/version DELETE endpoint exists; historical extractions and superseded analyses accumulate indefinitely; `CASCADE` from `ContractVersion` would delete the entire subtree (extractions → blocks → spans; analyses → clauses → spans/review events) if a version row were deleted. Table `storage_key` files are outside the database entirely.

**Proposed M2 persistence behavior (no duration invented):**

- Risk assessments, findings, evidence, and review events are retained for as long as their contract version subtree exists; reruns/supersession never delete prior rows (§5).
- The `excerpt` snapshot (§6.4) keeps a completed assessment *readable* even if block rows are later purged, but a purge that breaks the version subtree would also cascade-delete the assessments (§4.6) — excerpt retention only helps if a future purge is designed to delete source blocks while retaining assessments, which requires an explicit decision (D10, still open).
- Failed assessments are attempt records; whether they are purgeable earlier than completed ones is a policy question, not a schema one.

**Remaining policy questions (D10 — genuinely unresolved; no duration invented):**

1. Retention duration / archival trigger for assessments and review events (none exists today for any entity).
2. What happens on contract/version deletion if such an endpoint is ever added: cascade (consistent today) vs `RESTRICT` for risk rows (would block version deletion once assessed — a behavior change needing product/legal approval).
3. Whether superseded assessments may be purgeable while current ones are not, and who may purge.
4. Legal hold / export obligations for assessment history and stored excerpts (excerpts are copies of contract text — same sensitivity class as blocks themselves).
5. Whether the stored `excerpt` duplicates personal/confidential data beyond what blocks already hold, and whether redaction obligations apply to it separately.

---

## 10. Migration strategy

Compatible with the existing Alembic chain (`0001`…`0011_clause_lawyer_review`, verified head). M3/M4 implementation would add **one** migration; M2 creates none.

- **Name/position:** `0012_risk_intelligence.py`, `down_revision = "0011_clause_lawyer_review"`. Revision IDs in this repo are ≤44 chars and `alembic_version.version_num` was widened to `String(64)` in 0008 — `0012_risk_intelligence` (25 chars) is safe.
- **Upgrade:** create the four new tables only (`contract_version_risk_assessments`, `contract_risk_findings`, `contract_risk_finding_evidence`, `contract_risk_review_events`) with all CHECKs, composite FKs, supporting unique indexes (`uq_risk_assessment_id_*`, `(id, assessment_id)` on findings), and lookup indexes from §2/§4. **No changes to existing tables** — no new columns on `contract_clauses`, `contract_version_clause_analyses`, or any Phase 3 table; no backfill; existing rows untouched. Because entities are additive, upgrade is safe on a populated database and there is no data-conversion window.
- **Dialect parity:** composite FKs, `JSON`, VARCHAR+CHECK enums, and unique indexes all work on SQLite (tests) and PostgreSQL 16 (production) with no dialect branches — unlike 0008/0010, no `batch_alter_table` should be needed since no existing table is altered. The one caution is SQLite FK enforcement in tests requires `PRAGMA foreign_keys=ON` (already the test pattern) and FK creation order (parents before children) in `upgrade()`.
- **Downgrade (D11, approved):** **refuse** downgrade when any risk table contains rows — raise, following the 0008 precedent ("Cannot downgrade while risk assessments exist…") — and never silently destroy risk data. Only against empty risk tables may downgrade drop them, in reverse dependency order (review events → evidence → findings → assessments). (0011's plain-drop downgrade is explicitly *not* followed here.)
- **Model registration:** new models in `backend/app/models/risk.py`, exported from `app/models/__init__.py` (required for Alembic autogeneration/`alembic check` since `env.py` imports `app.models`), with `__table_args__` mirroring the migration exactly, in the established style.
- **Verification (M3):** `alembic upgrade head` → `alembic check` → `downgrade` to `0011_clause_lawyer_review` → `upgrade head` on SQLite (pattern in `test_clause_migration.py`), plus the PostgreSQL integration suite.

---

## 11. Test strategy and M2 acceptance checklist

Test patterns to reuse: in-memory SQLite + `PRAGMA foreign_keys=ON` + `Base.metadata.create_all` with `IntegrityError` assertions (`test_models.py`); boundary/offset unit tests (`test_clause_segmentation.py`, `test_clause_intelligence.py`); Alembic up/down/check (`test_clause_migration.py`); API tests (`test_api.py`); PostgreSQL integration (`test_postgres_integration.py`).

### 11.1 Model/integrity tests (M3)

- Happy path persists version→extraction→analysis→clauses chain plus assessment→findings→evidence→review events; page derived from block (incl. DOCX `None`).
- Cross-version assessment (analysis of version A + `contract_version_id` of B) rejected — `fk_risk_assessment_analysis_version`.
- Assessment whose `source_extraction_id` differs from its analysis's extraction rejected — `fk_risk_assessment_analysis_extraction`.
- Finding whose clause belongs to a different analysis than its assessment's rejected — `fk_risk_finding_clause_analysis` / `fk_risk_finding_assessment_analysis`.
- Evidence citing a block of a different extraction (same version or different version) rejected — `fk_risk_evidence_block_extraction` chain; evidence with a mismatched `assessment_id`/`source_extraction_id` pair rejected — `fk_risk_evidence_assessment_extraction` with exact `(assessment_id, source_extraction_id) → (id, source_extraction_id)` ordering; evidence with mismatched `assessment_id`/`clause_analysis_id` rejected — `fk_risk_evidence_assessment_analysis`; evidence whose `finding_id` belongs to a different assessment rejected — `fk_risk_evidence_finding_assessment`.
- Cross-clause evidence: non-NULL `source_clause_id` naming a clause of the same analysis persists; naming a clause of a different analysis (hence different extraction/version/contract) rejected — `fk_risk_evidence_source_clause_analysis` `(source_clause_id, clause_analysis_id) → (id, analysis_id)`; `source_clause_id=NULL` (own-clause fragment) persists and still requires valid assessment/analysis/extraction/block FKs.
- Review event for a finding under a different `assessment_id` rejected — `fk_risk_review_event_finding_assessment`.
- Duplicate fingerprint within one assessment rejected; same fingerprint inputs in *different* assessments allowed.
- Invalid offsets (`start<0`, `end<=start`) rejected; `confidence='weak'` rejected by CHECK; severity/category/decision CHECKs reject out-of-set values.
- Multiple findings per clause (distinct rules/categories/evidence) persist; multiple evidence fragments per finding persist with distinct `evidence_order`.

### 11.2 Lifecycle/API tests (M4)

- Assessment refused (409, no `completed` row) when the clause analysis is missing, `pending/processing/failed`, superseded, stale, or bound to a non-current extraction.
- Concurrent/`PROCESSING` assessment → 409; idempotent non-retry rerun returns the existing completed assessment.
- Explicit rerun creates a new row; previous completed assessment becomes `superseded` (no pointer column exists — assert the schema has no `superseded_by_id`); successor derived by `id` ordering; previous findings/evidence/review events unchanged and readable.
- Engine failure mid-assessment leaves zero findings and one `failed` row with generic `failure_detail` (assert no exception text).
- Weak matches and essential-cross-reference Moderate candidates produce **no** finding rows; bounded-ambiguity Moderate findings carry `AMBIGUOUS_CROSS_REFERENCE`.
- Review events: append-only (no update/delete route), latest-by-id is current decision, new events on superseded/historical assessment findings rejected (D9) while existing events remain readable, no reviewer identity in any payload.
- No aggregate score field/endpoint exists (schema + API surface assertion); transparent counts by provisional severity and by review decision (D8) are permitted and must not be combinable into a score/rank.

### 11.3 Migration tests (M3)

- SQLite: upgrade `0011 → head`, `alembic check` clean, downgrade to `0011_clause_lawyer_review`, re-upgrade; with pre-existing Phase 3 data present, upgrade preserves all existing rows (additive-only assertion).
- Downgrade with risk rows present is refused (D11) and leaves all risk data intact; downgrade against empty risk tables succeeds and re-upgrade is clean — both pinned by test.
- PostgreSQL integration: same chain against PG16 (`JSON` type, composite FKs, CHECKs behave identically).

### 11.4 M2 acceptance checklist

- [x] Existing entities, exact names, tables, and Phase 3 lifecycle verified from code (§1) — no assumed names/fields/migration numbers.
- [x] All four brief entities designed with field responsibilities (§2), mapped to repository naming conventions.
- [x] ERD provided (§3).
- [x] FK/uniqueness/CHECK constraints specified, including composite ownership FKs preventing cross-contract/version/extraction/analysis evidence (§4); non-enforceable rules explicitly assigned to engine/application (§4.5).
- [x] Lifecycle, rerun, supersession, and currency derivation defined; failed/incomplete analysis cannot yield a successful assessment (§5).
- [x] Evidence provenance: original-block offsets only, excerpt snapshots, derived page, multi-fragment support (§6).
- [x] Taxonomy/ruleset versioning: independent version strings, stable rule IDs, per-finding rule version, provisional severities as catalog data, Weak suppression, Moderate cross-reference boundedness (§7, §2.2).
- [x] Review-event immutability and automated/human separation; no fabricated reviewer identity (§8).
- [x] Retention/deletion behavior documented with unresolved policy decisions clearly separated — no duration invented (§9).
- [x] Migration strategy: single additive `0012_*`, no Phase 3 table changes, SQLite+PG parity (§10).
- [x] Test strategy and this checklist (§11).
- [x] Risks, assumptions, and approved decisions D1–D12 (§12); only retention/purge policy (D10) remains open (§9).
- [x] Corrected evidence-to-assessment FK ordering `(assessment_id, source_extraction_id) → (id, source_extraction_id)` and complete cross-clause evidence schema (`clause_analysis_id`, nullable `source_clause_id` iff own-clause, all five composite FKs verified against matching-order unique targets) (§2.3, §4.3).
- [x] `superseded_by_id` removed; history/successors derived from records + `id` ordering (D2) (§2.1, §4.1, §5).
- [x] No aggregate numerical contract risk score anywhere in the design (§2, §8); provisional severity framed as review priority only (§2.2); grouped counts allowed, scores never (D8).
- [x] No application code modified by M2 (documentation only).

---

## 12. Risks, assumptions, and approved decisions

### Risks

- **Synchronous execution:** clause identification runs inline; a full-corpus risk pass over large versions may exceed request timeouts. Mitigation is out of M2 scope (no queue infrastructure exists); the `pending` status leaves room for a future worker without schema change.
- **Clause-text join trap:** matching on `ContractClause.text` and persisting those indices would corrupt provenance (§1.4.3). M3 tests must include a multi-span clause fixture proving offsets land in blocks.
- **Currency derivation drift:** "current" depends on three derivations (extraction pointer, analysis status/ruleset/staleness, assessment supersession). If they diverge, two assessments could both appear current; the §5.2 input-tuple guard plus version-row lock is the control.
- **JSON vocabularies** (`matched_conditions`, `uncertainty_codes`) can silently drift from catalog constants without engine-side validation + pinned tests (§4.5.4).
- **Excerpt duplication** increases stored contract-text copies (§9.5) — a data-handling decision masquerading as a schema convenience.

### Assumptions

1. Risk assessment is synchronous and in-request, like every other processing step today.
2. The M1 catalog (8 rules, defaults, codes) is approved as proposed; M2 stores its values but does not re-litigate them.
3. Original extraction blocks for completed analyses remain immutable and retained (true today: new extractions create new rows).
4. SQLite tests + PostgreSQL production remain the two supported dialects.

### Approved decisions D1–D12 (final architecture corrections)

| # | Decision | Approved outcome (reflected throughout this document) |
|---|---|---|
| D1 | Model names/module | `ContractVersionRiskAssessment`, `ContractRiskFinding`, `ContractRiskFindingEvidence`, `ContractRiskReviewEvent` in `backend/app/models/risk.py` (§2). |
| D2 | `superseded_by_id` | **Removed.** No successor pointer/self-FK; history derived from records + `id` ordering (§2.1, §4.1, §5). |
| D3 | Weak findings | **Never persisted** (CHECK `strong/moderate` only); suppressed from all user-facing output (§2.2). |
| D4 | Fingerprints | Assessment-specific only; cross-assessment comparison out of scope (§2.2). |
| D5 | Cross-clause evidence | `source_clause_id` included with complete composite ownership constraints; nullable iff own-clause (§2.3, §4.3). |
| D6 | No eligible analysis | Refuse assessment creation; no row created (§5.1). |
| D7 | Category storage | Stable machine-readable codes; display labels from catalog (§2.2, §7). |
| D8 | Counts vs score | Transparent counts by provisional severity and review decision allowed; **never** an aggregate numerical risk score (§2, §8). |
| D9 | Historical findings | Read-only for new review events; existing events remain readable (§8). |
| D10 | Retention/purge policy | **Still unresolved** — see "Remaining policy questions" below; no duration invented (§9). |
| D11 | Migration downgrade | Refuse when risk data exists; never silently destroy it (§10). |
| D12 | Assessable analyses | Only the current eligible completed clause analysis; historical results remain readable (§5). |

### Remaining policy questions (D10 only — retention and deletion)

These are policy decisions, not schema decisions, and remain genuinely open (see §9 for current persistence behavior):

1. Retention duration / archival trigger for risk assessments, findings, evidence excerpts, and review events.
2. Contract/version deletion semantics if such an endpoint is ever added: subtree `CASCADE` (current Phase 3 behavior) vs `RESTRICT` on risk rows.
3. Whether superseded/historical assessments may be purged while current ones may not, who may purge, and whether failed attempts purge earlier.
4. Legal hold / export obligations for assessment history and stored excerpts (same sensitivity class as source blocks).
5. Whether stored excerpts attract separate redaction/handling obligations beyond the blocks they quote.

### Mandatory corrections applied in this revision

1. Evidence-to-assessment FK column order corrected to `(assessment_id, source_extraction_id) → contract_version_risk_assessments(id, source_extraction_id)` (`fk_risk_evidence_assessment_extraction`, §4.3).
2. Cross-clause evidence schema completed: `clause_analysis_id` added to evidence; `(source_clause_id, clause_analysis_id) → contract_clauses(id, analysis_id)` and `(assessment_id, clause_analysis_id) → contract_version_risk_assessments(id, clause_analysis_id)` added; evidence-to-block extraction ownership retained; `source_clause_id` NULL iff own-clause (§2.3, §4.3, §6).
3. `superseded_by_id` and its self-referencing FK removed everywhere; ERD self-loop removed (§2.1, §3, §4.1, §5, §11).
4. Every composite FK rechecked for exact local/remote ordering against an existing or newly-declared unique constraint (§4.3 verification block); ERD, entity definitions, constraints, lifecycle, migration plan, test strategy, and acceptance checklist updated to match D1–D12.

All M1 requirements remain intact: eight categories/rules with provisional severities as review priorities only, distinct-evidence multi-category rule, Weak suppressed, bounded-Moderate cross-references (essential unresolved reference ⇒ no finding), immutable rerun assessments preserving history, original-text evidence provenance, append-only human decisions with no fabricated identity, and no aggregate numerical score.

M2 corrections complete. Stopping here to wait for approval before M3 or any implementation.
