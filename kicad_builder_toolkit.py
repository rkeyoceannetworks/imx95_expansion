#!/usr/bin/env python3
"""
kicad_builder_toolkit.py — Generative KiCad 7/8 S-Expression, Tile-Placer, Isolation Auditor & Checkplot CLI
Project: NXP FRDM-IMX93 / FRDM-IMX95 / FRDM-IMX95-PRO Dual-Board Modular Expansion

Subcommands:
  1. Render a 240-DPI multi-layer PCB checkplot PNG directly from ANY .kicad_pcb (or state .json):
     python3 kicad_builder_toolkit.py checkplot \
       --input ./frdm_imx9x_hw/00_Board1_Final_Carrier/unpacked/Board1_Industrial_Carrier.kicad_pcb \
       --output ./Board1_Checkplot.png --optimize-png

  2. Geometrically audit copper-to-copper galvanic isolation creepage across domains on a .kicad_pcb:
     python3 kicad_builder_toolkit.py audit-isolation \
       --pcb ./frdm_imx9x_hw/00_Board1_Final_Carrier/unpacked/Board1_Industrial_Carrier.kicad_pcb \
       --preset board1

     python3 kicad_builder_toolkit.py audit-isolation \
       --pcb ./frdm_imx9x_hw/01_Board2_Final_Mezzanine/unpacked/Board2_Sensor_Mezzanine.kicad_pcb \
       --preset board2

  3. Synchronize hierarchical schematic instances & PCB footprint paths in an unpacked project folder:
     python3 kicad_builder_toolkit.py sync-hierarchy \
       --project-dir ./frdm_imx9x_hw/00_Board1_Final_Carrier/unpacked

  4. Rigidly transform (0 / 90 / 180 / 270 deg) a standalone sub-block .kicad_pcb tile to carrier (tx, ty):
     python3 kicad_builder_toolkit.py place-tile \
       --tile-pcb ./BLK11_Power_Control_Driver.kicad_pcb \
       --tx 48.0 --ty 17.5 --rot 270 --sheet-uuid b2000011-0000-4000-8000-000000000011 \
       --output ./blk11_transformed.json

  5. Package an unpacked KiCad project directory into a clean production .zip after S-exp verification:
     python3 kicad_builder_toolkit.py pack-zip \
       --project-dir ./frdm_imx9x_hw/00_Board1_Final_Carrier/unpacked \
       --output ./Board1_Industrial_Carrier_122x126mm_KiCad.zip
"""

import argparse
import io
import json
import math
import os
import re
import sys
import zipfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple


# ==============================================================================
# 1. BALANCED S-EXPRESSION ENGINE
# ==============================================================================
def verify_sexp_balance(txt: str, label: str = "<sexp>") -> None:
    """Raise ValueError if parentheses or quoted strings are unbalanced."""
    depth = 0
    in_str = False
    escape = False
    line_num = 1
    for ch in txt:
        if ch == "\n":
            line_num += 1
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
                    raise ValueError(f"[S-EXP] Negative paren depth in {label} at line {line_num}")
    if in_str:
        raise ValueError(f"[S-EXP] Unclosed string literal in {label}")
    if depth != 0:
        raise ValueError(f"[S-EXP] Unbalanced parentheses (net={depth}) in {label}")


def get_balanced_block(txt: str, start_idx: int) -> str:
    """Extract a complete balanced (...) block starting at start_idx."""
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
    raise ValueError(f"Unbalanced S-expression block starting at index {start_idx}")


def replace_balanced_blocks(txt: str, prefix: str, transform_fn: Callable[[str], str]) -> str:
    """Safely transform every balanced S-expression starting with `prefix` (e.g. '(instances')."""
    res: List[str] = []
    pos = 0
    n = len(txt)
    while True:
        idx = txt.find(prefix, pos)
        if idx == -1:
            res.append(txt[pos:])
            break
        nxt = txt[idx + len(prefix)] if idx + len(prefix) < n else " "
        if nxt not in (" ", "\t", "\r", "\n", ")"):
            res.append(txt[pos : idx + len(prefix)])
            pos = idx + len(prefix)
            continue
        res.append(txt[pos:idx])
        blk = get_balanced_block(txt, idx)
        res.append(transform_fn(blk))
        pos = idx + len(blk)
    return "".join(res)


# ==============================================================================
# 2. DIRECT `.kicad_pcb` GEOMETRY PARSER
# ==============================================================================
def parse_kicad_pcb(pcb_txt: str) -> Dict[str, Any]:
    """
    Parse board outline, net table, footprints (with world pad centers & radii),
    copper segments, vias, copper zones, keepout zones, and Dwgs.User tile rects
    directly from a KiCad 7/8 `.kicad_pcb` file.
    """
    verify_sexp_balance(pcb_txt, "parse_kicad_pcb")

    # 1. Nets: (net 4 "5V_MAIN")
    nets: Dict[int, str] = {}
    for m in re.finditer(r'^\s*\(net\s+(\d+)\s+"([^"]*)"\)', pcb_txt, re.M):
        nets[int(m.group(1))] = m.group(2)

    # 2. Board outline (Edge.Cuts) & Tile boxes (Dwgs.User)
    edge_xs: List[float] = []
    edge_ys: List[float] = []
    tile_rects: List[Tuple[float, float, float, float]] = []

    for m in re.finditer(r'\(gr_(rect|line)\b', pcb_txt):
        blk = get_balanced_block(pcb_txt, m.start())
        lyr_m = re.search(r'\(layer\s+"([^"]+)"\)', blk)
        if not lyr_m:
            continue
        lyr = lyr_m.group(1)
        sm = re.search(r'\(start\s+([\d\.\-]+)\s+([\d\.\-]+)\)', blk)
        em = re.search(r'\(end\s+([\d\.\-]+)\s+([\d\.\-]+)\)', blk)
        if not (sm and em):
            continue
        x1, y1 = float(sm.group(1)), float(sm.group(2))
        x2, y2 = float(em.group(1)), float(em.group(2))
        if lyr == "Edge.Cuts":
            edge_xs.extend([x1, x2])
            edge_ys.extend([y1, y2])
        elif lyr == "Dwgs.User" and m.group(1) == "rect":
            tile_rects.append((min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1)))

    if edge_xs and edge_ys:
        bx0, by0 = min(edge_xs), min(edge_ys)
        bw, bh = max(edge_xs) - bx0, max(edge_ys) - by0
    else:
        bx0, by0, bw, bh = 0.0, 0.0, 122.0, 126.0

    # 3. Footprints & Pads
    footprints: List[Dict[str, Any]] = []
    for m in re.finditer(r'^\s+\(footprint\s+"([^"]+)"', pcb_txt, re.M):
        fblk = get_balanced_block(pcb_txt, m.start())
        lib_fp = m.group(1)
        # Footprint header sits before first (fp_ or (pad
        hdr_end = len(fblk)
        for sub_tok in ("(fp_text", "(fp_rect", "(fp_line", "(pad ", "(property"):
            p = fblk.find(sub_tok)
            if p != -1 and p < hdr_end:
                hdr_end = p
        hdr = fblk[:hdr_end]
        atm = re.search(r'\(at\s+([\d\.\-]+)\s+([\d\.\-]+)(?:\s+([\d\.\-]+))?\)', hdr)
        fx = float(atm.group(1)) if atm else 0.0
        fy = float(atm.group(2)) if atm else 0.0
        frot = float(atm.group(3)) if (atm and atm.group(3)) else 0.0

        pm = re.search(r'\(path\s+"([^"]+)"\)', hdr)
        fpath = pm.group(1) if pm else ""
        rm = re.search(r'\(fp_text\s+reference\s+"([^"]+)"', fblk)
        if not rm:
            rm = re.search(r'\(property\s+"Reference"\s+"([^"]+)"', fblk)
        ref = rm.group(1) if rm else "REF?"
        vm = re.search(r'\(fp_text\s+value\s+"([^"]*)"', fblk)
        if not vm:
            vm = re.search(r'\(property\s+"Value"\s+"([^"]*)"', fblk)
        val = vm.group(1) if vm else ""

        # Note: KiCad footprint rotation angle `frot` is CCW in screen coordinates (X right, Y down):
        # world_x = fx + lx * cos(theta) + ly * sin(theta)
        # world_y = fy - lx * sin(theta) + ly * cos(theta)
        # Wait: let's support standard pad extraction accurately!
        rad = math.radians(frot)
        ct, st = math.cos(rad), math.sin(rad)

        pads: List[Dict[str, Any]] = []
        for pm_iter in re.finditer(r'\(pad\s+"([^"]*)"\s+(\w+)\s+(\w+)', fblk):
            pblk = get_balanced_block(fblk, pm_iter.start())
            pnum, ptype, pshape = pm_iter.group(1), pm_iter.group(2), pm_iter.group(3)
            pat = re.search(r'\(at\s+([\d\.\-]+)\s+([\d\.\-]+)(?:\s+([\d\.\-]+))?\)', pblk)
            psize = re.search(r'\(size\s+([\d\.\-]+)\s+([\d\.\-]+)\)', pblk)
            pnet = re.search(r'\(net\s+(\d+)\s+"([^"]*)"\)', pblk)
            lx = float(pat.group(1)) if pat else 0.0
            ly = float(pat.group(2)) if pat else 0.0
            prot = float(pat.group(3)) if (pat and pat.group(3)) else frot
            pw = float(psize.group(1)) if psize else 0.5
            ph = float(psize.group(2)) if psize else 0.5
            net_name = pnet.group(2) if pnet else ""
            # KiCad CCW screen rotation on local (lx, ly):
            wx = fx + lx * ct + ly * st
            wy = fy - lx * st + ly * ct
            pads.append({
                "num": pnum,
                "ptype": ptype,
                "shape": pshape,
                "lx": lx,
                "ly": ly,
                "wx": wx,
                "wy": wy,
                "pw": pw,
                "ph": ph,
                "prot": prot,
                "net": net_name,
            })

        footprints.append({
            "ref": ref,
            "val": val,
            "lib_fp": lib_fp,
            "fx": fx,
            "fy": fy,
            "frot": frot,
            "path": fpath,
            "pads": pads,
        })

    # 4. Segments
    segments: List[Tuple[float, float, float, float, float, str, str]] = []
    seg_re = re.compile(
        r'\(segment\s+\(start\s+([\d\.\-]+)\s+([\d\.\-]+)\)\s+'
        r'\(end\s+([\d\.\-]+)\s+([\d\.\-]+)\)\s+'
        r'\(width\s+([\d\.\-]+)\)\s+\(layer\s+"([^"]+)"\)\s+\(net\s+(\d+)\)'
    )
    for m in seg_re.finditer(pcb_txt):
        segments.append((
            float(m.group(1)), float(m.group(2)),
            float(m.group(3)), float(m.group(4)),
            float(m.group(5)), m.group(6),
            nets.get(int(m.group(7)), ""),
        ))

    # 5. Vias
    vias: List[Tuple[float, float, float, float, str]] = []
    via_re = re.compile(
        r'\(via\s+\(at\s+([\d\.\-]+)\s+([\d\.\-]+)\)\s+'
        r'\(size\s+([\d\.\-]+)\)\s+\(drill\s+([\d\.\-]+)\)[^\)]*\)\s+\(net\s+(\d+)\)'
    )
    for m in via_re.finditer(pcb_txt):
        vias.append((
            float(m.group(1)), float(m.group(2)),
            float(m.group(3)), float(m.group(4)),
            nets.get(int(m.group(5)), ""),
        ))

    # 6. Zones (copper pours vs keepouts)
    copper_zones: List[Dict[str, Any]] = []
    keepout_zones: List[Dict[str, Any]] = []
    for m in re.finditer(r'^\s+\(zone\b', pcb_txt, re.M):
        zblk = get_balanced_block(pcb_txt, m.start())
        znm = re.search(r'\(net_name\s+"([^"]*)"\)', zblk)
        zname_m = re.search(r'\(name\s+"([^"]*)"\)', zblk)
        zlyrs_m = re.search(r'\(layers?\s+([^\)]+)\)', zblk)
        pidx = zblk.find("(polygon")
        pts: List[Tuple[float, float]] = []
        if pidx != -1:
            pblk = get_balanced_block(zblk, pidx)
            pts = [(float(x), float(y)) for x, y in re.findall(r'\(xy\s+([\d\.\-]+)\s+([\d\.\-]+)\)', pblk)]
        zinfo = {
            "net": znm.group(1) if znm else "",
            "name": zname_m.group(1) if zname_m else "",
            "layers": re.findall(r'"([^"]+)"', zlyrs_m.group(1)) if zlyrs_m else [],
            "pts": pts,
        }
        if "(keepout" in zblk:
            keepout_zones.append(zinfo)
        else:
            copper_zones.append(zinfo)

    return {
        "origin": (bx0, by0),
        "board_size": (bw, bh),
        "nets": nets,
        "tile_rects": tile_rects,
        "footprints": footprints,
        "segments": segments,
        "vias": vias,
        "copper_zones": copper_zones,
        "keepout_zones": keepout_zones,
    }


# ==============================================================================
# 3. RIGID-BODY SUB-BLOCK TILE TRANSFORMER (0 / 90 / 180 / 270 DEG)
# ==============================================================================
def transform_point_ccw_screen(
    lx: float, ly: float, orig_w: float, orig_h: float, tx: float, ty: float, rot_deg: int
) -> Tuple[float, float]:
    """
    Transform local tile coordinate (lx, ly) in [0, orig_w] x [0, orig_h]
    onto carrier origin (tx, ty) under KiCad CCW screen rotation `rot_deg`.
    """
    r = rot_deg % 360
    if r == 0:
        return (round(tx + lx, 4), round(ty + ly, 4))
    if r == 90:
        return (round(tx + ly, 4), round(ty + (orig_w - lx), 4))
    if r == 180:
        return (round(tx + (orig_w - lx), 4), round(ty + (orig_h - ly), 4))
    if r == 270:
        return (round(tx + (orig_h - ly), 4), round(ty + lx, 4))
    raise ValueError(f"Unsupported orthogonal tile rotation: {rot_deg} (must be 0, 90, 180, or 270)")


def place_tile_command(tile_pcb_path: Path, tx: float, ty: float, rot: int, sheet_uuid: str, out_json: Path) -> None:
    parsed = parse_kicad_pcb(tile_pcb_path.read_text(encoding="utf-8"))
    ox, oy = parsed["origin"]
    ow, oh = parsed["board_size"]
    placed_w, placed_h = (ow, oh) if (rot % 180 == 0) else (oh, ow)

    xf_fps = []
    for fp in parsed["footprints"]:
        nx, ny = transform_point_ccw_screen(fp["fx"] - ox, fp["fy"] - oy, ow, oh, tx, ty, rot)
        nrot = (fp["frot"] + rot) % 360.0
        raw_uuid = fp["path"].strip("/").split("/")[-1]
        hpath = f"/{sheet_uuid.strip('/')}/{raw_uuid}" if sheet_uuid else f"/{raw_uuid}"
        xf_fps.append({
            "ref": fp["ref"],
            "val": fp["val"],
            "lib_fp": fp["lib_fp"],
            "fx": nx,
            "fy": ny,
            "frot": nrot,
            "path": hpath,
        })

    xf_segs = []
    for x1, y1, x2, y2, w, lyr, net in parsed["segments"]:
        nx1, ny1 = transform_point_ccw_screen(x1 - ox, y1 - oy, ow, oh, tx, ty, rot)
        nx2, ny2 = transform_point_ccw_screen(x2 - ox, y2 - oy, ow, oh, tx, ty, rot)
        xf_segs.append([nx1, ny1, nx2, ny2, w, lyr, net])

    xf_vias = []
    for vx, vy, vd, vdr, net in parsed["vias"]:
        nvx, nvy = transform_point_ccw_screen(vx - ox, vy - oy, ow, oh, tx, ty, rot)
        xf_vias.append([nvx, nvy, vd, vdr, net])

    payload = {
        "source_tile": tile_pcb_path.name,
        "orig_origin": [ox, oy],
        "orig_size": [ow, oh],
        "placed_box": [tx, ty, placed_w, placed_h, rot],
        "footprints": xf_fps,
        "segments": xf_segs,
        "vias": xf_vias,
    }
    out_json.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(
        f"[PLACE-TILE] Transformed {tile_pcb_path.name} ({ow}x{oh} mm @ ({ox},{oy})) -> "
        f"({tx},{ty}) rot={rot} deg ({placed_w}x{placed_h} mm): "
        f"{len(xf_fps)} footprints, {len(xf_segs)} segments, {len(xf_vias)} vias -> {out_json}"
    )


# ==============================================================================
# 4. GALVANIC ISOLATION CREEPAGE / CLEARANCE GEOMETRIC AUDITOR
# ==============================================================================
def _pt_seg_dist(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    dx, dy = x2 - x1, y2 - y1
    l2 = dx * dx + dy * dy
    if l2 <= 1e-12:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / l2))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def _seg_seg_dist(
    ax1: float, ay1: float, ax2: float, ay2: float,
    bx1: float, by1: float, bx2: float, by2: float,
) -> float:
    # Check segment intersection first
    def ccw(x1, y1, x2, y2, x3, y3):
        return (y3 - y1) * (x2 - x1) > (y2 - y1) * (x3 - x1)
    if (ccw(ax1, ay1, bx1, by1, bx2, by2) != ccw(ax2, ay2, bx1, by1, bx2, by2)) and (
        ccw(ax1, ay1, ax2, ay2, bx1, by1) != ccw(ax1, ay1, ax2, ay2, bx2, by2)
    ):
        return 0.0
    return min(
        _pt_seg_dist(ax1, ay1, bx1, by1, bx2, by2),
        _pt_seg_dist(ax2, ay2, bx1, by1, bx2, by2),
        _pt_seg_dist(bx1, by1, ax1, ay1, ax2, ay2),
        _pt_seg_dist(bx2, by2, ax1, ay1, ax2, ay2),
    )


BOARD1_RULES: List[Tuple[str, str, float, str]] = [
    ("DOM_HOST", "DOM_CAN",   7.45, "5 kVrms CAN-FD Barrier (UCC12050 + ISO1042 SOIC-W, 7.50 mm pkg)"),
    ("DOM_HOST", "DOM_RS232", 7.45, "5 kVrms RS-232 Barrier (UCC12050 + ISO7721 SOIC-W, 7.50 mm pkg)"),
    ("DOM_HOST", "DOM_FAN1",  7.50, "5 kVrms Fan 1 Barrier (2x VO618A-4 SMDIP-4)"),
    ("DOM_HOST", "DOM_FAN2",  7.50, "5 kVrms Fan 2 Barrier (2x VO618A-4 SMDIP-4)"),
    ("DOM_HOST", "DOM_FAN3",  7.50, "5 kVrms Fan 3 Barrier (2x VO618A-4 SMDIP-4)"),
    ("DOM_HOST", "DOM_FAN4",  7.50, "5 kVrms Fan 4 Barrier (2x VO618A-4 SMDIP-4)"),
    ("DOM_HOST", "DOM_RS485", 7.45, "2.5 kVrms RS-485 Barrier (ADM2587E SOIC-20W, 7.50 mm pkg)"),
    ("DOM_HOST", "DOM_PLC",   3.95, "2.5 kVrms PLC Barrier (ISO1212 SSOP-16 4.00 mm pkg + ISO808 5.40 mm)"),
    ("DOM_FAN1", "DOM_FAN2",  2.95, "Inter-Fan Ch1 <-> Ch2 Galvanic Gap"),
    ("DOM_FAN2", "DOM_FAN3",  2.95, "Inter-Fan Ch2 <-> Ch3 Galvanic Gap"),
    ("DOM_FAN3", "DOM_FAN4",  2.95, "Inter-Fan Ch3 <-> Ch4 Galvanic Gap"),
]

BOARD2_RULES: List[Tuple[str, str, float, str]] = [
    ("DOM_HOST", "DOM_SENS",  7.45, "5 kVrms Unified Sensor Island Barrier (T50 + U053 + ISO1640 + ISO7761 + ISO7710 + ISO7742F, 7.50 mm SOIC-W)"),
]

GND_SEED_TO_DOMAIN: Dict[str, str] = {
    "GND_SOC":  "DOM_HOST",
    "GND_SENS": "DOM_SENS",
    "GND_CAN":  "DOM_CAN",
    "GND_485":  "DOM_RS485",
    "GND_232":  "DOM_RS232",
    "GND_PLC":  "DOM_PLC",
    "GND_FAN1": "DOM_FAN1",
    "GND_FAN2": "DOM_FAN2",
    "GND_FAN3": "DOM_FAN3",
    "GND_FAN4": "DOM_FAN4",
}

BARRIER_VALUE_TOKENS = (
    "VO618A", "750313769", "ISO1212", "ISO808", "ISO1042",
    "ISO77", "ISO1640", "UCC12050", "ADM2587",
)


def partition_domains_graph_bfs(parsed: Dict[str, Any]) -> Tuple[Dict[str, str], List[str], List[str]]:
    """
    Partition every active net in a parsed .kicad_pcb into galvanic domains via
    bipartite graph BFS seeded from ground rails (GND_SOC, GND_SENS, GND_CAN, etc.),
    halting at galvanic barrier components (isolators, optocouplers, isolation transformers).
    Raises RuntimeError if any non-barrier path shorts two distinct galvanic domains.
    """
    from collections import defaultdict, deque

    barrier_refs: Set[str] = set()
    for fp in parsed["footprints"]:
        pnets = {p["net"] for p in fp["pads"] if p["net"] and "unconnected-(" not in p["net"]}
        base_gnds = {n.split("/")[-1] for n in pnets} & set(GND_SEED_TO_DOMAIN.keys())
        val_up = fp["val"].upper()
        if len(base_gnds) >= 2 or any(tok in val_up for tok in BARRIER_VALUE_TOKENS):
            barrier_refs.add(fp["ref"])

    net_adj: Dict[str, Set[str]] = defaultdict(set)
    all_nets: Set[str] = set()
    for fp in parsed["footprints"]:
        pnets = [p["net"] for p in fp["pads"] if p["net"] and "unconnected-(" not in p["net"]]
        all_nets.update(pnets)
        if fp["ref"] in barrier_refs:
            continue
        for a in pnets:
            for b in pnets:
                if a != b:
                    net_adj[a].add(b)

    net_dom: Dict[str, str] = {}
    for gnet, dname in GND_SEED_TO_DOMAIN.items():
        seed_matches = [n for n in all_nets if n.split("/")[-1] == gnet]
        if not seed_matches:
            continue
        q = deque(seed_matches)
        while q:
            u = q.popleft()
            if u in net_dom:
                if net_dom[u] != dname:
                    raise RuntimeError(
                        f"[GALVANIC SHORT] Net '{u}' bridges {net_dom[u]} and {dname} via non-barrier components!"
                    )
                continue
            net_dom[u] = dname
            for v in net_adj[u]:
                if v not in net_dom:
                    q.append(v)

    unclassified = sorted(all_nets - set(net_dom.keys()))
    return net_dom, sorted(barrier_refs), unclassified


def audit_isolation_command(pcb_path: Path, preset: str) -> None:
    parsed = parse_kicad_pcb(pcb_path.read_text(encoding="utf-8"))
    net_dom, barrier_refs, unclassified = partition_domains_graph_bfs(parsed)

    dom_counts: Dict[str, int] = {}
    for d in net_dom.values():
        dom_counts[d] = dom_counts.get(d, 0) + 1

    print(f"=== GALVANIC ISOLATION COPPER-TO-COPPER AUDIT: {pcb_path.name} ({preset.upper()}) ===")
    print(f"  [GRAPH-BFS] Barrier ICs/Xfmrs ({len(barrier_refs)}): {', '.join(barrier_refs)}")
    print(f"  [GRAPH-BFS] Partitioned {len(net_dom)} active nets ({dom_counts}); unclassified={len(unclassified)}")
    if unclassified:
        print(f"  [WARN] Unclassified floating nets: {unclassified}")

    dom_prims: Dict[str, List[Tuple[float, float, float, float, float, str]]] = {}

    def add_prim(dom: Optional[str], x1: float, y1: float, x2: float, y2: float, r: float, tag: str):
        if dom:
            dom_prims.setdefault(dom, []).append((x1, y1, x2, y2, r, tag))

    for fp in parsed["footprints"]:
        for pd in fp["pads"]:
            dom = net_dom.get(pd["net"])
            if not dom:
                continue
            tag = f"{fp['ref']}.{pd['num']}({pd['net']})"
            if pd["shape"] == "circle":
                add_prim(dom, pd["wx"], pd["wy"], pd["wx"], pd["wy"], pd["pw"] * 0.5, tag)
            else:
                prad = math.radians(pd["prot"])
                cp, sp = math.cos(prad), math.sin(prad)
                hw, hh = pd["pw"] * 0.5, pd["ph"] * 0.5
                corners_local = [(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)]
                corners = [
                    (pd["wx"] + lx * cp + ly * sp, pd["wy"] - lx * sp + ly * cp)
                    for lx, ly in corners_local
                ]
                for i in range(4):
                    cx1, cy1 = corners[i]
                    cx2, cy2 = corners[(i + 1) % 4]
                    add_prim(dom, cx1, cy1, cx2, cy2, 0.0, tag)

    for x1, y1, x2, y2, w, lyr, net in parsed["segments"]:
        add_prim(net_dom.get(net), x1, y1, x2, y2, w * 0.5, f"SEG[{lyr}:{net}]")

    for vx, vy, vd, vdr, net in parsed["vias"]:
        add_prim(net_dom.get(net), vx, vy, vx, vy, vd * 0.5, f"VIA[{net}]")

    for cz in parsed["copper_zones"]:
        dom = net_dom.get(cz["net"])
        pts = cz["pts"]
        for i in range(len(pts)):
            x1, y1 = pts[i]
            x2, y2 = pts[(i + 1) % len(pts)]
            add_prim(dom, x1, y1, x2, y2, 0.0, f"ZONE[{cz['name']}:{cz['net']}]")

    rules = BOARD1_RULES if preset == "board1" else BOARD2_RULES
    all_ok = True
    for d1, d2, min_req, desc in rules:
        p1 = dom_prims.get(d1, [])
        p2 = dom_prims.get(d2, [])
        best_gap = float("inf")
        best_pair = ("", "")
        for ax1, ay1, ax2, ay2, ar, atag in p1:
            for bx1, by1, bx2, by2, br, btag in p2:
                center_d = _seg_seg_dist(ax1, ay1, ax2, ay2, bx1, by1, bx2, by2)
                edge_gap = center_d - (ar + br)
                if edge_gap < best_gap:
                    best_gap = edge_gap
                    best_pair = (atag, btag)
        status = "PASS" if (best_gap + 1e-4) >= min_req else "WARN"
        if (best_gap + 1e-4) < min_req:
            all_ok = False
        print(
            f"  [{status}] {d1:9s} <-> {d2:9s} : min_gap = {best_gap:5.2f} mm "
            f"(target >= {min_req:4.2f} mm) | closest: {best_pair[0]} <-> {best_pair[1]} | {desc}"
        )
    if not all_ok or unclassified:
        sys.exit(2)


# ==============================================================================
# 5. HIERARCHICAL SCHEMATIC <-> PCB INSTANCE & PATH SYNCHRONIZER
# ==============================================================================
def sync_hierarchy_command(project_dir: Path) -> None:
    pro_files = list(project_dir.glob("*.kicad_pro"))
    if len(pro_files) != 1:
        raise ValueError(f"Expected exactly 1 .kicad_pro in {project_dir}, found {pro_files}")
    proj_name = pro_files[0].stem
    root_sch_path = project_dir / f"{proj_name}.kicad_sch"
    pcb_path = project_dir / f"{proj_name}.kicad_pcb"

    root_txt = root_sch_path.read_text(encoding="utf-8")
    verify_sexp_balance(root_txt, root_sch_path.name)
    root_uuid = re.search(r'\(uuid\s+"([^"]+)"\)', root_txt).group(1)

    # Map every symbol Reference -> desired PCB path
    desired_pcb_paths: Dict[str, str] = {}
    for m in re.finditer(r'\(symbol\s+\(lib_id\s+"([^"]+)"\)\s+\(at\s+[^\)]+\)', root_txt):
        if m.group(1).startswith("power:"):
            continue
        sblk = get_balanced_block(root_txt, m.start())
        um = re.search(r'\(uuid\s+"([^"]+)"\)', sblk).group(1)
        rm = re.search(r'\(property\s+"Reference"\s+"([^"]+)"', sblk).group(1)
        if not rm.startswith("#"):
            desired_pcb_paths[rm] = f"/{um}"

    sheet_count = 1
    for sm in re.finditer(r'\(sheet\s+\(at\s+[^\)]+\)', root_txt):
        sh_blk = get_balanced_block(root_txt, sm.start())
        sh_uuid = re.search(r'\(uuid\s+"([^"]+)"\)', sh_blk).group(1)
        sh_file = re.search(r'\(property\s+"Sheetfile"\s+"([^"]+)"', sh_blk).group(1)
        pm = re.search(r'\(page\s+"([^"]+)"\)', sh_blk)
        sh_page = pm.group(1) if pm else str(sheet_count + 1)
        child_path = project_dir / sh_file
        child_txt = child_path.read_text(encoding="utf-8")
        verify_sexp_balance(child_txt, sh_file)

        def xf_inst(blk: str, _su=sh_uuid) -> str:
            if f'"{proj_name}"' in blk:
                return blk
            rm = re.search(r'\(reference\s+"([^"]+)"\)\s+\(unit\s+(\d+)\)', blk)
            if not rm:
                return blk
            r_str, u_str = rm.group(1), rm.group(2)
            ins = f'\n      (project "{proj_name}"\n        (path "/{root_uuid}/{_su}" (reference "{r_str}") (unit {u_str}))\n      )\n    )'
            return blk[:-1].rstrip() + ins

        def xf_sh_inst(blk: str, _su=sh_uuid, _pg=sh_page) -> str:
            hpath = f"/{root_uuid}/{_su}"
            if hpath in blk:
                return blk
            opm = re.search(r'\(path\s+"/"\s+\(page\s+"([^"]+)"\)\)', blk)
            opg = opm.group(1) if opm else _pg
            return f'(sheet_instances\n    (path "{hpath}" (page "{_pg}"))\n    (path "/" (page "{opg}"))\n  )'

        updated_child = replace_balanced_blocks(child_txt, "(instances", xf_inst)
        updated_child = replace_balanced_blocks(updated_child, "(sheet_instances", xf_sh_inst)
        verify_sexp_balance(updated_child, sh_file)
        if updated_child != child_txt:
            child_path.write_text(updated_child, encoding="utf-8")

        for m in re.finditer(r'\(symbol\s+\(lib_id\s+"([^"]+)"\)\s+\(at\s+[^\)]+\)', updated_child):
            if m.group(1).startswith("power:"):
                continue
            sblk = get_balanced_block(updated_child, m.start())
            um = re.search(r'\(uuid\s+"([^"]+)"\)', sblk).group(1)
            rm = re.search(r'\(property\s+"Reference"\s+"([^"]+)"', sblk).group(1)
            if not rm.startswith("#"):
                desired_pcb_paths[rm] = f"/{sh_uuid}/{um}"
        sheet_count += 1

    # Synchronize .kicad_pcb footprint paths
    pcb_txt = pcb_path.read_text(encoding="utf-8")
    updated_fps = 0

    def xf_fp(fblk: str) -> str:
        nonlocal updated_fps
        rm = re.search(r'\(fp_text\s+reference\s+"([^"]+)"', fblk)
        if not rm:
            rm = re.search(r'\(property\s+"Reference"\s+"([^"]+)"', fblk)
        if not rm:
            return fblk
        ref = rm.group(1)
        target = desired_pcb_paths.get(ref)
        if not target:
            return fblk
        cur_m = re.search(r'\(path\s+"([^"]+)"\)', fblk)
        if cur_m and cur_m.group(1) != target:
            updated_fps += 1
            return fblk.replace(f'(path "{cur_m.group(1)}")', f'(path "{target}")', 1)
        return fblk

    new_pcb_txt = replace_balanced_blocks(pcb_txt, "(footprint", xf_fp)
    verify_sexp_balance(new_pcb_txt, pcb_path.name)
    if new_pcb_txt != pcb_txt:
        pcb_path.write_text(new_pcb_txt, encoding="utf-8")

    print(
        f"[SYNC-HIERARCHY] {proj_name}: verified {sheet_count} sheets, "
        f"{len(desired_pcb_paths)}/{len(desired_pcb_paths)} cross-probed footprints "
        f"({updated_fps} PCB paths updated)."
    )


# ==============================================================================
# 6. HIGH-DPI MULTI-LAYER PCB CHECKPLOT RENDERER (DIRECT `.kicad_pcb` OR `.json`)
# ==============================================================================
def render_checkplot_command(input_path: Path, output_png: Path, dpi: int = 240, optimize_png: bool = False) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Circle, Polygon, Rectangle

    if input_path.suffix == ".kicad_pcb":
        parsed = parse_kicad_pcb(input_path.read_text(encoding="utf-8"))
        ox, oy = parsed["origin"]
        bw, bh = parsed["board_size"]
        fig_w = max(8.0, min(14.0, bw / 10.0))
        fig_h = max(6.0, min(14.5, fig_w * (bh / max(1.0, bw))))
        fig, ax = plt.subplots(figsize=(fig_w, fig_h), dpi=dpi)
        fig.patch.set_facecolor("#0f172a")
        ax.set_facecolor("#0b1120")

        ax.add_patch(Rectangle((ox, oy), bw, bh, facecolor="#111827", edgecolor="#facc15", linewidth=2.0, zorder=1))

        for cz in parsed["copper_zones"]:
            if len(cz["pts"]) >= 3 and ("In1.Cu" in cz["layers"] or "F.Cu" in cz["layers"]):
                is_host = cz["net"] in ("GND_SOC", "VCC_3V3")
                fcol = "#1e3a8a" if is_host else "#065f46"
                ecol = "#3b82f6" if is_host else "#10b981"
                ax.add_patch(Polygon(cz["pts"], closed=True, facecolor=fcol, alpha=0.20, edgecolor=ecol, linewidth=0.8, zorder=2))

        for kz in parsed["keepout_zones"]:
            if len(kz["pts"]) >= 3:
                ax.add_patch(Polygon(kz["pts"], closed=True, facecolor="#7f1d1d", alpha=0.20, edgecolor="#f87171", linestyle="--", linewidth=0.8, zorder=3))

        for rx, ry, rw, rh in parsed["tile_rects"]:
            ax.add_patch(Rectangle((rx, ry), rw, rh, fill=False, edgecolor="#38bdf8", linestyle=":", linewidth=1.0, zorder=4))

        for x1, y1, x2, y2, w, lyr, _net in parsed["segments"]:
            col = "#ef4444" if lyr == "F.Cu" else ("#3b82f6" if lyr == "B.Cu" else "#a855f7")
            ax.plot([x1, x2], [y1, y2], color=col, linewidth=max(0.45, w * 1.35), alpha=0.86, solid_capstyle="round", zorder=6 if lyr == "F.Cu" else 5)

        for vx, vy, vd, _vdr, _net in parsed["vias"]:
            ax.add_patch(Circle((vx, vy), vd * 0.5, facecolor="#cbd5e1", edgecolor="#475569", linewidth=0.3, zorder=7))

        for fp in parsed["footprints"]:
            for pd in fp["pads"]:
                pcol = "#fbbf24" if pd["ptype"] != "smd" else "#f87171"
                ax.add_patch(Circle((pd["wx"], pd["wy"]), min(pd["pw"], pd["ph"]) * 0.42, facecolor=pcol, edgecolor="none", alpha=0.92, zorder=8))
            if fp["ref"].startswith(("U", "J", "H", "L", "F")):
                ax.text(
                    fp["fx"], fp["fy"], fp["ref"], color="#f8fafc", fontsize=5.8, fontweight="bold",
                    ha="center", va="center",
                    bbox=dict(boxstyle="round,pad=0.12", facecolor="#0f172a", alpha=0.72, edgecolor="none"),
                    zorder=9,
                )

        margin = max(2.0, min(bw, bh) * 0.03)
        ax.set_xlim(ox - margin, ox + bw + margin)
        ax.set_ylim(oy + bh + margin, oy - margin)
        title_str = (
            f"{input_path.stem} ({bw:.1f} x {bh:.1f} mm) — "
            f"{len(parsed['footprints'])} Footprints | {len(parsed['segments'])} Segs | {len(parsed['vias'])} Vias"
        )
    else:
        st = json.loads(input_path.read_text(encoding="utf-8"))
        bw, bh = st.get("board_size", [122.0, 126.0])
        fig, ax = plt.subplots(figsize=(12.2, 12.6), dpi=dpi)
        fig.patch.set_facecolor("#0f172a")
        ax.set_facecolor("#0b1120")
        ax.add_patch(Rectangle((0, 0), bw, bh, facecolor="#111827", edgecolor="#facc15", linewidth=2.0, zorder=1))
        for x1, y1, x2, y2, w, lyr, _net, _blk in st.get("all_segs", []):
            col = "#ef4444" if lyr == "F.Cu" else ("#3b82f6" if lyr == "B.Cu" else "#a855f7")
            ax.plot([x1, x2], [y1, y2], color=col, linewidth=max(0.45, w * 1.35), alpha=0.86, zorder=6 if lyr == "F.Cu" else 5)
        for vx, vy, vd, _vdr, _net, _blk in st.get("all_vias", []):
            ax.add_patch(Circle((vx, vy), vd * 0.5, facecolor="#cbd5e1", edgecolor="#475569", linewidth=0.3, zorder=7))
        ax.set_xlim(-3, bw + 3)
        ax.set_ylim(bh + 3, -3)
        title_str = f"{input_path.stem} ({bw:.1f} x {bh:.1f} mm)"

    ax.set_aspect("equal")
    ax.set_title(title_str, color="#f8fafc", fontsize=10.0, fontweight="bold", pad=9)
    ax.set_xlabel("X (mm) — F.Cu (Red) | B.Cu (Blue) | Inner Layers (Purple)", color="#cbd5e1", fontsize=8.5)
    ax.set_ylabel("Y (mm)", color="#cbd5e1", fontsize=8.5)
    ax.tick_params(colors="#94a3b8", labelsize=7.5)
    plt.tight_layout()

    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=dpi, facecolor=fig.get_facecolor())
    plt.close(fig)
    png_bytes = buf.getvalue()

    if optimize_png:
        try:
            from PIL import Image
            im = Image.open(io.BytesIO(png_bytes)).convert("RGB").quantize(colors=256, method=Image.Quantize.FASTOCTREE)
            obuf = io.BytesIO()
            im.save(obuf, format="PNG", optimize=True)
            png_bytes = obuf.getvalue()
        except ImportError:
            pass

    output_png.write_bytes(png_bytes)
    print(f"[CHECKPLOT] Saved {output_png} ({len(png_bytes):,d} B, dpi={dpi}, optimized={optimize_png})")


# ==============================================================================
# 7. PRODUCTION PROJECT ZIP PACKAGER
# ==============================================================================
def pack_zip_command(project_dir: Path, output_zip: Path) -> None:
    files = sorted(p for p in project_dir.iterdir() if p.is_file() and not p.name.startswith("."))
    if not any(p.suffix == ".kicad_pcb" for p in files) or not any(p.suffix == ".kicad_sch" for p in files):
        raise ValueError(f"{project_dir} does not contain both .kicad_pcb and .kicad_sch files")

    for p in files:
        if p.suffix in (".kicad_pcb", ".kicad_sch", ".kicad_dru"):
            verify_sexp_balance(p.read_text(encoding="utf-8"), p.name)

    with zipfile.ZipFile(output_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for p in files:
            zf.writestr(p.name, p.read_bytes())

    print(f"[PACK-ZIP] Packaged {len(files)} S-expression-verified files -> {output_zip} ({output_zip.stat().st_size:,d} B)")


# ==============================================================================
# 8. CLI ENTRYPOINT
# ==============================================================================
def main() -> int:
    parser = argparse.ArgumentParser(description="KiCad 7/8 Generative Builder, Tile Placer, Isolation Auditor & Checkplot CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_chk = sub.add_parser("checkplot", help="Render multi-layer PNG checkplot from .kicad_pcb or state .json")
    p_chk.add_argument("--input", type=Path, required=True, help="Path to .kicad_pcb or *_state.json")
    p_chk.add_argument("--output", type=Path, required=True, help="Output .png path")
    p_chk.add_argument("--dpi", type=int, default=240, help="Render DPI (default: 240)")
    p_chk.add_argument("--optimize-png", action="store_true", help="Quantize to lossless 256-color indexed PNG")

    p_iso = sub.add_parser("audit-isolation", help="Compute minimum copper-to-copper galvanic creepage across domains")
    p_iso.add_argument("--pcb", type=Path, required=True, help="Path to .kicad_pcb")
    p_iso.add_argument("--preset", choices=["board1", "board2"], required=True, help="Domain classification preset")

    p_sync = sub.add_parser("sync-hierarchy", help="Sync hierarchical schematic instances & PCB footprint UUID paths")
    p_sync.add_argument("--project-dir", type=Path, required=True, help="Path to unpacked KiCad project folder")

    p_tile = sub.add_parser("place-tile", help="Rigidly rotate/translate a standalone sub-block .kicad_pcb tile")
    p_tile.add_argument("--tile-pcb", type=Path, required=True, help="Standalone sub-block .kicad_pcb")
    p_tile.add_argument("--tx", type=float, required=True, help="Target X origin on carrier (mm)")
    p_tile.add_argument("--ty", type=float, required=True, help="Target Y origin on carrier (mm)")
    p_tile.add_argument("--rot", type=int, choices=[0, 90, 180, 270], default=0, help="KiCad CCW rotation angle")
    p_tile.add_argument("--sheet-uuid", type=str, default="", help="Optional child sheet UUID for hierarchical path")
    p_tile.add_argument("--output", type=Path, required=True, help="Output JSON path")

    p_pack = sub.add_parser("pack-zip", help="Verify S-expressions and package an unpacked KiCad folder into a .zip")
    p_pack.add_argument("--project-dir", type=Path, required=True, help="Unpacked KiCad project folder")
    p_pack.add_argument("--output", type=Path, required=True, help="Output .zip path")

    args = parser.parse_args()
    if args.cmd == "checkplot":
        render_checkplot_command(args.input, args.output, dpi=args.dpi, optimize_png=args.optimize_png)
    elif args.cmd == "audit-isolation":
        audit_isolation_command(args.pcb, args.preset)
    elif args.cmd == "sync-hierarchy":
        sync_hierarchy_command(args.project_dir)
    elif args.cmd == "place-tile":
        place_tile_command(args.tile_pcb, args.tx, args.ty, args.rot, args.sheet_uuid, args.output)
    elif args.cmd == "pack-zip":
        pack_zip_command(args.project_dir, args.output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
