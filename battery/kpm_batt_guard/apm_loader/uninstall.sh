#!/system/bin/sh
# Cleanly unload xperia_ii_batt_guard KPM on module uninstall if a valid SuperKey is available
MODDIR="${0%/*}"
[ "$MODDIR" = "$0" ] && MODDIR="."
MODDIR="$(cd "$MODDIR" 2>/dev/null && pwd)"

KPM_NAME="xperia_ii_batt_guard"
PLACEHOLDER_KEY="REPLACE_WITH_YOUR_APATCH_SUPERKEY"

read_valid_key_from_file() {
    f="$1"
    saw_placeholder=0
    tab="$(printf '\t')"
    [ -f "$f" ] || return 1
    while IFS= read -r raw || [ -n "$raw" ]; do
        line="$(printf '%s' "$raw" | tr -d '\r')"
        while :; do
            case "$line" in
                ' '*|"$tab"*) line="${line#?}" ;;
                *) break ;;
            esac
        done
        while :; do
            case "$line" in
                *' '|*"$tab") line="${line%?}" ;;
                *) break ;;
            esac
        done
        case "$line" in
            ''|'#'*) continue ;;
        esac
        if [ "$line" = "$PLACEHOLDER_KEY" ]; then
            saw_placeholder=1
            continue
        fi
        printf '%s' "$line"
        return 0
    done < "$f"
    [ "$saw_placeholder" -eq 1 ] && return 2
    return 1
}

SUPERKEY=""
for f in "$MODDIR/superkey.conf" "/data/adb/ap/.batt_guard_key"; do
    [ -f "$f" ] || continue
    cand="$(read_valid_key_from_file "$f")"
    if [ $? -eq 0 ] && [ -n "$cand" ]; then
        SUPERKEY="$cand"
        break
    fi
done

if [ -n "$SUPERKEY" ]; then
    KP_BIN=""
    KP_MODE=""
    for p in /data/adb/ap/bin/kpatch /data/adb/kpatch; do
        if [ -x "$p" ]; then
            KP_BIN="$p"
            KP_MODE="kpatch"
            break
        fi
    done
    if [ -z "$KP_BIN" ] && command -v kpatch >/dev/null 2>&1; then
        KP_BIN="$(command -v kpatch)"
        KP_MODE="kpatch"
    elif [ -z "$KP_BIN" ] && [ -x /system/bin/truncate ]; then
        KP_BIN="/system/bin/truncate"
        KP_MODE="truncate"
    fi

    if [ -n "$KP_BIN" ]; then
        if [ "$KP_MODE" = "kpatch" ]; then
            "$KP_BIN" "$SUPERKEY" kpm unload "$KPM_NAME" >/dev/null 2>&1 || true
        else
            "$KP_BIN" "$SUPERKEY" module unload "$KPM_NAME" >/dev/null 2>&1 || true
        fi
    fi
fi

rmdir "/dev/.xperia_batt_guard_loader.lock" 2>/dev/null || true
exit 0
