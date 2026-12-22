---
description: Audit genealogy identities, relationships, citations, conflicts, and privacy risks.
argument-hint: "[tree, claim, person, or source]"
disable-model-invocation: true
---

Load and follow the `genealogy:genealogy` skill. Route this command to its `audit` phase, passing `$ARGUMENTS` unchanged.

Resolve the project root, then run the installed strict gates and the completeness report against its
canonical working file (replace `/absolute/project` only after resolving it):

```sh
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tree_validate.py" "/absolute/project/data/tree.json"
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/privacy_scan.py" "/absolute/project/data/tree.json"
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/coverage_check.py" "/absolute/project/data/tree.json" --json
```

Report in the skill's "What the researcher gets back" shape. Coverage exit status `1` means gaps
exist, not failure. A `FILE_READ_ERROR` means the file could not be read: report it as a failed
check, separately from gaps. Report a check that did not run as unavailable, never as passed.
