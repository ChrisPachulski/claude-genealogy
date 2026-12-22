# Agent fleet and report contract

Use multiple agents only for independent source, jurisdiction, identity, or audit dimensions. Give each agent one bounded mission and prohibit it from merging tree identities or publishing output.

## Assignment dimensions

- source or repository;
- jurisdiction and record class;
- candidate identity or relationship edge;
- citation, conflict, privacy, or negative-search audit.

## Required report

Use the reusable [agent report template](../../../assets/docs/agent-report.md). Every agent returns:

- `status`: `COMPLETE`, `PARTIAL`, or `BLOCKED`;
- `mission`: the bounded question and search boundary;
- `methods`: repositories, queries, variants, filters, and access dates;
- `findings`: extracted facts and source locators;
- `negatives`: reproducible searches with no result;
- `conflicts`: incompatible evidence or interpretations;
- `pointers`: one or more `{site, identifiers, access_class, user_action}` objects.

For each pointer, classify the specific action rather than the whole site. The receiving agent verifies citations, resolves conflicts, and decides whether any claim can enter structured data.

## Fleet merge

Merge reports by stable source, person, relationship, and wall IDs. Never treat agreement among agents reading the same derivative source as independent corroboration. Preserve dissent and return unresolved identity decisions to the audit phase.
