# Phase 4 Risk Intelligence — M1 Taxonomy and Rule Specification

**Status:** Proposed for product approval  
**Taxonomy version:** `risk-taxonomy/1.0`  
**Rule catalog version:** `risk-rules/1.0`  
**Scope:** Planning/specification only. No runtime risk findings are produced by M1.

## Design basis

Phase 3 supplies the intended substrate: immutable contract versions; extracted blocks; normalized text; clause segmentation, hierarchy and deterministic classification; clause source spans tied to original extraction blocks; versioned analysis/ruleset metadata; and append-only lawyer review events kept separate from automated clause data. Risk assessment should consume a completed clause analysis for one exact contract version and retain direct source-block/span provenance. It should not infer evidence from a clause label alone. Rules are deterministic, local, explainable and versioned; the initial ruleset uses no LLM or external AI provider.

## 1. Approved taxonomy proposal

Categories group observable provision types. A category is not a judgment that a provision is adverse. Multiple categories may apply to one clause when distinct evidence supports each; do not force a single category.

| Category | Purpose | Observable contractual features | Detection boundaries | Illustrative examples |
|---|---|---|---|---|
| Liability & Exclusions | Describe allocation or limits of liability. | Caps, cap bases, excluded damages, carve-outs, aggregate/per-claim scope. | Do not decide adequacy, symmetry, enforceability, or whose cap is more favorable without explicit party roles and linked text. | “Aggregate liability shall not exceed fees paid in the prior twelve months”; “Neither party is liable for consequential damages.” |
| Indemnification | Identify express defense, indemnity, reimbursement, or hold-harmless duties. | Duty verbs plus covered claims/losses, claimant/beneficiary, trigger, procedure, or scope. | A bare mention of indemnity or insurance is insufficient. Do not infer who benefits where defined parties are unclear. | “Supplier will defend and indemnify Customer against third-party IP claims.” |
| Termination & Renewal | Identify duration, renewal mechanics, and termination rights/process. | Initial term, automatic renewal, notice window, termination trigger, cure, post-termination mechanics. | Do not infer a missing right or whether timing is commercially fair. Distinguish expiry/nonrenewal from termination for cause. | “Renews for successive one-year terms unless either party gives 60 days’ notice.” |
| Payment & Financial Terms | Identify payment duties and explicit financial adjustments. | Fee/payer/payee, invoice/due timing, late charge, taxes, expense, setoff, price change. | Do not infer which party pays unless roles are linked in text; do not judge market reasonableness. | “Customer shall pay undisputed invoices within 30 days.” |
| Warranties & Remedies | Identify express assurances and remedies tied to breach or defects. | Warranty/representation language, conformity, repair/replacement/refund, disclaimer, exclusive remedy. | Do not treat a representation as a warranty automatically; do not determine adequacy or legal effect. | “Provider warrants conformity to the specification and will repair nonconforming services.” |
| Intellectual Property | Identify ownership, assignment, license, and use restrictions for IP/materials. | Work product, pre-existing materials, ownership verbs, license grant, scope/duration, restrictions. | Do not infer ownership from possession or service performance; do not resolve conflicting grants or legal title. | “Each party retains its pre-existing materials; Provider grants Customer a term-limited license.” |
| Confidentiality & Data Handling | Identify confidentiality duties and handling of data, especially personal data. | Protected information, permitted use/disclosure, safeguards, incident notice, return/deletion, processing roles. | Do not infer a data protection law regime, controller/processor status, security adequacy, or breach from generic “data” language. | “Recipient uses Confidential Information only to perform this Agreement”; “Processor notifies Customer of a security incident.” |
| Dispute Resolution & Governing Law | Identify express law selection and dispute process/forum. | Governing-law selection, venue/forum, arbitration, mediation, escalation, waiver of jury trial. | Report the selected text only. Do not conclude jurisdiction, enforceability, venue availability, or legal outcome. | “This Agreement is governed by the laws of X”; “Disputes will be resolved by binding arbitration in Y.” |

## 2. Risk semantics

- **Severity** (`Low`, `Medium`, `High`, `Critical`, `Unknown`) is provisional review priority attached to a specific rule finding, not legal impact, legal advice, enforceability, or a legal conclusion. Rule defaults below are review triage defaults only. `Unknown` applies when evidence is inadequate to support a priority; it is not a fifth ordered level.
- **Confidence** (`Strong`, `Moderate`, `Weak`) describes strength of the deterministic rule match, not probability or correctness. Strong requires all rule conditions and required context with direct evidence; Moderate requires a substantially matched rule with a bounded ambiguity; Weak is for a tentative candidate and must not be represented as a confirmed finding. Insufficient evidence may yield no finding.
- **Uncertainty** is a set of explicit reason codes, not a numeric score: `AMBIGUOUS_PARTY_REFERENCE`, `AMBIGUOUS_SCOPE_OR_TRIGGER`, `AMBIGUOUS_NEGATION_OR_EXCEPTION`, `AMBIGUOUS_CROSS_REFERENCE`, `AMBIGUOUS_COMBINED_PROVISION`, `INCOMPLETE_OR_LOW_QUALITY_SOURCE`, `CONFLICTING_PROVISIONS`, `RULE_BOUNDARY_UNCLEAR`. Emit only applicable codes with a concise explanation and evidence link; never silently resolve them.
- There is **no aggregate numerical contract risk score**, weighted sum, rank, or roll-up that implies one. Findings remain individually reviewable.

## 3. Initial deterministic rule catalog

Catalog conventions: stable IDs use `RISK-<AREA>-<NN>` and retain their identity across revisions; rule versions increment when matching semantics change. Initial version for each is `1.0`. Conditions require clause text plus normalized/extracted source provenance. Category classification may select candidate clauses but is never sufficient evidence by itself. Direct quotation or exact source spans must support every emitted finding. “Required context” means the rule must not fire as confirmed without the listed relation being explicit in the clause or unambiguous cross-reference.

### RISK-LIAB-01 — Express cap or damages exclusion

- **Category/version:** Liability & Exclusions / `1.0`.
- **Observable conditions:** A liability allocation term plus an operative cap construction (amount/base and covered liability) or an operative exclusion naming a damages class; identify express exceptions in the same provision where present. Require both allocation and limitation/exclusion relation, not isolated vocabulary.
- **Required contextual signals:** Whose liability is covered (named party or unambiguous defined role); cap/exclusion scope; relevant carve-outs and cross-reference targets when present.
- **Evidence required:** Source span showing operative limitation and scope, and source span for a stated cap base, excluded class, or carve-out.
- **Proposed severity:** Medium — explicit allocation merits lawyer review, but presence alone does not establish harm.
- **Confidence:** Strong when scope and operative relation are explicit; Moderate when an explicit cross-reference cannot be resolved in the same analyzed version; Weak for a candidate lacking clear scope (do not assert a confirmed risk).
- **Uncertainty:** `AMBIGUOUS_PARTY_REFERENCE`, `AMBIGUOUS_SCOPE_OR_TRIGGER`, `AMBIGUOUS_CROSS_REFERENCE`, `CONFLICTING_PROVISIONS`, `INCOMPLETE_OR_LOW_QUALITY_SOURCE` as applicable.
- **Examples:** Positive: “Neither party’s aggregate liability under this Agreement will exceed fees paid in the preceding twelve months.” Negative: “The parties will discuss liability insurance at kickoff.” Ambiguous: “The cap in Section 9 does not apply to the foregoing.” (unless the referenced provision is resolved and the antecedent is clear.)

### RISK-INDEM-01 — Express indemnity or defense obligation

- **Category/version:** Indemnification / `1.0`.
- **Observable conditions:** Operative duty to defend, indemnify, hold harmless, or reimburse tied to stated claims/losses and an identified duty bearer or beneficiary. A heading or mention alone does not qualify.
- **Required contextual signals:** Duty bearer, protected party, covered claim/loss, and any stated trigger/third-party limitation. Do not assign party roles from presumed commercial convention.
- **Evidence required:** Span containing duty and linked scope; additional span for procedure/carve-out if described in the finding.
- **Proposed severity:** Medium — a substantive allocation warrants review; no direction or legal effect is presumed.
- **Confidence:** Strong when duty, parties, and covered claims are explicit; Moderate where one defined role is locally clear but its definition is elsewhere; Weak if bearer/beneficiary or claim scope is unresolved.
- **Uncertainty:** `AMBIGUOUS_PARTY_REFERENCE`, `AMBIGUOUS_SCOPE_OR_TRIGGER`, `AMBIGUOUS_CROSS_REFERENCE`, `AMBIGUOUS_NEGATION_OR_EXCEPTION`.
- **Examples:** Positive: “Supplier shall defend and indemnify Customer from third-party claims alleging the Deliverables infringe a patent.” Negative: “Supplier maintains commercial general liability insurance.” Ambiguous: “Each party is responsible for claims arising from its acts.” (no express indemnity/defense duty.)

### RISK-TERM-01 — Automatic renewal and notice window

- **Category/version:** Termination & Renewal / `1.0`.
- **Observable conditions:** Express renewal/extension mechanism, including automatic renewal when stated, plus any explicit notice deadline or renewal period. Do not synthesize missing notice mechanics.
- **Required contextual signals:** Term/renewal period and the event or notice that prevents renewal; identify which party may act only if stated.
- **Evidence required:** Span showing renewal mechanism and separate span for notice deadline/renewal period when split.
- **Proposed severity:** Medium — timing mechanics are useful for review and calendaring; no fairness assumption.
- **Confidence:** Strong with express period and trigger; Moderate if one is an unambiguous cross-reference; Weak if the renewal trigger or unit is unclear.
- **Uncertainty:** `AMBIGUOUS_SCOPE_OR_TRIGGER`, `AMBIGUOUS_PARTY_REFERENCE`, `AMBIGUOUS_CROSS_REFERENCE`, `INCOMPLETE_OR_LOW_QUALITY_SOURCE`.
- **Examples:** Positive: “This Agreement renews automatically for one-year periods unless either party gives 60 days’ written notice before expiration.” Negative: “The initial term is one year.” Ambiguous: “The term renews unless notice is given as provided above.” (referent/time window unclear.)

### RISK-PAY-01 — Due date or late charge expressly allocated

- **Category/version:** Payment & Financial Terms / `1.0`.
- **Observable conditions:** An operative obligation to pay an invoice/fee/charge with an explicit timing, or an express late interest/fee formula tied to overdue payment. “Payment” alone is not enough.
- **Required contextual signals:** Payer/payee or explicit role, triggering invoice/event, and timing/amount/formula. Separate undisputed/contested amounts if stated.
- **Evidence required:** Span linking payment obligation to amount category and due timing or late-charge formula.
- **Proposed severity:** Low — records an explicit commercial mechanic for review; does not judge rate or burden.
- **Confidence:** Strong when duty, trigger and timing/formula are explicit; Moderate when the payer/payee is a defined role with a clear in-document definition; Weak if any operative link is unclear.
- **Uncertainty:** `AMBIGUOUS_PARTY_REFERENCE`, `AMBIGUOUS_SCOPE_OR_TRIGGER`, `AMBIGUOUS_CROSS_REFERENCE`.
- **Examples:** Positive: “Customer shall pay each undisputed invoice within 30 days of receipt; overdue balances accrue 1% monthly.” Negative: “Payments can be made by wire transfer.” Ambiguous: “Amounts are due promptly.” (no measurable timing or clear trigger.)

### RISK-WARR-01 — Express warranty paired with stated remedy

- **Category/version:** Warranties & Remedies / `1.0`.
- **Observable conditions:** Express assurance (warrants/guarantees/conforms) and, for a paired-remedy finding, an explicitly linked remedy such as repair, replacement, re-performance, or refund. May emit a warranty-only feature when no remedy is linked; never infer remedy absence as adverse.
- **Required contextual signals:** Assuring party, subject/scope, duration or standard if stated, and remedy linkage if claimed.
- **Evidence required:** Span of assurance and linked remedy span for paired result.
- **Proposed severity:** Low — captures an express allocation for review; no conclusion about sufficiency.
- **Confidence:** Strong when assurance, subject, and remedy relation are explicit; Moderate where remedy depends on a clear cross-reference; Weak where assurance and remedy linkage are unclear.
- **Uncertainty:** `AMBIGUOUS_PARTY_REFERENCE`, `AMBIGUOUS_SCOPE_OR_TRIGGER`, `AMBIGUOUS_NEGATION_OR_EXCEPTION`, `AMBIGUOUS_CROSS_REFERENCE`.
- **Examples:** Positive: “Provider warrants that the Services will conform to Exhibit A and, upon notice, will re-perform nonconforming Services.” Negative: “Provider represents that it has authority to sign.” (not automatically classified as a warranty.) Ambiguous: “The foregoing is the customer’s sole remedy.” (antecedent not available.)

### RISK-IP-01 — Express ownership or license allocation

- **Category/version:** Intellectual Property / `1.0`.
- **Observable conditions:** Operative grant/retention/assignment of ownership or license rights over identified materials, work product, or IP; capture scope and restrictions only when explicit.
- **Required contextual signals:** Grantor/recipient or owner, identified subject matter, rights conveyed/retained; distinguish assignment from license and pre-existing from created material when text does.
- **Evidence required:** Span containing operative allocation and material/scope; linked definition span if essential to identify subject.
- **Proposed severity:** Medium — rights allocation warrants review, without presuming adverse direction or legal title.
- **Confidence:** Strong when parties, subject and operative right are explicit; Moderate when a defined subject or party resolves through a clear reference; Weak for unclear antecedent, scope, or conflicting grant.
- **Uncertainty:** `AMBIGUOUS_PARTY_REFERENCE`, `AMBIGUOUS_SCOPE_OR_TRIGGER`, `AMBIGUOUS_CROSS_REFERENCE`, `CONFLICTING_PROVISIONS`.
- **Examples:** Positive: “Customer owns all Deliverables created specifically for Customer; Provider retains its Background Technology.” Negative: “The parties acknowledge that IP is important.” Ambiguous: “All materials shall belong to the receiving party.” (unclear materials/transaction context.)

### RISK-DATA-01 — Confidential information use/disclosure duty

- **Category/version:** Confidentiality & Data Handling / `1.0`.
- **Observable conditions:** Identified confidential/protected information plus operative restriction on use/disclosure or duty to protect/return/delete; capture exceptions only when explicit. This rule does not make a privacy-law conclusion.
- **Required contextual signals:** Information scope, obligated recipient/party, restricted act or duty, and stated purpose/term/exceptions when material to the provision.
- **Evidence required:** Span linking protected information to obligation; span for exception, return/deletion, or term if included in the finding.
- **Proposed severity:** Low — identifies handling commitments for review; does not imply inadequate protection.
- **Confidence:** Strong when information and duty relation are explicit; Moderate with a bounded, defined-term dependency; Weak if the protected subject, party, or operative duty is unclear.
- **Uncertainty:** `AMBIGUOUS_PARTY_REFERENCE`, `AMBIGUOUS_SCOPE_OR_TRIGGER`, `AMBIGUOUS_NEGATION_OR_EXCEPTION`, `AMBIGUOUS_CROSS_REFERENCE`.
- **Examples:** Positive: “Recipient will use Confidential Information solely to perform this Agreement and will not disclose it except to permitted representatives.” Negative: “The parties will exchange business data.” Ambiguous: “Information may be disclosed as required.” (scope/authority/exception context unresolved.)

### RISK-DISP-01 — Express governing law or dispute procedure

- **Category/version:** Dispute Resolution & Governing Law / `1.0`.
- **Observable conditions:** Explicit choice of governing law or operative dispute step/forum (court venue, arbitration, mediation, escalation). Record the text as separate feature types; do not infer legal jurisdiction from a location alone.
- **Required contextual signals:** Selected law/forum or procedure, scope of disputes covered, and any stated sequence/condition. Governing law alone does not imply venue.
- **Evidence required:** Span with express selection or procedure and, if applicable, connected sequencing/condition span.
- **Proposed severity:** Low — identifies an express process/selection for review; not a jurisdictional assessment.
- **Confidence:** Strong when selection and scope are explicit; Moderate when a clear cross-reference supplies procedure details; Weak when location or applicability is only implied.
- **Uncertainty:** `AMBIGUOUS_SCOPE_OR_TRIGGER`, `AMBIGUOUS_CROSS_REFERENCE`, `AMBIGUOUS_PARTY_REFERENCE`.
- **Examples:** Positive: “This Agreement is governed by the laws of State X”; separately, “Any dispute shall be finally resolved by arbitration in City Y.” Negative: “The parties operate in State X.” Ambiguous: “Proceedings may be brought there.” (unclear “there” and what proceedings.)

## 4. Product boundaries, exclusions and limitations

- No missing-provision detection, including no claim that a contract lacks a clause/right/protection.
- No jurisdictional conclusions, governing-law advice, enforceability or validity judgments, compliance determinations, legal advice, or prediction of outcomes.
- No unsupported assumptions about drafter, customer/supplier role, which side benefits, market norms, fairness, negotiation posture, or business intent.
- No conclusion that every detected feature is harmful. Store the feature/rule match and provisional priority separately from any lawyer decision.
- Automated results and lawyer decisions remain distinct records/views. A reviewer action never overwrites automated evidence or its rule version; reviewer identity is not invented. Authentication and identity provisioning remain out of scope.
- Assessments are tied to the exact immutable contract version and input analysis. Re-runs under a new ruleset create a new historical assessment; do not rewrite prior output. Rule catalog/taxonomy versions and source provenance must be retained.
- Every eventual finding must link to original contract evidence through source spans/blocks (and page when available). If evidence cannot be mapped, do not emit a confirmed finding; surface an explicit uncertainty/quality outcome or no finding.
- Initial rules are deterministic and use only Phase 3 local extracted/normalized/clause evidence. OCR, external sources, LLMs, external AI providers, authentication and invented reviewer identities are excluded from this phase's initial ruleset.
- Detection is bounded by extraction quality, segmentation, defined-term/cross-reference resolution, tables and multi-clause interactions. Ambiguous or conflicting text must be surfaced rather than silently resolved. Proposed severity defaults are review-priority hypotheses requiring product/lawyer approval.

## 5. M2–M7 acceptance criteria

These are proposed gates; phase scope can be refined after M1 approval.

| Milestone | Acceptance criteria |
|---|---|
| M2 — Risk data and provenance design | Approve taxonomy/rule versioning and assessment lifecycle; define persisted links to exact contract version, clause analysis, original source blocks/spans, and immutable ruleset; keep automated findings separate from append-only human decisions; document retention/history behavior. No aggregate score. |
| M3 — Deterministic rule engine | Implement approved v1 rules locally with stable IDs/versions, explicit conditions and uncertainty codes; repeatable output for identical inputs; no unsupported inferred party direction; no LLM/external AI. |
| M4 — Evidence-linked API and workflow | Findings expose category, rule/version, severity, confidence, uncertainty and original evidence navigation; errors/low quality do not create unsupported positives; assessment reruns preserve historical outputs. |
| M5 — Review experience | Reviewers can inspect evidence and record decisions separately from automated findings; no auth or reviewer identity is fabricated; uncertainty and “feature is not necessarily harmful” are visible. |
| M6 — Validation and quality gates | Curated positive, negative and ambiguous fixtures for every rule; test deterministic repeatability, provenance, version isolation, history preservation, and extraction/segmentation failure paths; acceptance thresholds and reviewer sampling plan approved before release. |
| M7 — Release readiness | Product/legal approve taxonomy, severities, rule behavior and limitations; operational monitoring and rollback/version strategy documented; user-facing wording avoids legal conclusions and scores; release evidence and known limitations reviewed. |

## Decisions requiring product approval

1. Confirm the eight category names and whether multi-category findings are allowed (proposed: yes, only on distinct evidence).
2. Approve the rule catalog and review-priority defaults; these values are hypotheses, not legal-impact ratings.
3. Confirm whether `Weak` matches are retained as non-confirmed candidates or suppressed from user-facing findings (proposed: suppress as confirmed findings; optionally expose for internal validation).
4. Define whether unresolved cross-references can support a Moderate-confidence feature finding or must suppress it (catalog proposes Moderate only when the ambiguity is bounded and explicit).
5. Approve assessment retention and rerun behavior in M2, subject to existing preservation principles.

