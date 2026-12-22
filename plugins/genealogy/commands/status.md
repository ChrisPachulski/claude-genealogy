---
description: Report genealogy research progress, gaps, conflicts, walls, and next actions.
argument-hint: "[project or scope]"
disable-model-invocation: true
---

Load and follow the `genealogy:genealogy` skill. Route this command to its `status` phase, passing `$ARGUMENTS` unchanged.

Resolve the project root and read `.planning/RESUME-HERE.md` and `.planning/STATUS.md` when they
exist. Then run the installed validator and completeness report against the canonical working file
(replace `/absolute/project` only after resolving it):

```sh
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tree_validate.py" "/absolute/project/data/tree.json"
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/coverage_check.py" "/absolute/project/data/tree.json" --json
```

Report in the skill's "What the researcher gets back" shape. Coverage exit status `1` means gaps
exist, not failure. A `FILE_READ_ERROR` means the file could not be read: report it as a failed
check, separately from gaps. Do not describe the privacy gate as passed; this command does not run it.
