# 0002. Immutable, hashed field records with separate revisions

Date: 2026-12-06 · Status: Accepted

## Context
Original field observations must never change, and every correction must be traceable.

## Decision
Field data are append-only records of three types: `survey_event`, `species_observation`, `revision`. Each record's `hash` is SHA-256 over its RFC 8785 canonical JSON without the `hash` member. A correction is a new `revision` with a reason, author, time and JSON Pointer changes.

## Consequences
Tampering is detectable anywhere. The current value of a field is computed by applying revisions in order, so readers need that logic (to be shared from `tools/` and ported to Kotlin and R).
