# Phase 5 M1 — Ownership and Migration Consistency

## Summary

M1 is complete. Relationship ownership is enforced by composite foreign keys
at the database level on both SQLite and PostgreSQL. The schema is aligned
between the SQLAlchemy models and Alembic migrations, and the complete backend
suite passes.

```
281 passed, 5 skipped, 2 warnings
```

The 5 skipped tests are PostgreSQL integration tests that require a live
PostgreSQL database.

---

## 1. Ownership Enforcement

### Design

A relationship is owned by exactly one contract version. The relationship's
source clause, target clause, evidence span, and analysis must all belong to
that same version. This is enforced with composite foreign keys rather than
application-only checks or triggers.

```
contract_relationships
  (source_clause_id, contract_version_id)
      -> contract_clauses (id, contract_version_id)

  (target_clause_id, contract_version_id)
      -> contract_clauses (id, contract_version_id)

  (source_span_id, source_clause_id)
      -> contract_clause_source_spans (id, clause_id)

  (analysis_id, contract_version_id)
      -> contract_version_clause_analyses (id, contract_version_id)
```

Because the evidence span is tied to the source clause, and the source clause
is tied to the relationship's contract version, evidence cannot come from a
different clause or version. Cross-contract and cross-version relationships
are rejected by the database.

### Parent unique keys

Composite foreign keys require a unique parent key. The model and migration
add unique indexes:

- `uq_clause_id_contract_version` on `contract_clauses (id, contract_version_id)`
- `uq_clause_span_id_clause` on `contract_clause_source_spans (id, clause_id)`

Unique indexes are used instead of table-level unique constraints so SQLite
does not rebuild the parent tables while foreign-key enforcement is active.
The analysis parent key already existed as
`uq_clause_analysis_id_version` on
`contract_version_clause_analyses (id, contract_version_id)`.

### Foreign-key names

- `fk_relationship_source_clause_version`
- `fk_relationship_target_clause_version`
- `fk_relationship_source_span_clause`
- `fk_relationship_analysis_version`

### SQLite enforcement

SQLite only enforces foreign keys when `PRAGMA foreign_keys=ON` is set for each
connection. The application engine enables this automatically in
`app/db/session.py`, and the ownership tests enable it explicitly.

---

## 2. Model and Migration Alignment

| Feature | Model | Migration |
|---------|-------|-----------|
| `relationship_type` | `String(32)` + CHECK | `String(32)` + CHECK |
| `validation_status` | `String(16)` + default `pending` + CHECK | `String(16)` + server default `pending` + CHECK |
| `confidence` | `Float(nullable=True)` | `Float(nullable=True)` |
| `direction` | `String(16, nullable=True)` | `String(16, nullable=True)` (0015) |
| `detection_provenance` | `String(64, nullable=True)` | `String(64, nullable=True)` (0015) |
| `analysis_id` | composite FK to analysis/version | same |
| source/target ownership | composite FKs to clause/version | same |
| evidence ownership | composite FK to span/clause | same |
| duplicate prevention | unique `(contract_version_id, source_clause_id, target_clause_id, relationship_type)` | same |

Migration `0013_relationship_taxonomy` creates the relationship table and
backfills `contract_clauses.contract_version_id` from each clause's analysis.
Migration `0014_relationship_ownership_constraints` adds the parent unique
indexes and composite ownership FKs. Migration
`0015_relationship_detection_metadata` adds the nullable M2 detection metadata
columns without rebuilding the table, so ownership enforcement is unchanged.

### Safe migration behavior

Before adding the new constraints, `0014` verifies that existing relationship
rows are consistent. If any legacy row references a clause, evidence span, or
analysis outside its contract version, the migration stops with a clear error
instead of silently deleting or rewriting legal relationships. Valid legacy
data is preserved.

---

## 3. Negative Tests

`backend/tests/test_relationship_models.py` verifies database rejection of:

- source clause == target clause
- confidence outside `[0, 1]`
- invalid `relationship_type`
- invalid `validation_status`
- a target clause from another contract
- a target clause from another version of the same contract
- an analysis from another contract version
- an evidence span that belongs to a different clause

The valid counterpart is covered as well: same-version relationships with a
matching analysis and evidence span persist successfully.

---

## 4. Evidence Validation

Evidence provenance can be stored as `evidence_ref`, `source_span_id`, or both.
When `source_span_id` is present, the database requires:

1. the span exists,
2. the span belongs to the relationship's `source_clause_id`,
3. the source clause belongs to the relationship's `contract_version_id`.

Span offsets remain validated by
`ck_clause_span_offsets_valid: start_char >= 0 AND end_char > start_char`.
Source coordinates are preserved as zero-based Unicode code-point offsets into
the original extraction block text (inclusive start, exclusive end).

---

## 5. Verification Commands

```bash
# Relationship model and ownership tests
python -m pytest tests/test_relationship_models.py -v

# Relationship detection tests
python -m pytest tests/test_relationship_detection.py -v

# Migration upgrade/downgrade and metadata alignment
python -m pytest tests/test_relationship_migration.py -v
python -m pytest tests/test_clause_migration.py tests/test_risk_migration.py -v

# Complete backend suite
python -m pytest tests/ -q
```

Migration checks performed by the test suite include:

- `alembic upgrade head` on a fresh SQLite database
- upgrading from `0013` with valid pre-existing relationship data
- refusing to upgrade from `0013` with ownership-inconsistent data
- `alembic downgrade 0007_clause_segmentation`
- `alembic upgrade head`
- `alembic downgrade 0006_clause_knowledge_foundation`
- `alembic upgrade head`
- `alembic command.check(config)` with no autogenerate diffs

---

## 6. Scope

- M1 data model and ownership enforcement
- Additive M2 detection-metadata columns (`0015`) for schema alignment
- No changes to Phase 4 risk behavior
- No unrelated refactoring
- No commits, pushes, or deployments
