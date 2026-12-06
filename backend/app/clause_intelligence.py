"""Deterministic clause hierarchy and taxonomy classification rules."""
import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from app.models.contract import (
    ClauseCategory,
    ClauseClassificationStatus,
    ClauseSegmentType,
    ContractClause,
    ContractStructureElement,
    StructureElementType,
)


CLAUSE_INTELLIGENCE_RULESET_VERSION = "1.0"


@dataclass(frozen=True)
class ClauseEnrichment:
    clause_id: int
    parent_clause_id: int | None
    hierarchy_level: int
    category: ClauseCategory
    classification_status: ClauseClassificationStatus
    classification_confidence: float
    classification_rule: str
    classification_evidence: str


_HEADING_ALIASES: dict[ClauseCategory, set[str]] = {
    ClauseCategory.DEFINITIONS: {"definitions", "defined terms"},
    ClauseCategory.PARTIES: {"parties", "the parties"},
    ClauseCategory.SCOPE_OF_SERVICES: {
        "scope of services", "scope of work", "services", "service description",
    },
    ClauseCategory.PAYMENT: {"payment", "payment terms", "fees and payment"},
    ClauseCategory.TERM_AND_RENEWAL: {
        "term and renewal", "term", "duration", "renewal",
    },
    ClauseCategory.TERMINATION: {"termination", "termination rights"},
    ClauseCategory.CONFIDENTIALITY: {"confidentiality", "confidential information"},
    ClauseCategory.INTELLECTUAL_PROPERTY: {
        "intellectual property", "intellectual property rights", "ip rights",
    },
    ClauseCategory.INDEMNIFICATION: {"indemnification", "indemnity"},
    ClauseCategory.LIMITATION_OF_LIABILITY: {
        "limitation of liability", "liability limitations",
    },
    ClauseCategory.WARRANTIES: {"warranties", "warranty"},
    ClauseCategory.REPRESENTATIONS: {"representations", "representations of the parties"},
    ClauseCategory.GOVERNING_LAW: {"governing law", "applicable law"},
    ClauseCategory.DISPUTE_RESOLUTION: {
        "dispute resolution", "resolution of disputes", "disputes",
    },
    ClauseCategory.FORCE_MAJEURE: {"force majeure"},
    ClauseCategory.ASSIGNMENT: {"assignment", "assignment and transfer"},
    ClauseCategory.DATA_PROTECTION: {
        "data protection", "privacy", "personal data", "data privacy",
    },
    ClauseCategory.NOTICES: {"notices", "notice"},
    ClauseCategory.MISCELLANEOUS: {"miscellaneous", "general provisions"},
    ClauseCategory.UNCLASSIFIED: {"unclassified"},
}


# Context rules require signals from at least two distinct groups. A lone word
# such as “payment” or “liability” never classifies a clause by itself.
_CONTEXT_GROUPS: dict[ClauseCategory, tuple[tuple[str, ...], ...]] = {
    ClauseCategory.DEFINITIONS: (
        ("means", "shall mean", "has the meaning"),
        ("defined term", "capitalized term", "term used in this agreement"),
    ),
    ClauseCategory.PARTIES: (
        ("between", "by and between"),
        ("party", "parties", "company", "customer", "supplier"),
    ),
    ClauseCategory.SCOPE_OF_SERVICES: (
        ("services", "service", "statement of work"),
        ("provide", "perform", "deliver", "scope"),
    ),
    ClauseCategory.PAYMENT: (
        ("payment", "pay", "invoice", "fees", "fee"),
        ("due", "days", "late", "interest", "amount"),
    ),
    ClauseCategory.TERM_AND_RENEWAL: (
        ("term", "period", "duration"),
        ("renew", "renewal", "extend", "extension"),
    ),
    ClauseCategory.TERMINATION: (
        ("terminate", "termination"),
        ("notice", "upon termination", "written notice", "cure period"),
    ),
    ClauseCategory.CONFIDENTIALITY: (
        ("confidential information", "confidentiality"),
        ("disclose", "protect", "use", "recipient"),
    ),
    ClauseCategory.INTELLECTUAL_PROPERTY: (
        ("intellectual property", "ip rights"),
        ("license", "ownership", "own", "work product"),
    ),
    ClauseCategory.INDEMNIFICATION: (
        ("indemnify", "indemnification", "indemnity"),
        ("claim", "claims", "losses", "third party", "defend"),
    ),
    ClauseCategory.LIMITATION_OF_LIABILITY: (
        ("liability", "liable"),
        ("aggregate", "cap", "indirect damages", "consequential", "limitation"),
    ),
    ClauseCategory.WARRANTIES: (
        ("warranty", "warranties", "warrants"),
        ("repair", "replace", "defect", "conform", "merchantable"),
    ),
    ClauseCategory.REPRESENTATIONS: (
        ("represent", "representation", "represents"),
        ("true and correct", "accurate", "as of the date", "disclosed"),
    ),
    ClauseCategory.GOVERNING_LAW: (
        ("governed by", "governing law"),
        ("laws of", "jurisdiction", "construed under"),
    ),
    ClauseCategory.DISPUTE_RESOLUTION: (
        ("dispute", "disputes"),
        ("arbitration", "mediation", "court", "resolve", "proceeding"),
    ),
    ClauseCategory.FORCE_MAJEURE: (
        ("force majeure", "beyond its reasonable control"),
        ("delay", "failure to perform", "interruption", "excused"),
    ),
    ClauseCategory.ASSIGNMENT: (
        ("assign", "assignment", "transfer"),
        ("consent", "prior written approval", "successor"),
    ),
    ClauseCategory.DATA_PROTECTION: (
        ("personal data", "personal information"),
        ("process", "controller", "processor", "privacy", "security measures"),
    ),
    ClauseCategory.NOTICES: (
        ("notice", "notices"),
        ("address", "delivered", "sent", "mail", "receipt"),
    ),
    ClauseCategory.MISCELLANEOUS: (
        ("entire agreement", "severability", "waiver", "counterparts", "amendment"),
        ("agreement", "provision", "written", "invalid", "executed"),
    ),
}

_NUMBER = re.compile(r"^(?P<number>\d+(?:\.\d+)*)$")
_PAREN_NUMBER = re.compile(r"^\((?P<marker>[a-z]+|\d+)\)$", re.IGNORECASE)
_ROMAN_MARKERS = {"i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x"}
_HEADING_PREFIX = re.compile(
    r"^(?:(?:article|section)\s+)?(?:\d+(?:\.\d+)*|[ivxlcdm]+(?=\s|[.):\-–—])|\([a-z0-9ivxlcdm]+\))\s*[.):\-–—]*\s*",
    re.IGNORECASE,
)
_TOKEN = re.compile(r"\b[a-z][a-z0-9'-]*\b", re.IGNORECASE)


def enrich_clauses(
    clauses: Sequence[ContractClause],
    structure_elements: Sequence[ContractStructureElement] = (),
) -> list[ClauseEnrichment]:
    """Return hierarchy and classification values without mutating ORM rows."""
    ordered = sorted(clauses, key=lambda clause: clause.source_order)
    if len({clause.id for clause in ordered}) != len(ordered):
        raise ValueError("Clause references are duplicated.")
    structure_parents = _structure_parent_map(ordered, structure_elements)
    roman_series = _has_roman_series(ordered)
    numeric_ids: dict[tuple[int, ...], int] = {}
    active_numeric_parent: int | None = None
    active_numeric_level = 0
    active_alpha: int | None = None
    alpha_group_parent: int | None = None
    alpha_group_level = 0
    active_roman_parent: int | None = None
    results: list[ClauseEnrichment] = []

    for clause in ordered:
        parent_id: int | None = None
        level = 0
        number = (clause.clause_number or "").strip()
        numeric = _NUMBER.fullmatch(number)
        parenthetical = _PAREN_NUMBER.fullmatch(number)

        if getattr(clause, "segment_type", ClauseSegmentType.CLAUSE) is ClauseSegmentType.UNASSIGNED:
            active_numeric_parent = active_alpha = active_roman_parent = None
            alpha_group_parent = None
        elif numeric:
            path = tuple(int(part) for part in numeric.group("number").split("."))
            if len(path) > 1:
                parent_id = numeric_ids.get(path[:-1])
                level = len(path) - 1
                active_numeric_parent = clause.id
                active_numeric_level = len(path) - 1
            else:
                active_numeric_parent = clause.id
                active_numeric_level = 0
            numeric_ids[path] = clause.id
            active_alpha = active_roman_parent = None
            alpha_group_parent = None
        elif parenthetical:
            marker = parenthetical.group("marker").casefold()
            is_roman = marker in _ROMAN_MARKERS and roman_series
            if is_roman and active_alpha is not None:
                parent_id = active_alpha
                level = alpha_group_level + 1
                active_roman_parent = active_alpha
            elif marker in _ROMAN_MARKERS and not roman_series:
                # A leading i/v/x marker can be a Roman numeral or an alphabetic
                # marker. Without a corroborating series, retain it as a root.
                active_alpha = active_roman_parent = None
                alpha_group_parent = None
            elif marker.isalpha() and not is_roman:
                if active_alpha is None:
                    alpha_group_parent = active_numeric_parent
                    alpha_group_level = active_numeric_level + (1 if active_numeric_parent else 0)
                parent_id = alpha_group_parent
                level = alpha_group_level
                active_alpha = clause.id
                active_roman_parent = None
            else:
                # A lone (i) could be alpha or Roman. Keep it root-level unless
                # a reliable sequence elsewhere in the same analysis disambiguates it.
                active_alpha = active_roman_parent = None
                alpha_group_parent = None
        else:
            structural_parent = structure_parents.get(clause.id)
            if structural_parent is not None:
                parent_id, level = structural_parent
            active_numeric_parent = active_alpha = active_roman_parent = None
            alpha_group_parent = None

        if parent_id is None and clause.id in structure_parents:
            parent_id, level = structure_parents[clause.id]

        category, confidence, rule, evidence = _classify(clause)
        results.append(
            ClauseEnrichment(
                clause_id=clause.id,
                parent_clause_id=parent_id,
                hierarchy_level=level,
                category=category,
                classification_status=(
                    ClauseClassificationStatus.UNCLASSIFIED
                    if category is ClauseCategory.UNCLASSIFIED
                    else ClauseClassificationStatus.CLASSIFIED
                ),
                classification_confidence=confidence,
                classification_rule=rule,
                classification_evidence=evidence,
            )
        )
    return results


def _has_roman_series(clauses: Sequence[ContractClause]) -> bool:
    markers = {
        match.group("marker").casefold()
        for clause in clauses
        if (match := _PAREN_NUMBER.fullmatch((clause.clause_number or "").strip()))
    }
    return "i" in markers and "ii" in markers


def _structure_parent_map(
    clauses: Sequence[ContractClause],
    elements: Sequence[ContractStructureElement],
) -> dict[int, tuple[int, int]]:
    elements_by_block: dict[int, list[ContractStructureElement]] = defaultdict(list)
    for element in elements:
        elements_by_block[element.source_block_id].append(element)
    mapped: dict[int, ContractStructureElement] = {}
    for clause in clauses:
        if getattr(clause, "segment_type", ClauseSegmentType.CLAUSE) is ClauseSegmentType.UNASSIGNED:
            continue
        spans = getattr(clause, "source_spans", ())
        if not spans:
            continue
        first_block_id = spans[0].source_block_id
        first_line = (clause.text.splitlines() or [clause.text])[0].strip()
        candidates = [
            element
            for element in elements_by_block.get(first_block_id, ())
            if element.element_type
            in {StructureElementType.SECTION, StructureElementType.SUBSECTION, StructureElementType.HEADING}
            and not element.uncertain
            and element.confidence >= 0.85
            and (
                (clause.clause_number and element.section_number == clause.clause_number)
                or _normal(element.text) == _normal(first_line)
                or (clause.heading and _normal(element.text) == _normal(clause.heading))
            )
        ]
        if len(candidates) == 1:
            mapped[clause.id] = candidates[0]
    clause_by_element = {element.id: clause_id for clause_id, element in mapped.items()}
    level_by_id = {clause.id: 0 for clause in clauses}
    result: dict[int, tuple[int, int]] = {}
    source_order_by_id = {clause.id: clause.source_order for clause in clauses}
    for clause_id, element in mapped.items():
        parent_clause_id = clause_by_element.get(element.parent_id)
        if (
            parent_clause_id is not None
            and parent_clause_id != clause_id
            and source_order_by_id[parent_clause_id] < source_order_by_id[clause_id]
        ):
            result[clause_id] = (parent_clause_id, level_by_id.get(parent_clause_id, 0) + 1)
            level_by_id[clause_id] = level_by_id[parent_clause_id] + 1
    return result


def _classify(clause: ContractClause) -> tuple[ClauseCategory, float, str, str]:
    if getattr(clause, "segment_type", ClauseSegmentType.CLAUSE) is ClauseSegmentType.UNASSIGNED:
        return (
            ClauseCategory.UNCLASSIFIED,
            0.0,
            "unassigned_segment",
            "The segment was retained as unassigned content, not a confirmed clause.",
        )

    heading = _normal(_HEADING_PREFIX.sub("", clause.heading or "").strip(" :.-–—"))
    if heading == "representations and warranties":
        return (
            ClauseCategory.UNCLASSIFIED,
            0.45,
            "ambiguous_combined_heading",
            "The heading combines Representations and Warranties; the single-category model cannot choose one safely.",
        )
    exact_matches = [
        category
        for category, aliases in _HEADING_ALIASES.items()
        if heading in aliases
    ]
    if len(exact_matches) == 1:
        category = exact_matches[0]
        return (
            category,
            0.97,
            "exact_heading",
            f"Heading matches the approved {category.value} label or alias: {clause.heading!r}.",
        )

    prefix_matches = [
        category
        for category, aliases in _HEADING_ALIASES.items()
        if any(heading.startswith(alias + " ") for alias in aliases)
    ]
    if len(prefix_matches) == 1:
        category = prefix_matches[0]
        return (
            category,
            0.88,
            "heading_prefix",
            f"Heading begins with a distinctive {category.value} label: {clause.heading!r}.",
        )

    text = clause.text.casefold()
    matched: list[tuple[ClauseCategory, tuple[str, ...]]] = []
    for category, groups in _CONTEXT_GROUPS.items():
        signals = tuple(
            next((phrase for phrase in group if _contains_phrase(text, phrase)), "")
            for group in groups
        )
        hits = tuple(signal for signal in signals if signal)
        if len(hits) >= 2:
            matched.append((category, hits))
    if matched:
        matched.sort(key=lambda item: (-len(item[1]), item[0].value))
        best_category, best_signals = matched[0]
        if len(matched) > 1 and len(matched[1][1]) == len(best_signals):
            candidates = ", ".join(item[0].value for item in matched if len(item[1]) == len(best_signals))
            return (
                ClauseCategory.UNCLASSIFIED,
                0.45,
                "ambiguous_context",
                f"Context signals overlap across categories: {candidates}.",
            )
        confidence = min(0.84, 0.70 + 0.07 * (len(best_signals) - 2))
        return (
            best_category,
            confidence,
            "multi_signal_context",
            f"Matched independent context signals: {', '.join(best_signals)}.",
        )
    return (
        ClauseCategory.UNCLASSIFIED,
        0.0,
        "insufficient_evidence",
        "No specific heading or combination of independent context signals matched.",
    )


def _normal(value: str) -> str:
    return " ".join(_TOKEN.findall(value.casefold()))


def _contains_phrase(text: str, phrase: str) -> bool:
    return re.search(r"\b" + re.escape(phrase) + r"\b", text) is not None
