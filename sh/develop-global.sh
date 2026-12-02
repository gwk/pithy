#!/usr/bin/env bash
# Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.
# Install packages editable into the global python, making their libraries and scripts available system-wide.
# The packages, their workspace dependencies and the root dev dependency group are installed at the versions in `uv.lock`,
# so the global environment gets the same cooldown, exceptions and constraints as the lock.
# Workspace dependencies of the named packages are also installed editable.
# Packages already installed but absent from the export are left in place.

set -euo pipefail

function fail { echo "error: $@" 1>&2; exit 1; }

(( $# )) || fail "usage: $0 [packages ...]"

cd "$(dirname "$0")/.."

python="${GLOBAL_PYTHON:-/opt/py/bin/python3}"

"$python" build/check-pyproject.py "$@"

args=()
for pkg in "$@"; do
  args+=(--package "$pkg")
done

requirements="$(mktemp -t develop-global)"
trap 'rm -f "$requirements"' EXIT

# `--locked` fails if `uv.lock` is out of date with the pyproject files, rather than silently relocking.
uv export --quiet --locked --no-hashes --format requirements-txt --group dev "${args[@]}" --output-file "$requirements"
uv pip install --python "$python" --requirements "$requirements"
