#!/usr/bin/env python3
"""Independent verification of release/dtbo_a_4480.img against safety redlines and stock header."""

import argparse
import hashlib
import struct
import subprocess
from pathlib import Path

BASE = Path(__file__).resolve().parent
REPO_ROOT = BASE.parent.parent
DEFAULT_ORIG_IMG = REPO_ROOT / ".local_backup" / "stock_img" / "dtbo_a_backup.img"
DEFAULT_NEW_IMG = REPO_ROOT / "release" / "dtbo_a_4480.img"
VERIFY_DTB = BASE / "verify_extracted.dtb"


def to_wsl_path(p: Path) -> str:
    resolved = p.resolve()
    drive = resolved.drive.rstrip(":").lower()
    rest = resolved.as_posix().split(":", 1)[1]
    return f"/mnt/{drive}{rest}"


def read_header(path: Path):
    with path.open("rb") as f:
        hdr = f.read(64)
    return struct.unpack(">8I", hdr[:32]), struct.unpack(">8I", hdr[32:64])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--orig", type=Path, default=DEFAULT_ORIG_IMG)
    parser.add_argument("--img", type=Path, default=DEFAULT_NEW_IMG)
    args = parser.parse_args()

    orig_table, orig_entry = read_header(args.orig)
    new_table, new_entry = read_header(args.img)
    new_data = args.img.read_bytes()
    sha256 = hashlib.sha256(new_data).hexdigest()

    assert new_table[0] == orig_table[0] == 0xD7B7AB1E, "DTBO magic mismatch"
    assert new_table[1] == len(new_data), f"total_size {new_table[1]} != file size {len(new_data)}"
    assert new_table[2:] == orig_table[2:], f"Header metadata mismatch: {new_table[2:]} vs {orig_table[2:]}"
    assert new_entry[1:] == orig_entry[1:], f"Entry metadata mismatch: {new_entry[1:]} vs {orig_entry[1:]}"
    dt_size, dt_offset = new_entry[0], new_entry[1]
    assert dt_offset + dt_size == len(new_data)

    dtb = new_data[dt_offset : dt_offset + dt_size]
    assert struct.unpack(">I", dtb[:4])[0] == 0xD00DFEED, "Invalid FDT magic"

    VERIFY_DTB.write_bytes(dtb)
    try:
        wsl_dtb = to_wsl_path(VERIFY_DTB)
        checks = [
            ("/fragment@2/__overlay__/qcom,pm8150b@2/qcom,qpnp-smb5", "qcom,fv-max-uv", 4480000),
            ("/fragment@2/__overlay__/qcom,pm8150b@2/qpnp,fg", "qcom,fg-empty-voltage", 3000),
            ("/fragment@127/__overlay__/somc,battery-data-al0/qcom,pdx206_tdk_4400mv", "qcom,max-voltage-uv", 4480000),
            ("/fragment@127/__overlay__/somc,battery-data-al0/qcom,pdx206_tdk_4400mv", "qcom,fg-cc-cv-threshold-mv", 4470),
            ("/fragment@127/__overlay__/somc,battery-data-al0/qcom,pdx206_tdk_4400mv", "qcom,fastchg-current-ma", 3500),
            ("/fragment@127/__overlay__/somc,battery-data-al0/qcom,pdx206_tdk_4400mv", "somc,initial-capacity-uah", 5000000),
            ("/fragment@127/__overlay__/somc,battery-data-al0/qcom,pdx206_tdk_4400mv", "qcom,nom-batt-capacity-mah", 4860),
        ]

        print(f"Verified image: {args.img}")
        print(f"  File size : {len(new_data)} bytes")
        print(f"  SHA-256   : {sha256}")
        for node, prop, expected in checks:
            out = subprocess.check_output(["wsl", "fdtget", "-t", "u", wsl_dtb, node, prop], text=True).strip()
            val = int(out)
            assert val == expected, f"{node}:{prop} = {val}, expected {expected}"
            print(f"  [OK] {prop} = {val}")

        out_term = subprocess.check_output(
            ["wsl", "fdtget", "-t", "i", wsl_dtb, "/fragment@2/__overlay__/qcom,pm8150b@2/qcom,qpnp-smb5", "qcom,chg-term-current-ma"],
            text=True,
        ).strip()
        assert int(out_term) == -246
        print(f"  [OK] qcom,chg-term-current-ma = {out_term}")

        al_nodes = [
            ("al0", "qcom,pdx206_tdk_4400mv", 4480),
            ("al1", "qcom,pdx206_tdk_4370mv", 4450),
            ("al2", "qcom,pdx206_tdk_4340mv", 4430),
            ("al3", "qcom,pdx206_tdk_4300mv", 4400),
            ("al4", "qcom,pdx206_tdk_4250mv", 4370),
            ("al5", "qcom,pdx206_tdk_4200mv", 4350),
        ]
        for al, sub, max_fv in al_nodes:
            node = f"/fragment@127/__overlay__/somc,battery-data-{al}/{sub}"
            out_step = subprocess.check_output(["wsl", "fdtget", "-t", "i", wsl_dtb, node, "somc,step-cfg"], text=True).strip()
            vals = [int(x) for x in out_step.split()]
            assert len(vals) % 7 == 0
            max_v_hi = max(vals[i + 3] for i in range(0, len(vals), 7))
            max_fcc = max(vals[i + 4] for i in range(0, len(vals), 7))
            actual_max_fv = max(vals[i + 5] for i in range(0, len(vals), 7))
            assert max_v_hi == 4520 and max_fcc == 3500 and actual_max_fv == max_fv
            print(f"  [OK] {al} step-cfg: max_v_hi={max_v_hi}mV, max_fcc={max_fcc}mA, max_fv={actual_max_fv}mV")
    finally:
        VERIFY_DTB.unlink(missing_ok=True)

    print("ALL DTBO BINARY & SAFETY CHECKS PASSED!")


if __name__ == "__main__":
    main()
