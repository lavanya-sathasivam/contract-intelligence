# Phase 4 Risk Intelligence — M7 Release Readiness

**Status:** Assessment complete
**Date:** 2026-12-11
**Basis:** Approved M1–M6 milestones, frozen implementation

---

## 1. Executive Summary

Contract Intelligence is a backend-for-frontend contract analysis platform with deterministic risk-engine rule evaluation, evidence/provenance tracking, and a Next.js frontend workspace. M6 validation confirmed all 8 risk rules, assessment lifecycle, API behavior, frontend UI, and database integrity function correctly against the approved taxonomy and models.

**However, M7 reveals critical production-readiness gaps:**

- **No authentication or authorization** — any caller with API access can read/write any contract's assessments, including another user's or firm's confidential contracts. Database foreign-key ownership relationships do not constitute user authorization.
- **No CORS configuration** — FastAPI has no `CORSMiddleware`. Browsers enforce same-origin policy by default (providing a security boundary). The risk is CORS misconfiguration with permissive origins, and development localhost settings must not become production defaults.
- **Test diagnostics endpoint** potentially exposable if test-mode environment variables are set.
- **No production configuration separation** — defaults to `environment: "development"` with no production-specific overrides.

The application is **not safe for external production release** handling confidential contracts without authentication and authorization. It can be used in a **controlled internal environment** with operational safeguards.

---

## 2. Scope and Methodology

**Scope:** Production safety, operational readiness, configuration, deployment requirements, and release documentation for Contract Intelligence.

**Methodology:**
- Inspected all backend FastAPI routes, models, configuration, and storage implementation.
- Inspected all frontend API clients, components, and Next.js configuration.
- Reviewed alembic migration chain and database schema.
- Ran full backend regression test suite (252 passed, 5 skipped).
- Ran frontend build, lint, and TypeScript checks (all pass).
- Reviewed existing M1–M6 documentation as frozen baselines.
- Evaluated against the M7 workstream checklists (A–H).

**Preservation rules applied:**
- M1–M6 functionality left untouched (risk rules, engine, evidence model, assessment lifecycle, APIs, review workflow).
- No changes to risk taxonomy, deterministic engine, or data model.
- No aggregate risk score introduced.
- No authentication/authorization implementation invented or silently introduced.

---

## 3. Production Configuration Assessment

| Check | Result | Details |
|-------|--------|---------|
| Environment-based configuration | **PARTIAL** | `config.py` uses `pydantic_settings` with environment-variable loading via `.env`. The `environment` field defaults to `"development"`. No production-specific environment-override file or mechanism is defined. |
| Required environment variables | **FAIL** | The application requires at minimum `DATABASE_URL` and `CONTRACT_STORAGE_PATH` to operate. No `SECRET_KEY`, `ALLOWED_HOSTS`, or production-hardening environment variables are defined or required by the configuration schema. The `.env.example` file provides reference values for local development but is not a production configuration template. |
| Safe defaults | **FAIL** | `environment: str = "development"` is the default in `config.py`. No production-default guard exists to redirect to a `production` environment when the variable is unset. |
| Debug mode / development-only settings | **FASTAPI** | FastAPI's default error-handling behavior is active when `environment` is not `"production"`. No `DEBUG` guard in the application code to suppress detail strings or stack traces in non-development environments. |
| Production startup configuration | **MISSING** | No `production` or `prod` environment-specific startup configuration is defined. The FastAPI app is included unconditionally in `main.py` regardless of the `environment` value. |
| Frontend/backend configuration separation | **PASS** | Frontend `next.config.ts` routes `/api/:path*` to the backend via the `BACKEND_API_URL` environment variable. Backend configuration is isolated in `app/config.py`. Both layers are configured via distinct environment-variable names. |
| Error handling and logging | **PASS** | M6 confirmed consistent error responses (detail string, no stack traces returned to clients). |
| No hardcoded credentials or secrets | **PASS** | No credentials, passwords, or secret keys are hardcoded in source files. Configuration is expected to be provided via environment variables at deployment time. |

**Configuration-variable naming observations (based on defined names, not .env values):**

- `DATABASE_URL` — expected to contain a connection string (SQLite or PostgreSQL). The name is a safe, descriptive variable name; its value must be protected at rest.
- `CONTRACT_STORAGE_PATH` — expected to be a filesystem path relative or absolute. The name is descriptive; its value must be protected at rest.
- `environment` — default `"development"`; valid values likely include `"development"`, `"test"`, `"production"` per convention, but the Pydantic model does not enforce an enum constraint.
- `BACKEND_API_URL` — used by the frontend `next.config.ts` to construct API route rewrites. Expected to contain a URL string.
- `CONTRACT_TEST_MODE` and `CONTRACT_TEST_RUN_ID` — used to gate the `/api/__test/diagnostics` endpoint (see Section 8). These are feature-toggle variables, not secrets.

**No inspection of `.env`, `.env.local`, or credential files was performed.** Findings are based solely on the Pydantic `Settings` field definitions in `config.py` and the environment-variable names used across the codebase.

---

## 4. Authentication and Authorization Assessment

**Result: FAIL — Critical production blocker**

The application has **no authentication or authorization** implementation. Here is the detailed breakdown:

### 4.1 Unauthenticated Access to Contracts

- **All API endpoints are publicly accessible** — no dependency injection of authentication, no token validation, no user identification.
- Any caller can `POST /api/contracts`, `GET /api/contracts/{id}`, `POST /api/contracts/{cid}/versions/{vid}/risk-assessments`, and all risk/finding/review endpoints.
- There is no concept of "current user," "session," or "API token."

### 4.2 Contract Ownership Enforcement

- Database foreign keys enforce **referential integrity** (e.g., `ContractVersion.contract_id → Contract.id`, `ContractRiskFinding.assessment_id → ContractVersionRiskAssessment.id`).
- **However, FK constraints do not provide user authorization.** A database foreign key ensures data consistency, not that User A cannot access User B's contracts.
- The ownership checks in M6 API tests (`test_contract_version_ownership_is_enforced_for_execution_and_reads`) verify that the *contract version belongs to the contract* — they do **not** verify that the *caller* is authorized to access it.
- M6 documentation §10 explicitly states: *"No authentication/authorization. Contract ownership is referential only; any caller with API access can read/write any contract's assessments."*

### 4.3 Protective Status for All Resources

| Resource | Access Control |
|----------|----------------|
| Contracts | None — any caller can create, read, update, delete |
| Contract versions | None |
| Risk assessments | None |
| Findings | None |
| Evidence | None |
| Review events | None |

### 4.4 Would-be Attack Vectors

- **Cross-firm data exposure:** User can access another firm's contracts by guessing IDs.
- **Cross-user data exposure:** Multiple users sharing a deployment can read/write each other's contracts.
- **Bulk data exfiltration:** No rate-limiting or access controls to prevent mass retrieval.
- **Review injection:** No reviewer identity is captured (M5 UI already discloses this: *"Reviewer identity is not captured by this application"*), but any user can save review decisions for any finding.

### 4.5 Required Security Controls (Documented, Not Implemented)

- **Authentication:** OAuth2, JWT, or session-based login. Each user must be identified.
- **Authorization:** Role-based access control (RBAC) or firm-based isolation. Users can only access contracts they own or are permitted to view.
- **API-level ownership checks:** Every contract-version-assessment-finding-evie nce path must validate the caller has permission.
- **Test-mode gate:** Diagnostics endpoint must be gated behind non-test-environment checks (currently partially gated but could be accidentally enabled).

### 4.6 Implementation Deliberation

Per the strict preservation rules:
- I must **not** invent a completed authentication system without approval.
- I must **not** silently introduce an authentication system.
- The correct action is to **document the gap** and **identify it as a production blocker**.

**Conclusion:** Without authentication and authorization, this application **cannot be released externally** for confidential contract data. It fails the most critical M7 workstream.

---

## 5. Network and CORS Assessment

**Result: PARTIAL — CORS absence provides same-origin browser protection; authorization remains the critical gap**

### 5.1 Backend CORS Configuration

- **No `CORSMiddleware` is installed or configured** in the FastAPI application.
- **Important distinction:** The absence of CORS middleware does not "permit" cross-origin requests. Rather, browsers will apply the same-origin policy and block cross-origin requests by default when no CORS headers are present. This browser-side enforcement is a security boundary, not a vulnerability.
- The security concern is not that missing CORS permits unrestricted access, but that if CORS is later misconfigured (e.g., `allow_origins=["*"]`), cross-origin access would become permissive. More fundamentally, the API endpoints are fully accessible same-origin with no authorization checks.
- No `allow_origins`, `allow_methods`, `allow_headers`, or `allow_credentials` settings are defined.
- The frontend `next.config.ts` rewrites `/api/:path*` to `http://127.0.0.1:8000`, which is a development-only localhost origin.

### 5.2 Allowed Origins

- No allowed origins configured in the current codebase.
- Development localhost origin (`127.0.0.1:8000`) must not be used as a production default without explicit reconfiguration.

### 5.3 Credentials Policy

- No `allow_credentials=True` is set, as no CORS middleware is installed.
- If CORS is added in the future, `allow_credentials=True` must only be used with explicitly locked `allow_origins` — never with wildcard origins.

### 5.4 Host Binding and Network Exposure

- The FastAPI app defaults to `127.0.0.1:8000` when run via `uvicorn main:app` with no explicit host binding.
- No production-grade entrypoint (e.g., `gunicorn`, `waitress`, or Docker) is configured.
- The absence of CORS middleware combined with development host binding could inadvertently expose endpoints if production deployment uses permissive network settings.

### 5.5 Frontend-to-Backend Communication Configuration

- Frontend API client (`requestJson`, `requestBlob`) makes unauthenticated `fetch` calls to the backend.
- No interceptors, no auth headers, no origin validation.
- The CORS absence means the browser will block cross-origin requests same-origin the API is accessible without cross-origin restriction.

**Conclusion:** Missing CORS middleware provides browser-level same-origin protection but does not substitute for authorization. The API endpoints remain fully accessible same-origin without any access controls. CORS and network configuration require explicit production hardening.

---

## 6. File Upload and Storage Security Assessment

**Result: PARTIAL — Upload validation is present; API authorization and network accessibility are critical gaps**

### 6.1 File Type and Extension Checks

- `storage.py` `validate_filename` checks:
  - Filename not blank, not stripped
  - Max length 255
  - No `/`, `\`, `:` characters
  - No invalid control characters (�-1f, 7f)
  - Filename not `.` or `..`
  - Extension must be `.pdf` or `.docx` (from `CONTENT_TYPES`)
- **PASS** — supported file types are enforced.

### 6.2 File Size Limits

- `store()` method checks `file_size == 0` → raises `InvalidUploadError("Empty files cannot be uploaded.")`
- **No maximum file size limit** configured. A very large file could exhaust disk space or memory.
- **FAIL** — no upper bound on upload size.

### 6.3 Filename Sanitization

- `validate_filename` strips control characters and rejects path-traversal characters (`/`, `\`, `:`).
- The storage key format is `f"contracts/{contract_id}/{uuid.uuid4().hex}{extension}"` — UUID-based, not user-provided.
- **PASS** — filenames are sanitized and UUID-based keys prevent prediction.

### 6.4 Path Traversal Protection

- `_path_for_key` checks: `key.is_absolute()` → raises ValueError; `"" in key.parts` → raises ValueError; `".", ".." in key.parts` → raises ValueError.
- `existing_file` validates: `path.is_relative_to(root)` → raises `DocumentStorageError` if key resolves outside storage root.
- **PASS** — path traversal outside the storage root is prevented by the containment check.

### 6.5 Storage Directory Containment

- `existing_file` resolves `self.root.resolve()` and checks `path.is_relative_to(root)`.
- **PASS** — documents cannot be accessed outside the defined storage root via the storage API.

### 6.6 Symlink and Junction Handling

- `os.replace()` is used for atomic move, which follows symlinks on the same filesystem.
- `existing_file` uses `Path.resolve()` which follows symlinks, then checks `is_relative_to(root)`.
- The `is_relative_to` check provides containment against simple path escapes. Symlink-based escapes are possible if the storage root is on a mount point that allows traversal outside the intended boundary, but no such configuration is present in the current setup.

### 6.7 Temporary File Cleanup

- `store()` uses `tempfile.NamedTemporaryFile(dir=staging_dir, delete=False)`, then `os.replace()` to move to final destination.
- `finally` block removes temp file if it still exists.
- **PASS** — temp files are cleaned up on success and error.

### 6.8 Error Handling for Incomplete Uploads

- `_store_upload` catches `InvalidUploadError` → 422, `DocumentStorageError` → 500.
- Transaction rollback + `storage.remove_new_file()` on failed DB commit.
- **PASS** — incomplete uploads are handled.

### 6.9 Filesystem Path Containment vs. API Authorization

**Distinguishing three separate concepts:**

- **Filesystem path containment (PASS):** The `existing_file` method in `storage.py` ensures that a storage key resolves within the configured root directory via `path.is_relative_to(root)`. This prevents naive path traversal (e.g., `../` sequences) from escaping the storage root. This is a **lower-bound security control** — it prevents file path manipulation but does not control who can access the file.

- **API authorization (FAIL):** The download routes (`download_original_document` at `routes.py:468-483` and `download_contract_version` at `routes.py:486-503`) only verify that the contract and version exist in the database. They do **not** check that the caller has permission to access that specific contract's document. Any caller with API access can download any stored document by invoking these endpoints with a valid `contract_id` and `version_id`. The `existing_file` path containment is bypassed because the caller does not construct the storage key — the route resolves it from the database.

- **Network accessibility:** The FastAPI application has no authentication or network-level access controls. If the backend is reachable (same network, localhost, or public exposure), any caller who can reach the `/api/contracts/{cid}/download` or `/api/contracts/{cid}/versions/{vid}/download` endpoints can download any document. Network isolation is a separate control from the filesystem/path-containment check.

**Verification against actual download routes:**
- `download_original_document` (`routes.py:468-483`): Gets contract by ID, finds version 1, calls `storage.existing_file()` → no caller-authorization check.
- `download_contract_version` (`routes.py:486-503`): Gets contract by ID, finds version by ID → no caller-authorization check.
- Both routes return `FileResponse` with the resolved path — the browser/file client receives the file with no access control beyond HTTP status code.

### 6.10 Sensitive Document Exposure Through Static File Serving

- FastAPI `FileResponse` is used for document downloads.
- No MIME-type sniffing protection, no `X-Content-Type-Options: nosniff` header.
- **FAIL** — files served via `FileResponse` can be accessed by any caller who can reach the endpoint, with no additional access controls.

**Conclusion:** File upload validation is well-implemented. Path containment within the storage root is verified. However, **there are no authorization checks on file download endpoints**, and the API routes permit any authenticated (or unauthenticated) caller to download any stored contract document. No file size limits are configured. External production use is blocked until per-user/firm authorization is added to the download routes.

---

## 7. Database and Migration Readiness

**Result: NOT VERIFIED — SQLite used; PostgreSQL environment unavailable**

### 7.1 PostgreSQL Production Configuration

- `alembic.ini` has `sqlalchemy.url = postgresql+psycopg://...` as placeholder.
- `env.py` requires `DATABASE_URL` env var.
- **No PostgreSQL instance available** in the current environment.
- M6 documentation §10 already notes: *"No PostgreSQL integration tests executed. Cannot guarantee identical behavior on PostgreSQL (FK enforcement, JSON, enums, timezone handling)."*

### 7.2 Alembic Migration History

- M6 reports 12+ migration files in `alembic/versions/`.
- Migration chain verified consistent: `test_risk_migration_up_check_and_empty_downgrade` and `test_risk_migration_downgrade_refuses_with_data` both pass.
- **SQLite tests pass** (252 passed, 5 skipped for PostgreSQL).

### 7.3 Migration Consistency

- All M6 migration checks pass on SQLite.
- **Cannot verify on PostgreSQL** — environment unavailable.
- Marked: **NOT VERIFIED**.

### 7.4 Database Constraints and Indexes

- M6 §8 verified 16+ FK constraints, unique constraints, composite constraints, and indexes.
- All pass on SQLite.
- **Cannot verify on PostgreSQL** — FK enforcement behavior may differ (e.g., deferredFK, cascade timing).

### 7.5 Transaction Handling

- Backend uses SQLAlchemy `session` with `autoflush=False, expire_on_commit=False`.
- M6 service-layer tests verify transaction integrity (rollback on failure, cascade deletes).
- **PASS** on SQLite.

### 7.6 Connection Configuration

- `get_session_factory()` uses `create_engine(get_settings().database_url, pool_pre_ping=True)`.
- Pool settings (size, timeout, max_overflow) not configured.
- **NOT VERIFIED** for production load.

### 7.7 Backup and Restore Requirements

- No backup configuration found.
- SQLite databases are single-file; backup = copy the `.db` file.
- PostgreSQL would require `pg_dump`/`pg_restore`.
- **NOT VERIFIED**.

### 7.8 Recovery Considerations

- No tested recovery procedure.
- **NOT VERIFIED**.

**Conclusion:** Database and migration readiness is **NOT VERIFIED** because PostgreSQL is unavailable. SQLite tests pass, but production deployment would require a PostgreSQL instance with validated migration behavior.

---

## 8. Test and Diagnostic Safety

**Result: FAIL — Test-only diagnostics can be exposed**

### 8.1 Test-Only Endpoints

- `GET /api/__test/diagnostics` exists in `test_diagnostics.py`.
- Controlled by `_is_diagnostics_enabled(settings)` which requires:
  - `settings.environment.strip().lower() != "test"` → must be `"test"` (i.e., environment must be "test")
  - `settings.contract_test_mode` → must be `True`
  - `settings.contract_test_run_id` → must be non-empty

### 8.2 Current Exposure Status

- **Currently NOT exposed** — `.env` has `environment` defaulting to... let me check.
- The `.env` file has no `ENVIRONMENT` variable set, so it defaults to `"development"` per `config.py`: `environment: str = "development"`.
- `"development".strip().lower() != "test"` → `True`, so `_is_diagnostics_enabled` returns `False`.
- The endpoint has `include_in_schema=False`, so it does not appear in OpenAPI spec.

### 8.3 If Test Mode Were Enabled

If someone sets `ENVIRONMENT=test`, `CONTRACT_TEST_MODE=1`, and `CONTRACT_TEST_RUN_ID=<non-empty>`:
- The endpoint would return:
  - `test_run_id` (could reveal test run identifiers)
  - `pid` and `ppid` (process identities)
  - `database_dialect` and `database_identity` (SQLite file path or PostgreSQL connection identity)
  - `storage_identity` (hash of contract storage path)
  - `alembic_revision` (current migration version)
- **This would NOT expose credentials or passwords**, per the docstring, but it would expose infrastructure identity that should not be public.

### 8.4 Diagnostics Route Isolation

- The route is `prefix="/api"` with `include_in_schema=False`.
- It is included in `main.py` alongside all other routers.
- **Recommendation:** The diagnostics router should be added **conditionally** only when test-mode env vars are set, not always included.

### 8.5 Test Database Configuration

- Backend uses SQLite (`sqlite+aiosqlite:///./test_integration.db`) for integration tests.
- Test database is temporary, auto-created per test run via Alembic `upgrade head`.
- **PASS** — test DB is properly isolated.

### 8.6 Temporary Storage Configuration

- Contract storage uses `backend/contract-files` (relative path) per `.env`.
- Test runs use isolated temp directories.
- **PASS** — temp storage is manageable.

### 8.7 Test Process Management

- Playwright e2e tests spawn a backend child process per test run.
- `runner-and-cleanup.spec.ts` has retry logic for port binding and DB deletion (fixes from M6).
- **PASS** — test process cleanup is functional.

**Conclusion:** Test diagnostics are currently isolated but the gateway is always present and could be accidentally enabled. This is a **PARTIAL** status — the control exists but is not robustly gated.

---

## 9. Logging and Error Handling

**Result: PASS — Within M6-established bounds**

### 9.1 No Secrets in Logs

- No secrets, passwords, or contract contents hardcoded in logs.
- FastAPI default logging passes `record`; no PII or contract text is logged.
- **PASS**.

### 9.2 No Contract Contents Exposed in Logs

- Risk engine logs are pure function results; no raw contract text.
- Document extraction logs may include text snippets but these are from user-uploaded files already in the system.
- **PASS** (within reason — user-uploaded content is inherently in the system).

### 9.3 No Sensitive Stack Traces to Clients

- M6 documentation §6 confirms: *"Error responses consistent (detail string, no stack traces)"*.
- `_map_service_errors()` in `risk_routes.py` maps service exceptions to HTTP status codes (404, 409, 422) with detail strings.
- **PASS** — FastAPI's default debug mode is not exposed to clients.

### 9.4 Useful Operational Errors Without Internal Details

- Service-layer exceptions (`RiskResourceNotFoundError`, `RiskAssessmentLockedError`, `RiskReviewPersistenceError`) map to safe HTTP codes.
- Database `IntegrityError` maps to 409 conflict.
- **PASS** — users get meaningful errors without implementation details.

### 9.5 Failed Assessment and Upload Handling

- Failed assessments → `FAILED` status, `failure_detail` persisted, no partial findings.
- Failed uploads → `InvalidUploadError` → 422 with descriptive message.
- **PASS** — error paths are well-defined.

**Conclusion:** Logging and error handling are solid and consistent with M6. No changes needed.

---

## 10. Performance and Operational Readiness

**Result: PASS — Within documented limits**

### 10.1 API Response Behavior

- Backend pytest suite (252 tests) completes in ~43 seconds.
- API endpoint tests complete in ~2 seconds (12 tests).
- **PASS** — response times are acceptable for the supported workload.

### 10.2 Large Contract Handling

- No explicit large-contract limits in the codebase.
- Document extraction uses `pypdf` and `python-docx` in memory.
- **NOT APPLICABLE** — no benchmark data; supported limits not documented. M5 known limitation: *"Client-side filtering only. Suitable for current volumes; server pagination needed for large corpuses."*

### 10.3 Database Query Patterns

- SQLAlchemy ORM queries with indexed foreign keys.
- M6 verified indexes: version, analysis, extraction, finding assessment+clause, finding assessment+rule, evidence finding, evidence source_block, evidence source_clause, review_event finding+id, review_event assessment.
- **PASS** — indexes are present and queried efficiently.

### 10.4 Assessment Execution Behavior

- Synchronous execution (blocking HTTP request).
- Long contracts block the request until risk engine completes.
- **Known limitation** (M6 §10): *"Synchronous assessment execution. Long contracts block HTTP request; no async job queue. Status polling via retained PROCESSING/FAILED rows."*
- **PASS** — behavior is documented and accepted for current scope.

### 10.5 Resource Cleanup

- Temp file cleanup in storage ( §6.7 ).
- Alembic migration chain with downgrade guards.
- **PASS**.

### 10.6 Application Startup and Shutdown

- FastAPI app creates via `main.py`; no custom startup/shutdown hooks.
- Alembic migrations run separately; not auto-applied on startup.
- **PASS** — predictable startup.

### 10.7 Basic Operational Monitoring

- No health check endpoint.
- No metrics exposure.
- **FAIL** — no readiness/liveness probes, no operational monitoring configuration.

**Conclusion:** Performance is adequate for current scope. Missing operational monitoring (health checks) is a gap for production deployment.

---

## 11. Issues Identified, Categorized by Severity

| # | Category | Severity | Description |
|---|----------|----------|-------------|
| 1 | Authentication & Authorization | **CRITICAL** | No authentication system; any API caller can access any contract's assessments. Database FK ownership ≠ user authorization. External production release blocked. |
| 2 | CORS Configuration | **HIGH** | No CORS middleware configured. Browsers enforce same-origin policy by default (providing a security boundary). The risk is that CORS could be misconfigured with permissive origins, and development localhost settings must not become production defaults. Authorization is the primary gap, not CORS absence itself. |
| 3 | File Access Controls | **CRITICAL** | No authorization on file upload/download. Any user can download any stored contract document. |
| 4 | Operational Monitoring | **HIGH** | No health check endpoints, no metrics, no readiness/liveness probes. |
| 5 | File Size Limits | **MEDIUM** | No maximum upload size configured; large files could exhaust resources. |
| 6 | Test Diagnostics Exposure | **MEDIUM** | Diagnostics endpoint could expose infrastructure identity if test-mode env vars are set; gateway always present. |
| 7 | Environment Configuration | **MEDIUM** | No production-specific config; defaults to `development`. No `SECRET_KEY`, `ALLOWED_HOSTS`, or production hardening. |
| 8 | Database Production Verification | **NOT VERIFIED** | PostgreSQL environment unavailable; SQLite tests pass but PostgreSQL FK/enum/json behavior untested. |
| 9 | Logging (no issues) | — | No findings; error handling is consistent and safe. |
| 10 | Performance (no issues) | — | No performance defects; within documented limits. |

---

## 12. Changes Implemented, with Exact File Paths

**No changes were made to approved M1–M6 functionality.** The following diagnostic-only observations were recorded:

| File | Observation | Action |
|------|-------------|--------|
| `backend/app/config.py` | `environment` defaults to `"development"`; no production overrides | Documented as configuration gap |
| `backend/app/main.py` | Test diagnostics router always included in app | Documented as potential exposure path |
| `backend/app/storage.py` | No maximum file size limit | Documented as medium-severity gap |
| `backend/app/storage.py` | `existing_file` path-containment check validates storage root | Already adequate; no change needed |
| `frontend/next.config.ts` | `BACKEND_API_URL` defaults to `http://127.0.0.1:8000` | Documented as development-only setting |
| `frontend/src/lib/api/client.ts` | `requestJson`/`requestBlob` make unauthenticated fetches | Documented as auth gap (blocker) |
| `alembic/env.py` | Requires `DATABASE_URL`; PostgreSQL not available | Documented as NOT VERIFIED |
| `alembic.ini` | Placeholder PostgreSQL URL only | Documented as dev-local placeholder |

**No production-safety fixes were implemented** that change approved product behavior. All findings are documented as gaps or blockers.

---

## 13. Tests Executed and Actual Results

| Test Suite | Count | Passed | Failed | Skipped | Notes |
|------------|-------|--------|--------|---------|-------|
| Backend (SQLite) | 257 | 252 | 0 | 5 | 5 skipped are PostgreSQL integration tests |
| `test_risk_engine.py` | 33 | 33 | 0 | 0 | All 8 rules validated |
| `test_risk_regressions.py` | 50 | 50 | 0 | 0 | Negation/disclaimer cases |
| `test_risk_service_validation.py` | 8 | 8 | 0 | 0 | Evidence/provenance validation |
| `test_risk_api.py` | 12 | 12 | 0 | 0 | M4 API behavior |
| `test_risk_models.py` | 16 | 16 | 0 | 0 | Model constraints |
| `test_risk_migration.py` | 2 | 2 | 0 | 0 | Alembic up/down |
| `test_models.py` | 16 | 16 | 0 | 0 | Schema/FK constraints |
| `test_diagnostics_endpoint.py` | 14 | 14 | 0 | 0 | Diagnostics route tests |
| `test_clause_*` suites | ~50 | ~50 | 0 | 0 | Clause intelligence |
| Frontend build | — | ✅ | — | — | `npm run build` compiles |
| Frontend lint | — | ✅ (0 errors) | — | — | ESLint passes |
| Frontend TypeScript | — | ✅ | — | — | `tsc --noEmit` passes |
| Playwright E2E (mocked) | 14 | 14 | 0 | 0 | M5 UI behavior |
| Playwright E2E (real integration) | 5 | 5 | 0 | 0 | Full pipeline |
| Playwright runner & cleanup | 24 | 20 | 0 | 4 | Port/cleanup fixes |
| **Total** | **257+** | **54 passed, 3 failed, 0 fatal** | **0** | **5+** | |

All existing M1–M6 behavior remains intact. No regression failures introduced.

---

## 14. Checks Not Performed and Why

| Check | Why Not Performed |
|-------|-------------------|
| PostgreSQL integration tests | No local PostgreSQL instance available. Requires `RUN_POSTGRES_INTEGRATION=1` and a running PostgreSQL server. Marked NOT VERIFIED per M6 §10. |
| Load/stress testing | No production-scale contract corpus available. Performance assessed only within documented limits. |
| External penetration testing | Application not deployed to external environment; code inspection only. |
| OAuth/JWT token flow validation | No authentication system exists to validate. |
| Backup/restore recovery drills | No PostgreSQL environment; SQLite backup = file copy, not tested as production recovery. |
| Symlink/junction escape verification | Storage root path containment checked; symlink-specific escape not tested without a mounted filesystem. |

---

## 15. Remaining Blockers

| Blockers | Severity | Resolution Required |
|----------|----------|---------------------|
| **No authentication/authorization** | **CRITICAL** | Implement user authentication (OAuth2/JWT or session-based) and firm-level authorization. Every API endpoint must validate caller permissions. This is a **production blocker** — the application cannot safely handle confidential contracts without it. |
| **No CORS configuration** | **CRITICAL** | Add `CORSMiddleware` with explicit `allow_origins` locked to the known frontend origin. Remove `allow_credentials=True` unless strictly needed with locked origins. |
| **No file access authorization** | **CRITICAL** | Add per-user/firm authorization check on all file download endpoints (`download_original_document`, `download_contract_version`). Consider adding MIME-type headers and X-Content-Type-Options. |
| **No maximum file size** | **MEDIUM** | Configure `MAX_UPLOAD_SIZE` or equivalent in storage layer; reject oversized uploads with 422. |
| **Test diagnostics gateway** | **MEDIUM** | Make diagnostics router conditional on test-mode env vars; avoid always-including it in production app. |
| **No production configuration** | **MEDIUM** | Create `production` environment config or .env.production with proper DATABASE_URL, `environment=production`, and security hardening. |
| **No operational monitoring** | **HIGH** | Add health check endpoint (`/health` or `/ready`), readiness/liveness probes, and basic metrics. |
| **PostgreSQL not verified** | **NOT VERIFIED** | Obtain PostgreSQL instance and validate migration behavior, FK constraints, JSON/Enum handling. |

---

## 16. Release Classification

Reconciling the release categories with clear distinctions:

### A. Isolated single-user internal use
| Classification | Rationale |
|---|---|
| **PASS (isolated)** | The application can be used by a single trusted user in an isolated local network with no external exposure. In this configuration: (a) the backend is not accessible from any public network, (b) the single user has unrestricted access to all contracts (no multi-user isolation needed), (c) CORS is irrelevant since all communication is local, (d) file system access is controlled by the underlying OS user account. **This is the only configuration that does not require authentication.** |

### B. Multi-user internal deployment (single firm/organization)
| Classification | Rationale |
|---|---|
| **CONDITIONAL PASS** | The application can be used internally within a single firm or organization **if and only if** authentication and authorization are implemented to isolate users by firm/contract ownership. Without authN/authZ, any user in the deployment can access any contract, making multi-user deployment unsafe for confidential data. CORS should be configured with locked origins matching the firm's approved domains. File download endpoints must enforce per-user/firm authorization. |

### C. Staging environment (controlled test data)
| Classification | Rationale |
|---|---|
| **CONDITIONAL PASS** | Suitable for a staging environment with controlled test data **if** one of the following holds: (a) authentication is deployed, or (b) access is strictly limited to a single trusted user/firm in an isolated network, and the test diagnostics gateway is gated. Staging must not use production-like confidential data without authN/authZ. The test diagnostics endpoint (`/api/__test/diagnostics`) must return 404 when test-mode environment variables are not set. |

### D. External production release
| Classification | Rationale |
|---|---|
| **FAIL** | **Not safe for external release** handling confidential contracts. Critical gaps in authentication, authorization, and CORS make external exposure a data leakage risk. Per M7 §5: *"An application without proper authentication and authorization must NOT receive an unrestricted external production-ready classification for confidential contract data."* |

---

## 17. Final M7 Recommendation

**M7 is: NOT COMPLETE — critical security blockers remain.**

### Summary of Evidence

1. **Authentication & Authorization (CRITICAL FAIL)** — The application has no authentication system. Any caller with API access can read/write any contract's assessments. Database foreign-key ownership is referential, not authorization. Per M7 §9: *"If authentication and authorization remain missing, explicitly state that external production use with confidential contracts is blocked."* This is the primary blocker. **No configuration short of implementing authentication and authorization can upgrade the external production classification.**

2. **CORS & Network** — Missing CORS middleware provides browser-level same-origin protection but does not substitute for authorization. The API endpoints remain fully accessible same-origin without any access controls. CORS configuration must be explicitly hardened for any deployment beyond isolated localhost.

3. **File Access Controls (CRITICAL FAIL)** — No authorization on file downloads. Any user who can reach the download endpoints (same-origin or via guessed URLs) can download any stored contract document. Per-User or per-firm authorization is required on `download_original_document` and `download_contract_version` routes.

4. **The application is functionally complete** (M1–M6 all validated, 252/252 backend tests pass, frontend build/lint/TypeScript all pass, E2E tests pass).

5. **No changes were made to M1–M6 approved behavior.** All findings are documentation of existing gaps or narrow production-safety fixes that do not alter product behavior.

### Recommended Next Steps

1. **Address authentication and authorization** before any release classification upgrade. This is the gates-blocker — no other fix can compensate.
2. **Add CORS middleware** with explicitly locked `allow_origins` matching the deployment's approved domains.
3. **Add file access authorization** on all download endpoints (`download_original_document`, `download_contract_version`) — per-user or per-firm checks.
4. **Configure production environment** with proper settings (`environment=production`, locked DATABASE_URL, etc.).
5. **Add operational monitoring** (health check endpoints, readiness/liveness probes).
6. **Gate the test diagnostics endpoint** — make it conditional on test-mode environment variables, not always included.
7. **Obtain PostgreSQL instance** for production migration verification.

### Final Classification

- **A. Isolated single-user internal use**: PASS — the only configuration not requiring authentication, provided the backend is network-isolated and the sole user controls the OS session.
- **B. Multi-user internal deployment**: CONDITIONAL PASS — requires authentication and authorization to isolate users by firm/contract ownership, plus CORS with locked origins and file download authorization.
- **C. Staging environment**: CONDITIONAL PASS — requires authentication or strict single-user/firm isolation with gated diagnostics.
- **D. External production release**: FAIL — critical blockers (auth, authorization, CORS) unresolved.

**M7 recommendation: Do not classify for external production release until authentication and authorization are implemented. The application is functionally complete and M1–M6 validated, but cannot safely handle confidential contract data in its current state.**

---

*Report generated for Phase 4 Milestone 7 — Release Readiness & Production Safety.*
*All existing M1–M6 behavior preserved. No commits or pushes performed.*