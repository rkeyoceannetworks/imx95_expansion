#!/usr/bin/env python3
"""
fix_board2_parity.py — Resolve Final 23 Board 2 Schematic-PCB Parity Warnings (23 -> 0)
Project: NXP FRDM-IMX93 / FRDM-IMX95 / FRDM-IMX95-PRO Dual-Board Modular Expansion
"""

import argparse
import re
import shutil
import subprocess
import sys
import zipfile
from collections import Counter, defaultdict, deque
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

import close_phase4_zero_errors as c4
import fix_phase4_sch_erc as p2
import kicad_builder_toolkit as kbt


INTERSHEET_GLOBALS = {"PG_5V_MAIN", "PG_SENS_ISO", "IGN_SENSE", "HOST_SPARE_IO"}
D2_BYPASS_UID1 = "b20b00d2-0001-4000-8000-000000000001"


# ==============================================================================
# 1. LIFT `U50.3 (D2) <-> T50.1` WIRE OFF `GND_SOC` IN `BLK0B_Sensor_Iso_DCDC.kicad_sch`
# ==============================================================================
def fix_blk0b_d2_crossover(b2_dir: Path, subblocks_b2_dir: Path) -> None:
    sch_path = b2_dir / "BLK0B_Sensor_Iso_DCDC.kicad_sch"
    cur_txt = sch_path.read_text(encoding="utf-8")
    if D2_BYPASS_UID1 in cur_txt:
        print("[BLK0B D2] Clean D2 bypass dogleg already present.")
        return

    # Load original un-split wires from standalone BLK0B archive
    zips = sorted(subblocks_b2_dir.glob("BLK0B*.zip"))
    if not zips:
        raise FileNotFoundError(f"BLK0B archive not found in {subblocks_b2_dir}")
    orig_txt = ""
    with zipfile.ZipFile(zips[0], "r") as zf:
        for n in zf.namelist():
            if n.endswith(".kicad_sch"):
                orig_txt = zf.read(n).decode("utf-8")
                break

    lidx = cur_txt.find("(lib_symbols")
    lblk = p2.get_balanced_block(cur_txt, lidx)
    lib_pins = p2.parse_lib_pin_coords(lblk)
    body = cur_txt[lidx + len(lblk) :]

    # Locate world pin coordinates on current BLK0B sheet
    pin_by_ref_num: Dict[Tuple[str, str], Tuple[float, float]] = {}
    other_nodes: Set[Tuple[int, int]] = set()

    for sblk in p2.iter_balanced_blocks_ws(body, "(symbol"):
        sm = re.match(
            r'\(symbol\s+\(lib_id\s+"([^"]+)"\)\s+\(at\s+([\d\.\-]+)\s+([\d\.\-]+)(?:\s+([\d\.\-]+))?\)',
            sblk,
        )
        rm = re.search(r'\(property\s+"Reference"\s+"([^"]+)"', sblk)
        if not (sm and rm):
            continue
        lid, ref = sm.group(1), rm.group(1)
        sx, sy, srot = float(sm.group(2)), float(sm.group(3)), float(sm.group(4) or 0.0)
        hdr = sblk[:250]
        mir_x, mir_y = ("(mirror x)" in hdr), ("(mirror y)" in hdr)
        for pnum, lx, ly, _pt in lib_pins.get(lid, []):
            wx, wy = p2.pin_world_xy(sx, sy, srot, mir_x, mir_y, lx, ly)
            pin_by_ref_num[(ref, pnum)] = (wx, wy)
            other_nodes.add(p2.qkey(wx, wy))

    for lprefix in ("(hierarchical_label", "(global_label", "(label"):
        for lb in p2.iter_balanced_blocks_ws(body, lprefix):
            am = re.search(r'\(at\s+([\d\.\-]+)\s+([\d\.\-]+)', lb)
            if am:
                other_nodes.add(p2.qkey(float(am.group(1)), float(am.group(2))))

    w_u50_3 = pin_by_ref_num[("U50", "3")]
    w_t50_1 = pin_by_ref_num[("T50", "1")]
    k_start, k_goal = p2.qkey(*w_u50_3), p2.qkey(*w_t50_1)
    forbidden_nodes = other_nodes - {k_start, k_goal}

    # Find original endpoint-only wire path from U50.3 to T50.1 in untouched archive
    ol_idx = orig_txt.find("(lib_symbols")
    ol_blk = p2.get_balanced_block(orig_txt, ol_idx)
    obody = orig_txt[ol_idx + len(ol_blk) :]
    orig_adj: Dict[Tuple[int, int], List[Tuple[Tuple[int, int], Tuple[float, float, float, float]]]] = defaultdict(list)
    for wb in p2.iter_balanced_blocks_ws(obody, "(wire"):
        wm = re.search(r'\(pts\s+\(xy\s+([\d\.\-]+)\s+([\d\.\-]+)\)\s+\(xy\s+([\d\.\-]+)\s+([\d\.\-]+)\)\)', wb)
        if wm:
            x1, y1, x2, y2 = float(wm.group(1)), float(wm.group(2)), float(wm.group(3)), float(wm.group(4))
            ka, kb = p2.qkey(x1, y1), p2.qkey(x2, y2)
            orig_adj[ka].append((kb, (x1, y1, x2, y2)))
            orig_adj[kb].append((ka, (x1, y1, x2, y2)))

    q = deque([k_start])
    parent: Dict[Tuple[int, int], Tuple[Optional[Tuple[int, int]], Optional[Tuple[float, float, float, float]]]] = {
        k_start: (None, None)
    }
    while q and k_goal not in parent:
        u = q.popleft()
        for v, seg in orig_adj.get(u, ()):
            if v not in parent:
                parent[v] = (u, seg)
                q.append(v)

    orig_d2_segs: List[Tuple[float, float, float, float]] = []
    cur_k: Optional[Tuple[int, int]] = k_goal
    while cur_k is not None and cur_k in parent:
        prev_k, seg = parent[cur_k]
        if seg is not None:
            orig_d2_segs.append(seg)
        cur_k = prev_k

    def pt_on_seg(px: float, py: float, sx1: float, sy1: float, sx2: float, sy2: float, tol: float = 0.01) -> bool:
        if abs(sx1 - sx2) <= tol:
            return abs(px - sx1) <= tol and (min(sy1, sy2) - tol) <= py <= (max(sy1, sy2) + tol)
        if abs(sy1 - sy2) <= tol:
            return abs(py - sy1) <= tol and (min(sx1, sx2) - tol) <= px <= (max(sx1, sx2) + tol)
        return False

    # Strip only current wire sub-segments lying on orig_d2_segs
    remaining_wires: List[Tuple[float, float, float, float]] = []

    def xf_strip_d2(wb: str) -> str:
        wm = re.search(r'\(pts\s+\(xy\s+([\d\.\-]+)\s+([\d\.\-]+)\)\s+\(xy\s+([\d\.\-]+)\s+([\d\.\-]+)\)\)', wb)
        if not wm:
            return wb
        x1, y1, x2, y2 = float(wm.group(1)), float(wm.group(2)), float(wm.group(3)), float(wm.group(4))
        for ox1, oy1, ox2, oy2 in orig_d2_segs:
            if pt_on_seg(x1, y1, ox1, oy1, ox2, oy2) and pt_on_seg(x2, y2, ox1, oy1, ox2, oy2):
                return ""
        remaining_wires.append((x1, y1, x2, y2))
        for wx, wy in ((x1, y1), (x2, y2)):
            wk = p2.qkey(wx, wy)
            if wk not in (k_start, k_goal):
                forbidden_nodes.add(wk)
        return wb

    body = p2.replace_balanced_blocks_ws(body, "(wire", xf_strip_d2)

    # Pick a 1.27mm-grid 3-segment dogleg from w_u50_3 to w_t50_1 that touches zero forbidden nodes or collinear wires
    x1, y1 = w_u50_3
    x2, y2 = w_t50_1
    chosen_segs: List[Tuple[float, float, float, float]] = []

    def candidate_ok(segs: List[Tuple[float, float, float, float]]) -> bool:
        for sx1, sy1, sx2, sy2 in segs:
            for fxk, fyk in forbidden_nodes:
                if pt_on_seg(fxk / 1000.0, fyk / 1000.0, sx1, sy1, sx2, sy2, tol=0.02):
                    return False
            for rx1, ry1, rx2, ry2 in remaining_wires:
                # Reject collinear overlap
                if abs(sy1 - sy2) < 0.01 and abs(ry1 - ry2) < 0.01 and abs(sy1 - ry1) < 0.02:
                    if max(min(sx1, sx2), min(rx1, rx2)) <= min(max(sx1, sx2), max(rx1, rx2)) + 0.02:
                        return False
                if abs(sx1 - sx2) < 0.01 and abs(rx1 - rx2) < 0.01 and abs(sx1 - rx1) < 0.02:
                    if max(min(sy1, sy2), min(ry1, ry2)) <= min(max(sy1, sy2), max(ry1, ry2)) + 0.02:
                        return False
        return True

    # Try vertical-horizontal-vertical doglegs first, then horizontal-vertical-horizontal
    for step in (-2, 2, -3, 3, -4, 4, -5, 5, -6, 6, -7, 7, -1, 1):
        yj = round(min(y1, y2) + step * 1.27, 4)
        cand = [s for s in [(x1, y1, x1, yj), (x1, yj, x2, yj), (x2, yj, x2, y2)] if p2.qkey(s[0], s[1]) != p2.qkey(s[2], s[3])]
        if candidate_ok(cand):
            chosen_segs = cand
            break
    if not chosen_segs:
        for step in (-2, 2, -3, 3, -4, 4, -5, 5, -6, 6):
            xj = round(min(x1, x2) + step * 1.27, 4)
            cand = [s for s in [(x1, y1, xj, y1), (xj, y1, xj, y2), (xj, y2, x2, y2)] if p2.qkey(s[0], s[1]) != p2.qkey(s[2], s[3])]
            if candidate_ok(cand):
                chosen_segs = cand
                break

    if not chosen_segs:
        raise RuntimeError("Could not find conflict-free 1.27mm dogleg for U50.3 <-> T50.1")

    new_w_lines = []
    for idx_s, (sx1, sy1, sx2, sy2) in enumerate(chosen_segs, start=1):
        uid = f"b20b00d2-{idx_s:04d}-4000-8000-{idx_s:012d}"
        new_w_lines.append(
            f'  (wire (pts (xy {p2.gfmt(sx1)} {p2.gfmt(sy1)}) (xy {p2.gfmt(sx2)} {p2.gfmt(sy2)})) '
            f'(stroke (width 0) (type default)) (uuid "{uid}"))'
        )

    si_idx = body.rfind("(sheet_instances")
    body = body[:si_idx] + "\n".join(new_w_lines) + "\n\n  " + body[si_idx:]
    final_txt = cur_txt[: lidx + len(lblk)] + body
    p2.verify_sexp_balance(final_txt, sch_path.name)
    sch_path.write_text(final_txt, encoding="utf-8")
    p2.clean_and_split_sheet(sch_path)
    print(f"[BLK0B D2] Rerouted U50.3 <-> T50.1 via {len(chosen_segs)}-segment conflict-free dogleg around GND_SOC.")


# ==============================================================================
# 2. UPGRADE 4 INTER-SHEET `BLK11` SIGNALS TO `global_label` ON ROOT & `BLK11`
# ==============================================================================
def upgrade_blk11_intersheet_globals(b2_dir: Path) -> None:
    upgraded = 0
    ties_removed = 0

    for sname in ("Board2_Sensor_Mezzanine.kicad_sch", "BLK11_Power_Control_Driver.kicad_sch"):
        spath = b2_dir / sname
        txt = spath.read_text(encoding="utf-8")
        lidx = txt.find("(lib_symbols")
        lblk = p2.get_balanced_block(txt, lidx)
        body = txt[lidx + len(lblk) :]

        drop_yk: Set[int] = set()
        for lb in p2.iter_balanced_blocks_ws(body, "(label"):
            nm = re.match(r'\(label\s+"([^"]+)"', lb)
            am = re.search(r'\(at\s+([\d\.\-]+)\s+([\d\.\-]+)', lb)
            if nm and am and nm.group(1) in INTERSHEET_GLOBALS and abs(float(am.group(1)) - 12.7) < 0.01:
                drop_yk.add(int(round(float(am.group(2)) * 1000.0)))

        def xf_label(lb: str) -> str:
            nonlocal upgraded
            nm = re.match(r'\(label\s+"([^"]+)"', lb)
            am = re.search(r'\(at\s+([\d\.\-]+)\s+([\d\.\-]+)(?:\s+([\d\.\-]+))?\)', lb)
            if not (nm and am):
                return lb
            lname = nm.group(1)
            if lname not in INTERSHEET_GLOBALS:
                return lb
            lx, ly, lrot = float(am.group(1)), float(am.group(2)), float(am.group(3) or 0.0)
            if abs(lx - 12.7) < 0.01 and int(round(ly * 1000.0)) in drop_yk:
                return ""
            um = re.search(r'\(uuid\s+"([^"]+)"\)', lb)
            uid = um.group(1) if um else p2.det_uid(f"GLBL_{sname}_{lname}_{lx}_{ly}")
            just = "right" if int(round(lrot)) % 360 == 180 else "left"
            upgraded += 1
            return (
                f'(global_label "{lname}" (shape passive) (at {p2.gfmt(lx)} {p2.gfmt(ly)} {p2.gfmt(lrot)}) (fields_autoplaced yes)\n'
                f'    (effects (font (size 1.05 1.05)) (justify {just}))\n'
                f'    (uuid "{uid}")\n'
                f'    (property "Intersheetrefs" "${{INTERSHEET_REFS}}" (at {p2.gfmt(lx)} {p2.gfmt(ly)} 0)\n'
                f'      (effects (font (size 1.05 1.05)) hide)\n'
                f'    )\n'
                f'  )'
            )

        def xf_wire(wb: str) -> str:
            wm = re.search(r'\(pts\s+\(xy\s+([\d\.\-]+)\s+([\d\.\-]+)\)\s+\(xy\s+([\d\.\-]+)\s+([\d\.\-]+)\)\)', wb)
            if wm:
                x1, y1, x2, y2 = float(wm.group(1)), float(wm.group(2)), float(wm.group(3)), float(wm.group(4))
                if abs(y1 - y2) < 0.01 and int(round(y1 * 1000.0)) in drop_yk:
                    if abs(min(x1, x2) - 12.7) < 0.01 and abs(max(x1, x2) - 15.24) < 0.01:
                        return ""
            return wb

        def xf_sym(sb: str) -> str:
            sm = re.match(r'\(symbol\s+\(lib_id\s+"power:PASS_THRU"\)\s+\(at\s+([\d\.\-]+)\s+([\d\.\-]+)', sb)
            if sm and abs(float(sm.group(1)) - 15.24) < 0.01 and int(round(float(sm.group(2)) * 1000.0)) in drop_yk:
                return ""
            return sb

        ties_removed += len(drop_yk)
        body = p2.replace_balanced_blocks_ws(body, "(label", xf_label)
        body = p2.replace_balanced_blocks_ws(body, "(wire", xf_wire)
        body = p2.replace_balanced_blocks_ws(body, "(symbol", xf_sym)
        new_txt = txt[: lidx + len(lblk)] + body
        p2.verify_sexp_balance(new_txt, sname)
        spath.write_text(new_txt, encoding="utf-8")
        p2.clean_and_split_sheet(spath)

    print(f"[BLK11 GLOBALS] Upgraded {upgraded} labels to global_label and removed {ties_removed} redundant PASS_THRU ties.")


# ==============================================================================
# 3. ROTATE 180-DEG REVERSED 2-PIN BYPASS PASSIVES IN SCHEMATIC TO MATCH PCB
# ==============================================================================
def fix_reversed_2pin_passives(proj_name: str, proj_dir: Path, out_dir: Path, cli_exe: str) -> None:
    root_sch = proj_dir / f"{proj_name}.kicad_sch"
    pcb_path = proj_dir / f"{proj_name}.kicad_pcb"
    rep_dir = out_dir / proj_name / "reports"
    rep_dir.mkdir(parents=True, exist_ok=True)
    net_file = rep_dir / f"{proj_name}_orient.net"

    subprocess.run(
        [cli_exe, "sch", "export", "netlist", "--format", "kicadsexpr", "-o", str(net_file), str(root_sch)],
        check=True,
        capture_output=True,
    )
    ntxt = net_file.read_text(encoding="utf-8")
    net_file.unlink(missing_ok=True)

    nets_idx = ntxt.find("(nets")
    nets_blk = p2.get_balanced_block(ntxt, nets_idx)
    sch_pad_to_net: Dict[Tuple[str, str], str] = {}
    for nblk in p2.iter_balanced_blocks_ws(nets_blk[len("(nets") : -1], "(net"):
        nm = re.search(r'\(name\s+"([^"]*)"\)', nblk)
        if not nm:
            continue
        sname = nm.group(1)
        for node_blk in p2.iter_balanced_blocks_ws(nblk, "(node"):
            rm = re.search(r'\(ref\s+"([^"]+)"\)', node_blk)
            pm = re.search(r'\(pin\s+"([^"]+)"\)', node_blk)
            if rm and pm:
                sch_pad_to_net[(rm.group(1), pm.group(1))] = sname

    parsed_pcb = kbt.parse_kicad_pcb(pcb_path.read_text(encoding="utf-8"))
    pcb_net_votes: Dict[str, Counter] = defaultdict(Counter)
    pcb_two_pin: Dict[str, Tuple[str, str]] = {}

    for fp in parsed_pcb["footprints"]:
        ref = fp["ref"]
        for pd in fp["pads"]:
            snet = sch_pad_to_net.get((ref, pd["num"]))
            if pd["net"] and snet:
                pcb_net_votes[pd["net"]][snet] += 1
        if ref.startswith(("C", "R", "L", "FB")) and len(fp["pads"]) == 2:
            pmap = {pd["num"]: pd["net"] for pd in fp["pads"]}
            if "1" in pmap and "2" in pmap and pmap["1"] != pmap["2"]:
                pcb_two_pin[ref] = (pmap["1"], pmap["2"])

    majority_sch: Dict[str, str] = {
        pnet: cnt.most_common(1)[0][0] for pnet, cnt in pcb_net_votes.items() if cnt
    }

    reversed_refs: Set[str] = set()
    for ref, (p1_net, p2_net) in sorted(pcb_two_pin.items()):
        s1_net = sch_pad_to_net.get((ref, "1"))
        s2_net = sch_pad_to_net.get((ref, "2"))
        if not (s1_net and s2_net) or s1_net == s2_net:
            continue
        if majority_sch.get(p1_net) == s2_net and majority_sch.get(p2_net) == s1_net:
            reversed_refs.add(ref)

    if not reversed_refs:
        print("[PASSIVE ORIENT] 0 reversed 2-pin passives detected.")
        return

    for sf in sorted(proj_dir.glob("*.kicad_sch")):
        stxt = sf.read_text(encoding="utf-8")
        lidx = stxt.find("(lib_symbols")
        lblk = p2.get_balanced_block(stxt, lidx)
        lib_pins = p2.parse_lib_pin_coords(lblk)
        body = stxt[lidx + len(lblk) :]
        changed_sheet = False

        def xf_sym(sblk: str) -> str:
            nonlocal changed_sheet
            rm = re.search(r'\(property\s+"Reference"\s+"([^"]+)"', sblk)
            if not rm or rm.group(1) not in reversed_refs:
                return sblk
            sm = re.match(
                r'\(symbol\s+\(lib_id\s+"([^"]+)"\)\s+\(at\s+([\d\.\-]+)\s+([\d\.\-]+)(?:\s+([\d\.\-]+))?\)',
                sblk,
            )
            if not sm:
                return sblk
            lid = sm.group(1)
            pins = lib_pins.get(lid, [])
            if len(pins) != 2:
                return sblk
            sx, sy, srot = float(sm.group(2)), float(sm.group(3)), float(sm.group(4) or 0.0)
            hdr_end = min(p for p in (sblk.find("(in_bom"), sblk.find("(uuid"), sblk.find("(property")) if p != -1)
            hdr = sblk[:hdr_end]
            mir_x, mir_y = ("(mirror x)" in hdr), ("(mirror y)" in hdr)
            w1 = p2.pin_world_xy(sx, sy, srot, mir_x, mir_y, pins[0][1], pins[0][2])
            w2 = p2.pin_world_xy(sx, sy, srot, mir_x, mir_y, pins[1][1], pins[1][2])
            nsx = round(w1[0] + w2[0] - sx, 4)
            nsy = round(w1[1] + w2[1] - sy, 4)
            nsrot = int(round(srot + 180)) % 360
            new_hdr = re.sub(
                r"\(at\s+[\d\.\-]+\s+[\d\.\-]+(?:\s+[\d\.\-]+)?\)",
                f"(at {p2.gfmt(nsx)} {p2.gfmt(nsy)} {nsrot})",
                hdr,
                count=1,
            )
            changed_sheet = True
            return new_hdr + sblk[hdr_end:]

        new_body = p2.replace_balanced_blocks_ws(body, "(symbol", xf_sym)
        if changed_sheet:
            new_txt = stxt[: lidx + len(lblk)] + new_body
            p2.verify_sexp_balance(new_txt, sf.name)
            sf.write_text(new_txt, encoding="utf-8")

    print(f"[PASSIVE ORIENT] Rotated {len(reversed_refs)} 2-pin passives 180 deg in-place to match PCB: {sorted(reversed_refs)}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Close final 23 Board 2 Schematic-PCB parity warnings")
    parser.add_argument("--workspace", type=Path, default=Path("./frdm_imx9x_hw"))
    parser.add_argument("--out-dir", type=Path, default=Path("./fab_out"))
    parser.add_argument("--kicad-cli", type=str, default="kicad-cli")
    args = parser.parse_args()

    cli_exe = shutil.which(args.kicad_cli) or "/usr/bin/kicad-cli"
    b2_dir = args.workspace / "01_Board2_Final_Mezzanine" / "unpacked"
    subblocks_b2 = args.workspace / "03_Board2_All_7_SubBlocks"

    fix_blk0b_d2_crossover(b2_dir, subblocks_b2)
    upgrade_blk11_intersheet_globals(b2_dir)
    fix_reversed_2pin_passives("Board2_Sensor_Mezzanine", b2_dir, args.out_dir, cli_exe)
    c4.align_full_netlist_via_kicad_cli("Board2_Sensor_Mezzanine", b2_dir, args.out_dir, cli_exe)
    return 0


if __name__ == "__main__":
    sys.exit(main())
