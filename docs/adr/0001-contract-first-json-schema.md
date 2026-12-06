# 0001. Contract-first data model in JSON Schema

Date: 2026-12-06 · Status: Accepted

## Context
Three apps, a server and an R package must read and write the same project and field data. Drift between them would corrupt research data silently.

## Decision
`contracts/schemas/` (JSON Schema 2020-12) is the single source of truth. Schemas change first; code follows. CI validates the example files and the cross-file rules in `tools/validate.py` on every change.

## Consequences
Every component validates input against the same rules. Rules that a schema cannot express (hashes, values against the protocol, taxa against the checklist) live in one validator that other languages must match.
