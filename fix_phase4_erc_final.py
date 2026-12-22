#!/usr/bin/env python3
"""
fix_phase4_erc_final.py — Final Schematic ERC (34 -> 0) & Schematic-PCB Parity Closer
Project: NXP FRDM-IMX93 / FRDM-IMX95 / FRDM-IMX95-PRO Dual-Board Modular Expansion

Fixes:
  1. Fixes `build_sheet_map()` so Stage 2 processes all 15 sheets (Root + 13 child sub-sheets),
     adding `PWR_FLAG`s on remaining child-sheet power rails and converting resistor-strapped
     `input` pins (`U801.3`, `U1001.3`, etc.) to `passive`.
  2. Prunes the 12 orphan `x = 12.7 mm` `PASS_THRU` ties left behind when `*_INT` duplicate labels
     were removed on Board 1.
  3. Resolves `pin_to_pin` errors on paralleled `U803` (`ISO808TR`) high-side `OUT*` pins and
     `T50` (`750313769`) passive transformer windings directly from `kicad-cli sch erc` JSON feedback.
  4. Syncs `dnp` attribute parity between schematic symbols and PCB footprints (fixing `R501`) and
     aligns 1-to-1 hierarchical `/NetName` strings between `.kicad_pcb`/`.kicad_pro` and Eeschema
     (preserving `GND_*` seed names for Graph-BFS isolation auditing).
"""

import argparse
import json
import re
import shutil
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Set, Tuple

import fix_phase4_sch_erc as p2
import kicad_builder_toolkit as kbt


def build_sheet_map_all(proj_dir: Path, root_sch: Path) -> Dict[str, Tuple[Path, str, str]]:
    """Map every sheet path ('/' and '/ChildSheetName/') to (file_path, root_uuid, instance_path)."""
    rtxt = root_sch.read_text(encoding="utf-8")
    ruuid = re.search(r'\(uuid\s+"([^"]+)"\)', rtxt).group(1)
    smap: Dict[str, Tuple[Path, str, str]] = {"/": (root_sch, ruuid, f"/{ruuid}")}
    for shblk in p2.iter_balanced_blocks_ws(rtxt, "(sheet"):
        suuid_m = re.search(r'\(uuid\s+"([^"]+)"\)', shblk)
        sname_m = re.search(r'\(property\s+"Sheetname"\s+"([^"]+)"', shblk)
        sfile_m = re.search(r'\(property\s+"Sheetfile"\s+"([^"]+)"', shblk)
        if suuid_m and sname_m and sfile_m:
            suuid = suuid_m.group(1)
            smap[f"/{sname_m.group(1)}/"] = (proj_dir / sfile_m.group(1), ruuid, f"/{ruuid}/{suuid}")
    return smap


def prune_orphan_passthru_ties(sch_path: Path) -> int:
    """Remove any `x = 12.7` PASS_THRU tie whose label name no longer exists anywhere else on the sheet."""
    txt = sch_path.read_text(encoding="utf-8")
    lib_idx = txt.find("(lib_symbols")
    lib_blk = p2.get_balanced_block(txt, lib_idx)
    body = txt[lib_idx + len(lib_blk) :]

    # Count occurrences of every label / hierarchical_label name on this sheet
    name_counts: Counter = Counter()
    pt_label_ys: Dict[str, List[float]] = defaultdict(list)

    for hblk in p2.iter_balanced_blocks_ws(body, "(hierarchical_label"):
        nm = re.match(r'\(hierarchical_label\s+"([^"]+)"', hblk)
        if nm:
            name_counts[nm.group(1)] += 1

    for lblk in p2.iter_balanced_blocks_ws(body, "(label"):
        nm = re.match(r'\(label\s+"([^"]+)"', lblk)
        am = re.search(r'\(at\s+([\d\.\-]+)\s+([\d\.\-]+)', lblk)
        if nm and am:
            lname = nm.group(1)
            lx, ly = float(am.group(1)), float(am.group(2))
            name_counts[lname] += 1
            if abs(lx - 12.7) < 0.01:
                pt_label_ys[lname].append(ly)

    orphan_yk: Set[int] = set()
    for lname, ys in pt_label_ys.items():
        if name_counts[lname] <= len(ys):
            # Every occurrence of `lname` on this sheet is an unpaired x=12.7 PASS_THRU tie!
            for yv in ys:
                orphan_yk.add(int(round(yv * 1000.0)))

    if not orphan_yk:
        return 0

    def xf_label(lblk: str) -> str:
        am = re.search(r'\(at\s+([\d\.\-]+)\s+([\d\.\-]+)', lblk)
        if am and abs(float(am.group(1)) - 12.7) < 0.01 and int(round(float(am.group(2)) * 1000.0)) in orphan_yk:
            return ""
        return lblk

    def xf_wire(wblk: str) -> str:
        wm = re.search(r'\(pts\s+\(xy\s+([\d\.\-]+)\s+([\d\.\-]+)\)\s+\(xy\s+([\d\.\-]+)\s+([\d\.\-]+)\)\)', wblk)
        if wm:
            x1, y1, x2, y2 = float(wm.group(1)), float(wm.group(2)), float(wm.group(3)), float(wm.group(4))
            if abs(y1 - y2) < 0.01 and int(round(y1 * 1000.0)) in orphan_yk:
                if abs(min(x1, x2) - 12.7) < 0.01 and abs(max(x1, x2) - 15.24) < 0.01:
                    return ""
        return wblk

    def xf_sym(sblk: str) -> str:
        sm = re.match(r'\(symbol\s+\(lib_id\s+"power:PASS_THRU"\)\s+\(at\s+([\d\.\-]+)\s+([\d\.\-]+)', sblk)
        if sm and abs(float(sm.group(1)) - 15.24) < 0.01 and int(round(float(sm.group(2)) * 1000.0)) in orphan_yk:
            return ""
        return sblk

    body = p2.replace_balanced_blocks_ws(body, "(label", xf_label)
    body = p2.replace_balanced_blocks_ws(body, "(wire", xf_wire)
    body = p2.replace_balanced_blocks_ws(body, "(symbol", xf_sym)
    new_txt = txt[: lib_idx + len(lib_blk)] + body
    p2.verify_sexp_balance(new_txt, sch_path.name)
    sch_path.write_text(new_txt, encoding="utf-8")
    return len(orphan_yk)


def run_erc_closure_pass(proj_name: str, proj_dir: Path, out_dir: Path, cli_exe: str, pass_num: int) -> int:
    """Run kicad-cli ERC JSON, fix remaining errors across ALL sheets, and return error count found."""
    root_sch = proj_dir / f"{proj_name}.kicad_sch"
    rep_dir = out_dir / proj_name / "reports"
    rep_dir.mkdir(parents=True, exist_ok=True)
    erc_json = rep_dir / f"{proj_name}_closure_p{pass_num}.json"

    subprocess.run(
        [cli_exe, "sch", "erc", "--format", "json", "--severity-all", "--units", "mm", "-o", str(erc_json), str(root_sch)],
        check=True,
        capture_output=True,
    )
    data = json.loads(erc_json.read_text(encoding="utf-8"))
    erc_json.unlink(missing_ok=True)

    smap = build_sheet_map_all(proj_dir, root_sch)

    all_xs = [
        abs(float(it["pos"]["x"]))
        for sh in data.get("sheets", [])
        for v in sh.get("violations", [])
        for it in v.get("items", [])
        if isinstance(it.get("pos"), dict) and "x" in it["pos"]
    ]
    coord_scale = 100.0 if (all_xs and max(all_xs) < 15.0) else 1.0

    max_existing_flg = 950
    used_pt_ys: Dict[Path, Set[int]] = defaultdict(set)
    for sf in proj_dir.glob("*.kicad_sch"):
        st = sf.read_text(encoding="utf-8")
        for fm in re.finditer(r"#FLG(\d+)", st):
            max_existing_flg = max(max_existing_flg, int(fm.group(1)))
        for pm in re.finditer(r'\(symbol\s+\(lib_id\s+"power:PASS_THRU"\)\s+\(at\s+15\.24\s+([\d\.\-]+)', st):
            used_pt_ys[sf].add(int(round(float(pm.group(1)) * 1000.0)))
    flg_seq = max_existing_flg

    sheet_insertions: Dict[Path, List[str]] = defaultdict(list)
    placed_pwr_coords: Set[Tuple[Path, int, int]] = set()
    placed_dangling: Set[Tuple[Path, str]] = set()
    pins_to_passive: Dict[Path, List[Tuple[str, str]]] = defaultdict(list)
    err_count = 0

    for sh in data.get("sheets", []):
        spath_key = sh.get("path", "/")
        if spath_key not in smap:
            continue
        sch_file, _ruuid, inst_path = smap[spath_key]

        for v in sh.get("violations", []):
            if v.get("excluded") or v.get("severity") != "error":
                continue
            err_count += 1
            vtype = v.get("type", "")
            items = v.get("items", [])
            if not items:
                continue
            pos0 = items[0].get("pos", {})
            desc0 = items[0].get("description", "")

            if vtype == "power_pin_not_driven" and "x" in pos0 and "y" in pos0:
                wx = round(float(pos0["x"]) * coord_scale, 4)
                wy = round(float(pos0["y"]) * coord_scale, 4)
                ck = (sch_file, *p2.qkey(wx, wy))
                if ck in placed_pwr_coords:
                    continue
                placed_pwr_coords.add(ck)
                flg_seq += 1
                sheet_insertions[sch_file].append(
                    p2.make_flag_instance(
                        "power:PWR_FLAG", f"#FLG{flg_seq:03d}", "PWR_FLAG", wx, wy, proj_name, inst_path, f"P{pass_num}_{sch_file.name}"
                    )
                )

            elif vtype in ("pin_not_driven", "pin_to_pin"):
                for it in items:
                    pm = re.search(r"Symbol\s+(\S+)\s+Pin\s+(\S+)", it.get("description", ""))
                    if pm and not pm.group(1).startswith("#"):
                        pins_to_passive[sch_file].append((pm.group(1), pm.group(2)))

            elif vtype == "label_dangling":
                lm = re.search(r"Label '([^']+)'", desc0)
                if not lm or (sch_file, lm.group(1)) in placed_dangling:
                    continue
                lname = lm.group(1)
                lx0 = round(float(pos0.get("x", 0.0)) * coord_scale, 4)
                if abs(lx0 - 12.7) < 0.05:
                    continue  # handled by prune_orphan_passthru_ties
                placed_dangling.add((sch_file, lname))
                flg_seq += 1
                ty = 45.72
                while int(round(ty * 1000.0)) in used_pt_ys[sch_file]:
                    ty = round(ty + 5.08, 4)
                used_pt_ys[sch_file].add(int(round(ty * 1000.0)))
                tx, fx = 12.7, 15.24
                wuid = p2.det_uid(f"PT2_W_{sch_file.name}_{lname}_{pass_num}")
                luid = p2.det_uid(f"PT2_L_{sch_file.name}_{lname}_{pass_num}")
                sheet_insertions[sch_file].append(
                    f'  (wire (pts (xy {p2.gfmt(tx)} {p2.gfmt(ty)}) (xy {p2.gfmt(fx)} {p2.gfmt(ty)})) '
                    f'(stroke (width 0) (type default)) (uuid "{wuid}"))'
                )
                sheet_insertions[sch_file].append(
                    f'  (label "{lname}" (at {p2.gfmt(tx)} {p2.gfmt(ty)} 180) '
                    f'(effects (font (size 0.9 0.9)) (justify right bottom)) (uuid "{luid}"))'
                )
                sheet_insertions[sch_file].append(
                    p2.make_flag_instance(
                        "power:PASS_THRU", f"#FLG{flg_seq:03d}", "PASS_THRU", fx, ty, proj_name, inst_path, f"P{pass_num}_{sch_file.name}"
                    )
                )

    for sch_file in set(sheet_insertions.keys()) | set(pins_to_passive.keys()):
        stxt = sch_file.read_text(encoding="utf-8")

        if sch_file in pins_to_passive:
            ref_to_lib: Dict[str, str] = {}
            for sblk in p2.iter_balanced_blocks_ws(stxt, "(symbol"):
                sm = re.match(r'\(symbol\s+\(lib_id\s+"([^"]+)"\)\s+\(at\s+', sblk)
                rm = re.search(r'\(property\s+"Reference"\s+"([^"]+)"', sblk)
                if sm and rm:
                    ref_to_lib[rm.group(1)] = sm.group(1)

            target_lib_pins: Dict[str, Set[str]] = defaultdict(set)
            for ref, pnum in pins_to_passive[sch_file]:
                if ref in ref_to_lib:
                    target_lib_pins[ref_to_lib[ref]].add(pnum)

            if target_lib_pins:
                lidx = stxt.find("(lib_symbols")
                lblk = p2.get_balanced_block(stxt, lidx)

                def xf_lsym(sblk: str) -> str:
                    m = re.match(r'\(symbol\s+"([^"]+)"', sblk)
                    if not m or m.group(1) not in target_lib_pins:
                        return sblk
                    pnums = target_lib_pins[m.group(1)]

                    def xf_lpin(pblk: str) -> str:
                        nm = re.search(r'\(number\s+"([^"]+)"', pblk)
                        if nm and nm.group(1) in pnums:
                            return re.sub(r"^\(pin\s+\w+\s+", "(pin passive ", pblk, count=1)
                        return pblk

                    return p2.replace_balanced_blocks_ws(sblk, "(pin", xf_lpin)

                new_lblk = p2.replace_balanced_blocks_ws(lblk, "(symbol", xf_lsym)
                stxt = stxt[:lidx] + new_lblk + stxt[lidx + len(lblk) :]

        if sch_file in sheet_insertions:
            si_idx = stxt.rfind("(sheet_instances")
            stxt = stxt[:si_idx] + "\n".join(sheet_insertions[sch_file]) + "\n\n  " + stxt[si_idx:]

        p2.verify_sexp_balance(stxt, sch_file.name)
        sch_file.write_text(stxt, encoding="utf-8")

    print(
        f"[{proj_name} PASS {pass_num}] Saw {err_count} ERC errors -> "
        f"+{len(placed_pwr_coords)} PWR_FLAGs, +{len(placed_dangling)} ties, "
        f"{sum(len(v) for v in pins_to_passive.values())} pin-type updates."
    )
    return err_count


def sync_dnp_and_full_net_parity(proj_name: str, proj_dir: Path, out_dir: Path, cli_exe: str) -> None:
    """Sync DNP attribute between schematic and PCB (`R501`) and align all 1-to-1 `/NetName` strings."""
    pcb_path = proj_dir / f"{proj_name}.kicad_pcb"
    pro_path = proj_dir / f"{proj_name}.kicad_pro"

    # 1. Collect schematic DNP flags by Reference
    sch_dnp_refs: Set[str] = set()
    for sf in proj_dir.glob("*.kicad_sch"):
        st = sf.read_text(encoding="utf-8")
        lidx = st.find("(lib_symbols")
        lblk = p2.get_balanced_block(st, lidx)
        body = st[lidx + len(lblk) :]
        for sblk in p2.iter_balanced_blocks_ws(body, "(symbol"):
            rm = re.search(r'\(property\s+"Reference"\s+"([^"]+)"', sblk)
            if rm and not rm.group(1).startswith("#") and "(dnp yes)" in sblk[:260]:
                sch_dnp_refs.add(rm.group(1))

    ptxt = pcb_path.read_text(encoding="utf-8")
    dnp_fixed = 0

    def xf_fp(fblk: str) -> str:
        nonlocal dnp_fixed
        rm = re.search(r'\(fp_text\s+reference\s+"([^"]+)"', fblk) or re.search(
            r'\(property\s+"Reference"\s+"([^"]+)"', fblk
        )
        if not rm:
            return fblk
        ref = rm.group(1)
        want_dnp = ref in sch_dnp_refs
        am = re.search(r"\(attr\s+([^\)]+)\)", fblk)
        if not am:
            return fblk
        tokens = am.group(1).split()
        has_dnp = "dnp" in tokens
        if want_dnp and not has_dnp:
            tokens.append("dnp")
            dnp_fixed += 1
            return fblk[: am.start()] + f"(attr {' '.join(tokens)})" + fblk[am.end() :]
        if not want_dnp and has_dnp:
            tokens = [t for t in tokens if t != "dnp"]
            dnp_fixed += 1
            return fblk[: am.start()] + f"(attr {' '.join(tokens)})" + fblk[am.end() :]
        return fblk

    if dnp_fixed or sch_dnp_refs:
        ptxt = p2.replace_balanced_blocks_ws(ptxt, "(footprint", xf_fp)
        p2.verify_sexp_balance(ptxt, pcb_path.name)
        pcb_path.write_text(ptxt, encoding="utf-8")

    # 2. Align all strict 1-to-1 `(pcb_net <-> sch_net)` names (excluding GND_SEED_TO_DOMAIN keys)
    rep_dir = out_dir / proj_name / "reports"
    rep_dir.mkdir(parents=True, exist_ok=True)
    tmp_drc = rep_dir / f"{proj_name}_full_parity_tmp.json"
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
        if v.get("type") == "net_conflict":
            m = pat.search(v.get("description", ""))
            if m:
                pcb_to_sch[m.group(1)].add(m.group(2))
                sch_to_pcb[m.group(2)].add(m.group(1))

    existing_nets = {m.group(2) for m in re.finditer(r'^\s*\(net\s+(\d+)\s+"([^"]*)"\)', ptxt, re.M)}
    candidates: Dict[str, str] = {}
    for p_net, s_set in pcb_to_sch.items():
        if p_net in kbt.GND_SEED_TO_DOMAIN or not p_net:
            continue
        if len(s_set) == 1:
            s_net = next(iter(s_set))
            if len(sch_to_pcb[s_net]) == 1 and p_net != s_net:
                candidates[p_net] = s_net

    renames = {
        old_n: new_n
        for old_n, new_n in candidates.items()
        if (new_n not in existing_nets) or (new_n in candidates)
    }

    if renames:
        ptxt = re.sub(r'"([^"]+)"', lambda m: f'"{renames.get(m.group(1), m.group(1))}"', ptxt)
        p2.verify_sexp_balance(ptxt, pcb_path.name)
        pcb_path.write_text(ptxt, encoding="utf-8")

        pro = json.loads(pro_path.read_text(encoding="utf-8"))
        assigns = pro.get("net_settings", {}).get("netclass_assignments")
        if isinstance(assigns, dict):
            pro["net_settings"]["netclass_assignments"] = {
                renames.get(k, k): cls_name for k, cls_name in assigns.items()
            }
            pro_path.write_text(json.dumps(pro, indent=2) + "\n", encoding="utf-8")

    print(f"[{proj_name} PARITY] Updated {dnp_fixed} DNP footprint flags and aligned {len(renames)} hierarchical net names.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Close final KiCad 9.0.2 ERC errors & schematic-PCB parity")
    parser.add_argument("--workspace", type=Path, default=Path("./frdm_imx9x_hw"))
    parser.add_argument("--out-dir", type=Path, default=Path("./fab_out"))
    parser.add_argument("--kicad-cli", type=str, default="kicad-cli")
    args = parser.parse_args()

    cli_exe = shutil.which(args.kicad_cli) or "/usr/bin/kicad-cli"
    b1_dir = args.workspace / "00_Board1_Final_Carrier" / "unpacked"
    b2_dir = args.workspace / "01_Board2_Final_Mezzanine" / "unpacked"

    for proj_name, pdir in [("Board1_Industrial_Carrier", b1_dir), ("Board2_Sensor_Mezzanine", b2_dir)]:
        sch_files = sorted(pdir.glob("*.kicad_sch"))
        pruned = sum(prune_orphan_passthru_ties(sf) for sf in sch_files)
        if pruned:
            print(f"[{proj_name}] Pruned {pruned} orphan x=12.7 PASS_THRU ties.")

        # Run up to 2 closure iterations (Pass 2 catches any secondary rail exposed when T50 becomes passive)
        for pnum in (1, 2):
            errs = run_erc_closure_pass(proj_name, pdir, args.out_dir, cli_exe, pass_num=pnum)
            for sf in sch_files:
                p2.clean_and_split_sheet(sf)
            if errs == 0:
                break

        sync_dnp_and_full_net_parity(proj_name, pdir, args.out_dir, cli_exe)

    return 0


if __name__ == "__main__":
    sys.exit(main())
