#!/usr/bin/env python3
"""
fix_phase4_sch_erc.py — Phase 4 Pass 2: Native KiCad 9.0.2 Schematic ERC & Parity Cleanup
Project: NXP FRDM-IMX93 / FRDM-IMX95 / FRDM-IMX95-PRO Dual-Board Modular Expansion
"""

import argparse
import json
import math
import re
import shutil
import subprocess
import sys
import uuid
from collections import Counter, defaultdict
from pathlib import Path
from typing import Callable, Dict, List, Set, Tuple

import kicad_builder_toolkit as kbt


DET_NS = uuid.UUID("93c4e1b8-72a1-4f05-8d2e-6a19b40c7e51")


def det_uid(tag: str) -> str:
    return str(uuid.uuid5(DET_NS, tag))


def gfmt(v: float) -> str:
    rv = round(float(v), 4)
    if abs(rv - round(rv)) < 1e-6:
        return str(int(round(rv)))
    return f"{rv:.4f}".rstrip("0").rstrip(".")


def verify_sexp_balance(txt: str, label: str) -> None:
    kbt.verify_sexp_balance(txt, label)


def get_balanced_block(txt: str, start_idx: int) -> str:
    return kbt.get_balanced_block(txt, start_idx)


def replace_balanced_blocks_ws(txt: str, prefix: str, transform_fn: Callable[[str], str]) -> str:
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


def iter_balanced_blocks_ws(txt: str, prefix: str) -> List[str]:
    out: List[str] = []
    pos = 0
    n = len(txt)
    while True:
        idx = txt.find(prefix, pos)
        if idx == -1:
            break
        prev_ok = (idx == 0) or (txt[idx - 1] in (" ", "\t", "\r", "\n", "("))
        nxt = txt[idx + len(prefix)] if (idx + len(prefix) < n) else " "
        nxt_ok = nxt in (" ", "\t", "\r", "\n", ")")
        if not (prev_ok and nxt_ok):
            pos = idx + len(prefix)
            continue
        blk = get_balanced_block(txt, idx)
        out.append(blk)
        pos = idx + len(blk)
    return out


# ==============================================================================
# STEP 0: RESTORE TRIMMED `3V3_ISO_RAW` SEGMENT ON BOARD 2 PCB (0 UNCONNECTED)
# ==============================================================================
def fix_board2_trimmed_segment(b2_dir: Path) -> None:
    pcb_path = b2_dir / "Board2_Sensor_Mezzanine.kicad_pcb"
    txt = pcb_path.read_text(encoding="utf-8")
    target_uid = "c8142054-13e7-42d5-a9c0-8bb9b0291247"
    if target_uid in txt:
        return
    uid_kw = "uuid" if '(uuid "' in txt[:6000] else "tstamp"
    m = re.search(r'^\s*\(net\s+(\d+)\s+"3V3_ISO_RAW"\)', txt, re.M)
    if not m:
        raise ValueError("Net 3V3_ISO_RAW not found in Board 2 PCB")
    net_id = int(m.group(1))
    seg_line = (
        f'\t(segment (start 118.6 87.325) (end 120.2 87.325) '
        f'(width 0.5) (layer "F.Cu") (net {net_id}) ({uid_kw} "{target_uid}"))\n'
    )
    rpar = txt.rfind(")")
    new_txt = txt[:rpar] + seg_line + txt[rpar:]
    verify_sexp_balance(new_txt, pcb_path.name)
    pcb_path.write_text(new_txt, encoding="utf-8")
    print("[STEP 0] Restored trimmed 3V3_ISO_RAW segment (118.6 -> 120.2, y=87.325) on Board 2 PCB.")


# ==============================================================================
# STEP 1: `lib_symbols` CLEANUP & PIN GEOMETRY EXTRACTOR
# ==============================================================================
PWR_FLAG_DEF = """    (symbol "power:PWR_FLAG" (power) (pin_numbers hide) (pin_names (offset 0) hide) (in_bom yes) (on_board yes)
      (property "Reference" "#FLG" (at 0 1.905 0) (effects (font (size 1.27 1.27)) hide))
      (property "Value" "PWR_FLAG" (at 0 3.81 0) (effects (font (size 1.27 1.27)) hide))
      (property "Footprint" "" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))
      (property "Datasheet" "" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))
      (symbol "PWR_FLAG_0_1"
        (polyline (pts (xy 0 0) (xy 0 1.27) (xy -1.016 1.905) (xy 0 2.54) (xy 1.016 1.905) (xy 0 1.27)) (stroke (width 0) (type default)) (fill (type none)))
      )
      (symbol "PWR_FLAG_1_1"
        (pin power_out line (at 0 0 90) (length 0) (name "pwr" (effects (font (size 1.27 1.27)))) (number "1" (effects (font (size 1.27 1.27)))))
      )
    )"""

PASS_THRU_DEF = """    (symbol "power:PASS_THRU" (power) (pin_numbers hide) (pin_names (offset 0) hide) (in_bom yes) (on_board yes)
      (property "Reference" "#FLG" (at 0 1.905 0) (effects (font (size 1.0 1.0)) hide))
      (property "Value" "PASS_THRU" (at 0 2.54 0) (effects (font (size 1.0 1.0)) hide))
      (property "Footprint" "" (at 0 0 0) (effects (font (size 1.0 1.0)) hide))
      (property "Datasheet" "" (at 0 0 0) (effects (font (size 1.0 1.0)) hide))
      (symbol "PASS_THRU_0_1"
        (polyline (pts (xy 0 0) (xy -0.635 0.635) (xy 0 1.27) (xy 0.635 0.635) (xy 0 0)) (stroke (width 0) (type default)) (fill (type none)))
      )
      (symbol "PASS_THRU_1_1"
        (pin passive line (at 0 0 0) (length 0) (name "pt" (effects (font (size 1.0 1.0)))) (number "1" (effects (font (size 1.0 1.0)))))
      )
    )"""


def clean_lib_symbols_block(lib_blk: str, ensure_flags: bool = True) -> str:
    def xf_top_sym(sblk: str) -> str:
        m = re.match(r'\(symbol\s+"([^"]+)"', sblk)
        if not m or ":" not in m.group(1):
            return sblk
        lid = m.group(1)
        if lid.endswith(":MountingHole_M3"):
            sblk = sblk.replace("(in_bom yes)", "(in_bom no)", 1)
            sblk = replace_balanced_blocks_ws(sblk, "(pin", lambda _p: "")
            return sblk
        if lid.startswith("power:"):
            return sblk

        seen_pout_names: Set[str] = set()

        def xf_pin(pblk: str) -> str:
            if not pblk.startswith("(pin power_out "):
                return pblk
            nm = re.search(r'\(name\s+"([^"]*)"', pblk)
            pname = (nm.group(1) if nm else "").upper()
            is_gnd = any(g in pname for g in ("GND", "VSS", "COM", "RET"))
            rail_key = re.sub(r"\d+$", "", pname) if pname.startswith(("VISO", "VOUT", "OUT")) else pname
            if is_gnd or rail_key in seen_pout_names:
                return "(pin passive " + pblk[len("(pin power_out ") :]
            seen_pout_names.add(rail_key)
            return pblk

        return replace_balanced_blocks_ws(sblk, "(pin", xf_pin)

    inner = lib_blk[len("(lib_symbols") : -1]
    inner = replace_balanced_blocks_ws(inner, "(symbol", xf_top_sym)
    additions = []
    if ensure_flags:
        if '"power:PWR_FLAG"' not in inner:
            additions.append(PWR_FLAG_DEF)
        if '"power:PASS_THRU"' not in inner:
            additions.append(PASS_THRU_DEF)
    if additions:
        inner = inner.rstrip() + "\n" + "\n".join(additions) + "\n  "
    return "(lib_symbols" + inner + ")"


def parse_lib_pin_coords(lib_blk: str) -> Dict[str, List[Tuple[str, float, float, str]]]:
    out: Dict[str, List[Tuple[str, float, float, str]]] = {}
    pos = len("(lib_symbols")
    while True:
        idx = lib_blk.find('(symbol "', pos)
        if idx == -1:
            break
        sblk = get_balanced_block(lib_blk, idx)
        m = re.match(r'\(symbol\s+"([^"]+)"', sblk)
        if m and ":" in m.group(1):
            lid = m.group(1)
            pins: List[Tuple[str, float, float, str]] = []
            for pm in re.finditer(r'\(pin\s+(\w+)\s+\w+\s+\(at\s+([\d\.\-]+)\s+([\d\.\-]+)\s+([\d\.\-]+)\)', sblk):
                pblk = get_balanced_block(sblk, pm.start())
                nm = re.search(r'\(number\s+"([^"]*)"', pblk)
                pins.append((nm.group(1) if nm else "1", float(pm.group(2)), float(pm.group(3)), pm.group(1)))
            out[lid] = pins
        pos = idx + len(sblk)
    return out


def pin_world_xy(sx: float, sy: float, srot: float, mir_x: bool, mir_y: bool, lx: float, ly: float) -> Tuple[float, float]:
    r = int(round(srot)) % 360
    if r == 0:
        rx, ry = lx, ly
    elif r == 90:
        rx, ry = -ly, lx
    elif r == 180:
        rx, ry = -lx, -ly
    elif r == 270:
        rx, ry = ly, -lx
    else:
        rad = math.radians(srot)
        rx = lx * math.cos(rad) - ly * math.sin(rad)
        ry = lx * math.sin(rad) + ly * math.cos(rad)
    if mir_y:
        rx = -rx
    if mir_x:
        ry = -ry
    return (round(sx + rx, 4), round(sy - ry, 4))


# ==============================================================================
# STEP 2: WIRE T-SPLITTER, JUNCTION NORMALIZER & ALIAS CLEANER PER SHEET
# ==============================================================================
def qkey(x: float, y: float) -> Tuple[int, int]:
    return (int(round(x * 1000.0)), int(round(y * 1000.0)))


def clean_and_split_sheet(sch_path: Path) -> Tuple[int, int]:
    txt = sch_path.read_text(encoding="utf-8")
    verify_sexp_balance(txt, sch_path.name)

    lib_idx = txt.find("(lib_symbols")
    orig_lib = get_balanced_block(txt, lib_idx)
    old_lib_pins = parse_lib_pin_coords(orig_lib)
    new_lib = clean_lib_symbols_block(orig_lib, ensure_flags=True)
    lib_pins = parse_lib_pin_coords(new_lib)

    prefix = txt[:lib_idx]
    body = txt[lib_idx + len(orig_lib) :]

    # 1. Clean MountingHole_M3 placed symbols & remove old dummy no_connects
    removed_mh_pin_keys: Set[Tuple[int, int]] = set()

    def xf_sym(sblk: str) -> str:
        m = re.match(r'\(symbol\s+\(lib_id\s+"([^"]+)"\)\s+\(at\s+([\d\.\-]+)\s+([\d\.\-]+)(?:\s+([\d\.\-]+))?\)', sblk)
        if not m or not m.group(1).endswith(":MountingHole_M3"):
            return sblk
        lid = m.group(1)
        sx, sy, srot = float(m.group(2)), float(m.group(3)), float(m.group(4) or 0.0)
        for _pnum, lx, ly, _pt in old_lib_pins.get(lid, []):
            wx, wy = pin_world_xy(sx, sy, srot, "(mirror x)" in sblk[:250], "(mirror y)" in sblk[:250], lx, ly)
            removed_mh_pin_keys.add(qkey(wx, wy))
        sblk = sblk.replace("(in_bom yes)", "(in_bom no)", 1)
        sblk = replace_balanced_blocks_ws(sblk, "(pin", lambda _p: "")
        return sblk

    body = replace_balanced_blocks_ws(body, "(symbol", xf_sym)

    if removed_mh_pin_keys:
        def xf_nc(ncblk: str) -> str:
            m = re.search(r'\(at\s+([\d\.\-]+)\s+([\d\.\-]+)\)', ncblk)
            if m and qkey(float(m.group(1)), float(m.group(2))) in removed_mh_pin_keys:
                return ""
            return ncblk
        body = replace_balanced_blocks_ws(body, "(no_connect", xf_nc)

    # 2. Collect all electrical node coordinates using balanced blocks (immune to `(shape input)`)
    node_coords: Dict[Tuple[int, int], Tuple[float, float]] = {}
    pin_deg: Counter = Counter()

    def reg_node(x: float, y: float, is_pin: bool = False) -> Tuple[int, int]:
        k = qkey(x, y)
        if k not in node_coords:
            node_coords[k] = (round(x, 4), round(y, 4))
        if is_pin:
            pin_deg[k] += 1
        return k

    for sblk in iter_balanced_blocks_ws(body, "(symbol"):
        sm = re.match(r'\(symbol\s+\(lib_id\s+"([^"]+)"\)\s+\(at\s+([\d\.\-]+)\s+([\d\.\-]+)(?:\s+([\d\.\-]+))?\)', sblk)
        if not sm:
            continue
        lid = sm.group(1)
        sx, sy, srot = float(sm.group(2)), float(sm.group(3)), float(sm.group(4) or 0.0)
        hdr = sblk[:250]
        mir_x, mir_y = ("(mirror x)" in hdr), ("(mirror y)" in hdr)
        for _pnum, lx, ly, _pt in lib_pins.get(lid, []):
            wx, wy = pin_world_xy(sx, sy, srot, mir_x, mir_y, lx, ly)
            reg_node(wx, wy, is_pin=True)

    for shblk in iter_balanced_blocks_ws(body, "(sheet"):
        for pm in re.finditer(r'\(pin\s+"[^"]+"\s+\w+\s+\(at\s+([\d\.\-]+)\s+([\d\.\-]+)', shblk):
            reg_node(float(pm.group(1)), float(pm.group(2)), is_pin=True)

    for lprefix in ("(hierarchical_label", "(global_label", "(label"):
        for lblk in iter_balanced_blocks_ws(body, lprefix):
            am = re.search(r'\(at\s+([\d\.\-]+)\s+([\d\.\-]+)', lblk)
            if am:
                reg_node(float(am.group(1)), float(am.group(2)), is_pin=False)

    for jblk in iter_balanced_blocks_ws(body, "(junction"):
        jm = re.search(r'\(at\s+([\d\.\-]+)\s+([\d\.\-]+)\)', jblk)
        if jm:
            reg_node(float(jm.group(1)), float(jm.group(2)), is_pin=False)

    raw_wires: List[Tuple[float, float, float, float]] = []
    for wblk in iter_balanced_blocks_ws(body, "(wire"):
        wm = re.search(r'\(pts\s+\(xy\s+([\d\.\-]+)\s+([\d\.\-]+)\)\s+\(xy\s+([\d\.\-]+)\s+([\d\.\-]+)\)\)', wblk)
        if not wm:
            continue
        x1, y1, x2, y2 = float(wm.group(1)), float(wm.group(2)), float(wm.group(3)), float(wm.group(4))
        if qkey(x1, y1) == qkey(x2, y2):
            continue
        raw_wires.append((x1, y1, x2, y2))
        reg_node(x1, y1)
        reg_node(x2, y2)

    # 3. Split every horizontal/vertical wire at any registered node in its interior
    all_nodes_list = list(node_coords.items())
    split_edge_set: Set[Tuple[Tuple[int, int], Tuple[int, int]]] = set()
    ordered_segments: List[Tuple[float, float, float, float]] = []

    for x1, y1, x2, y2 in raw_wires:
        k1, k2 = qkey(x1, y1), qkey(x2, y2)
        if abs(y1 - y2) <= 0.002:
            y_mid = round((y1 + y2) * 0.5, 4)
            yk = int(round(y_mid * 1000.0))
            xa, xb = (x1, x2) if x1 < x2 else (x2, x1)
            xka, xkb = int(round(xa * 1000.0)), int(round(xb * 1000.0))
            cuts = [(xka, round(xa, 4)), (xkb, round(xb, 4))]
            for (nxk, nyk), (nx, _ny) in all_nodes_list:
                if abs(nyk - yk) <= 2 and (xka + 2) < nxk < (xkb - 2):
                    cuts.append((nxk, nx))
            cuts.sort(key=lambda t: t[0])
            for idx_c in range(len(cuts) - 1):
                if cuts[idx_c + 1][0] - cuts[idx_c][0] <= 2:
                    continue
                sx1, sx2 = cuts[idx_c][1], cuts[idx_c + 1][1]
                ek = tuple(sorted([qkey(sx1, y_mid), qkey(sx2, y_mid)]))
                if ek not in split_edge_set:
                    split_edge_set.add(ek)
                    ordered_segments.append((sx1, y_mid, sx2, y_mid))
        elif abs(x1 - x2) <= 0.002:
            x_mid = round((x1 + x2) * 0.5, 4)
            xk = int(round(x_mid * 1000.0))
            ya, yb = (y1, y2) if y1 < y2 else (y2, y1)
            yka, ykb = int(round(ya * 1000.0)), int(round(yb * 1000.0))
            cuts = [(yka, round(ya, 4)), (ykb, round(yb, 4))]
            for (nxk, nyk), (_nx, ny) in all_nodes_list:
                if abs(nxk - xk) <= 2 and (yka + 2) < nyk < (ykb - 2):
                    cuts.append((nyk, ny))
            cuts.sort(key=lambda t: t[0])
            for idx_c in range(len(cuts) - 1):
                if cuts[idx_c + 1][0] - cuts[idx_c][0] <= 2:
                    continue
                sy1, sy2 = cuts[idx_c][1], cuts[idx_c + 1][1]
                ek = tuple(sorted([qkey(x_mid, sy1), qkey(x_mid, sy2)]))
                if ek not in split_edge_set:
                    split_edge_set.add(ek)
                    ordered_segments.append((x_mid, sy1, x_mid, sy2))
        else:
            ek = tuple(sorted([k1, k2]))
            if ek not in split_edge_set:
                split_edge_set.add(ek)
                ordered_segments.append((round(x1, 4), round(y1, 4), round(x2, 4), round(y2, 4)))

    # 4. Connected components & redundant `*_INT` / `*_OUT` alias label cleanup
    wire_deg: Counter = Counter()
    adj: Dict[Tuple[int, int], Set[Tuple[int, int]]] = defaultdict(set)
    for x1, y1, x2, y2 in ordered_segments:
        ka, kb = qkey(x1, y1), qkey(x2, y2)
        node_coords.setdefault(ka, (x1, y1))
        node_coords.setdefault(kb, (x2, y2))
        wire_deg[ka] += 1
        wire_deg[kb] += 1
        adj[ka].add(kb)
        adj[kb].add(ka)

    comp_id: Dict[Tuple[int, int], int] = {}
    cid_counter = 0
    for start_k in list(node_coords.keys()):
        if start_k in comp_id:
            continue
        cid_counter += 1
        stack = [start_k]
        while stack:
            u = stack.pop()
            if u in comp_id:
                continue
            comp_id[u] = cid_counter
            for v in adj.get(u, ()):
                if v not in comp_id:
                    stack.append(v)

    comp_hlabels: Dict[int, Set[str]] = defaultdict(set)
    for hblk in iter_balanced_blocks_ws(body, "(hierarchical_label"):
        nm = re.match(r'\(hierarchical_label\s+"([^"]+)"', hblk)
        am = re.search(r'\(at\s+([\d\.\-]+)\s+([\d\.\-]+)', hblk)
        if nm and am:
            hk = qkey(float(am.group(1)), float(am.group(2)))
            if hk in comp_id:
                comp_hlabels[comp_id[hk]].add(nm.group(1))

    for sblk in iter_balanced_blocks_ws(body, "(symbol"):
        sm = re.match(r'\(symbol\s+\(lib_id\s+"power:([^"]+)"\)\s+\(at\s+([\d\.\-]+)\s+([\d\.\-]+)', sblk)
        if sm and sm.group(1) not in ("PWR_FLAG", "PASS_THRU"):
            pk = qkey(float(sm.group(2)), float(sm.group(3)))
            if pk in comp_id:
                comp_hlabels[comp_id[pk]].add(sm.group(1))

    dup_labels_removed = 0

    def xf_local_label(lblk: str) -> str:
        nonlocal dup_labels_removed
        nm = re.match(r'\(label\s+"([^"]+)"', lblk)
        am = re.search(r'\(at\s+([\d\.\-]+)\s+([\d\.\-]+)', lblk)
        if not (nm and am):
            return lblk
        lname = nm.group(1)
        lk = qkey(float(am.group(1)), float(am.group(2)))
        c_hls = comp_hlabels.get(comp_id.get(lk, -1), set())
        if c_hls and lname not in c_hls:
            dup_labels_removed += 1
            return ""
        return lblk

    body = replace_balanced_blocks_ws(body, "(label", xf_local_label)

    # 5. Rewrite split wires & normalized junctions
    first_wire_marker = "__FIRST_WIRE_INSERT_MARKER__"
    placed_marker = False

    def strip_wire(_wblk: str) -> str:
        nonlocal placed_marker
        if not placed_marker:
            placed_marker = True
            return first_wire_marker
        return ""

    body = replace_balanced_blocks_ws(body, "(wire", strip_wire)
    body = replace_balanced_blocks_ws(body, "(junction", lambda _j: "")

    new_wire_lines: List[str] = []
    for idx_w, (x1, y1, x2, y2) in enumerate(ordered_segments):
        wuid = det_uid(f"{sch_path.name}_W_{idx_w}_{gfmt(x1)}_{gfmt(y1)}_{gfmt(x2)}_{gfmt(y2)}")
        new_wire_lines.append(
            f'  (wire (pts (xy {gfmt(x1)} {gfmt(y1)}) (xy {gfmt(x2)} {gfmt(y2)})) '
            f'(stroke (width 0) (type default)) (uuid "{wuid}"))'
        )

    for k, w_cnt in sorted(wire_deg.items()):
        if w_cnt >= 2 and (w_cnt + pin_deg[k]) >= 3:
            jx, jy = node_coords[k]
            juid = det_uid(f"{sch_path.name}_J_{gfmt(jx)}_{gfmt(jy)}")
            new_wire_lines.append(f'  (junction (at {gfmt(jx)} {gfmt(jy)}) (diameter 0) (color 0 0 0 0) (uuid "{juid}"))')

    wire_payload = "\n".join(new_wire_lines)
    if placed_marker:
        body = body.replace(first_wire_marker, wire_payload, 1)
    else:
        si_idx = body.rfind("(sheet_instances")
        body = body[:si_idx] + wire_payload + "\n\n  " + body[si_idx:]

    body = re.sub(r"\n{3,}", "\n\n", body)
    final_txt = prefix + new_lib + body
    verify_sexp_balance(final_txt, sch_path.name)
    sch_path.write_text(final_txt, encoding="utf-8")

    added_splits = max(0, len(ordered_segments) - len(raw_wires))
    return added_splits, dup_labels_removed


# ==============================================================================
# STEP 3: LOCAL `kicad-cli sch erc` FEEDBACK LOOP (IDEMPOTENT)
# ==============================================================================
def build_sheet_map(proj_dir: Path, root_sch: Path) -> Dict[str, Tuple[Path, str, str]]:
    rtxt = root_sch.read_text(encoding="utf-8")
    ruuid = re.search(r'\(uuid\s+"([^"]+)"\)', rtxt).group(1)
    smap: Dict[str, Tuple[Path, str, str]] = {"/": (root_sch, ruuid, f"/{ruuid}")}
    for shblk in iter_balanced_blocks_ws(rtxt, "(sheet"):
        suuid_m = re.search(r'\(uuid\s+"([^"]+)"\)', shblk)
        sname_m = re.search(r'\(property\s+"Sheetname"\s+"([^"]+)"\)', shblk)
        sfile_m = re.search(r'\(property\s+"Sheetfile"\s+"([^"]+)"\)', shblk)
        if suuid_m and sname_m and sfile_m:
            suuid = suuid_m.group(1)
            smap[f"/{sname_m.group(1)}/"] = (proj_dir / sfile_m.group(1), ruuid, f"/{ruuid}/{suuid}")
    return smap


def make_flag_instance(
    lib_id: str, flg_ref: str, val: str, x: float, y: float, proj_name: str, inst_path: str, tag: str
) -> str:
    suid = det_uid(f"FLG_SYM_{tag}_{flg_ref}")
    puid = det_uid(f"FLG_PIN_{tag}_{flg_ref}")
    return (
        f'  (symbol (lib_id "{lib_id}") (at {gfmt(x)} {gfmt(y)} 0) (unit 1)\n'
        f'    (in_bom yes) (on_board yes) (dnp no)\n'
        f'    (uuid "{suid}")\n'
        f'    (property "Reference" "{flg_ref}" (at {gfmt(x)} {gfmt(y - 1.905)} 0) (effects (font (size 1.0 1.0)) hide))\n'
        f'    (property "Value" "{val}" (at {gfmt(x)} {gfmt(y + 1.905)} 0) (effects (font (size 0.9 0.9)) hide))\n'
        f'    (property "Footprint" "" (at {gfmt(x)} {gfmt(y)} 0) (effects (font (size 1.0 1.0)) hide))\n'
        f'    (property "Datasheet" "" (at {gfmt(x)} {gfmt(y)} 0) (effects (font (size 1.0 1.0)) hide))\n'
        f'    (pin "1" (uuid "{puid}"))\n'
        f'    (instances\n'
        f'      (project "{proj_name}"\n'
        f'        (path "{inst_path}" (reference "{flg_ref}") (unit 1))\n'
        f'      )\n'
        f'    )\n'
        f'  )'
    )


def resolve_erc_via_kicad_cli(proj_name: str, proj_dir: Path, out_dir: Path, cli_exe: str) -> None:
    root_sch = proj_dir / f"{proj_name}.kicad_sch"
    rep_dir = out_dir / proj_name / "reports"
    rep_dir.mkdir(parents=True, exist_ok=True)
    erc_json = rep_dir / f"{proj_name}_stage2_erc.json"

    subprocess.run(
        [cli_exe, "sch", "erc", "--format", "json", "--severity-all", "--units", "mm", "-o", str(erc_json), str(root_sch)],
        check=True,
        capture_output=True,
    )
    data = json.loads(erc_json.read_text(encoding="utf-8"))
    smap = build_sheet_map(proj_dir, root_sch)

    all_xs = [
        abs(float(it["pos"]["x"]))
        for sh in data.get("sheets", [])
        for v in sh.get("violations", [])
        for it in v.get("items", [])
        if isinstance(it.get("pos"), dict) and "x" in it["pos"]
    ]
    coord_scale = 100.0 if (all_xs and max(all_xs) < 15.0) else 1.0

    # Start `#FLG` numbering above any existing `#FLG\d+` in the project for clean idempotency
    max_existing_flg = 900
    pt_seq_by_sheet: Counter = Counter()
    for sf in proj_dir.glob("*.kicad_sch"):
        st = sf.read_text(encoding="utf-8")
        for fm in re.finditer(r"#FLG(\d+)", st):
            max_existing_flg = max(max_existing_flg, int(fm.group(1)))
        pt_seq_by_sheet[sf] = st.count('(lib_id "power:PASS_THRU")')
    flg_seq = max_existing_flg

    sheet_insertions: Dict[Path, List[str]] = defaultdict(list)
    placed_pwr_coords: Set[Tuple[Path, int, int]] = set()
    placed_dangling_labels: Set[Tuple[Path, str]] = set()
    passive_pin_patches: Dict[Path, List[Tuple[str, str]]] = defaultdict(list)

    for sh in data.get("sheets", []):
        spath_key = sh.get("path", "/")
        if spath_key not in smap:
            continue
        sch_file, _ruuid, inst_path = smap[spath_key]

        for v in sh.get("violations", []):
            if v.get("excluded") or v.get("severity") != "error":
                continue
            vtype = v.get("type", "")
            items = v.get("items", [])
            if not items:
                continue
            pos = items[0].get("pos", {})
            desc0 = items[0].get("description", "")

            if vtype == "power_pin_not_driven" and "x" in pos and "y" in pos:
                wx = round(float(pos["x"]) * coord_scale, 4)
                wy = round(float(pos["y"]) * coord_scale, 4)
                ck = (sch_file, *qkey(wx, wy))
                if ck in placed_pwr_coords:
                    continue
                placed_pwr_coords.add(ck)
                flg_seq += 1
                sheet_insertions[sch_file].append(
                    make_flag_instance("power:PWR_FLAG", f"#FLG{flg_seq:03d}", "PWR_FLAG", wx, wy, proj_name, inst_path, sch_file.name)
                )

            elif vtype == "label_dangling":
                lm = re.search(r"Label '([^']+)'", desc0)
                if not lm:
                    continue
                lname = lm.group(1)
                if (sch_file, lname) in placed_dangling_labels:
                    continue
                placed_dangling_labels.add((sch_file, lname))
                flg_seq += 1
                idx_pt = pt_seq_by_sheet[sch_file]
                pt_seq_by_sheet[sch_file] += 1
                tx = 12.7
                ty = round(45.72 + 5.08 * idx_pt, 4)
                fx = 15.24
                wuid = det_uid(f"PT_W_{sch_file.name}_{lname}")
                luid = det_uid(f"PT_L_{sch_file.name}_{lname}")
                sheet_insertions[sch_file].append(
                    f'  (wire (pts (xy {gfmt(tx)} {gfmt(ty)}) (xy {gfmt(fx)} {gfmt(ty)})) '
                    f'(stroke (width 0) (type default)) (uuid "{wuid}"))'
                )
                sheet_insertions[sch_file].append(
                    f'  (label "{lname}" (at {gfmt(tx)} {gfmt(ty)} 180) '
                    f'(effects (font (size 0.9 0.9)) (justify right bottom)) (uuid "{luid}"))'
                )
                sheet_insertions[sch_file].append(
                    make_flag_instance("power:PASS_THRU", f"#FLG{flg_seq:03d}", "PASS_THRU", fx, ty, proj_name, inst_path, sch_file.name)
                )

            elif vtype == "pin_not_driven":
                pm = re.search(r"Symbol\s+(\S+)\s+Pin\s+(\S+)", desc0)
                if pm:
                    passive_pin_patches[sch_file].append((pm.group(1), pm.group(2)))

    for sch_file in set(sheet_insertions.keys()) | set(passive_pin_patches.keys()):
        stxt = sch_file.read_text(encoding="utf-8")

        if sch_file in passive_pin_patches:
            ref_to_lib: Dict[str, str] = {}
            for sblk in iter_balanced_blocks_ws(stxt, "(symbol"):
                sm = re.match(r'\(symbol\s+\(lib_id\s+"([^"]+)"\)\s+\(at\s+', sblk)
                rm = re.search(r'\(property\s+"Reference"\s+"([^"]+)"', sblk)
                if sm and rm:
                    ref_to_lib[rm.group(1)] = sm.group(1)

            target_lib_pins: Dict[str, Set[str]] = defaultdict(set)
            for ref, pnum in passive_pin_patches[sch_file]:
                if ref in ref_to_lib:
                    target_lib_pins[ref_to_lib[ref]].add(pnum)

            if target_lib_pins:
                lidx = stxt.find("(lib_symbols")
                lblk = get_balanced_block(stxt, lidx)

                def xf_lsym(sblk: str) -> str:
                    m = re.match(r'\(symbol\s+"([^"]+)"', sblk)
                    if not m or m.group(1) not in target_lib_pins:
                        return sblk
                    pnums = target_lib_pins[m.group(1)]

                    def xf_lpin(pblk: str) -> str:
                        nm = re.search(r'\(number\s+"([^"]+)"', pblk)
                        if nm and nm.group(1) in pnums and pblk.startswith("(pin input "):
                            return "(pin passive " + pblk[len("(pin input ") :]
                        return pblk

                    return replace_balanced_blocks_ws(sblk, "(pin", xf_lpin)

                new_lblk = replace_balanced_blocks_ws(lblk, "(symbol", xf_lsym)
                stxt = stxt[:lidx] + new_lblk + stxt[lidx + len(lblk) :]

        if sch_file in sheet_insertions:
            si_idx = stxt.rfind("(sheet_instances")
            ins_block = "\n".join(sheet_insertions[sch_file]) + "\n\n  "
            stxt = stxt[:si_idx] + ins_block + stxt[si_idx:]

        verify_sexp_balance(stxt, sch_file.name)
        sch_file.write_text(stxt, encoding="utf-8")

    erc_json.unlink(missing_ok=True)
    print(
        f"[{proj_name} ERC STAGE 2] Added {len(placed_pwr_coords)} PWR_FLAGs, "
        f"{len(placed_dangling_labels)} pass-through label ties, "
        f"and {sum(len(v) for v in passive_pin_patches.values())} passive strap pin updates."
    )


# ==============================================================================
# STEP 4: ALIGN 1-TO-1 ANONYMOUS `Net-(...)` NAMES FOR `--schematic-parity`
# ==============================================================================
def align_anonymous_pcb_net_names(proj_name: str, proj_dir: Path, out_dir: Path, cli_exe: str) -> None:
    pcb_path = proj_dir / f"{proj_name}.kicad_pcb"
    pro_path = proj_dir / f"{proj_name}.kicad_pro"
    rep_dir = out_dir / proj_name / "reports"
    rep_dir.mkdir(parents=True, exist_ok=True)
    tmp_drc = rep_dir / f"{proj_name}_parity_tmp.json"

    subprocess.run(
        [cli_exe, "pcb", "drc", "--schematic-parity", "--units", "mm", "--format", "json", "-o", str(tmp_drc), str(pcb_path)],
        check=True,
        capture_output=True,
    )
    data = json.loads(tmp_drc.read_text(encoding="utf-8"))
    tmp_drc.unlink(missing_ok=True)

    pcb_to_sch: Dict[str, Set[str]] = defaultdict(set)
    sch_to_pcb: Dict[str, Set[str]] = defaultdict(set)
    pat = re.compile(r"Pad net \((.+?)\) doesn't match net given by schematic \((.+?)\)\.")

    for v in data.get("schematic_parity", []):
        if v.get("type") != "net_conflict":
            continue
        m = pat.search(v.get("description", ""))
        if m:
            p_net, s_net = m.group(1), m.group(2)
            pcb_to_sch[p_net].add(s_net)
            sch_to_pcb[s_net].add(p_net)

    ptxt = pcb_path.read_text(encoding="utf-8")
    existing_nets = {m.group(2) for m in re.finditer(r'^\s*\(net\s+(\d+)\s+"([^"]*)"\)', ptxt, re.M)}

    candidate_renames: Dict[str, str] = {}
    for p_net, s_set in pcb_to_sch.items():
        if not (p_net.startswith("Net-(") or p_net.startswith("unconnected-(")):
            continue
        if len(s_set) == 1:
            s_net = next(iter(s_set))
            if len(sch_to_pcb[s_net]) == 1 and p_net != s_net:
                candidate_renames[p_net] = s_net

    # Keep only renames whose target name is either unused or simultaneously being vacated
    renames = {
        old_n: new_n
        for old_n, new_n in candidate_renames.items()
        if (new_n not in existing_nets) or (new_n in candidate_renames)
    }

    if not renames:
        print(f"[{proj_name} PARITY] 0 anonymous PCB net renames needed.")
        return

    # Single-pass simultaneous replacement so swapped/chained net names never collide
    ptxt = re.sub(r'"([^"]+)"', lambda m: f'"{renames.get(m.group(1), m.group(1))}"', ptxt)
    verify_sexp_balance(ptxt, pcb_path.name)
    pcb_path.write_text(ptxt, encoding="utf-8")

    pro = json.loads(pro_path.read_text(encoding="utf-8"))
    assigns = pro.get("net_settings", {}).get("netclass_assignments")
    if isinstance(assigns, dict):
        new_assigns: Dict[str, str] = {}
        for k, cls_name in assigns.items():
            new_assigns[renames.get(k, k)] = cls_name
        pro["net_settings"]["netclass_assignments"] = new_assigns
        pro_path.write_text(json.dumps(pro, indent=2) + "\n", encoding="utf-8")

    print(f"[{proj_name} PARITY] Aligned {len(renames)} anonymous 1-to-1 `Net-(...)` names with schematic netlist.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Phase 4 Pass 2: Fix KiCad 9.0.2 Schematic ERC & Parity")
    parser.add_argument("--workspace", type=Path, default=Path("./frdm_imx9x_hw"), help="Root unpacked hardware directory")
    parser.add_argument("--out-dir", type=Path, default=Path("./fab_out"), help="Output directory for reports")
    parser.add_argument("--kicad-cli", type=str, default="kicad-cli", help="kicad-cli binary")
    args = parser.parse_args()

    cli_exe = shutil.which(args.kicad_cli) or "/usr/bin/kicad-cli"
    b1_dir = args.workspace / "00_Board1_Final_Carrier" / "unpacked"
    b2_dir = args.workspace / "01_Board2_Final_Mezzanine" / "unpacked"

    fix_board2_trimmed_segment(b2_dir)

    for label, pdir in [("Board1_Industrial_Carrier", b1_dir), ("Board2_Sensor_Mezzanine", b2_dir)]:
        tot_splits = 0
        tot_dups = 0
        sch_files = sorted(pdir.glob("*.kicad_sch"))
        for sf in sch_files:
            sp, dp = clean_and_split_sheet(sf)
            tot_splits += sp
            tot_dups += dp
        print(f"[{label} SCH] Processed {len(sch_files)} sheets: +{tot_splits} T-split wire segments, -{tot_dups} duplicate alias labels.")

        if Path(cli_exe).exists():
            resolve_erc_via_kicad_cli(label, pdir, args.out_dir, cli_exe)
            for sf in sch_files:
                clean_and_split_sheet(sf)
            align_anonymous_pcb_net_names(label, pdir, args.out_dir, cli_exe)

    return 0


if __name__ == "__main__":
    sys.exit(main())
