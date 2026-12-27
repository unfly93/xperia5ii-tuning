#!/usr/bin/env python3
"""Package the zero-bootloop APM dynamic loader for xperia_ii_batt_guard_1.1.0.kpm."""

import hashlib
import zipfile
from pathlib import Path

BASE = Path(__file__).resolve().parent
REPO_ROOT = BASE.parent.parent
APM_DIR = BASE / "apm_loader"
KPM_SRC = REPO_ROOT / "release" / "xperia_ii_batt_guard_1.1.0.kpm"
ZIP_OUT = REPO_ROOT / "release" / "xperia5ii_batt_guard_loader_v1.1.0.zip"


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def add_file(zf: zipfile.ZipFile, src: Path, arcname: str, mode: int, text_lf: bool = False):
    data = src.read_bytes()
    if text_lf:
        data = data.replace(b"\r\n", b"\n")
    zi = zipfile.ZipInfo(arcname)
    zi.create_system = 3
    zi.external_attr = ((0o100000 | mode) << 16)
    zi.compress_type = zipfile.ZIP_DEFLATED
    zf.writestr(zi, data)


def main():
    assert KPM_SRC.exists(), f"Missing compiled KPM: {KPM_SRC}"
    ZIP_OUT.parent.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(ZIP_OUT, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        add_file(zf, APM_DIR / "module.prop", "module.prop", 0o644, text_lf=True)
        add_file(zf, APM_DIR / "superkey.conf.example", "superkey.conf.example", 0o600, text_lf=True)
        add_file(zf, APM_DIR / "service.sh", "service.sh", 0o755, text_lf=True)
        add_file(zf, APM_DIR / "action.sh", "action.sh", 0o755, text_lf=True)
        add_file(zf, APM_DIR / "uninstall.sh", "uninstall.sh", 0o755, text_lf=True)
        add_file(zf, KPM_SRC, "files/xperia_ii_batt_guard_1.1.0.kpm", 0o644, text_lf=False)

    with zipfile.ZipFile(ZIP_OUT, "r") as zf:
        assert zf.testzip() is None
        names = zf.namelist()
        assert not any(n.startswith("system/") for n in names)

    print(f"OUT: {ZIP_OUT} | {ZIP_OUT.stat().st_size} B | sha256={sha256_file(ZIP_OUT)}")


if __name__ == "__main__":
    main()
