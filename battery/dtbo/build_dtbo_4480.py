#!/usr/bin/env python3
"""
Compile modified DTS (dtbo.0.4480.dts) via WSL dtc and pack into DTBO image
matching the exact header, entry table, and page_size of stock dtbo_a_backup.img.
"""

import argparse
import hashlib
import os
import struct
import subprocess
from pathlib import Path

BASE = Path(__file__).resolve().parent
REPO_ROOT = BASE.parent.parent
DEFAULT_ORIG_IMG = REPO_ROOT / ".local_backup" / "stock_img" / "dtbo_a_backup.img"
MOD_DTS = BASE / "dtbo.0.4480.dts"
OUT_DTB = BASE / "dtbo.0.4480.dtb"
DEFAULT_OUT_IMG = REPO_ROOT / "release" / "dtbo_a_4480.img"


def to_wsl_path(p: Path) -> str:
    resolved = p.resolve()
    drive = resolved.drive.rstrip(":").lower()
    rest = resolved.as_posix().split(":", 1)[1]
    return f"/mnt/{drive}{rest}"


def pack_dtbo_like_orig(orig_img_path: Path, dtb_bytes: bytes) -> bytes:
    with orig_img_path.open("rb") as f:
        orig_hdr = f.read(64)

    magic, _orig_total_size, header_size, dt_entry_size, dt_entry_count, dt_entries_offset, page_size, version = (
        struct.unpack(">8I", orig_hdr[:32])
    )
    assert magic == 0xD7B7AB1E, f"Unexpected DTBO magic: 0x{magic:08x}"
    assert dt_entry_count == 1, f"Expected 1 DT entry, got {dt_entry_count}"
    assert header_size == 32 and dt_entry_size == 32 and dt_entries_offset == 32

    _orig_dt_size, dt_offset, dt_id, dt_rev, c0, c1, c2, c3 = struct.unpack(">8I", orig_hdr[32:64])
    assert dt_offset == 64

    dt_size = len(dtb_bytes)
    total_size = dt_offset + dt_size

    new_table_hdr = struct.pack(
        ">8I",
        magic,
        total_size,
        header_size,
        dt_entry_size,
        dt_entry_count,
        dt_entries_offset,
        page_size,
        version,
    )
    new_entry_hdr = struct.pack(">8I", dt_size, dt_offset, dt_id, dt_rev, c0, c1, c2, c3)
    return new_table_hdr + new_entry_hdr + dtb_bytes


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--orig", type=Path, default=DEFAULT_ORIG_IMG, help="Stock dtbo_a_backup.img path")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT_IMG, help="Output DTBO image path")
    parser.add_argument("--pad-page", action="store_true", help="Pad output image to 4096-byte page boundary")
    args = parser.parse_args()

    assert args.orig.exists(), f"Missing stock DTBO backup: {args.orig}"

    cmd = ["wsl", "dtc", "-q", "-I", "dts", "-O", "dtb", "-o", to_wsl_path(OUT_DTB), to_wsl_path(MOD_DTS)]
    subprocess.run(cmd, check=True)

    dtb_bytes = OUT_DTB.read_bytes()
    assert struct.unpack(">I", dtb_bytes[:4])[0] == 0xD00DFEED, "Invalid compiled DTB magic"

    img_bytes = pack_dtbo_like_orig(args.orig, dtb_bytes)
    if args.pad_page and (len(img_bytes) % 4096):
        img_bytes += b"\x00" * (4096 - (len(img_bytes) % 4096))

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(img_bytes)
    OUT_DTB.unlink(missing_ok=True)

    sha = hashlib.sha256(img_bytes).hexdigest()
    print(f"Built DTBO: {args.out} ({len(img_bytes)} B) sha256={sha}")


if __name__ == "__main__":
    main()
