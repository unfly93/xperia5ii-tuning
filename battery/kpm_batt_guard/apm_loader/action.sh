#!/system/bin/sh
# APatch Action button: ensure loaded (fast mode, idempotent) & print live battery guard status
MODDIR="${0%/*}"
[ "$MODDIR" = "$0" ] && MODDIR="."
MODDIR="$(cd "$MODDIR" 2>/dev/null && pwd)"

sh "$MODDIR/service.sh" --now
echo "=== Xperia 5 II Battery Guard Status ==="
echo "batt_aging_level = $(cat /sys/class/power_supply/bms/batt_aging_level 2>/dev/null)"
echo "voltage_max      = $(cat /sys/class/power_supply/battery/voltage_max 2>/dev/null)"
echo "bms/charge_full  = $(cat /sys/class/power_supply/bms/charge_full 2>/dev/null)"
echo "bat/charge_full  = $(cat /sys/class/power_supply/battery/charge_full 2>/dev/null)"
echo "--- loader.log ---"
cat "$MODDIR/loader.log" 2>/dev/null || true
exit 0
