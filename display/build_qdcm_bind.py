#!/usr/bin/env python3
"""
Sony Xperia 5 II (pdx206) Aftermarket LCD Hardware GC Calibration Builder
- Patches ONLY SDR modes (ModeID 1, 2, 4, 6) FeatureType="8" (1024-entry uint32 LE LUT)
- Preserves 12-byte GC header, HDR modes (ModeID 3, 5), and all other 48 features byte-identical
- Packs standalone bind-mount APM ZIPs (files/qdcm_calib_data_1.xml + post-fs-data.sh + uninstall.sh)
  requiring ZERO meta-overlayfs metamodule.
"""

import argparse
import hashlib
import re
import struct
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

BASE = Path(__file__).resolve().parent
REPO_ROOT = BASE.parent
DEFAULT_INPUT_XML = REPO_ROOT / ".local_backup" / "stock_img" / "qdcm_calib_data_1.xml"
DEFAULT_OUT_DIR = REPO_ROOT / "release"
POST_FS = BASE / "post-fs-data.sh"
UNINSTALL = BASE / "uninstall.sh"

EXPECTED_DATA_SIZE = 12300
EXPECTED_HEX_LEN = 24600
HEADER_HEX_LEN = 24
LUT_ENTRIES = 1024


def _assert_monotonic(lut: list[int], expect_max: int):
    assert len(lut) == LUT_ENTRIES and lut[0] == 0 and lut[-1] == expect_max
    for i in range(LUT_ENTRIES - 1):
        assert 0 <= lut[i] <= lut[i + 1] <= 1023


def compute_power_lut(gamma: float) -> tuple[list[int], list[int], list[int]]:
    lut = [max(0, min(1023, int(round(1023.0 * ((i / 1023.0) ** gamma))))) for i in range(LUT_ENTRIES)]
    _assert_monotonic(lut, 1023)
    return lut, list(lut), list(lut)


def compute_scurve_lut(
    gamma_dark: float = 1.46,
    gamma_high: float = 0.98,
    blend_power: float = 0.85,
) -> tuple[list[int], list[int], list[int]]:
    lut = []
    for i in range(LUT_ENTRIES):
        if i == 0:
            y = 0.0
        elif i == 1023:
            y = 1.0
        else:
            x = i / 1023.0
            w = x ** blend_power
            g_eff = gamma_dark * (1.0 - w) + gamma_high * w
            y = x ** g_eff
        lut.append(max(0, min(1023, int(round(1023.0 * y)))))
    _assert_monotonic(lut, 1023)
    return lut, list(lut), list(lut)


def build_feature8_hex(orig_header_hex: str, r: list[int], g: list[int], b: list[int]) -> str:
    payload = struct.pack(f"<{LUT_ENTRIES}I", *r) + struct.pack(f"<{LUT_ENTRIES}I", *g) + struct.pack(f"<{LUT_ENTRIES}I", *b)
    full_hex = orig_header_hex.upper() + payload.hex().upper()
    assert len(full_hex) == EXPECTED_HEX_LEN
    return full_hex


def patch_xml_sdr_gc(xml_text: str, r: list[int], g: list[int], b: list[int]) -> str:
    mode_pat = re.compile(r'(<Mode\b[^>]*>)(.*?)(</Mode>)', re.DOTALL)
    ft8_pat = re.compile(
        r'(<Feature\b[^>]*\bFeatureType="8"[^>]*\bDataSize="12300"[^>]*>)(.*?)(</Feature>)',
        re.DOTALL,
    )
    patched_modes = 0

    def repl_mode(m: re.Match) -> str:
        nonlocal patched_modes
        open_tag, body, close_tag = m.group(1), m.group(2), m.group(3)
        if 'DynamicRange="sdr"' not in open_tag:
            return m.group(0)

        def repl_ft8(fm: re.Match) -> str:
            nonlocal patched_modes
            f_open, f_hex, f_close = fm.group(1), fm.group(2), fm.group(3)
            f_open_new = f_open.replace('Disable="true"', 'Disable="false"')
            orig_hex = f_hex.strip()
            assert len(orig_hex) == EXPECTED_HEX_LEN
            new_hex = build_feature8_hex(orig_hex[:HEADER_HEX_LEN], r, g, b)
            patched_modes += 1
            return f"{f_open_new}{new_hex}{f_close}"

        body_new, cnt = ft8_pat.subn(repl_ft8, body, count=1)
        assert cnt == 1, f"Expected FeatureType=8 in SDR mode: {open_tag}"
        return f"{open_tag}{body_new}{close_tag}"

    out_text = mode_pat.sub(repl_mode, xml_text)
    assert patched_modes == 4, f"Expected 4 SDR modes patched, got {patched_modes}"
    ET.fromstring(out_text.encode("utf-8"))
    return out_text


def add_bytes_with_mode(zf: zipfile.ZipFile, arcname: str, data: bytes, mode: int):
    zi = zipfile.ZipInfo(arcname)
    zi.create_system = 3
    zi.external_attr = ((0o100000 | mode) << 16)
    zi.compress_type = zipfile.ZIP_DEFLATED
    zf.writestr(zi, data)


VARIANTS = [
    (
        "xperia5ii_lcd_gc_g135_bind.zip",
        "Xperia 5 II LCD GC Calibration (Gamma 1.35 Standalone Bind)",
        "v2.1-g135-bind",
        "210",
        "SDR hardware GC Gamma 1.35 calibration for aftermarket LCD on pdx206. Standalone post-fs-data.sh bind-mount (no metamodule needed), HDR untouched.",
        lambda: compute_power_lut(1.35),
    ),
    (
        "xperia5ii_lcd_gc_scurve_bind.zip",
        "Xperia 5 II LCD GC Calibration (S-Curve Standalone Bind)",
        "v2.1-scurve-bind",
        "211",
        "SDR hardware GC S-Curve dark-crushing calibration for aftermarket LCD on pdx206. Standalone post-fs-data.sh bind-mount (no metamodule needed), HDR untouched.",
        lambda: compute_scurve_lut(1.46, 0.98, 0.85),
    ),
]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT_XML, help="Stock qdcm_calib_data_1.xml path")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR, help="Output directory for APM ZIPs")
    args = parser.parse_args()

    assert args.input.exists(), f"Missing stock QDCM XML: {args.input}"
    orig_text = args.input.read_text(encoding="utf-8")
    post_bytes = POST_FS.read_bytes().replace(b"\r\n", b"\n")
    uninst_bytes = UNINSTALL.read_bytes().replace(b"\r\n", b"\n")
    args.out_dir.mkdir(parents=True, exist_ok=True)

    for zip_name, mod_name, ver, ver_code, desc, lut_fn in VARIANTS:
        r, g, b = lut_fn()
        xml_bytes = patch_xml_sdr_gc(orig_text, r, g, b).encode("utf-8")
        assert len(xml_bytes) == 2219817, f"Unexpected XML size: {len(xml_bytes)}"

        prop = (
            f"id=xperia5ii_lcd_gc\n"
            f"name={mod_name}\n"
            f"version={ver}\n"
            f"versionCode={ver_code}\n"
            f"author=custom-pdx206\n"
            f"description={desc}\n"
        ).encode("utf-8")

        zip_path = args.out_dir / zip_name
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
            add_bytes_with_mode(zf, "module.prop", prop, 0o644)
            add_bytes_with_mode(zf, "post-fs-data.sh", post_bytes, 0o755)
            add_bytes_with_mode(zf, "uninstall.sh", uninst_bytes, 0o755)
            add_bytes_with_mode(zf, "files/qdcm_calib_data_1.xml", xml_bytes, 0o644)

        with zipfile.ZipFile(zip_path, "r") as zf:
            assert zf.testzip() is None

        sha = hashlib.sha256(zip_path.read_bytes()).hexdigest()
        print(f"Built LCD APM: {zip_path} ({zip_path.stat().st_size} B) sha256={sha}")


if __name__ == "__main__":
    main()
