#!/bin/sh
# Disabled example: inspect staged genealogy state and signal with exit status.
set -eu

repo=$(git rev-parse --show-toplevel)
cd "$repo"

script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
scanner=${GENEALOGY_PRIVACY_SCAN:-"$script_dir/../../scripts/privacy_scan.py"}
if [ ! -f "$scanner" ]; then
  printf 'privacy gate: set GENEALOGY_PRIVACY_SCAN to privacy_scan.py; scanner not found: %s\n' "$scanner" >&2
  exit 2
fi

tmp_dir=$(mktemp -d "${TMPDIR:-/tmp}/genealogy-pre-commit.XXXXXX")
cleanup() {
  rm -rf -- "$tmp_dir"
}
trap cleanup 0 HUP INT TERM

python3 - "$tmp_dir/publish" "$tmp_dir/has-publish" <<'PY'
import os
from pathlib import Path, PurePosixPath
import subprocess
import sys

snapshot = Path(sys.argv[1])
marker = Path(sys.argv[2])
listed = subprocess.run(
    ["git", "ls-files", "--stage", "-z", "--", "publish"],
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
    check=False,
)
if listed.returncode:
    sys.stderr.buffer.write(listed.stderr)
    raise SystemExit(2)

entries = []
for record in listed.stdout.split(b"\0"):
    if not record:
        continue
    try:
        metadata, raw_path = record.split(b"\t", 1)
        mode, object_id, stage = metadata.split()
    except ValueError:
        print("privacy gate: could not parse staged publish index", file=sys.stderr)
        raise SystemExit(2)
    path = os.fsdecode(raw_path)
    raw_parts = raw_path.split(b"/")
    relative = PurePosixPath(path)
    if stage != b"0":
        print(f"privacy gate: unmerged staged publish path: {ascii(path)}", file=sys.stderr)
        raise SystemExit(1)
    if (
        relative.is_absolute()
        or raw_parts[:1] != [b"publish"]
        or len(raw_parts) < 2
        or any(raw_part in {b"", b".", b".."} for raw_part in raw_parts)
    ):
        print(f"privacy gate: invalid staged publish path: {ascii(path)}", file=sys.stderr)
        raise SystemExit(1)
    if mode == b"120000":
        print(f"privacy gate: staged publish symlink is forbidden: {ascii(path)}", file=sys.stderr)
        raise SystemExit(1)
    if mode not in {b"100644", b"100755"}:
        print(
            f"privacy gate: unsupported staged publish mode {mode.decode('ascii', 'replace')}: {ascii(path)}",
            file=sys.stderr,
        )
        raise SystemExit(1)
    entries.append((relative.parts[1:], object_id.decode("ascii"), path))

if not entries:
    raise SystemExit(0)

snapshot.mkdir()
for parts, object_id, path in entries:
    destination = snapshot.joinpath(*parts)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("wb") as staged_file:
        materialized = subprocess.run(
            ["git", "cat-file", "blob", object_id],
            stdout=staged_file,
            stderr=subprocess.PIPE,
            check=False,
        )
    if materialized.returncode:
        sys.stderr.buffer.write(materialized.stderr)
        print(f"privacy gate: could not materialize staged blob: {ascii(path)}", file=sys.stderr)
        raise SystemExit(2)
marker.touch()
PY

has_tree=0
if git cat-file -e ":data/tree.json" 2>/dev/null; then
  git show ":data/tree.json" > "$tmp_dir/tree.json"
  has_tree=1
fi

if [ -f "$tmp_dir/has-publish" ] && [ "$has_tree" -eq 0 ]; then
  printf 'privacy gate: indexed publish/ requires indexed data/tree.json\n' >&2
  exit 1
fi

if [ "$has_tree" -eq 1 ]; then
  if [ -f "$tmp_dir/has-publish" ]; then
    python3 "$scanner" "$tmp_dir/tree.json" --publish-dir "$tmp_dir/publish"
  else
    python3 "$scanner" "$tmp_dir/tree.json"
  fi
fi
