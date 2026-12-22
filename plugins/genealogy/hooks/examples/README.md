# Disabled hook examples

These examples are disabled. The plugin manifest contains no hooks, and installing the plugin does not run these scripts. Opt in only after reviewing a local copy.

## Stop validation

Copy `stop-validate.sh` into a project's `.claude/hooks/` directory, make it executable, and add a `Stop` command entry to the project's local `settings.local.json`. Set `GENEALOGY_TREE_VALIDATE` in that command's environment to the installed `tree_validate.py` path. Do not commit a machine-specific path.

The script consumes hook stdin. With no `data/tree.json`, or a valid one, it emits only `systemMessage`, `continue`, and `suppressOutput`. An invalid existing tree emits the Stop event's `decision: "block"` and `reason` fields. A missing validator also blocks, but identifies `GENEALOGY_TREE_VALIDATE` as a configuration problem rather than blaming the data. It never emits `additionalContext`.

Example configuration shape to merge locally (do not replace other hooks):

```json
{
  "hooks": {
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "GENEALOGY_TREE_VALIDATE=path-to-tree-validator .claude/hooks/stop-validate.sh",
            "timeout": 10
          }
        ]
      }
    ]
  }
}
```

## Git pre-commit privacy check

Copy `pre-commit-privacy.sh` to `.git/hooks/pre-commit`, make it executable, and set `GENEALOGY_PRIVACY_SCAN` in the local Git environment to the installed `privacy_scan.py`. The script reconstructs the complete indexed `publish/` snapshot from NUL-delimited `git ls-files --stage` records and staged blobs, rejects staged symlinks without following them, and extracts indexed `data/tree.json` with `git show`. It delegates tree and publish policy to the canonical privacy scanner, so unstaged worktree edits do not change its verdict. A publish snapshot without an indexed tree fails closed; deletions disappear from the snapshot and renames are checked at their indexed destination. The Git hook uses exit status and emits no Claude hook JSON.

## Pipe-test protocol

Use Python's standard-library JSON parser; no extra command-line dependency is required.

```sh
bash -n .claude/hooks/stop-validate.sh
printf '{}' | .claude/hooks/stop-validate.sh | python3 -m json.tool
bash -n .git/hooks/pre-commit
```

Also test the Stop hook from a temporary project once with a valid `data/tree.json` and once with an invalid one. Confirm the invalid case returns `decision: "block"`. For pre-commit, stage a known-safe tree, alter only the worktree, and confirm the hook still evaluates the staged version.
