#!/system/bin/sh
# Xperia 5 II (PDX206) Zero-Bootloop KPM Dynamic Loader (service.sh)
# Loads xperia_ii_batt_guard_1.1.0.kpm after sys.boot_completed=1 via kpatch,
# triggers safe ctl0 SRAM reset (idempotent), and restores al0 (4.48V / 4934mAh).

MODDIR="${0%/*}"
[ "$MODDIR" = "$0" ] && MODDIR="."
MODDIR="$(cd "$MODDIR" 2>/dev/null && pwd)"

KPM_NAME="xperia_ii_batt_guard"
KPM_FILE="$MODDIR/files/xperia_ii_batt_guard_1.1.0.kpm"
LOG="$MODDIR/loader.log"
LOCKDIR="/dev/.xperia_batt_guard_loader.lock"
TARGET_AGING="0"
RESTORE_FULL_UAH="4934000"
MIN_HEALTHY_FULL_UAH="4500000"
PLACEHOLDER_KEY="REPLACE_WITH_YOUR_APATCH_SUPERKEY"
FAST_MODE=0
[ "${1:-}" = "--now" ] && FAST_MODE=1

log_msg() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S' 2>/dev/null || echo boot)] $1" >> "$LOG"
}

# Pure POSIX trim + skip empty/comment/placeholder lines (toybox/busybox/mksh safe)
read_valid_key_from_file() {
    f="$1"
    saw_placeholder=0
    tab="$(printf '\t')"
    [ -f "$f" ] || return 1
    chmod 600 "$f" 2>/dev/null || true
    while IFS= read -r raw || [ -n "$raw" ]; do
        line="$(printf '%s' "$raw" | tr -d '\r')"
        # Trim leading spaces/tabs (explicitly quoted tab)
        while :; do
            case "$line" in
                ' '*|"$tab"*) line="${line#?}" ;;
                *) break ;;
            esac
        done
        # Trim trailing spaces/tabs (explicitly quoted tab)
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

# Prevent overlapping executions (e.g. boot service.sh vs manual Action tap)
if ! mkdir "$LOCKDIR" 2>/dev/null; then
    log_msg "SKIP: Another loader instance is already running ($LOCKDIR exists)."
    exit 0
fi
trap 'rmdir "$LOCKDIR" 2>/dev/null || true' EXIT INT TERM

: > "$LOG"
log_msg "service.sh start: MODDIR=$MODDIR fast=$FAST_MODE"

# 1. Wait for Android boot completion (max 120s) + settle window on cold boot
if [ "$FAST_MODE" -eq 0 ]; then
    i=0
    while [ "$(getprop sys.boot_completed 2>/dev/null)" != "1" ] && [ "$i" -lt 120 ]; do
        sleep 1
        i=$((i + 1))
    done
    sleep 3
    log_msg "boot_completed wait done (waited=${i}s)"
fi

if [ ! -f "$KPM_FILE" ]; then
    log_msg "ERROR: KPM file missing: $KPM_FILE"
    exit 0
fi

# 2. Resolve SuperKey: validate each candidate and fall through if empty/placeholder
KEY_FILE=""
SUPERKEY=""
for f in "$MODDIR/superkey.conf" "/data/adb/ap/.batt_guard_key"; do
    [ -f "$f" ] || continue
    cand="$(read_valid_key_from_file "$f")"
    rc=$?
    if [ "$rc" -eq 0 ] && [ -n "$cand" ]; then
        KEY_FILE="$f"
        SUPERKEY="$cand"
        break
    elif [ "$rc" -eq 2 ]; then
        log_msg "INFO: Ignoring placeholder key in $f, checking next candidate."
    else
        log_msg "INFO: Ignoring empty/comment-only key file $f, checking next candidate."
    fi
done

if [ -z "$SUPERKEY" ]; then
    log_msg "SKIP: No valid SuperKey found in $MODDIR/superkey.conf or /data/adb/ap/.batt_guard_key."
    exit 0
fi
log_msg "Loaded SuperKey from: $KEY_FILE"

# 3. Locate kpatch binary (with /system/bin/truncate super-command fallback)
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

if [ -z "$KP_BIN" ]; then
    log_msg "ERROR: Neither kpatch nor /system/bin/truncate found."
    exit 0
fi
log_msg "Using loader: $KP_BIN (mode=$KP_MODE)"

kp_kpm() {
    if [ "$KP_MODE" = "kpatch" ]; then
        "$KP_BIN" "$SUPERKEY" kpm "$@"
    else
        "$KP_BIN" "$SUPERKEY" module "$@"
    fi
}

# 4. Verify SuperKey authentication & check if KPM is already loaded (exact line match)
LOADED_LIST="$(kp_kpm list 2>&1)"
LIST_RC=$?
if [ "$LIST_RC" -ne 0 ]; then
    log_msg "ERROR: kpm list failed (rc=$LIST_RC, check SuperKey): $LOADED_LIST"
    exit 0
fi

if printf '%s\n' "$LOADED_LIST" | grep -Fqx "$KPM_NAME"; then
    log_msg "KPM $KPM_NAME already loaded."
else
    LOAD_OUT="$(kp_kpm load "$KPM_FILE" "$TARGET_AGING" 2>&1)"
    LOAD_RC=$?
    log_msg "kpm load rc=$LOAD_RC out=$LOAD_OUT"
    if [ "$LOAD_RC" -ne 0 ]; then
        log_msg "ERROR: Failed to load KPM; aborting remaining steps."
        exit 0
    fi
fi

# 5. Trigger harmless FG SRAM reads so before_fg_sram_read captures fg_ptr
t=0
FG_CAPTURED=0
SRAM_ALREADY_DONE=0
while [ "$t" -lt 8 ]; do
    cat /sys/class/power_supply/bms/voltage_ocv >/dev/null 2>&1 || true
    cat /sys/class/power_supply/bms/charge_full_raw >/dev/null 2>&1 || true
    cat /sys/class/power_supply/bms/batt_aging_level >/dev/null 2>&1 || true
    ST="$(kp_kpm ctl0 "$KPM_NAME" status 2>&1 || true)"
    if printf '%s\n' "$ST" | grep -Fq "sram_done=1"; then
        SRAM_ALREADY_DONE=1
    fi
    if printf '%s\n' "$ST" | grep -Fq "fg_cap=1"; then
        FG_CAPTURED=1
        break
    fi
    sleep 1
    t=$((t + 1))
done
log_msg "fg_ptr capture check: captured=$FG_CAPTURED sram_done=$SRAM_ALREADY_DONE tries=$t"

# 6. Execute decoupled SRAM aging reset safely via ctl0 (idempotent: skip if already done)
if [ "$SRAM_ALREADY_DONE" -eq 1 ]; then
    log_msg "ctl0 sram skipped (already completed in this boot)."
elif [ "$FG_CAPTURED" -eq 1 ]; then
    SRAM_OUT="$(kp_kpm ctl0 "$KPM_NAME" sram 2>&1)"
    SRAM_RC=$?
    log_msg "ctl0 sram rc=$SRAM_RC out=$SRAM_OUT"
else
    log_msg "WARN: fg_ptr not captured within timeout; skipping ctl0 sram (psy guard still active)."
fi

# 7. Restore live sysfs from early-boot al4 overwrite while batt_guard blocks counter-writes
CUR_AGING="$(cat /sys/class/power_supply/bms/batt_aging_level 2>/dev/null || echo '')"
if [ -n "$CUR_AGING" ] && [ "$CUR_AGING" != "$TARGET_AGING" ]; then
    echo "$TARGET_AGING" > /sys/class/power_supply/bms/batt_aging_level 2>/dev/null || true
    sleep 1
    log_msg "Restored batt_aging_level: $CUR_AGING -> $TARGET_AGING"
fi

CUR_FULL="$(cat /sys/class/power_supply/bms/charge_full 2>/dev/null || echo 0)"
case "$CUR_FULL" in
    ''|*[!0-9]*) CUR_FULL=0 ;;
esac
if [ "$CUR_FULL" -lt "$MIN_HEALTHY_FULL_UAH" ]; then
    echo "$RESTORE_FULL_UAH" > /sys/class/power_supply/bms/charge_full 2>/dev/null || true
    sleep 1
    log_msg "Restored charge_full: $CUR_FULL -> $RESTORE_FULL_UAH"
else
    log_msg "Kept healthy charge_full: $CUR_FULL"
fi

# 8. Final verification snapshot
FINAL_AGE="$(cat /sys/class/power_supply/bms/batt_aging_level 2>/dev/null || echo '?')"
FINAL_VMAX="$(cat /sys/class/power_supply/battery/voltage_max 2>/dev/null || echo '?')"
FINAL_BMS_FULL="$(cat /sys/class/power_supply/bms/charge_full 2>/dev/null || echo '?')"
FINAL_BAT_FULL="$(cat /sys/class/power_supply/battery/charge_full 2>/dev/null || echo '?')"
FINAL_CTL="$(kp_kpm ctl0 "$KPM_NAME" status 2>&1 || true)"

log_msg "FINAL: aging=$FINAL_AGE vmax=$FINAL_VMAX bms_full=$FINAL_BMS_FULL bat_full=$FINAL_BAT_FULL"
log_msg "CTL0:  $FINAL_CTL"
exit 0
