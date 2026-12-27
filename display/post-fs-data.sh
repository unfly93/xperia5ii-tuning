#!/system/bin/sh
# Xperia 5 II (pdx206) QDCM Hardware GC Bind-Mount Script (APatch / Magisk / KSU)
MODDIR="${0%/*}"
[ "$MODDIR" = "$0" ] && MODDIR="."
MODDIR="$(cd "$MODDIR" 2>/dev/null && pwd)"
SRC="$MODDIR/files/qdcm_calib_data_1.xml"
TARGET="/vendor/etc/qdcm_calib_data_1.xml"
LOG="$MODDIR/mount.log"

log_msg() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S' 2>/dev/null || echo boot)] $1" >> "$LOG"
}

: > "$LOG"
log_msg "post-fs-data start: MODDIR=$MODDIR"

# 1. Disable / Remove safety guard (clean fallback)
if [ -f "$MODDIR/disable" ] || [ -f "$MODDIR/remove" ]; then
    log_msg "Module disabled or pending removal; ensuring target is unmounted and exiting."
    if grep -Fq " $TARGET " /proc/mounts 2>/dev/null; then
        umount -l "$TARGET" 2>/dev/null || true
    fi
    exit 0
fi

# 2. Validate source & target existence
if [ ! -f "$SRC" ] || [ ! -s "$SRC" ]; then
    log_msg "ERROR: Source XML missing or empty: $SRC"
    exit 0
fi
if [ ! -f "$TARGET" ]; then
    log_msg "ERROR: Target XML not found: $TARGET"
    exit 0
fi

SRC_SIZE="$(wc -c < "$SRC" 2>/dev/null | tr -d ' ')"
if [ -z "$SRC_SIZE" ] || [ "$SRC_SIZE" -lt 1000000 ]; then
    log_msg "ERROR: Unexpected source XML size ($SRC_SIZE bytes), aborting mount for safety."
    exit 0
fi

# 3. Enforce and verify 0644 permissions + root:root ownership on source XML
chown 0:0 "$SRC" 2>/dev/null || true
chmod 0644 "$SRC" 2>/dev/null || true
PERM="$(stat -c '%a' "$SRC" 2>/dev/null || true)"
if [ -n "$PERM" ] && [ "$PERM" != "644" ]; then
    log_msg "ERROR: Permission check failed (got $PERM, expected 644); aborting."
    exit 0
fi
log_msg "Permission verified: mode=${PERM:-0644}, size=$SRC_SIZE"

# 4. Read real SELinux context from target BEFORE mounting and apply via chcon
CTX="$(stat -c '%C' "$TARGET" 2>/dev/null || true)"
if [ -z "$CTX" ] || [ "$CTX" = "?" ]; then
    CTX="$(ls -Z "$TARGET" 2>/dev/null | awk '{print $1}')"
fi
case "$CTX" in
    u:object_r:*:s0*) ;;
    *) CTX="u:object_r:vendor_configs_file:s0" ;;
esac
chcon "$CTX" "$SRC" 2>/dev/null || true
SRC_CTX="$(stat -c '%C' "$SRC" 2>/dev/null || true)"
log_msg "SELinux context target=$CTX applied=$SRC_CTX"

# 5. Idempotency check via /proc/mounts and inode comparison
if grep -Fq " $TARGET " /proc/mounts 2>/dev/null; then
    SRC_INO="$(stat -c '%d:%i' "$SRC" 2>/dev/null || true)"
    TGT_INO="$(stat -c '%d:%i' "$TARGET" 2>/dev/null || true)"
    if [ -n "$SRC_INO" ] && [ "$SRC_INO" = "$TGT_INO" ]; then
        log_msg "Idempotent skip: $TARGET already bind-mounted to $SRC ($SRC_INO)."
        exit 0
    fi
    log_msg "Existing different mount detected on $TARGET ($TGT_INO vs $SRC_INO); unmounting first."
    umount -l "$TARGET" 2>/dev/null || true
fi

# 6. Execute bind-mount and best-effort read-only remount
if mount --bind "$SRC" "$TARGET" 2>>"$LOG"; then
    mount -o remount,ro,bind "$TARGET" 2>/dev/null || true
    TGT_SIZE="$(wc -c < "$TARGET" 2>/dev/null | tr -d ' ')"
    if [ "$TGT_SIZE" = "$SRC_SIZE" ]; then
        log_msg "SUCCESS: Bind-mounted $SRC -> $TARGET ($TGT_SIZE bytes)."
    else
        log_msg "WARNING: Size mismatch after mount (target=$TGT_SIZE vs src=$SRC_SIZE); rolling back."
        umount -l "$TARGET" 2>/dev/null || true
    fi
else
    log_msg "ERROR: mount --bind failed."
fi

exit 0
