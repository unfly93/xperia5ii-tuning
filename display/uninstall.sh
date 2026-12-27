#!/system/bin/sh
# Safely rollback bind-mount upon module uninstall
TARGET="/vendor/etc/qdcm_calib_data_1.xml"
if grep -Fq " $TARGET " /proc/mounts 2>/dev/null; then
    umount -l "$TARGET" 2>/dev/null || true
fi
exit 0
