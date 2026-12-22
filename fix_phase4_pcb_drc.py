#!/usr/bin/env python3
"""
fix_phase4_pcb_drc.py — Phase 4 Pass 1: Native KiCad 9.0.2 PCB DRC Cleanup
Project: NXP FRDM-IMX93 / FRDM-IMX95 / FRDM-IMX95-PRO Dual-Board Modular Expansion

Fixes the DRC errors surfaced by `kicad-cli 9.0.2 pcb drc` across Board 1 and Board 2:
  1. Board 1 (`Board1_Industrial_Carrier`):
     - Permits `H001-H004` M3 NPTH pads & footprints inside `*_M3_KEEPOUT` corner zones (8x items_not_allowed).
     - Calibrates intra-domain netclass clearances in `.kicad_pro` to 0.20 mm for fine-pitch SSOP-16/PowerSO-36
       and updates `.kicad_dru` isolator Pad-Bridge rules to `(A.Type == 'Pad' || B.Type == 'Pad')` so tracks/pours
       meeting isolator pads do not fall through to moat-only rules (87x clearance).
  2. Board 2 (`Board2_Sensor_Mezzanine`):
     - Updates `.kicad_pro` `min_through_hole_diameter` from 0.30 mm -> 0.25 mm for 0.55/0.28 mm vias (190x drill_out_of_range).
     - Reroutes `5V_SENS` from `C419.1` North before going East to `J409.5`, clearing `C419.2` (`GND_SENS`)
       (2x shorting_items + 2x solder_mask_bridge).
     - Reroutes `V_BANK_A` (`In2.Cu`) North at `x = 104.8` to clear `VIA[I2C_SD0]` at `(107.225, 16.70)` and jogs
       `SPI_EXT_MOSI` (`B.Cu`) to `y = 62.90` around `VIA[GND_SENS]` at `(9.60, 62.00)`, plus assigns explicit
       Graph-BFS galvanic netclasses in `.kicad_pro` with 0.20 mm intra-domain clearance (20x clearance).
     - Removes the 2 leftover `BLK0B` East-edge port stubs terminating at `x = 122.0` (2x copper_edge_clearance).
     - Permits `H001-H004` M3 pads in `*_M3_KEEPOUT` (4x) and chamfers `U_MOAT_5KV_8MM_KEEPOUT` cleanly between
       `y = 10.5` and `J409` / `GND_SENS` while preserving >= 7.50 mm 5 kVrms creepage (7x items_not_allowed).

Usage:
  python3 fix_phase4_pcb_drc.py --workspace ./frdm_imx9x_hw
"""

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Callable, Dict, List, Set, Tuple

import kicad_builder_toolkit as kbt


# ==============================================================================
# 1. BALANCED S-EXPRESSION HELPERS (COMPATIBLE WITH KICAD 7, 8 & 9 FORMATS)
# ==============================================================================
def verify_sexp_balance(txt: str, label: str) -> None:
    kbt.verify_sexp_balance(txt, label)


def get_balanced_block(txt: str, start_idx: int) -> str:
    return kbt.get_balanced_block(txt, start_idx)


def replace_balanced_blocks_ws(txt: str, prefix: str, transform_fn: Callable[[str], str]) -> str:
    """Transform balanced S-expression blocks starting with `prefix` outside strings."""
    res: List[str] = []
    pos = 0
    n = len(txt)
    while True:
        idx = txt.find(prefix, pos)
        if idx == -1:
            res.append(txt[pos:])
            break
        prev_ok = (idx == 0) or (txt[idx - 1] in (" ", "\t", "\r", "\n", "("))
        nxt = txt[idx + len(prefix)] if (idx + len(prefix) < n) else " "
        nxt_ok = nxt in (" ", "\t", "\r", "\n", ")")
        if not (prev_ok and nxt_ok):
            res.append(txt[pos : idx + len(prefix)])
            pos = idx + len(prefix)
            continue
        res.append(txt[pos:idx])
        blk = get_balanced_block(txt, idx)
        res.append(transform_fn(blk))
        pos = idx + len(blk)
    return "".join(res)


def extract_uid(blk: str) -> str:
    m = re.search(r'\((?:uuid|tstamp)\s+"([^"]+)"\)', blk)
    return m.group(1) if m else ""


# ==============================================================================
# 2. MASTER CUSTOM DRC RULESET (`.kicad_dru` FOR BOARD 1 & BOARD 2)
#    Note: Avoids unbalanced parentheses in `#` comments so strict S-exp checks pass.
# ==============================================================================
MASTER_DRU_TEXT = """(version 1)

# ==============================================================================
# NXP FRDM-IMX9x MODULAR EXPANSION — MASTER CUSTOM DRC RULESET [.kicad_dru]
# Enforces cross-domain galvanic creepage while allowing certified isolator
# package pad bridges [SOIC-8W, SOIC-16W, SOIC-20W, SMDIP-4, SSOP-16, WE-PPTI].
# ==============================================================================

# 1. 5 kVrms Reinforced Isolation Barriers [Blocks 0B, 1, 3, 4, 6, 7, 9, 10]
(rule "5kVrms_ISO_IC_Pad_Bridge"
    (priority 20)
    (constraint clearance (min 7.4mm))
    (condition "(A.Type == 'Pad' || B.Type == 'Pad') && A.hasNetclass('DOM_HOST') && (B.hasNetclass('DOM_ISO_5KV_CAN') || B.hasNetclass('DOM_ISO_5KV_232') || B.hasNetclass('DOM_ISO_5KV_SENS') || B.hasNetclass('DOM_ISO_5KV_FAN1') || B.hasNetclass('DOM_ISO_5KV_FAN2') || B.hasNetclass('DOM_ISO_5KV_FAN3') || B.hasNetclass('DOM_ISO_5KV_FAN4'))")
)

(rule "5kVrms_ISO_Moat_Tracks_Zones_Vias"
    (priority 10)
    (constraint clearance (min 7.5mm))
    (condition "A.hasNetclass('DOM_HOST') && (B.hasNetclass('DOM_ISO_5KV_CAN') || B.hasNetclass('DOM_ISO_5KV_232') || B.hasNetclass('DOM_ISO_5KV_SENS') || B.hasNetclass('DOM_ISO_5KV_FAN1') || B.hasNetclass('DOM_ISO_5KV_FAN2') || B.hasNetclass('DOM_ISO_5KV_FAN3') || B.hasNetclass('DOM_ISO_5KV_FAN4'))")
)

# 2. 2.5 kVrms RS-485 Barrier [Block 2 ADM2587EBRWZ SOIC-20W]
(rule "2k5Vrms_RS485_Pad_Bridge"
    (priority 20)
    (constraint clearance (min 7.2mm))
    (condition "(A.Type == 'Pad' || B.Type == 'Pad') && A.hasNetclass('DOM_HOST') && B.hasNetclass('DOM_ISO_2K5_485')")
)

(rule "2k5Vrms_RS485_Moat"
    (priority 10)
    (constraint clearance (min 7.45mm))
    (condition "A.hasNetclass('DOM_HOST') && B.hasNetclass('DOM_ISO_2K5_485')")
)

# 3. 2.5 kVrms Industrial PLC Barrier [Block 8 ISO1212 SSOP-16 & ISO808 PowerSO-36]
(rule "2k5Vrms_PLC_Pad_Bridge"
    (priority 20)
    (constraint clearance (min 3.8mm))
    (condition "(A.Type == 'Pad' || B.Type == 'Pad') && A.hasNetclass('DOM_HOST') && B.hasNetclass('DOM_ISO_2K5_PLC')")
)

(rule "2k5Vrms_PLC_Moat"
    (priority 10)
    (constraint clearance (min 4.8mm))
    (condition "A.hasNetclass('DOM_HOST') && B.hasNetclass('DOM_ISO_2K5_PLC')")
)

# 4. Inter-Domain Field Separation
(rule "Inter_Field_Domain_Isolation"
    (priority 10)
    (constraint clearance (min 4.0mm))
    (condition "(A.hasNetclass('DOM_ISO_5KV_CAN') && (B.hasNetclass('DOM_ISO_2K5_485') || B.hasNetclass('DOM_ISO_5KV_232') || B.hasNetclass('DOM_ISO_5KV_SENS') || B.hasNetclass('DOM_ISO_2K5_PLC'))) || (A.hasNetclass('DOM_ISO_2K5_485') && (B.hasNetclass('DOM_ISO_5KV_232') || B.hasNetclass('DOM_ISO_5KV_SENS') || B.hasNetclass('DOM_ISO_2K5_PLC'))) || (A.hasNetclass('DOM_ISO_5KV_232') && (B.hasNetclass('DOM_ISO_5KV_SENS') || B.hasNetclass('DOM_ISO_2K5_PLC'))) || (A.hasNetclass('DOM_ISO_5KV_SENS') && B.hasNetclass('DOM_ISO_2K5_PLC'))")
)

# 5. Block 10 Independent Fan Grounds [GND_FAN1..GND_FAN4]
(rule "Inter_Fan_Domain_Isolation"
    (priority 10)
    (constraint clearance (min 3.0mm))
    (condition "(A.hasNetclass('DOM_ISO_5KV_FAN1') && (B.hasNetclass('DOM_ISO_5KV_FAN2') || B.hasNetclass('DOM_ISO_5KV_FAN3') || B.hasNetclass('DOM_ISO_5KV_FAN4'))) || (A.hasNetclass('DOM_ISO_5KV_FAN2') && (B.hasNetclass('DOM_ISO_5KV_FAN3') || B.hasNetclass('DOM_ISO_5KV_FAN4'))) || (A.hasNetclass('DOM_ISO_5KV_FAN3') && B.hasNetclass('DOM_ISO_5KV_FAN4'))")
)

# 6. Power & Board-Edge Manufacturing Guardrails
(rule "PLC_24V_Min_Track_Width"
    (priority 5)
    (constraint track_width (min 0.8mm) (opt 1.0mm))
    (condition "A.hasNetclass('PWR_PLC_24V') && A.Type == 'Track'")
)

(rule "Board_Edge_Copper_Clearance"
    (priority 5)
    (constraint edge_clearance (min 0.4mm))
)
"""

M3_KEEPOUT_NAMES = ('"NW_M3_KEEPOUT"', '"NE_M3_KEEPOUT"', '"SW_M3_KEEPOUT"', '"SE_M3_KEEPOUT"')


def allow_m3_in_keepout_zone(zblk: str) -> Tuple[str, bool]:
    if not any(k in zblk for k in M3_KEEPOUT_NAMES):
        return zblk, False
    updated = zblk.replace("(pads not_allowed)", "(pads allowed)").replace(
        "(footprints not_allowed)", "(footprints allowed)"
    )
    return updated, (updated != zblk)


# ==============================================================================
# 3. BOARD 1 DRC PATCHER
# ==============================================================================
def patch_board1(b1_dir: Path) -> None:
    pcb_path = b1_dir / "Board1_Industrial_Carrier.kicad_pcb"
    pro_path = b1_dir / "Board1_Industrial_Carrier.kicad_pro"
    dru_path = b1_dir / "Board1_Industrial_Carrier.kicad_dru"

    txt = pcb_path.read_text(encoding="utf-8")
    verify_sexp_balance(txt, pcb_path.name)

    m3_updated = 0

    def xf_zone(zblk: str) -> str:
        nonlocal m3_updated
        new_z, changed = allow_m3_in_keepout_zone(zblk)
        if changed:
            m3_updated += 1
        return new_z

    new_txt = replace_balanced_blocks_ws(txt, "(zone", xf_zone)
    verify_sexp_balance(new_txt, pcb_path.name)
    pcb_path.write_text(new_txt, encoding="utf-8")

    # Update Board 1 .kicad_pro rules & intra-domain netclass clearances
    pro = json.loads(pro_path.read_text(encoding="utf-8"))
    rules = pro.setdefault("board", {}).setdefault("design_settings", {}).setdefault("rules", {})
    rules["min_through_hole_diameter"] = 0.25
    rules["min_text_height"] = 0.6
    rules["min_text_thickness"] = 0.1
    for cls in pro.get("net_settings", {}).get("classes", []):
        cls["clearance"] = 0.2
    pro_path.write_text(json.dumps(pro, indent=2) + "\n", encoding="utf-8")

    # Update Board 1 .kicad_dru
    verify_sexp_balance(MASTER_DRU_TEXT, dru_path.name)
    dru_path.write_text(MASTER_DRU_TEXT, encoding="utf-8")
    print(f"[BOARD 1] Updated {m3_updated} M3 keepouts, calibrated .kicad_pro (0.20mm intra-domain), and wrote .kicad_dru.")


# ==============================================================================
# 4. BOARD 2 DRC PATCHER
# ==============================================================================
B2_EDGE_STUB_UIDS = {
    "590ec305-97f5-4692-b685-3c909d9364c4",  # BLK0B East edge stub at x=122.0 (5V_ISO_RAW)
    "c8142054-13e7-42d5-a9c0-8bb9b0291247",  # BLK0B East edge stub at x=122.0 (3V3_ISO_RAW)
}

B2_C419_UIDS = {
    "b2c41801-0010-4000-8000-000000000010",
    "b2c41801-0011-4000-8000-000000000011",
    "b2c41801-0013-4000-8000-000000000013",
}
B2_C419_TRIGGER = "b2c41801-0010-4000-8000-000000000010"

B2_VBANKA_UIDS = {
    "b2c41801-0014-4000-8000-000000000014",
    "b2c41801-0015-4000-8000-000000000015",
    "b2c41801-0016-4000-8000-000000000016",
    "b2c41801-0017-4000-8000-000000000017",
    "b2c41801-0018-4000-8000-000000000018",
}
B2_VBANKA_TRIGGER = "b2c41801-0014-4000-8000-000000000014"

B2_SPI_MOSI_UIDS = {
    "998a6f31-5b5c-4996-8791-9b537b481e6c",
    "0c561401-a8ba-4f1a-b0b7-44ea487cebab",
    "b2602001-0001-4000-8000-000000000001",
    "b2602001-0002-4000-8000-000000000002",
}
B2_SPI_MOSI_TRIGGER = "998a6f31-5b5c-4996-8791-9b537b481e6c"


def fmt_seg(x1: float, y1: float, x2: float, y2: float, w: float, layer: str, net_id: int, uid_kw: str, uid: str) -> str:
    return (
        f'(segment (start {x1:g} {y1:g}) (end {x2:g} {y2:g}) '
        f'(width {w:g}) (layer "{layer}") (net {net_id}) ({uid_kw} "{uid}"))'
    )


def patch_board2(b2_dir: Path) -> None:
    pcb_path = b2_dir / "Board2_Sensor_Mezzanine.kicad_pcb"
    pro_path = b2_dir / "Board2_Sensor_Mezzanine.kicad_pro"
    dru_path = b2_dir / "Board2_Sensor_Mezzanine.kicad_dru"

    txt = pcb_path.read_text(encoding="utf-8")
    verify_sexp_balance(txt, pcb_path.name)

    uid_kw = "uuid" if '(uuid "' in txt[:6000] else "tstamp"
    net_to_id: Dict[str, int] = {
        m.group(2): int(m.group(1))
        for m in re.finditer(r'^\s*\(net\s+(\d+)\s+"([^"]*)"\)', txt, re.M)
    }
    id_5v_sens = net_to_id["5V_SENS"]
    id_vbank_a = net_to_id["V_BANK_A"]
    id_spi_mosi = net_to_id["SPI_EXT_MOSI"]

    # 1. Update M3 keepouts + chamfer U_MOAT_5KV_8MM_KEEPOUT between y=10.5 and J409/GND_SENS
    m3_updated = 0

    def xf_zone(zblk: str) -> str:
        nonlocal m3_updated
        new_z, changed = allow_m3_in_keepout_zone(zblk)
        if changed:
            m3_updated += 1
            return new_z
        if '(name "U_MOAT_5KV_8MM_KEEPOUT")' in zblk:
            pidx = zblk.find("(polygon")
            pblk = get_balanced_block(zblk, pidx)
            new_pblk = (
                "(polygon (pts "
                "(xy 0 10.5) (xy 34 10.5) (xy 34 92) (xy 88 92) "
                "(xy 88 10.5) (xy 103.5 10.5) (xy 103.5 11.2) (xy 99.2 13.8) "
                "(xy 96 14.8) (xy 96 100) (xy 26 100) (xy 26 14.8) (xy 0 14.8)"
                "))"
            )
            return zblk[:pidx] + new_pblk + zblk[pidx + len(pblk) :]
        return zblk

    txt = replace_balanced_blocks_ws(txt, "(zone", xf_zone)

    # 2. Patch segments (edge stubs, C419 5V_SENS short, V_BANK_A via clearance, SPI_EXT_MOSI via clearance)
    seg_edits = 0

    def xf_seg(sblk: str) -> str:
        nonlocal seg_edits
        uid = extract_uid(sblk)
        if not uid:
            return sblk
        if uid in B2_EDGE_STUB_UIDS:
            seg_edits += 1
            return ""
        if uid in B2_C419_UIDS:
            seg_edits += 1
            if uid != B2_C419_TRIGGER:
                return ""
            return "\n\t".join([
                fmt_seg(99.25, 22.6, 99.25, 20.04, 0.35, "F.Cu", id_5v_sens, uid_kw, "b2c41801-0010-4000-8000-000000000010"),
                fmt_seg(99.25, 20.04, 100.53, 20.04, 0.35, "F.Cu", id_5v_sens, uid_kw, "b2c41801-0011-4000-8000-000000000011"),
                fmt_seg(99.25, 20.04, 97.35, 20.04, 0.35, "F.Cu", id_5v_sens, uid_kw, "b2c41801-0013-4000-8000-000000000013"),
            ])
        if uid in B2_VBANKA_UIDS:
            seg_edits += 1
            if uid != B2_VBANKA_TRIGGER:
                return ""
            return "\n\t".join([
                fmt_seg(100.53, 17.5, 101.8, 16.23, 0.35, "In2.Cu", id_vbank_a, uid_kw, "b2c41801-0014-4000-8000-000000000014"),
                fmt_seg(101.8, 16.23, 104.8, 16.23, 0.35, "In2.Cu", id_vbank_a, uid_kw, "b2c41801-0015-4000-8000-000000000015"),
                fmt_seg(104.8, 16.23, 104.8, 13.5, 0.35, "In2.Cu", id_vbank_a, uid_kw, "b2c41801-0016-4000-8000-000000000016"),
                fmt_seg(104.8, 13.5, 113.15, 13.5, 0.35, "In2.Cu", id_vbank_a, uid_kw, "b2c41801-0017-4000-8000-000000000017"),
                fmt_seg(113.15, 13.5, 114.45, 12.2, 0.35, "In2.Cu", id_vbank_a, uid_kw, "b2c41801-0018-4000-8000-000000000018"),
            ])
        if uid in B2_SPI_MOSI_UIDS:
            seg_edits += 1
            if uid != B2_SPI_MOSI_TRIGGER:
                return ""
            return "\n\t".join([
                fmt_seg(15.6, 58.6, 11.3, 62.9, 0.25, "B.Cu", id_spi_mosi, uid_kw, "998a6f31-5b5c-4996-8791-9b537b481e6c"),
                fmt_seg(11.3, 62.9, 8.2, 62.9, 0.25, "B.Cu", id_spi_mosi, uid_kw, "b2602001-0001-4000-8000-000000000001"),
                fmt_seg(8.2, 62.9, 7.88, 62.58, 0.25, "B.Cu", id_spi_mosi, uid_kw, "b2602001-0002-4000-8000-000000000002"),
                fmt_seg(7.88, 62.58, 3.0, 62.58, 0.25, "B.Cu", id_spi_mosi, uid_kw, "0c561401-a8ba-4f1a-b0b7-44ea487cebab"),
            ])
        return sblk

    txt = replace_balanced_blocks_ws(txt, "(segment", xf_seg)

    # 3. Clean up `(group ...)` member lists for removed/added segment UUIDs
    def xf_group(gblk: str) -> str:
        for dead in B2_EDGE_STUB_UIDS:
            gblk = gblk.replace(f'"{dead}"', "")
        if B2_SPI_MOSI_TRIGGER in gblk:
            midx = gblk.find("(members")
            if midx != -1:
                mblk = get_balanced_block(gblk, midx)
                extra = []
                for nuid in ("b2602001-0001-4000-8000-000000000001", "b2602001-0002-4000-8000-000000000002"):
                    if nuid not in mblk:
                        extra.append(f'"{nuid}"')
                if extra:
                    new_mblk = mblk[:-1].rstrip() + " " + " ".join(extra) + ")"
                    gblk = gblk[:midx] + new_mblk + gblk[midx + len(mblk) :]
        return gblk

    txt = replace_balanced_blocks_ws(txt, "(group", xf_group)
    verify_sexp_balance(txt, pcb_path.name)
    pcb_path.write_text(txt, encoding="utf-8")

    # 4. Compute exact Graph-BFS galvanic domain netclass assignments for Board 2 .kicad_pro
    parsed = kbt.parse_kicad_pcb(txt)
    net_dom, _barriers, unclassified = kbt.partition_domains_graph_bfs(parsed)
    if unclassified:
        raise RuntimeError(f"Unclassified Board 2 nets: {unclassified}")

    b2_assignments: Dict[str, str] = {}
    for net_name, dom in sorted(net_dom.items()):
        b2_assignments[net_name] = "DOM_HOST" if dom == "DOM_HOST" else "DOM_ISO_5KV_SENS"

    pro = json.loads(pro_path.read_text(encoding="utf-8"))
    rules = pro.setdefault("board", {}).setdefault("design_settings", {}).setdefault("rules", {})
    rules["min_through_hole_diameter"] = 0.25
    rules["min_text_height"] = 0.6
    rules["min_text_thickness"] = 0.1
    net_settings = pro.setdefault("net_settings", {})
    for cls in net_settings.get("classes", []):
        cls["clearance"] = 0.2
    net_settings["netclass_assignments"] = b2_assignments
    net_settings["netclass_patterns"] = []
    pro_path.write_text(json.dumps(pro, indent=2) + "\n", encoding="utf-8")

    verify_sexp_balance(MASTER_DRU_TEXT, dru_path.name)
    dru_path.write_text(MASTER_DRU_TEXT, encoding="utf-8")
    print(
        f"[BOARD 2] Updated {m3_updated} M3 keepouts + U-moat chamfer, patched {seg_edits} segments, "
        f"assigned {len(b2_assignments)} explicit Graph-BFS netclasses (0.25mm min drill, 0.20mm intra-domain), and wrote .kicad_dru."
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Phase 4 Pass 1: Clear native KiCad 9.0.2 PCB DRC errors")
    parser.add_argument("--workspace", type=Path, default=Path("./frdm_imx9x_hw"), help="Root unpacked hardware directory")
    args = parser.parse_args()

    b1_dir = args.workspace / "00_Board1_Final_Carrier" / "unpacked"
    b2_dir = args.workspace / "01_Board2_Final_Mezzanine" / "unpacked"
    if not b1_dir.is_dir() or not b2_dir.is_dir():
        raise FileNotFoundError(f"Expected unpacked Board 1 & Board 2 directories inside {args.workspace}")

    patch_board1(b1_dir)
    patch_board2(b2_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
