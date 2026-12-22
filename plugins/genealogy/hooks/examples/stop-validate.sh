#!/bin/sh
# Disabled example: validate an existing tree before Claude stops.
set -u

cat >/dev/null || true

allow_stop() {
  printf '%s\n' '{"systemMessage":"Genealogy stop check passed.","continue":true,"suppressOutput":false}'
}

block_configuration() {
  printf '%s\n' '{"decision":"block","reason":"Genealogy validator is unavailable; set GENEALOGY_TREE_VALIDATE to the installed tree_validate.py path before stopping.","systemMessage":"Stop blocked: genealogy validator configuration is missing."}'
}

block_invalid_tree() {
  printf '%s\n' '{"decision":"block","reason":"data/tree.json failed genealogy validation; run tree_validate.py and resolve every issue before stopping.","systemMessage":"Stop blocked: the genealogy tree is invalid."}'
}

if [ ! -f data/tree.json ]; then
  allow_stop
  exit 0
fi

script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
validator=${GENEALOGY_TREE_VALIDATE:-"$script_dir/../../scripts/tree_validate.py"}
if [ ! -f "$validator" ]; then
  block_configuration
  exit 0
fi
if ! python3 "$validator" data/tree.json >/dev/null 2>&1; then
  block_invalid_tree
  exit 0
fi

allow_stop
