/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * Sony Xperia 5 II (PDX206 / SM8250, firmware 58.2.A.10.126)
 * Battery Aging & Capacity Guard KPM v1.1.0 (Boot-Safe & Decoupled SRAM)
 *
 * Key architectural fixes over v1.0.0:
 * 1. Complete decoupling of fg_sram_write from before_fg_sram_read:
 *    - before_fg_sram_read ONLY performs a lock-free one-shot capture of
 *      struct fg_dev * (guarded by atomic fg_captured) and immediately
 *      short-circuits on all subsequent calls.
 *    - fg_sram_write is NEVER invoked inside before_fg_sram_read, eliminating
 *      early-boot fg_gen4_probe sram_rw_lock mutex self-deadlock and hook
 *      re-entrancy crashes.
 *    - SRAM reset (word 291, offset 0 -> target_aging) is triggered strictly
 *      on-demand via ctl0("sram") in safe user/syscall context after boot.
 * 2. Strict boot-safe defensive validation in before_psy_store:
 *    - Validates dev, psy (dev + 0xb8), psy->use_cnt (psy + 0x4b0 >= 1),
 *      psy->desc (psy + 0x00), psy->desc->name, attr, attr->name, buf, count.
 *    - Scoped exclusively to "bms" and "battery" power_supply instances.
 * 3. Paired hook_wrapN / hook_unwrap lifecycle with RCU-safe exit:
 *    - Uses hook_unwrap() (not raw unhook()) in reverse registration order,
 *      with zero blocking/sleeping operations inside KPM_EXIT.
 */

#include <compiler.h>
#include <hook.h>
#include <kpmodule.h>
#include <kputils.h>
#include <ksyms.h>
#include <linux/kernel.h>
#include <linux/printk.h>

KPM_NAME("xperia_ii_batt_guard");
KPM_VERSION(MYKPM_VERSION);
KPM_LICENSE("GPL v2");
KPM_AUTHOR("custom-pdx206");
KPM_DESCRIPTION("Boot-safe guard for Xperia 5 II batt_aging_level & learned charge_full (decoupled SRAM reset via ctl0)");

#define FG_IMA_DEFAULT           0
#define SOMC_AGING_LEVEL_WORD    291
#define SOMC_AGING_LEVEL_OFFSET  0
#define DEFAULT_MIN_CAP_UAH      3500000LL
#define MAX_SYSFS_NAME_LEN       48
#define MAX_SYSFS_BUF_LEN        64

/*
 * Stock PDX206 (58.2.A.10.126, Linux 4.19.157-perf+) verified struct offsets:
 *   power_supply_store_property @ 0x00b531a0: ldr x20, [x0, #184]  (dev->driver_data)
 *   power_supply_set_property   @ 0x00b51f78: ldr w8,  [x0, #1200] (psy->use_cnt)
 *   power_supply_set_property   @ 0x00b51f8c: ldr x8,  [x0]        (psy->desc)
 */
#define PDX206_DEV_DRVDATA_OFF   0xb8
#define PDX206_PSY_DESC_OFF      0x00
#define PDX206_PSY_USECNT_OFF    0x4b0

struct fg_dev;
struct device;
struct device_attribute;

static int (*fg_sram_read)(struct fg_dev *fg, u16 address, u8 offset, u8 *val, int len, int flags) = 0;
static int (*fg_sram_write)(struct fg_dev *fg, u16 address, u8 offset, u8 *val, int len, int flags) = 0;
static ssize_t (*power_supply_store_property)(struct device *dev, struct device_attribute *attr,
                                              const char *buf, size_t count) = 0;

static u8 target_aging = 0;
static int guard_enabled = 1;
static int sram_hook_active = 0;
static int psy_hook_active = 0;

static int fg_captured = 0;
static struct fg_dev *fg_ptr = NULL;
static int sram_busy = 0;
static int sram_done = 0;
static int sram_last_rc = 0;

static long long min_cap_uah = DEFAULT_MIN_CAP_UAH;
static unsigned long long blocked_aging_cnt = 0;
static unsigned long long blocked_cap_cnt = 0;

static int local_streq_n(const char *a, const char *b, size_t max_len) {
    size_t i = 0;
    if (!a || !b || is_bad_address((void *)a) || is_bad_address((void *)b))
        return 0;
    while (i < max_len) {
        char ca = a[i];
        char cb = b[i];
        if (ca != cb)
            return 0;
        if (ca == '\0')
            return 1;
        i++;
    }
    return 0;
}

static int local_parse_s64(const char *buf, size_t count, long long *out) {
    size_t i = 0;
    int neg = 0;
    int has_digit = 0;
    long long val = 0;

    if (!buf || count == 0 || !out)
        return 0;
    if (count > MAX_SYSFS_BUF_LEN)
        count = MAX_SYSFS_BUF_LEN;

    while (i < count && (buf[i] == ' ' || buf[i] == '\t'))
        i++;

    if (i < count && (buf[i] == '-' || buf[i] == '+')) {
        neg = (buf[i] == '-');
        i++;
    }

    while (i < count && buf[i] >= '0' && buf[i] <= '9') {
        has_digit = 1;
        if (val > 900000000000000000LL)
            return 0;
        val = val * 10 + (buf[i] - '0');
        i++;
    }

    if (!has_digit)
        return 0;

    *out = neg ? -val : val;
    return 1;
}

/*
 * Ultra-lightweight, lock-free, non-sleeping one-shot fg_dev capture.
 * NEVER calls fg_sram_write() or printk() in this context.
 */
static void before_fg_sram_read(hook_fargs6_t *args, void *udata) {
    struct fg_dev *cand;
    int expected = 0;

    if (__atomic_load_n(&fg_captured, __ATOMIC_ACQUIRE))
        return;

    if (!args || is_bad_address((void *)args))
        return;

    cand = (struct fg_dev *)args->arg0;
    if (!cand || is_bad_address((void *)cand))
        return;

    if (__atomic_compare_exchange_n(&fg_captured, &expected, 1, 0,
                                    __ATOMIC_ACQ_REL, __ATOMIC_RELAXED)) {
        __atomic_store_n(&fg_ptr, cand, __ATOMIC_RELEASE);
    }
}

static void before_psy_store(hook_fargs4_t *args, void *udata) {
    void *dev_raw;
    void *attr_raw;
    const char *buf;
    size_t count;
    void *psy_raw;
    void *desc_raw;
    const char *psy_name;
    const char *attr_name;
    int use_cnt;

    if (!__atomic_load_n(&guard_enabled, __ATOMIC_ACQUIRE))
        return;
    if (!args || is_bad_address((void *)args))
        return;

    dev_raw = (void *)args->arg0;
    attr_raw = (void *)args->arg1;
    buf = (const char *)args->arg2;
    count = (size_t)args->arg3;

    if (!dev_raw || !attr_raw || !buf || count == 0 || count > MAX_SYSFS_BUF_LEN)
        return;
    if (is_bad_address(dev_raw) || is_bad_address(attr_raw) || is_bad_address((void *)buf))
        return;

    /* Validate psy = dev_get_drvdata(dev) and ensure power_supply is initialized */
    psy_raw = *(void *const *)((const char *)dev_raw + PDX206_DEV_DRVDATA_OFF);
    if (!psy_raw || is_bad_address(psy_raw))
        return;

    use_cnt = *(const int *)((const char *)psy_raw + PDX206_PSY_USECNT_OFF);
    if (use_cnt <= 0)
        return;

    /* Validate psy->desc and psy->desc->name; only guard "bms" and "battery" */
    desc_raw = *(void *const *)((const char *)psy_raw + PDX206_PSY_DESC_OFF);
    if (!desc_raw || is_bad_address(desc_raw))
        return;

    psy_name = *(const char *const *)desc_raw;
    if (!psy_name || is_bad_address((void *)psy_name))
        return;

    if (!local_streq_n(psy_name, "bms", MAX_SYSFS_NAME_LEN) &&
        !local_streq_n(psy_name, "battery", MAX_SYSFS_NAME_LEN))
        return;

    /* struct device_attribute { struct attribute { const char *name; ... } attr; ... }; */
    attr_name = *(const char *const *)attr_raw;
    if (!attr_name || is_bad_address((void *)attr_name))
        return;

    if (local_streq_n(attr_name, "batt_aging_level", MAX_SYSFS_NAME_LEN) ||
        local_streq_n(attr_name, "batt_age_level", MAX_SYSFS_NAME_LEN)) {
        long long val = 0;
        u8 lim = __atomic_load_n(&target_aging, __ATOMIC_RELAXED);
        if (local_parse_s64(buf, count, &val) && val > (long long)lim) {
            unsigned long long hits = __atomic_add_fetch(&blocked_aging_cnt, 1, __ATOMIC_RELAXED);
            logki("batt_guard: blocked %s/%s=%lld (keep <=%u), hits=%llu\n",
                  psy_name, attr_name, val, (unsigned)lim, hits);
            args->skip_origin = 1;
            args->ret = (uint64_t)count;
            return;
        }
        return;
    }

    if (local_streq_n(attr_name, "charge_full", MAX_SYSFS_NAME_LEN)) {
        long long val = 0;
        long long min_cap = __atomic_load_n(&min_cap_uah, __ATOMIC_RELAXED);
        if (local_parse_s64(buf, count, &val) && val > 0 && val < min_cap) {
            unsigned long long hits = __atomic_add_fetch(&blocked_cap_cnt, 1, __ATOMIC_RELAXED);
            logki("batt_guard: blocked %s/%s=%lld (< %lld uAh), hits=%llu\n",
                  psy_name, attr_name, val, min_cap, hits);
            args->skip_origin = 1;
            args->ret = (uint64_t)count;
            return;
        }
        return;
    }
}

static int trigger_sram_reset_safe(void) {
    struct fg_dev *fg;
    u8 val;
    int rc;

    if (__atomic_exchange_n(&sram_busy, 1, __ATOMIC_ACQ_REL) != 0)
        return -16; /* -EBUSY */

    fg = __atomic_load_n(&fg_ptr, __ATOMIC_ACQUIRE);
    if (!fg || is_bad_address((void *)fg)) {
        sram_last_rc = -11; /* -EAGAIN: fg_ptr not yet captured */
        logkw("batt_guard: sram skipped (fg_ptr not captured yet; read /sys/class/power_supply/bms/voltage_ocv first)\n");
        __atomic_store_n(&sram_busy, 0, __ATOMIC_RELEASE);
        return sram_last_rc;
    }

    if (!fg_sram_write || is_bad_address((void *)fg_sram_write)) {
        sram_last_rc = -2; /* -ENOENT */
        logke("batt_guard: fg_sram_write unavailable\n");
        __atomic_store_n(&sram_busy, 0, __ATOMIC_RELEASE);
        return sram_last_rc;
    }

    val = __atomic_load_n(&target_aging, __ATOMIC_RELAXED);
    rc = fg_sram_write(fg, SOMC_AGING_LEVEL_WORD, SOMC_AGING_LEVEL_OFFSET,
                       &val, 1, FG_IMA_DEFAULT);
    sram_last_rc = rc;
    if (rc < 0) {
        logke("batt_guard: fg_sram_write aging=%u failed rc=%d\n", (unsigned)val, rc);
    } else {
        __atomic_store_n(&sram_done, 1, __ATOMIC_RELEASE);
        logki("batt_guard: fg_sram_write aging=%u success\n", (unsigned)val);
    }

    __atomic_store_n(&sram_busy, 0, __ATOMIC_RELEASE);
    return rc;
}

static long batt_guard_ctl0(const char *args, char *__user out_msg, int outlen) {
    char echo[256];
    int len;

    if (args && !is_bad_address((void *)args) && args[0] != '\0') {
        if (local_streq_n(args, "disable", 16) || local_streq_n(args, "off", 16)) {
            __atomic_store_n(&guard_enabled, 0, __ATOMIC_RELEASE);
        } else if (local_streq_n(args, "enable", 16) || local_streq_n(args, "on", 16)) {
            __atomic_store_n(&guard_enabled, 1, __ATOMIC_RELEASE);
        } else if (local_streq_n(args, "sram", 16)) {
            trigger_sram_reset_safe();
        }
    }

    len = snprintf(echo, sizeof(echo),
                   "enabled=%d aging=%u min_cap=%lld blk_age=%llu blk_cap=%llu fg_cap=%d sram_done=%d sram_rc=%d\n",
                   __atomic_load_n(&guard_enabled, __ATOMIC_ACQUIRE),
                   (unsigned)__atomic_load_n(&target_aging, __ATOMIC_RELAXED),
                   __atomic_load_n(&min_cap_uah, __ATOMIC_RELAXED),
                   __atomic_load_n(&blocked_aging_cnt, __ATOMIC_RELAXED),
                   __atomic_load_n(&blocked_cap_cnt, __ATOMIC_RELAXED),
                   __atomic_load_n(&fg_captured, __ATOMIC_ACQUIRE),
                   __atomic_load_n(&sram_done, __ATOMIC_ACQUIRE),
                   sram_last_rc);

    if (len < 0)
        len = 0;
    else if ((size_t)len >= sizeof(echo))
        len = (int)sizeof(echo) - 1;

    logki("batt_guard: %s", echo);
    if (out_msg && outlen > 0) {
        int cp = len + 1;
        if (cp > outlen)
            cp = outlen;
        compat_copy_to_user(out_msg, echo, cp);
    }
    return 0;
}

static long batt_guard_init(const char *args, const char *event, void *__user reserved) {
    hook_err_t err;
    const char *ev_str = (event && !is_bad_address((void *)event)) ? event : "null";

    if (args && !is_bad_address((void *)args) &&
        args[0] >= '0' && args[0] <= '5' && args[1] == '\0') {
        target_aging = (u8)(args[0] - '0');
    }

    pr_info("batt_guard: init v%s (event=%s, target_aging=%u)\n",
            MYKPM_VERSION, ev_str, (unsigned)target_aging);

    power_supply_store_property =
        (typeof(power_supply_store_property))kallsyms_lookup_name("power_supply_store_property");
    if (!power_supply_store_property || is_bad_address((void *)power_supply_store_property)) {
        pr_err("batt_guard: power_supply_store_property not found, degrading cleanly\n");
        power_supply_store_property = 0;
        return -21;
    }

    err = hook_wrap4((void *)power_supply_store_property, before_psy_store, 0, 0);
    if (err) {
        pr_err("batt_guard: hook power_supply_store_property failed rc=%d\n", err);
        power_supply_store_property = 0;
        return -23;
    }
    psy_hook_active = 1;
    pr_info("batt_guard: hook power_supply_store_property success\n");

    /*
     * Optional lightweight fg_dev pointer capture hook.
     * Failure here degrades gracefully to psy guard only without aborting boot.
     */
    fg_sram_write = (typeof(fg_sram_write))kallsyms_lookup_name("fg_sram_write");
    fg_sram_read = (typeof(fg_sram_read))kallsyms_lookup_name("fg_sram_read");
    if (fg_sram_write && !is_bad_address((void *)fg_sram_write) &&
        fg_sram_read && !is_bad_address((void *)fg_sram_read)) {
        err = hook_wrap6((void *)fg_sram_read, before_fg_sram_read, 0, 0);
        if (err) {
            pr_err("batt_guard: hook fg_sram_read failed rc=%d (psy guard remains active)\n", err);
            fg_sram_read = 0;
        } else {
            sram_hook_active = 1;
            pr_info("batt_guard: hook fg_sram_read capture-only success\n");
        }
    } else {
        fg_sram_write = 0;
        fg_sram_read = 0;
        pr_info("batt_guard: fg_sram symbols unavailable (psy guard only)\n");
    }

    return 0;
}

static long batt_guard_exit(void *__user reserved) {
    /* Quiesce callbacks first so concurrent invocations return immediately */
    __atomic_store_n(&guard_enabled, 0, __ATOMIC_RELEASE);
    __atomic_store_n(&fg_captured, 1, __ATOMIC_RELEASE);

    /* Unwrap strictly in reverse registration order; zero sleeping/blocking calls */
    if (sram_hook_active && fg_sram_read && !is_bad_address((void *)fg_sram_read)) {
        hook_unwrap((void *)fg_sram_read, (void *)before_fg_sram_read, 0);
        sram_hook_active = 0;
    }
    if (psy_hook_active && power_supply_store_property && !is_bad_address((void *)power_supply_store_property)) {
        hook_unwrap((void *)power_supply_store_property, (void *)before_psy_store, 0);
        psy_hook_active = 0;
    }

    __atomic_store_n(&fg_ptr, NULL, __ATOMIC_RELEASE);
    fg_sram_read = 0;
    fg_sram_write = 0;
    power_supply_store_property = 0;

    logki("batt_guard: exited cleanly (blk_age=%llu blk_cap=%llu)\n",
          __atomic_load_n(&blocked_aging_cnt, __ATOMIC_RELAXED),
          __atomic_load_n(&blocked_cap_cnt, __ATOMIC_RELAXED));
    return 0;
}

KPM_INIT(batt_guard_init);
KPM_CTL0(batt_guard_ctl0);
KPM_EXIT(batt_guard_exit);
