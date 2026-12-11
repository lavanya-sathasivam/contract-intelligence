# Phase 5 M2 — Relationship Detection Engine

## Summary

`app/relationship_detection.py` implements deterministic, evidence-backed
relationship detection over the M1 taxonomy. Detection runs against one clause
analysis, returns directed `DetectedRelationship` results, and can persist them
through the ownership constraints added in M1.

## Detection patterns

| Pattern | Relationship type | Provenance |
|---------|-------------------|------------|
| Explicit numbered cross-reference (`See Clause 2`) | `clause-to-clause` | `explicit_cross_reference` |
| Relative cross-reference (`above` / `below`) | `clause-to-clause` | `relative_cross_reference` |
| Dependency keyword | `dependency` | `keyword_match` |
| Conditional (`if` / `unless` / `provided that`) | `clause-to-condition` | `conditional_pattern` |
| Exception (`except` / `without`) | `exception` | `exception_pattern` |
| Amendment (`amend` / `variation` / `modification`) | `amendment` | `amendment_keyword` |
| Obligation (`shall` / `must` / `required to`) | `clause-to-obligation` | `obligation_keyword` |
| Consequence (`therefore` / `as a result`) | `clause-to-consequence` | `consequence_pattern` |
| Reference (`refers to` / `per`) | `reference` | `reference_pattern` |

Each result includes:

- directed source and target clause IDs
- relationship type
- direction (`forward` when the target follows the source in document order,
  `backward` when it precedes it)
- a human-readable explanation
- an evidence reference
- a source span when the source clause has provenance (the span always
  belongs to that source clause, satisfying the M1 ownership foreign key)
- confidence
- detection provenance

`confidence` is match strength on a `[0, 1]` scale. It is not a calibrated
probability. `direction` and `detection_provenance` are persisted in the
relationship row by migration `0015_relationship_detection_metadata`.

## Pipeline

```python
detected = detect_relationships(session, contract_version, analysis)
persisted = persist_detected_relationships(
    session, contract_version, detected, analysis.id
)
```

`run_detection_for_version(session, contract_version_id)` wraps both steps and
returns a summary.

### Analysis selection

- If an analysis is supplied, it must belong to the supplied contract version.
- Otherwise the latest completed analysis is used, falling back to the latest
  analysis of any status.
- If no analysis exists, detection returns an empty list. It does not create a
  fabricated empty analysis.

### Persistence

- Directions are normalized from clause order after all detectors run.
- Results are deduplicated by `(source, target, type)`, matching the database
  uniqueness rule.
- Existing rows for the version prevent duplicate inserts across runs.
- Persisted rows are always scoped to the supplied contract version and
  analysis, satisfying the M1 composite foreign keys.
- Direction, confidence, and detection provenance are stored on the row.

## Tests

`backend/tests/test_relationship_detection.py` covers:

- all eight detection patterns
- numbered and relative cross-references, including backward direction
- result metadata (direction, confidence, explanation, provenance)
- attaching and persisting owned source-span evidence
- persisting direction and detection provenance
- persistence and idempotency
- latest-completed-analysis selection
- empty-version behavior
- rejecting an analysis from another contract version
