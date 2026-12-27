# xperia5ii-tuning

Sony Xperia 5 II (`XQ-AS72` / `pdx206`, SM8250, stock firmware `58.2.A.10.126` / Linux `4.19.157-perf+`, APatch `11224` / KernelPatch `0.13.3`) hardware & kernel tuning kit — 5000mAh / 4.48V battery DTBO + KPM guard + aftermarket LCD hardware Gamma calibration.

> Forked from `lzghzr/APatch_kpm` and stripped down to only the modules and tools used on this device.

---

## Directory Layout

```text
.
├── .github/workflows/release.yml    # GitHub Actions 自动编译、校验与 Release 发布
├── KernelPatch/                     # Git submodule (KPM build headers)
├── battery/                         # 电池：内核防覆写 KPM + 零死循环加载器 + 4.48V/5000mAh DTBO
│   ├── kpm_batt_guard/              # xperia_ii_batt_guard v1.1.0 (Boot-Safe & Decoupled SRAM)
│   │   ├── xperia_ii_batt_guard.c
│   │   ├── Makefile
│   │   ├── build.sh
│   │   ├── pack_loader_apm.py
│   │   ├── test_scripts.sh
│   │   └── apm_loader/              # service.sh / action.sh / uninstall.sh / module.prop
│   └── dtbo/                        # 5000mAh / 4.48V DTBO 补丁与校验脚本
│       ├── dtbo.0.4480.dts
│       ├── dtbo_4480.diff
│       ├── unpack_dtbo.py
│       ├── patch_dts.py
│       ├── build_dtbo_4480.py
│       └── verify_dtbo_4480.py
├── display/                         # 屏幕：国产 LCD 高通 SDM 硬件 GC 暗部校色
│   ├── base/qdcm_calib_data_1.xml   # 原厂基础校准表（供 CI 源码构建）
│   ├── build_qdcm_bind.py           # 生成免元模块独立 bind-mount APM 包
│   ├── inspect_all_features.py
│   ├── post-fs-data.sh              # SELinux chcon + 0644 + 幂等 mount --bind
│   ├── uninstall.sh
│   └── qdcm_v2_validation_report.txt
└── release/                         # 本地编译输出目录（已加入 .gitignore，正式成品请前往 GitHub Releases 下载）
```

---

## Key Specifications & Safety Redlines

### 1. Battery (`battery/`)
- **DTBO (`dtbo_a_4480.img`)**:
  - Strict **4.48V (`4480000 uV`)** max float voltage (`fv-max-uv` & `al0`~`al5`), step-charging guard ceiling `4520 mV`, max fast-charge current `3500 mA`, `initial-capacity-uah = 5000000`, `al0 nom-batt-capacity-mah = 4860`.
  - Never uses 4.50V cell settings; never touches or erases MiscTA.
- **KPM (`xperia_ii_batt_guard_1.1.0.kpm`)**:
  - Hooks `power_supply_store_property` (scoped strictly to `bms`/`battery` with verified `58.2.A.10.126` struct offsets) to block Sony `charge_service` from overwriting `batt_aging_level > 0` or `charge_full < 3500000 uAh` from legacy MiscTA, while keeping Battery Care, H.S. Power Control, JEITA, and organic capacity learning intact.
  - Decouples `fg_sram_write` completely from `before_fg_sram_read` (capture-only leaf hook; SRAM reset triggered safely via `ctl0 sram`).
- **Zero-Bootloop Loader (`xperia5ii_batt_guard_loader_v1.1.0.zip`)**:
  - Dynamically loads the KPM via `kpatch` after `sys.boot_completed=1`, triggers `ctl0 sram`, and restores `al0` (`4480000 uV` / `4934000 uAh`) without embedding into `boot.img`.
  - Save your APatch SuperKey (chmod `600`) to `/data/adb/ap/.batt_guard_key` (persists across module updates) or `<moddir>/superkey.conf`.

### 2. Display (`display/`)
- Hardware Qualcomm SDM Gamma Correction (`FeatureType="8"`, 1024-entry `uint32` LE LUT) for aftermarket LCD dark-level fogging (0%~30% gray crush).
- Only enables and calibrates SDR modes (`ModeID 1, 2, 4, 6`); HDR modes (`ModeID 3, 5`) and all other 48 features remain byte-identical.
- Standalone `post-fs-data.sh` bind-mount (`files/qdcm_calib_data_1.xml`) — **zero `meta-overlayfs` metamodule required**.
- Two presets in `release/` (same module ID `xperia5ii_lcd_gc`, pick one):
  - `xperia5ii_lcd_gc_g135_bind.zip` — Gamma `1.35` (recommended baseline)
  - `xperia5ii_lcd_gc_scurve_bind.zip` — S-Curve (stronger shadow crush, preserved highlights)

---

## Build Instructions

Clone with submodule:
```sh
git clone --recursive https://github.com/unfly93/xperia5ii-tuning.git
```

Build KPM & zero-bootloop APM loader (Linux / WSL with `aarch64-linux-gnu-gcc` & Python 3):
```sh
bash battery/kpm_batt_guard/build.sh
sh battery/kpm_batt_guard/test_scripts.sh
python3 battery/kpm_batt_guard/pack_loader_apm.py
```

Build DTBO & LCD APM (outputs to local `release/`):
```sh
python3 battery/dtbo/build_dtbo_4480.py
python3 battery/dtbo/verify_dtbo_4480.py
python3 display/build_qdcm_bind.py
```

## Releases (GitHub Actions)

All prebuilt deliverables (`dtbo_a_4480.img`, `xperia_ii_batt_guard_*.kpm`, `xperia5ii_batt_guard_loader_*.zip`, `xperia5ii_lcd_gc_*_bind.zip`, and `SHA256SUMS.txt`) are built, audited, and published automatically by `.github/workflows/release.yml` when pushing a version tag (`v*`) or triggering `workflow_dispatch`:

```sh
git tag -a v1.1.0 -m "Release v1.1.0"
git push origin v1.1.0
```
