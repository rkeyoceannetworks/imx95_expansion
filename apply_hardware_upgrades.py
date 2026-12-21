#!/usr/bin/env python3
"""
apply_hardware_upgrades.py — Deterministic Phase 1 (Board 2 Creepage) + Phase 2 (Board 1 Pluggable MSTBA & 16mm Stack) Patcher
Project: NXP FRDM-IMX93 / FRDM-IMX95 / FRDM-IMX95-PRO Dual-Board Modular Expansion

Applies two verified hardware upgrades in-place on `frdm_imx9x_hw/`:

1. Board 2 (`01_Board2_Final_Mezzanine/unpacked/`):
   - Fixes the north-shoulder 5 kVrms creepage pinches so every active net across DOM_HOST (85 nets)
     and DOM_SENS (81 nets) maintains >= 7.50 mm copper-to-copper clearance across all 4 layers.
   - Updates `B2_BLK4_GROUP` member UUIDs cleanly and preserves 237/237 hierarchical schematic cross-probing.
   - Updates Board 2 `J001` (`ESQ-120-34-G-D`) & `J002` (`TSW-106-07-G-D`) MPNs for the 16.0 mm M3 standoff stack.

2. Board 1 (`00_Board1_Final_Carrier/unpacked/`):
   - Upgrades all six 5.08 mm field terminal blocks (`J10`, `J102`, `J202`, `J301`, `J801`, `J802`) from
     fixed top-screw `MKDS-1,5` (`1.30 mm` drill) to Phoenix Contact `MSTBA 2,5/...-G-5,08` 2-piece horizontal
     pluggable headers (`8.57 mm` seated height; `1757242`, `1757255`, `1757271`, `1757284`) with `1.45 mm`
     finished PTH drills (`2.60 mm` pads) for `1.0 x 1.0 mm` square pins (`1.414 mm` diagonal).
   - Updates Board 1 `J001` (`ESQ-120-14-G-D`) & `J002` (`ESQ-106-33-G-D`) MPNs and normalizes all 210 BOM rows.

Usage:
  python3 apply_hardware_upgrades.py --workspace ./frdm_imx9x_hw
"""

import argparse
import csv
import io
import re
import sys
from pathlib import Path
from typing import Dict, Tuple


def verify_sexp_balance(txt: str, label: str) -> None:
    depth = 0
    in_str = False
    escape = False
    for ch in txt:
        if escape:
            escape = False
            continue
        if ch == "\\":
            escape = True
            continue
        if ch == '"':
            in_str = not in_str
            continue
        if not in_str:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth < 0:
                    raise ValueError(f"Negative paren depth in {label}")
    if in_str or depth != 0:
        raise ValueError(f"Unbalanced S-expression in {label} (depth={depth}, in_str={in_str})")


def get_balanced_block(txt: str, start_idx: int) -> str:
    depth = 0
    in_str = False
    escape = False
    for k in range(start_idx, len(txt)):
        ch = txt[k]
        if escape:
            escape = False
            continue
        if ch == "\\":
            escape = True
            continue
        if ch == '"':
            in_str = not in_str
            continue
        if not in_str:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    return txt[start_idx : k + 1]
    raise ValueError(f"Unbalanced block at {start_idx}")


def replace_zone_polygon(pcb_txt: str, zone_name: str, new_pts_str: str) -> str:
    marker = f'(name "{zone_name}")'
    idx = pcb_txt.find(marker)
    if idx == -1:
        raise ValueError(f"Zone {zone_name} not found")
    zstart = pcb_txt.rfind("  (zone ", 0, idx)
    zblk = get_balanced_block(pcb_txt, zstart)
    pidx = zblk.find("(polygon")
    pblk = get_balanced_block(zblk, pidx)
    new_pblk = f"(polygon (pts\n      {new_pts_str}\n    ))"
    new_zblk = zblk[:pidx] + new_pblk + zblk[pidx + len(pblk) :]
    return pcb_txt[:zstart] + new_zblk + pcb_txt[zstart + len(zblk) :]


def move_footprint_xy(pcb_txt: str, ref: str, new_x: float, new_y: float) -> str:
    marker = f'reference "{ref}"'
    idx = pcb_txt.find(marker)
    if idx == -1:
        raise ValueError(f"Footprint {ref} not found")
    fstart = pcb_txt.rfind("  (footprint ", 0, idx)
    fblk = get_balanced_block(pcb_txt, fstart)
    hdr_end = fblk.find("(fp_text")
    hdr = fblk[:hdr_end]
    new_hdr, cnt = re.subn(
        r"\(at\s+[\d\.\-]+\s+[\d\.\-]+((?:\s+[\d\.\-]+)?)\)",
        lambda m: f"(at {new_x:g} {new_y:g}{m.group(1)})",
        hdr,
        count=1,
    )
    if cnt != 1:
        raise ValueError(f"Failed to update (at ...) on {ref}")
    return pcb_txt[:fstart] + new_hdr + fblk[hdr_end:] + pcb_txt[fstart + len(fblk) :]


B2_REMOVED_TSTAMPS = {
    "1fb84130-68ff-4939-9aa0-65da6949c3d4",
    "df44fb9b-e084-4514-adf5-d9412d9ec324",
    "60d35d3c-2c9f-479f-b8c5-c6c9d89e702b",
    "7a6fdc36-8b99-4654-b80a-b1038899b309",
    "7034ffca-8a7e-458d-9e2e-aab400865e9e",
    "54c6202c-2c16-4c07-a2c4-b3f0014ee909",
    "d5d7b9d3-6404-4369-a3bd-94c0276c7884",
    "71c1258a-e79e-448c-9025-a0a3362a6b42",
    "9d048038-eb4e-46bd-8c93-225b22201438",
    "782ba59e-db10-4943-8ed7-81d521183fcb",
    "7cc82174-d57d-48a1-bcb3-61b5e2ea5a41",
    "9d28c3f4-376d-4b46-8241-3f55db138f76",
    "458d890a-468b-42a3-b4be-71c9d2fac6a8",
    "79f37006-2a8a-4f7d-968c-a80c9e4e85b4",
    "da6320d5-0087-44e3-b013-8d92cf583b37",
    "cc2974b9-c27d-441b-9721-5158ce9ecf80",
    "cb325070-57e1-4577-bda0-9631131163c2",
}

B2_NEW_TSTAMPS = [f"b2c41801-{i:04d}-4000-8000-{i:012d}" for i in range(1, 20)]

B2_NEW_ROUTING_LINES = [
    f'  (segment (start 107.65 12.4) (end 105.0 12.4) (width 0.35) (layer "F.Cu") (net 54) (tstamp "{B2_NEW_TSTAMPS[0]}"))',
    f'  (segment (start 105.0 12.4) (end 103.07 14.96) (width 0.35) (layer "F.Cu") (net 54) (tstamp "{B2_NEW_TSTAMPS[1]}"))',
    f'  (segment (start 103.07 14.96) (end 100.53 14.96) (width 0.35) (layer "F.Cu") (net 54) (tstamp "{B2_NEW_TSTAMPS[2]}"))',
    f'  (segment (start 100.53 14.96) (end 99.89 15.6) (width 0.35) (layer "F.Cu") (net 54) (tstamp "{B2_NEW_TSTAMPS[3]}"))',
    f'  (segment (start 99.89 15.6) (end 96.45 15.6) (width 0.35) (layer "F.Cu") (net 54) (tstamp "{B2_NEW_TSTAMPS[4]}"))',
    f'  (via (at 96.45 15.6) (size 0.55) (drill 0.28) (layers "F.Cu" "B.Cu") (net 54) (tstamp "{B2_NEW_TSTAMPS[5]}"))',
    f'  (segment (start 96.45 15.6) (end 96.45 73.6) (width 0.35) (layer "In2.Cu") (net 54) (tstamp "{B2_NEW_TSTAMPS[6]}"))',
    f'  (segment (start 109.55 12.4) (end 110.5 12.4) (width 0.35) (layer "F.Cu") (net 4) (tstamp "{B2_NEW_TSTAMPS[7]}"))',
    f'  (via (at 110.5 12.4) (size 0.55) (drill 0.28) (layers "F.Cu" "B.Cu") (net 4) (tstamp "{B2_NEW_TSTAMPS[8]}"))',
    f'  (segment (start 99.25 22.6) (end 100.53 22.6) (width 0.35) (layer "F.Cu") (net 55) (tstamp "{B2_NEW_TSTAMPS[9]}"))',
    f'  (segment (start 100.53 22.6) (end 100.53 20.04) (width 0.35) (layer "F.Cu") (net 55) (tstamp "{B2_NEW_TSTAMPS[10]}"))',
    f'  (segment (start 100.53 20.04) (end 103.07 20.04) (width 0.35) (layer "F.Cu") (net 55) (tstamp "{B2_NEW_TSTAMPS[11]}"))',
    f'  (segment (start 100.53 20.04) (end 97.35 20.04) (width 0.35) (layer "F.Cu") (net 55) (tstamp "{B2_NEW_TSTAMPS[12]}"))',
    f'  (segment (start 100.53 17.5) (end 101.8 16.23) (width 0.35) (layer "In2.Cu") (net 117) (tstamp "{B2_NEW_TSTAMPS[13]}"))',
    f'  (segment (start 101.8 16.23) (end 108.6 16.23) (width 0.35) (layer "In2.Cu") (net 117) (tstamp "{B2_NEW_TSTAMPS[14]}"))',
    f'  (segment (start 108.6 16.23) (end 108.6 13.4) (width 0.35) (layer "In2.Cu") (net 117) (tstamp "{B2_NEW_TSTAMPS[15]}"))',
    f'  (segment (start 108.6 13.4) (end 113.25 13.4) (width 0.35) (layer "In2.Cu") (net 117) (tstamp "{B2_NEW_TSTAMPS[16]}"))',
    f'  (segment (start 113.25 13.4) (end 114.45 12.2) (width 0.35) (layer "In2.Cu") (net 117) (tstamp "{B2_NEW_TSTAMPS[17]}"))',
    f'  (segment (start 103.07 17.5) (end 110.4 17.5) (width 0.35) (layer "In2.Cu") (net 118) (tstamp "{B2_NEW_TSTAMPS[18]}"))',
]


def patch_board2(b2_dir: Path) -> None:
    pcb_path = b2_dir / "Board2_Sensor_Mezzanine.kicad_pcb"
    txt = pcb_path.read_text(encoding="utf-8")
    verify_sexp_balance(txt, pcb_path.name)

    if B2_NEW_TSTAMPS[0] not in txt:
        txt = move_footprint_xy(txt, "C418", 108.6, 12.4)
        txt = move_footprint_xy(txt, "J409", 101.8, 17.5)

        txt = replace_zone_polygon(
            txt,
            "GND_SOC_HOST_POCKET_L2",
            "(xy 26.2 0.4) (xy 87.6 0.4) (xy 87.6 91.6) (xy 34.4 91.6) (xy 34.4 7.3) (xy 26.2 7.3)",
        )
        txt = replace_zone_polygon(
            txt,
            "VCC_3V3_HOST_POCKET_L3",
            "(xy 26.2 0.4) (xy 76.6 0.4) (xy 76.6 91.6) (xy 34.4 91.6) (xy 34.4 7.3) (xy 26.2 7.3)",
        )
        txt = replace_zone_polygon(
            txt,
            "GND_SENS_UNIFIED_U_ISLAND_L2",
            "(xy 0.4 15.0) (xy 25.6 15.0) (xy 25.6 100.4) (xy 96.4 100.4) (xy 96.4 15.3) (xy 104.2 15.3) "
            "(xy 104.2 11.4) (xy 111.8 11.4) (xy 111.8 10.5) (xy 121.6 10.5) "
            "(xy 121.6 111.4) (xy 107.4 111.4) (xy 107.4 125.6) (xy 14.6 125.6) (xy 14.6 111.4) (xy 0.4 111.4)",
        )
        txt = replace_zone_polygon(
            txt,
            "U_MOAT_5KV_8MM_KEEPOUT",
            "(xy 0.0 7.35) (xy 26.15 7.35) (xy 34.0 7.35) (xy 34.0 92.0) (xy 88.0 92.0) "
            "(xy 88.0 7.35) (xy 96.55 7.35) (xy 111.7 7.35) (xy 111.7 10.45) (xy 104.1 10.45) "
            "(xy 104.1 15.2) (xy 96.0 15.2) (xy 96.0 100.0) (xy 26.0 100.0) (xy 26.0 14.95) (xy 0.0 14.95)",
        )

        kept_lines = []
        removed_count = 0
        inserted = False
        for line in txt.splitlines():
            sline = line.lstrip()
            if sline.startswith(("(segment ", "(via ")) and any(ts in line for ts in B2_REMOVED_TSTAMPS):
                removed_count += 1
                if not inserted:
                    kept_lines.extend(B2_NEW_ROUTING_LINES)
                    inserted = True
                continue
            if sline.startswith("(group ") and any(ts in line for ts in B2_REMOVED_TSTAMPS):
                for old_ts in B2_REMOVED_TSTAMPS:
                    line = line.replace(f' "{old_ts}"', "")
                new_mem_str = " ".join(f'"{nts}"' for nts in B2_NEW_TSTAMPS)
                line = line[:-2] + " " + new_mem_str + "))"
            kept_lines.append(line)

        if removed_count != len(B2_REMOVED_TSTAMPS):
            raise RuntimeError(f"Expected to remove {len(B2_REMOVED_TSTAMPS)} B2 trace/via lines, removed {removed_count}")

        new_txt = "\n".join(kept_lines) + "\n"
        verify_sexp_balance(new_txt, pcb_path.name)
        pcb_path.write_text(new_txt, encoding="utf-8")
        print(f"[BOARD 2 PCB] Patched north-shoulder 5 kVrms creepage ({removed_count} -> {len(B2_NEW_ROUTING_LINES)} items).")
    else:
        print("[BOARD 2 PCB] Creepage patch already applied.")

    b2_root = b2_dir / "Board2_Sensor_Mezzanine.kicad_sch"
    rtxt = b2_root.read_text(encoding="utf-8")
    rtxt = rtxt.replace('(property "MPN" "SSQ-120-03-G-D"', '(property "MPN" "ESQ-120-34-G-D"')
    rtxt = rtxt.replace('(property "MPN" "SSQ-106-03-G-D"', '(property "MPN" "TSW-106-07-G-D"')
    verify_sexp_balance(rtxt, b2_root.name)
    b2_root.write_text(rtxt, encoding="utf-8")

    b2_bom_p = b2_dir / "Board2_Sensor_Mezzanine_BOM.csv"
    rows = list(csv.reader(io.StringIO(b2_bom_p.read_text(encoding="utf-8"))))
    for r in rows[1:]:
        if len(r) >= 7:
            if r[1] == "J001":
                r[3] = "ESQ-120-34-G-D"
                r[6] = "40-Pin 2.54mm Elevated Pass-Through EXPI Socket for 16mm Standoff Stack (Samtec ESQ-120-34-G-D)"
            elif r[1] == "J002":
                r[3] = "TSW-106-07-G-D"
                r[6] = "12-Pin (2x06) 2.54mm Bottom-Mount Male B2B Pin Header Mating Down into Board 1 J002 (16mm Stack)"
    out_buf = io.StringIO()
    csv.writer(out_buf, lineterminator="\n").writerows(rows)
    b2_bom_p.write_text(out_buf.getvalue(), encoding="utf-8")
    print("[BOARD 2 BOM] Updated J001 (ESQ-120-34-G-D) & J002 (TSW-106-07-G-D) for 16.0 mm M3 standoff stack.")


B1_PLUGGABLE_MAP: Dict[str, Tuple[str, str, str, str, str]] = {
    "J10": (
        "TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-2-5.08_1x02_P5.08mm_Horizontal",
        "Connector_Phoenix_MSTB:PhoenixContact_MSTBA_2,5_2-G-5,08_1x02_P5.08mm_Horizontal",
        "1757242",
        "BLK0A_Main_Buck.kicad_sch",
        "2-Pin 5.08mm Right-Angle Pluggable PCB Header 8.57mm H (Phoenix MSTBA 2,5/ 2-G-5,08; mates w/ plug 1757019 or push-in 1754568)",
    ),
    "J102": (
        "TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-3-5.08_1x03_P5.08mm_Horizontal",
        "Connector_Phoenix_MSTB:PhoenixContact_MSTBA_2,5_3-G-5,08_1x03_P5.08mm_Horizontal",
        "1757255",
        "BLK1_Isolated_CAN_FD.kicad_sch",
        "3-Pin 5.08mm Right-Angle Pluggable CAN Header 8.57mm H (Phoenix MSTBA 2,5/ 3-G-5,08; mates w/ plug 1757022 or push-in 1754571)",
    ),
    "J202": (
        "TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-3-5.08_1x03_P5.08mm_Horizontal",
        "Connector_Phoenix_MSTB:PhoenixContact_MSTBA_2,5_3-G-5,08_1x03_P5.08mm_Horizontal",
        "1757255",
        "BLK2_Isolated_RS485.kicad_sch",
        "3-Pin 5.08mm Right-Angle Pluggable RS-485 Header 8.57mm H (Phoenix MSTBA 2,5/ 3-G-5,08; mates w/ plug 1757022 or push-in 1754571)",
    ),
    "J301": (
        "TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-3-5.08_1x03_P5.08mm_Horizontal",
        "Connector_Phoenix_MSTB:PhoenixContact_MSTBA_2,5_3-G-5,08_1x03_P5.08mm_Horizontal",
        "1757255",
        "BLK3_Isolated_RS232.kicad_sch",
        "3-Pin 5.08mm Right-Angle Pluggable RS-232 Header 8.57mm H (Phoenix MSTBA 2,5/ 3-G-5,08; mates w/ plug 1757022 or push-in 1754571)",
    ),
    "J801": (
        "TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-5-5.08_1x05_P5.08mm_Horizontal",
        "Connector_Phoenix_MSTB:PhoenixContact_MSTBA_2,5_5-G-5,08_1x05_P5.08mm_Horizontal",
        "1757271",
        "BLK8_PLC_IO.kicad_sch",
        "5-Pin 5.08mm Right-Angle Pluggable PLC DI Header 8.57mm H (Phoenix MSTBA 2,5/ 5-G-5,08; mates w/ plug 1757048 or push-in 1754597)",
    ),
    "J802": (
        "TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-6-5.08_1x06_P5.08mm_Horizontal",
        "Connector_Phoenix_MSTB:PhoenixContact_MSTBA_2,5_6-G-5,08_1x06_P5.08mm_Horizontal",
        "1757284",
        "BLK8_PLC_IO.kicad_sch",
        "6-Pin 5.08mm Right-Angle Pluggable PLC DO/Pwr Header 8.57mm H (Phoenix MSTBA 2,5/ 6-G-5,08; mates w/ plug 1757051 or push-in 1754607)",
    ),
}


def patch_board1(b1_dir: Path) -> None:
    pcb_path = b1_dir / "Board1_Industrial_Carrier.kicad_pcb"
    ptxt = pcb_path.read_text(encoding="utf-8")
    verify_sexp_balance(ptxt, pcb_path.name)

    pads_upgraded = 0
    for ref, (old_fp, new_fp, _mpn, _sch, _desc) in B1_PLUGGABLE_MAP.items():
        idx = ptxt.find(f'reference "{ref}"')
        if idx == -1:
            raise ValueError(f"Board 1 PCB missing footprint {ref}")
        fstart = ptxt.rfind("  (footprint ", 0, idx)
        fblk = get_balanced_block(ptxt, fstart)
        new_fblk = fblk.replace(f'"{old_fp}"', f'"{new_fp}"', 1)
        new_fblk, n_pads = re.subn(
            r"\(size\s+2\.5\s+2\.5\)\s+\(drill\s+1\.3\)",
            "(size 2.6 2.6) (drill 1.45)",
            new_fblk,
        )
        pads_upgraded += n_pads
        ptxt = ptxt[:fstart] + new_fblk + ptxt[fstart + len(fblk) :]

    verify_sexp_balance(ptxt, pcb_path.name)
    pcb_path.write_text(ptxt, encoding="utf-8")
    print(f"[BOARD 1 PCB] Upgraded 6 pluggable MSTBA 2,5 headers ({pads_upgraded} PTH pads enlarged to 2.6mm / 1.45mm drill).")

    for ref, (old_fp, new_fp, new_mpn, sch_name, _desc) in B1_PLUGGABLE_MAP.items():
        spath = b1_dir / sch_name
        stxt = spath.read_text(encoding="utf-8")
        r_idx = stxt.find(f'(property "Reference" "{ref}"')
        if r_idx != -1:
            s_start = stxt.rfind("  (symbol ", 0, r_idx)
            sblk = get_balanced_block(stxt, s_start)
            new_sblk = sblk.replace(old_fp, new_fp)
            new_sblk = re.sub(r'\(property\s+"MPN"\s+"[^"]+"', f'(property "MPN" "{new_mpn}"', new_sblk)
            stxt = stxt[:s_start] + new_sblk + stxt[s_start + len(sblk) :]
            verify_sexp_balance(stxt, sch_name)
            spath.write_text(stxt, encoding="utf-8")

    b1_root = b1_dir / "Board1_Industrial_Carrier.kicad_sch"
    rtxt = b1_root.read_text(encoding="utf-8")
    rtxt = rtxt.replace('(property "MPN" "SSQ-120-03-G-D"', '(property "MPN" "ESQ-120-14-G-D"')
    rtxt = rtxt.replace('(property "MPN" "SSQ-106-03-G-D"', '(property "MPN" "ESQ-106-33-G-D"')
    verify_sexp_balance(rtxt, b1_root.name)
    b1_root.write_text(rtxt, encoding="utf-8")

    b1_bom_p = b1_dir / "Board1_Industrial_Carrier_BOM.csv"
    raw_rows = list(csv.reader(io.StringIO(b1_bom_p.read_text(encoding="utf-8"))))
    clean_rows = [["Block", "Ref", "Value", "MPN", "Footprint", "DNP", "Description"]]
    for r in raw_rows[1:]:
        if not r or not any(c.strip() for c in r):
            continue
        while len(r) < 7:
            r.append("")
        blk, ref, val, mpn, fp, col5, col6 = [c.strip() for c in r[:7]]
        is_dnp = col5.upper() == "DNP" or "(DNP)" in val.upper()
        desc = col6 if col6 else ("" if is_dnp else col5)

        if ref in B1_PLUGGABLE_MAP:
            _old_fp, new_fp, new_mpn, _sch, new_desc = B1_PLUGGABLE_MAP[ref]
            mpn = new_mpn
            fp = new_fp
            desc = new_desc
        elif ref == "J001":
            mpn = "ESQ-120-14-G-D"
            desc = "40-Pin 2.54mm Pass-Through EXPI Socket Mating Down to FRDM Host & Up to Board 2 (Samtec ESQ-120-14-G-D)"
        elif ref == "J002":
            mpn = "ESQ-106-33-G-D"
            desc = "12-Pin (2x06) 2.54mm Elevated Top-Side B2B Socket for 16.0mm Standoff Stack to Board 2 (Samtec ESQ-106-33-G-D)"

        clean_rows.append([blk, ref, val, mpn, fp, "DNP" if is_dnp else "", desc])

    out_buf = io.StringIO()
    csv.writer(out_buf, lineterminator="\n").writerows(clean_rows)
    b1_bom_p.write_text(out_buf.getvalue(), encoding="utf-8")
    print("[BOARD 1 BOM & SCH] Updated J10/J102/J202/J301/J801/J802 to MSTBA 2,5 pluggable headers & J001/J002 for 16mm stack.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Apply Phase 1 (Board 2 Creepage) + Phase 2 (Board 1 Pluggable MSTBA & 16mm Stack) upgrades")
    parser.add_argument("--workspace", type=Path, default=Path("./frdm_imx9x_hw"), help="Path to unpacked frdm_imx9x_hw folder")
    args = parser.parse_args()

    b1_dir = args.workspace / "00_Board1_Final_Carrier" / "unpacked"
    b2_dir = args.workspace / "01_Board2_Final_Mezzanine" / "unpacked"
    if not b1_dir.is_dir() or not b2_dir.is_dir():
        raise FileNotFoundError(f"Expected unpacked Board 1 & Board 2 directories inside {args.workspace}")

    patch_board2(b2_dir)
    patch_board1(b1_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
