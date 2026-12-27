#!/usr/bin/env python3
"""
Compile modified DTS (dtbo.0.4480.dts) via dtc (native on Linux, via WSL on Windows)
and pack into DTBO image matching the exact stock PDX206 header, entry table, and page_size.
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

# Stock Sony Xperia 5 II (XQ-AS72 / pdx206, 58.2.A.10.126) verified DTBO header constants
PDX206_DTBO_MAGIC = 0xD7B7AB1E
PDX206_HEADER_SIZE = 32
PDX206_ENTRY_SIZE = 32
PDX206_ENTRY_COUNT = 1
PDX206_ENTRIES_OFFSET = 32
PDX206_PAGE_SIZE = 4096
PDX206_VERSION = 0
PDX206_DT_OFFSET = 64
PDX206_DT_ID = 0
PDX206_DT_REV = 0
PDX206_CUSTOM = (0, 0, 0, 0)


def to_tool_path(p: Path) -> str:
    resolved = p.resolve()
    if os.name == "nt":
        drive = resolved.drive.rstrip(":").lower()
        rest = resolved.as_posix().split(":", 1)[1]
        return f"/mnt/{drive}{rest}"
    return str(resolved)


def run_dtc(dts_path: Path, dtb_path: Path):
    cmd = ["dtc", "-q", "-I", "dts", "-O", "dtb", "-o", to_tool_path(dtb_path), to_tool_path(dts_path)]
    if os.name == "nt":
        cmd = ["wsl", *cmd]
    subprocess.run(cmd, check=True)


def pack_dtbo(dtb_bytes: bytes, orig_img_path: Path | None = None) -> bytes:
    if orig_img_path and orig_img_path.exists():
        with orig_img_path.open("rb") as f:
            orig_hdr = f.read(64)
        magic, _orig_total, header_size, dt_entry_size, dt_entry_count, dt_entries_offset, page_size, version = (
            struct.unpack(">8I", orig_hdr[:32])
        )
        _orig_dt_size, dt_offset, dt_id, dt_rev, c0, c1, c2, c3 = struct.unpack(">8I", orig_hdr[32:64])
        assert magic == PDX206_DTBO_MAGIC and dt_entry_count == 1 and dt_offset == 64
    else:
        magic = PDX206_DTBO_MAGIC
        header_size = PDX206_HEADER_SIZE
        dt_entry_size = PDX206_ENTRY_SIZE
        dt_entry_count = PDX206_ENTRY_COUNT
        dt_entries_offset = PDX206_ENTRIES_OFFSET
        page_size = PDX206_PAGE_SIZE
        version = PDX206_VERSION
        dt_offset = PDX206_DT_OFFSET
        dt_id = PDX206_DT_ID
        dt_rev = PDX206_DT_REV
        c0, c1, c2, c3 = PDX206_CUSTOM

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
    parser.add_argument("--orig", type=Path, default=DEFAULT_ORIG_IMG, help="Optional stock dtbo_a_backup.img")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT_IMG, help="Output DTBO image path")
    parser.add_argument("--pad-page", action="store_true", help="Pad output image to 4096-byte page boundary")
    args = parser.parse_args()

    run_dtc(MOD_DTS, OUT_DTB)
    try:
        dtb_bytes = OUT_DTB.read_bytes()
    finally:
        OUT_DTB.unlink(missing_ok=True)

    assert struct.unpack(">I", dtb_bytes[:4])[0] == 0xD00DFEED, "Invalid compiled DTB magic"

    img_bytes = pack_dtbo(dtb_bytes, args.orig if args.orig.exists() else None)
    if args.pad_page and (len(img_bytes) % 4096):
        img_bytes += b"\x00" * (4096 - (len(img_bytes) % 4096))

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(img_bytes)

    sha = hashlib.sha256(img_bytes).hexdigest()
    print(f"Built DTBO: {args.out} ({len(img_bytes)} B) sha256={sha}")


if __name__ == "__main__":
    main()
