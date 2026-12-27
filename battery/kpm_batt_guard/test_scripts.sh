#!/usr/bin/env sh
set -eu

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

PLACEHOLDER_KEY="REPLACE_WITH_YOUR_APATCH_SUPERKEY"
eval "$(awk '/^read_valid_key_from_file\(\) \{/,/^\}/' "$SCRIPT_DIR/apm_loader/service.sh")"

# Case 1: Placeholder only -> rc=2
printf '# comment\n\n  REPLACE_WITH_YOUR_APATCH_SUPERKEY  \r\n' > "$TMP/k1"
set +e
out=$(read_valid_key_from_file "$TMP/k1"); rc=$?
set -e
[ "$rc" -eq 2 ] && [ -z "$out" ] || { echo "FAIL case 1: rc=$rc out=$out"; exit 1; }

# Case 2: Blank lines + CRLF + tabs + real key -> rc=0
printf '# header\r\n\r\n   \t  MyRealKey_2026! \t\r\n' > "$TMP/k2"
out=$(read_valid_key_from_file "$TMP/k2")
[ "$out" = "MyRealKey_2026!" ] || { echo "FAIL case 2: out=[$out]"; exit 1; }

# Case 3: Placeholder line followed by real key -> rc=0
printf 'REPLACE_WITH_YOUR_APATCH_SUPERKEY\nSecondLineKey\n' > "$TMP/k3"
out=$(read_valid_key_from_file "$TMP/k3")
[ "$out" = "SecondLineKey" ] || { echo "FAIL case 3: out=[$out]"; exit 1; }

# Case 4: Empty/comment-only -> rc=1
printf '# only comment\n   \n\t\r\n' > "$TMP/k4"
set +e
out=$(read_valid_key_from_file "$TMP/k4"); rc=$?
set -e
[ "$rc" -eq 1 ] && [ -z "$out" ] || { echo "FAIL case 4: rc=$rc out=$out"; exit 1; }

# Case 5: Fallthrough from placeholder superkey.conf -> real .batt_guard_key
SUPERKEY=""
KEY_FILE=""
for f in "$TMP/k1" "$TMP/k2"; do
    [ -f "$f" ] || continue
    set +e
    cand=$(read_valid_key_from_file "$f"); rc=$?
    set -e
    if [ "$rc" -eq 0 ] && [ -n "$cand" ]; then
        KEY_FILE="$f"
        SUPERKEY="$cand"
        break
    fi
done
[ "$KEY_FILE" = "$TMP/k2" ] && [ "$SUPERKEY" = "MyRealKey_2026!" ] || { echo "FAIL case 5: file=$KEY_FILE key=$SUPERKEY"; exit 1; }

for s in \
    "$SCRIPT_DIR/apm_loader/service.sh" \
    "$SCRIPT_DIR/apm_loader/action.sh" \
    "$SCRIPT_DIR/apm_loader/uninstall.sh" \
    "$REPO_ROOT/display/post-fs-data.sh" \
    "$REPO_ROOT/display/uninstall.sh"; do
    sh -n "$s"
done

echo "ALL 5 UNIT TESTS + 5 sh -n SYNTAX CHECKS PASSED!"
