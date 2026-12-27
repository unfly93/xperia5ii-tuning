import difflib
import os
import re
import struct

ORIG_DTS = r"D:\Projects\xperia\dtbo_work\unpacked\dtbo.0.dts"
REF_OVERLAY = r"D:\Projects\xperia\ref_mark2_5000\dts\overlay_pdx206.dts"
MOD_DTS = r"D:\Projects\xperia\dtbo_work\dtbo.0.4480.dts"
DIFF_OUT = r"D:\Projects\xperia\dtbo_work\dtbo_4480.diff"

# Safe upper voltage boundary for step-cfg (strictly within 4500mV~4520mV)
SAFE_STEP_V_HI_MV = 4520  # 0x11a8 (+40mV above 4480mV charging limit)

# Target parameters per Aging Level (al0..al5)
# Nameplate: 3.89V nominal, 4.48V charge limit, 4860mAh rated / 5000mAh typical
AL_CONFIG = {
    "somc,battery-data-al0": {
        "ref_label": "edo_batterydata_al0",
        "max_voltage_uv": 4480000,       # 4.48V strictly
        "cc_cv_mv": 4470,                # 4.47V
        "nom_cap_mah": 4860,             # 4860mAh rated
        "init_cap_uah": 5000000,         # 5000mAh typical design capacity
        "fastchg_ma": 3500,              # Conservative <= 3600mA
    },
    "somc,battery-data-al1": {
        "ref_label": "edo_batterydata_al1",
        "max_voltage_uv": 4450000,       # 4.45V
        "cc_cv_mv": 4440,
        "nom_cap_mah": 4711,
        "init_cap_uah": 5000000,
        "fastchg_ma": 3500,
    },
    "somc,battery-data-al2": {
        "ref_label": "edo_batterydata_al2",
        "max_voltage_uv": 4430000,       # 4.43V
        "cc_cv_mv": 4420,
        "nom_cap_mah": 4625,
        "init_cap_uah": 5000000,
        "fastchg_ma": 3500,
    },
    "somc,battery-data-al3": {
        "ref_label": "edo_batterydata_al3",
        "max_voltage_uv": 4400000,       # 4.40V
        "cc_cv_mv": 4390,
        "nom_cap_mah": 4524,
        "init_cap_uah": 5000000,
        "fastchg_ma": 3500,
    },
    "somc,battery-data-al4": {
        "ref_label": "edo_batterydata_al4",
        "max_voltage_uv": 4370000,       # 4.37V
        "cc_cv_mv": 4360,
        "nom_cap_mah": 4375,
        "init_cap_uah": 5000000,
        "fastchg_ma": 3500,
    },
    "somc,battery-data-al5": {
        "ref_label": "edo_batterydata_al5",
        "max_voltage_uv": 4350000,       # 4.35V
        "cc_cv_mv": 4340,
        "nom_cap_mah": 4294,
        "init_cap_uah": 5000000,
        "fastchg_ma": 3500,
    },
}


def to_u32_hex(val: int) -> str:
    if val < 0:
        val = val & 0xFFFFFFFF
    return f"0x{val:02x}" if val < 0x10 else f"0x{val:x}"


def parse_ref_overlay(path: str):
    """Extract somc,step-cfg (with v_hi clamped to SAFE_STEP_V_HI_MV) and qcom,fg-profile-data from overlay_pdx206.dts."""
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()

    result = {}
    for al_idx in range(6):
        label = f"edo_batterydata_al{al_idx}"
        m = re.search(rf"&{label}\s*\{{(.*?)\n\}};", text, re.S)
        if not m:
            raise ValueError(f"Could not find &{label} in {path}")
        block = m.group(1)

        # Parse somc,step-cfg
        m_step = re.search(r"somc,step-cfg\s*=\s*<(.*?)>;", block, re.S)
        if not m_step:
            raise ValueError(f"Missing somc,step-cfg in {label}")
        tokens = re.findall(r"-?\d+", m_step.group(1))
        nums = [int(t) for t in tokens]
        assert len(nums) % 7 == 0, f"step-cfg length {len(nums)} not divisible by 7"

        safe_nums = []
        for i in range(0, len(nums), 7):
            t_lo, t_hi, v_lo, v_hi, fcc, fv, mode = nums[i : i + 7]
            if v_hi > SAFE_STEP_V_HI_MV:
                v_hi = SAFE_STEP_V_HI_MV
            assert fv <= 4480, f"Safety violation: fv={fv} > 4480 in {label}"
            assert fcc <= 3600, f"Safety violation: fcc={fcc} > 3600 in {label}"
            safe_nums.extend([t_lo, t_hi, v_lo, v_hi, fcc, fv, mode])

        # Parse qcom,fg-profile-data byte array -> 104 big-endian uint32 cells (matching dtc -O dts format)
        m_fg = re.search(r"qcom,fg-profile-data\s*=\s*\[(.*?)\];", block, re.S)
        if not m_fg:
            raise ValueError(f"Missing qcom,fg-profile-data in {label}")
        hex_bytes = bytes(int(b, 16) for b in re.findall(r"[0-9A-Fa-f]{2}", m_fg.group(1)))
        assert len(hex_bytes) == 416, f"Expected 416 bytes for fg-profile-data, got {len(hex_bytes)}"
        fg_u32s = struct.unpack(">104I", hex_bytes)

        result[label] = {
            "step_cfg": safe_nums,
            "fg_profile_u32s": fg_u32s,
        }
    return result


def main():
    ref = parse_ref_overlay(REF_OVERLAY)
    with open(ORIG_DTS, "r", encoding="utf-8") as f:
        orig_lines = f.readlines()

    mod_lines = list(orig_lines)

    # Track context while scanning line by line
    in_smb5 = False
    in_fg = False
    current_al = None
    brace_depth = 0
    smb5_depth = None
    fg_depth = None
    al_depth = None

    changes_applied = []

    for idx, line in enumerate(mod_lines):
        stripped = line.strip()

        # Detect entering target blocks
        if stripped == "qcom,qpnp-smb5 {":
            in_smb5 = True
            smb5_depth = brace_depth
        elif stripped == "qpnp,fg {":
            in_fg = True
            fg_depth = brace_depth
        else:
            for al_name in AL_CONFIG:
                if stripped == f"{al_name} {{":
                    current_al = al_name
                    al_depth = brace_depth
                    break

        indent = line[: len(line) - len(line.lstrip())]

        # Apply edits inside qcom,qpnp-smb5
        if in_smb5:
            if stripped.startswith("qcom,fv-max-uv = "):
                mod_lines[idx] = f"{indent}qcom,fv-max-uv = <{to_u32_hex(4480000)}>;\n"
                changes_applied.append((idx + 1, "pm8150b_charger: qcom,fv-max-uv -> 4480000 uV (4.48V)"))
            elif stripped.startswith("qcom,chg-term-current-ma = "):
                mod_lines[idx] = f"{indent}qcom,chg-term-current-ma = <{to_u32_hex(-246)}>;\n"
                changes_applied.append((idx + 1, "pm8150b_charger: qcom,chg-term-current-ma -> -246 mA"))

        # Apply edits inside qpnp,fg
        if in_fg:
            if stripped.startswith("qcom,fg-empty-voltage = "):
                mod_lines[idx] = f"{indent}qcom,fg-empty-voltage = <{to_u32_hex(3000)}>;\n"
                changes_applied.append((idx + 1, "pm8150b_fg: qcom,fg-empty-voltage -> 3000 mV"))

        # Apply edits inside somc,battery-data-al0..al5
        if current_al is not None:
            cfg = AL_CONFIG[current_al]
            ref_al = ref[cfg["ref_label"]]

            if stripped.startswith("qcom,fastchg-current-ma = "):
                mod_lines[idx] = f"{indent}qcom,fastchg-current-ma = <{to_u32_hex(cfg['fastchg_ma'])}>;\n"
                changes_applied.append((idx + 1, f"{current_al}: qcom,fastchg-current-ma -> {cfg['fastchg_ma']} mA"))
            elif stripped.startswith("somc,initial-capacity-uah = "):
                mod_lines[idx] = f"{indent}somc,initial-capacity-uah = <{to_u32_hex(cfg['init_cap_uah'])}>;\n"
                changes_applied.append((idx + 1, f"{current_al}: somc,initial-capacity-uah -> {cfg['init_cap_uah']} uAh"))
            elif stripped.startswith("somc,step-cfg = "):
                cells = " ".join(to_u32_hex(v) for v in ref_al["step_cfg"])
                mod_lines[idx] = f"{indent}somc,step-cfg = <{cells}>;\n"
                changes_applied.append((idx + 1, f"{current_al}: somc,step-cfg -> 4.48V-family curve, v_hi capped at {SAFE_STEP_V_HI_MV} mV"))
            elif stripped.startswith("qcom,max-voltage-uv = "):
                mod_lines[idx] = f"{indent}qcom,max-voltage-uv = <{to_u32_hex(cfg['max_voltage_uv'])}>;\n"
                changes_applied.append((idx + 1, f"{current_al}: qcom,max-voltage-uv -> {cfg['max_voltage_uv']} uV"))
            elif stripped.startswith("qcom,fg-cc-cv-threshold-mv = "):
                mod_lines[idx] = f"{indent}qcom,fg-cc-cv-threshold-mv = <{to_u32_hex(cfg['cc_cv_mv'])}>;\n"
                changes_applied.append((idx + 1, f"{current_al}: qcom,fg-cc-cv-threshold-mv -> {cfg['cc_cv_mv']} mV"))
            elif stripped.startswith("qcom,nom-batt-capacity-mah = "):
                mod_lines[idx] = f"{indent}qcom,nom-batt-capacity-mah = <{to_u32_hex(cfg['nom_cap_mah'])}>;\n"
                changes_applied.append((idx + 1, f"{current_al}: qcom,nom-batt-capacity-mah -> {cfg['nom_cap_mah']} mAh"))
            elif stripped.startswith("qcom,fg-profile-data = "):
                cells = " ".join(to_u32_hex(v) for v in ref_al["fg_profile_u32s"])
                mod_lines[idx] = f"{indent}qcom,fg-profile-data = <{cells}>;\n"
                changes_applied.append((idx + 1, f"{current_al}: qcom,fg-profile-data -> 3.89V/4.48V 416B OCV profile"))

        # Update brace depth
        brace_depth += line.count("{") - line.count("}")
        if in_smb5 and brace_depth <= smb5_depth:
            in_smb5 = False
            smb5_depth = None
        if in_fg and brace_depth <= fg_depth:
            in_fg = False
            fg_depth = None
        if current_al is not None and brace_depth <= al_depth:
            current_al = None
            al_depth = None

    with open(MOD_DTS, "w", encoding="utf-8", newline="\n") as f:
        f.writelines(mod_lines)

    diff_lines = list(
        difflib.unified_diff(
            orig_lines,
            mod_lines,
            fromfile="dtbo.0.orig.dts",
            tofile="dtbo.0.4480.dts",
            n=3,
        )
    )
    with open(DIFF_OUT, "w", encoding="utf-8", newline="\n") as f:
        f.writelines(diff_lines)

    print(f"Total changes applied: {len(changes_applied)}")
    for ln, desc in changes_applied:
        print(f"  L{ln}: {desc}")
    print(f"\nModified DTS written to: {MOD_DTS}")
    print(f"Unified diff written to: {DIFF_OUT} ({len(diff_lines)} lines)")


if __name__ == "__main__":
    main()
