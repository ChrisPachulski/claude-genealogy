---
description: Look at your family tree in a private preview on this computer.
argument-hint: "[project or tree path]"
disable-model-invocation: true
---

Load and follow the `genealogy:genealogy` skill. Route this command to its `render` phase, passing `$ARGUMENTS` unchanged.

Before claiming a tree can render, run the validator against its canonical working file (replace
`/absolute/project` only after resolving it):

```sh
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tree_validate.py" "/absolute/project/data/tree.json"
```

If it passes, start the private preview from the project folder with `python3 serve.py` and give the user the
exact address it prints. Only this computer can open that page, so living people may appear on it.

The privacy scan decides what may be published. It belongs to `/genealogy:publish`. Do not run it here, and do
not hold back a preview because of it.

Compare the project's `static/index.html` with the bundled viewer:

```sh
diff "/absolute/project/static/index.html" "${CLAUDE_PLUGIN_ROOT}/assets/repo-template/static/index.html"
```

If a bundle reported `VIEWER_OUTDATED`, the project viewer is older than the tree's wall-status
vocabulary. If that happened, or the files differ outside the `genealogy-viewer-config` block, tell
the user and offer the upgrade in the viewer reference. Replace nothing without their approval
and a saved copy of the current file.

Use `${CLAUDE_PLUGIN_ROOT}/assets/repo-template/static/index.html` only as generic viewer code. Do not
copy private tree data into that file or claim a browser check passed unless it was actually run.
