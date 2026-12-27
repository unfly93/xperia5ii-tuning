#!/usr/bin/env python3
"""Deep inspection of all Feature types in qdcm_calib_data_1.xml for LCD tuning opportunities."""

import struct
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

XML_PATH = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / ".local_backup" / "stock_img" / "qdcm_calib_data_1.xml"

tree = ET.parse(XML_PATH)
root = tree.getroot()

for mode in root.findall(".//Mode"):
    mid = mode.attrib.get("ModeID")
    name = mode.attrib.get("Name")
    dr = mode.attrib.get("DynamicRange")
    if dr != "sdr":
        continue
    print(f"\n=== Mode {mid}: {name} (DR={dr}, Gamut={mode.attrib.get('ColorGamut')}, PQ={mode.attrib.get('PictureQuality')}) ===")
    for feat in mode.findall("Feature"):
        ft = feat.attrib.get("FeatureType")
        dis = feat.attrib.get("Disable")
        sz = feat.attrib.get("DataSize")
        hex_s = (feat.text or "").strip()
        raw = bytes.fromhex(hex_s) if hex_s else b""
        if ft == "2":  # PCC (Polynomial Color Correction, 272B = 34 doubles or similar)
            # Check doubles or uint32s
            doubles = struct.unpack("<34d", raw) if len(raw) == 272 else ()
            nonzero = [(i, round(v, 5)) for i, v in enumerate(doubles) if abs(v) > 1e-9]
            print(f"  FT=2 (PCC) Disable={dis} Size={sz}: nonzero doubles={nonzero}")
        elif ft == "4":  # PA (Picture Adjustment)
            u32s = struct.unpack("<16I", raw[:64]) if len(raw) >= 64 else ()
            i32s = struct.unpack("<16i", raw[:64]) if len(raw) >= 64 else ()
            print(f"  FT=4 (PA) Disable={dis} Size={sz}: first16_u32={u32s[:10]}, i32={i32s[:10]}")
        elif ft == "7":  # IGC (Inverse Gamma Correction)
            hdr = struct.unpack("<3I", raw[:12]) if len(raw) >= 12 else ()
            vals = struct.unpack("<5I", raw[12:32]) if len(raw) >= 32 else ()
            tail = struct.unpack("<3I", raw[-12:]) if len(raw) >= 12 else ()
            print(f"  FT=7 (IGC) Disable={dis} Size={sz}: hdr={hdr}, first5={vals}, last3={tail}")
        elif ft == "8":  # GC (Gamma Correction)
            hdr = struct.unpack("<3I", raw[:12]) if len(raw) >= 12 else ()
            print(f"  FT=8 (GC) Disable={dis} Size={sz}: hdr={hdr}")
        elif ft in ("20", "22", "23", "28"):
            u32s = struct.unpack(f"<{min(len(raw)//4, 8)}I", raw[:min(len(raw), 32)]) if len(raw) >= 4 else ()
            print(f"  FT={ft} Disable={dis} Size={sz}: first_u32={u32s}")
        else:
            print(f"  FT={ft} Disable={dis} Size={sz}")
