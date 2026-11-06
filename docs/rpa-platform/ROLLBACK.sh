#!/usr/bin/env bash
set -euo pipefail

repo_root="${1:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"
patch_file="${2:-$repo_root/docs/rpa-platform/08-api-contracts-svc.diff}"

git -C "$repo_root" apply -R -- "$patch_file"
