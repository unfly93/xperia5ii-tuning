#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
cd "$SCRIPT_DIR"

make clean
make

mkdir -p "$REPO_ROOT/release"
cp xperia_ii_batt_guard_1.1.0.kpm "$REPO_ROOT/release/xperia_ii_batt_guard_1.1.0.kpm"

echo "=== FILE ==="
file xperia_ii_batt_guard_1.1.0.kpm
ls -la xperia_ii_batt_guard_1.1.0.kpm

echo "=== UNDEFINED SYMBOLS ==="
aarch64-linux-gnu-nm -u xperia_ii_batt_guard_1.1.0.kpm

echo "=== FP/SIMD & x18 AUDIT ==="
BAD=$(aarch64-linux-gnu-objdump -d xperia_ii_batt_guard_1.1.0.kpm | awk '/^[[:space:]]+[0-9a-f]+:/ { $1=""; $2=""; print }' | grep -E '\b(x18|w18|[vqds][0-9]+)\b' || true)
if [ -n "$BAD" ]; then
    echo "ERROR: Unexpected FP/SIMD or x18 register usage detected:"
    echo "$BAD"
    exit 1
fi
echo "PASS: ZERO FP/SIMD and ZERO x18 instructions"

echo "=== KPM INFO ==="
aarch64-linux-gnu-readelf -p .kpm.info xperia_ii_batt_guard_1.1.0.kpm

echo "=== SHA256 ==="
sha256sum "$REPO_ROOT/release/xperia_ii_batt_guard_1.1.0.kpm"
