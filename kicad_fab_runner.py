#!/usr/bin/env python3
"""
kicad_fab_runner.py — KiCad 7/8/9 CLI ERC/DRC Runner, Turnkey Gerber/PCBA Exporter & Git Initializer
Project: NXP FRDM-IMX93 / FRDM-IMX95 / FRDM-IMX95-PRO Dual-Board Modular Expansion

Subcommands:
  1. Write a clean KiCad 7/8/9 + Python .gitignore (and optionally run `git init`):
     python3 kicad_fab_runner.py init-git --dir . --git-init

  2. Run batch ERC + DRC (with zone refill & schematic parity) across Board 1 & Board 2:
     python3 kicad_fab_runner.py check --workspace ./frdm_imx9x_hw --out-dir ./fab_out

  3. Generate turnkey 4-Layer ENIG Gerbers, Excellon Drills, Vector Schematic PDFs,
     Normalized BOMs, and JLCPCB/PCBWay Pick-and-Place CPL CSVs (supports --dry-run if kicad-cli is absent):
     python3 kicad_fab_runner.py fab --workspace ./frdm_imx9x_hw --out-dir ./fab_out

  4. Generate normalized BOMs + Pick-and-Place CPL CSVs purely from .kicad_pcb + _BOM.csv (no kicad-cli required):
     python3 kicad_fab_runner.py pcba-only --workspace ./frdm_imx9x_hw --out-dir ./fab_out
"""

import argparse
import csv
import io
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


# ==============================================================================
# 1. CLEAN KICAD 7/8/9 + PYTHON `.gitignore` TEMPLATE
# ==============================================================================
KICAD_GITIGNORE = """# ==============================================================================
# KiCad 7 / 8 / 9 & Python Local Workspace .gitignore
# Tracks: *.kicad_pcb, *.kicad_sch, *.kicad_pro, *.kicad_dru, *_BOM.csv, *.py, *.md, *.json
# ==============================================================================

# KiCad temporary lock, autosave, backup & local user state files
*~
*.lck
*.kicad_prl
*.kicad_pcb-bak
*.kicad_sch-bak
*-backups/
_autosave-*
fp-info-cache
sym-lib-table.bak
fp-lib-table.bak

# Generated fabrication, DRC/ERC report & 3D outputs (regenerate via kicad_fab_runner.py)
fab_out/
*.rpt
*-erc.json
*-drc.json

# Scratch checkplots & temporary repackaged zips in repo root
*_Live_Checkplot.png

# Python bytecode & virtual environments
__pycache__/
*.py[cod]
.venv/
venv/

# OS / Editor metadata
.DS_Store
Thumbs.db
.vscode/settings.json
"""


def init_git_command(target_dir: Path, run_git_init: bool = False) -> None:
    target_dir = target_dir.resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    gi_path = target_dir / ".gitignore"
    gi_path.write_text(KICAD_GITIGNORE, encoding="utf-8")
    print(f"[INIT-GIT] Wrote clean KiCad 7/8/9 + Python .gitignore -> {gi_path}")

    if run_git_init:
        git_bin = shutil.which("git")
        if not git_bin:
            print("[INIT-GIT] Warning: `git` binary not found on PATH; skipped `git init`.")
            return
        if not (target_dir / ".git").exists():
            subprocess.run([git_bin, "init"], cwd=str(target_dir), check=True)
            print(f"[INIT-GIT] Initialized Git repository in {target_dir}")
        else:
            print(f"[INIT-GIT] Git repository already exists in {target_dir}")
        st = subprocess.run([git_bin, "status", "-s"], cwd=str(target_dir), capture_output=True, text=True)
        lines = [ln for ln in st.stdout.splitlines() if ln.strip()]
        print(f"[INIT-GIT] `git status -s` sees {len(lines)} untracked/modified paths ready to stage.")


# ==============================================================================
# 2. PROJECT DISCOVERY & `kicad-cli` CAPABILITY PROBER
# ==============================================================================
def resolve_projects(workspace: Optional[Path], project_dir: Optional[Path]) -> List[Tuple[str, Path, Path, Path]]:
    """Return list of (proj_name, folder, root_sch, pcb_path)."""
    dirs: List[Path] = []
    if project_dir is not None:
        dirs.append(project_dir.resolve())
    elif workspace is not None:
        ws = workspace.resolve()
        for rel in ("00_Board1_Final_Carrier/unpacked", "01_Board2_Final_Mezzanine/unpacked"):
            cand = ws / rel
            if cand.is_dir():
                dirs.append(cand)
    if not dirs:
        raise FileNotFoundError("No unpacked KiCad project directories found. Pass --workspace or --project-dir.")

    projects: List[Tuple[str, Path, Path, Path]] = []
    for d in dirs:
        pros = list(d.glob("*.kicad_pro"))
        if len(pros) != 1:
            raise ValueError(f"Expected 1 .kicad_pro in {d}, found {pros}")
        stem = pros[0].stem
        sch = d / f"{stem}.kicad_sch"
        pcb = d / f"{stem}.kicad_pcb"
        if not sch.exists() or not pcb.exists():
            raise FileNotFoundError(f"Missing {sch.name} or {pcb.name} in {d}")
        projects.append((stem, d, sch, pcb))
    return projects


def refill_zones_via_pcbnew(pcb_path: Path, dry_run: bool = False) -> bool:
    """
    KiCad 9.0's `kicad-cli pcb drc` and `pcb export gerbers` do not refill zones automatically;
    they check and plot only the `(filled_polygon ...)` data already saved in `.kicad_pcb`.
    Use KiCad's Python `pcbnew.ZONE_FILLER` C++ binding when installed to fill & save all zones headlessly.
    """
    if dry_run:
        print(f"  [ZONE-FILL] (dry-run) pcbnew.ZONE_FILLER -> {pcb_path.name}")
        return True
    code = (
        "import sys, pcbnew; "
        "b = pcbnew.LoadBoard(sys.argv[1]); "
        "zs = b.Zones(); "
        "ok = pcbnew.ZONE_FILLER(b).Fill(zs); "
        "pcbnew.SaveBoard(sys.argv[1], b); "
        "print(f'FILLED:{len(zs)}:{int(bool(ok))}')"
    )
    for py_exe in (sys.executable, "/usr/bin/python3"):
        if not Path(py_exe).exists():
            continue
        res = subprocess.run([py_exe, "-c", code, str(pcb_path)], capture_output=True, text=True)
        if res.returncode == 0 and "FILLED:" in res.stdout:
            tag = [ln for ln in res.stdout.splitlines() if ln.startswith("FILLED:")][0]
            _, n_z, ok_flag = tag.split(":")
            print(f"  [ZONE-FILL] Refilled & saved {n_z} zones in {pcb_path.name} via native pcbnew.ZONE_FILLER (ok={ok_flag})")
            return True
    return False


def probe_kicad_cli(cli_bin: Optional[str]) -> Tuple[Optional[str], str, bool]:
    """Return (resolved_path, version_str, supports_refill_zones)."""
    resolved = shutil.which(cli_bin or "kicad-cli")
    if not resolved:
        return None, "NOT_INSTALLED", False
    ver_res = subprocess.run([resolved, "version"], capture_output=True, text=True)
    ver_str = ver_res.stdout.strip() or "unknown"
    drc_help = subprocess.run([resolved, "pcb", "drc", "--help"], capture_output=True, text=True)
    has_refill = "--refill-zones" in (drc_help.stdout + drc_help.stderr)
    return resolved, ver_str, has_refill


def run_cli_cmd(cmd: List[str], dry_run: bool = False, allow_violation_exit: bool = False) -> int:
    print("  $", " ".join(cmd))
    if dry_run:
        return 0
    res = subprocess.run(cmd, capture_output=True, text=True)
    # Note: kicad-cli returns exit code 5 when --exit-code-violations finds violations
    if res.returncode != 0 and not (allow_violation_exit and res.returncode == 5):
        if res.stdout.strip():
            print(res.stdout.strip())
        if res.stderr.strip():
            print(res.stderr.strip(), file=sys.stderr)
        raise RuntimeError(f"Command failed with exit code {res.returncode}: {' '.join(cmd)}")
    return res.returncode


# ==============================================================================
# 3. PURE-PYTHON PCBA BOM NORMALIZER & CENTROID (CPL) EXTRACTOR
# ==============================================================================
def _get_balanced_block(txt: str, start_idx: int) -> str:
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


def extract_cpl_from_pcb(pcb_path: Path, dnp_refs: set) -> List[Dict[str, Any]]:
    """Extract pick-and-place centroid rows directly from `.kicad_pcb` footprint blocks."""
    pcb_txt = pcb_path.read_text(encoding="utf-8")
    rows: List[Dict[str, Any]] = []
    for m in re.finditer(r'^\s+\(footprint\s+"([^"]+)"', pcb_txt, re.M):
        fblk = _get_balanced_block(pcb_txt, m.start())
        pkg = m.group(1).split(":")[-1]
        hdr_end = len(fblk)
        for sub_tok in ("(fp_text", "(fp_rect", "(fp_line", "(pad ", "(property"):
            p = fblk.find(sub_tok)
            if p != -1 and p < hdr_end:
                hdr_end = p
        hdr = fblk[:hdr_end]
        if "exclude_from_pos_files" in hdr or "exclude_from_bom" in hdr:
            continue
        lyr_m = re.search(r'\(layer\s+"([^"]+)"\)', hdr)
        side = "Bottom" if (lyr_m and lyr_m.group(1) == "B.Cu") else "Top"
        atm = re.search(r'\(at\s+([\d\.\-]+)\s+([\d\.\-]+)(?:\s+([\d\.\-]+))?\)', hdr)
        fx = float(atm.group(1)) if atm else 0.0
        fy = float(atm.group(2)) if atm else 0.0
        frot = float(atm.group(3)) if (atm and atm.group(3)) else 0.0

        rm = re.search(r'\(fp_text\s+reference\s+"([^"]+)"', fblk) or re.search(r'\(property\s+"Reference"\s+"([^"]+)"', fblk)
        vm = re.search(r'\(fp_text\s+value\s+"([^"]*)"', fblk) or re.search(r'\(property\s+"Value"\s+"([^"]*)"', fblk)
        ref = rm.group(1) if rm else ""
        val = vm.group(1) if vm else ""
        if not ref or ref.startswith("#") or ref in dnp_refs:
            continue

        # Note: KiCad Y-axis points downward; JLCPCB/standard Gerber X-Y uses +Y upward (negate Y or keep mm with clear sign;
        # KiCad `pcb export pos` outputs PosY = -fy in mm by default). We match KiCad's standard PosY = -fy convention.
        rows.append({
            "Designator": ref,
            "Val": val,
            "Package": pkg,
            "Mid X": f"{fx:.4f}",
            "Mid Y": f"{-fy:.4f}",
            "Rotation": f"{frot % 360.0:.1f}",
            "Layer": side,
        })
    rows.sort(key=lambda r: (re.sub(r"\d+", "", r["Designator"]), int(re.sub(r"\D+", "", r["Designator"]) or "0")))
    return rows


def generate_pcba_tables(proj_name: str, proj_dir: Path, pcb_path: Path, out_pcba_dir: Path) -> Tuple[int, int, int]:
    """
    Normalize `<proj_name>_BOM.csv` (handling 6-col vs 7-col legacy rows cleanly),
    emit `<proj_name>_Normalized_BOM.csv`, grouped `<proj_name>_JLCPCB_BOM.csv`,
    `<proj_name>_DNP_List.csv`, and `<proj_name>_JLCPCB_CPL.csv`.
    Returns (populated_parts, unique_bom_lines, dnp_parts).
    """
    out_pcba_dir.mkdir(parents=True, exist_ok=True)
    bom_candidates = list(proj_dir.glob("*_BOM.csv"))
    if not bom_candidates:
        raise FileNotFoundError(f"No *_BOM.csv found in {proj_dir}")
    raw_rows = list(csv.reader(io.StringIO(bom_candidates[0].read_text(encoding="utf-8"))))

    norm_rows: List[Dict[str, str]] = []
    dnp_refs = set()

    for r in raw_rows[1:]:
        if not r or not any(c.strip() for c in r):
            continue
        while len(r) < 7:
            r.append("")
        blk, ref, val, mpn, fp, col5, col6 = [c.strip() for c in r[:7]]
        # Detect shifted 6-column row where Description landed in col5 (`DNP`) and col6 is empty
        if col5.upper() in ("DNP", "YES", "TRUE", "1"):
            is_dnp = True
            desc = col6
        elif "(DNP)" in val.upper():
            is_dnp = True
            desc = col6 or col5
        else:
            is_dnp = False
            desc = col6 if col6 else col5

        if is_dnp:
            dnp_refs.add(ref)
        norm_rows.append({
            "Block": blk,
            "Ref": ref,
            "Value": val,
            "MPN": mpn,
            "Footprint": fp,
            "DNP": "DNP" if is_dnp else "",
            "Description": desc,
        })

    # 1. Write clean 7-column Normalized BOM
    norm_path = out_pcba_dir / f"{proj_name}_Normalized_BOM.csv"
    with norm_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["Block", "Ref", "Value", "MPN", "Footprint", "DNP", "Description"])
        w.writeheader()
        w.writerows(norm_rows)

    # 2. Write grouped JLCPCB / Turnkey PCBA BOM (populated parts only)
    grouped: "OrderedDict[Tuple[str, str, str], List[str]]" = OrderedDict()
    dnp_list: List[Dict[str, str]] = []
    for nr in norm_rows:
        if nr["DNP"] == "DNP":
            dnp_list.append(nr)
            continue
        key = (nr["Value"], nr["Footprint"].split(":")[-1], nr["MPN"])
        grouped.setdefault(key, []).append(nr["Ref"])

    jlc_bom_path = out_pcba_dir / f"{proj_name}_JLCPCB_BOM.csv"
    with jlc_bom_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Comment", "Designator", "Footprint", "MPN", "Qty"])
        for (val, pkg, mpn), refs in grouped.items():
            w.writerow([val, ",".join(refs), pkg, mpn, len(refs)])

    # 3. Write DNP list
    dnp_path = out_pcba_dir / f"{proj_name}_DNP_List.csv"
    with dnp_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["Block", "Ref", "Value", "MPN", "Footprint", "DNP", "Description"])
        w.writeheader()
        w.writerows(dnp_list)

    # 4. Write Pick-and-Place CPL CSV (populated parts only, mechanical NPTH excluded)
    cpl_rows = extract_cpl_from_pcb(pcb_path, dnp_refs)
    jlc_cpl_path = out_pcba_dir / f"{proj_name}_JLCPCB_CPL.csv"
    with jlc_cpl_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
        for cr in cpl_rows:
            w.writerow([cr["Designator"], f"{cr['Mid X']}mm", f"{cr['Mid Y']}mm", cr["Layer"], cr["Rotation"]])

    pop_count = sum(len(v) for v in grouped.values())
    return pop_count, len(grouped), len(dnp_list)


# ==============================================================================
# 4. `check` SUBCOMMAND (BATCH ERC + DRC VIA `kicad-cli`)
# ==============================================================================
def summarize_erc_json(erc_json_path: Path) -> Tuple[int, int]:
    data = json.loads(erc_json_path.read_text(encoding="utf-8"))
    errs, warns = 0, 0
    for sheet in data.get("sheets", []):
        for v in sheet.get("violations", []):
            if v.get("excluded"):
                continue
            sev = v.get("severity", "")
            if sev == "error":
                errs += 1
            elif sev == "warning":
                warns += 1
    return errs, warns


def summarize_drc_json(drc_json_path: Path) -> Tuple[int, int, int]:
    data = json.loads(drc_json_path.read_text(encoding="utf-8"))
    errs, warns = 0, 0
    for section in ("violations", "schematic_parity"):
        for v in data.get(section, []):
            if v.get("excluded"):
                continue
            sev = v.get("severity", "")
            if sev == "error":
                errs += 1
            elif sev == "warning":
                warns += 1
    unconn = len([u for u in data.get("unconnected_items", []) if not u.get("excluded")])
    return errs, warns, unconn


def check_command(
    projects: List[Tuple[str, Path, Path, Path]],
    out_dir: Path,
    cli_arg: Optional[str],
    dry_run: bool,
) -> None:
    cli_path, ver_str, has_refill = probe_kicad_cli(cli_arg)
    if not cli_path and not dry_run:
        print(
            "[CHECK] `kicad-cli` is not installed on this machine yet.\n"
            "  -> Install KiCad on Debian 13:  sudo apt-get update && sudo apt-get install -y kicad\n"
            "  -> Or preview exact commands:   python3 kicad_fab_runner.py check --workspace ./frdm_imx9x_hw --dry-run"
        )
        sys.exit(1)

    cli_exe = cli_path or "kicad-cli"
    print(f"=== KICAD-CLI BATCH ERC & DRC ({ver_str}, refill_zones={has_refill or dry_run}, dry_run={dry_run}) ===")

    for proj_name, _pdir, sch_path, pcb_path in projects:
        rep_dir = out_dir.resolve() / proj_name / "reports"
        rep_dir.mkdir(parents=True, exist_ok=True)
        print(f"\n--- Auditing {proj_name} ---")

        erc_json = rep_dir / f"{proj_name}_ERC.json"
        erc_rpt = rep_dir / f"{proj_name}_ERC.rpt"
        run_cli_cmd([cli_exe, "sch", "erc", "--format", "json", "--severity-all", "--units", "mm", "-o", str(erc_json), str(sch_path)], dry_run=dry_run)
        run_cli_cmd([cli_exe, "sch", "erc", "--format", "report", "--severity-all", "--units", "mm", "-o", str(erc_rpt), str(sch_path)], dry_run=dry_run)

        if not has_refill:
            refill_zones_via_pcbnew(pcb_path, dry_run=dry_run)
        drc_json = rep_dir / f"{proj_name}_DRC.json"
        drc_rpt = rep_dir / f"{proj_name}_DRC.rpt"
        drc_flags = ["pcb", "drc", "--severity-all", "--schematic-parity", "--units", "mm"]
        if has_refill or dry_run:
            drc_flags.append("--refill-zones")
        run_cli_cmd([cli_exe, *drc_flags, "--format", "json", "-o", str(drc_json), str(pcb_path)], dry_run=dry_run)
        run_cli_cmd([cli_exe, *drc_flags, "--format", "report", "-o", str(drc_rpt), str(pcb_path)], dry_run=dry_run)

        if not dry_run:
            e_err, e_warn = summarize_erc_json(erc_json)
            d_err, d_warn, d_unconn = summarize_drc_json(drc_json)
            print(f"  [ERC SUMMARY] Errors: {e_err} | Warnings: {e_warn} -> {erc_rpt}")
            print(f"  [DRC SUMMARY] Errors: {d_err} | Warnings: {d_warn} | Unconnected: {d_unconn} -> {drc_rpt}")


# ==============================================================================
# 5. `fab` SUBCOMMAND (4-LAYER GERBERS + DRILLS + PDFS + PCBA + OPTIONAL STEP)
# ==============================================================================
GERBER_LAYERS_4L = "F.Cu,In1.Cu,In2.Cu,B.Cu,F.Paste,B.Paste,F.SilkS,B.SilkS,F.Mask,B.Mask,Edge.Cuts"


def fab_command(
    projects: List[Tuple[str, Path, Path, Path]],
    out_dir: Path,
    cli_arg: Optional[str],
    with_step: bool,
    dry_run: bool,
    pcba_only: bool = False,
) -> None:
    cli_path, ver_str, _ = probe_kicad_cli(cli_arg)
    if not pcba_only and not cli_path and not dry_run:
        print(
            "[FAB] `kicad-cli` is not installed yet; generating normalized PCBA BOM + CPL tables now.\n"
            "  -> For Gerbers/Drills/PDFs/STEP, install KiCad (`sudo apt-get install -y kicad`) or pass `--dry-run`."
        )
        pcba_only = True

    cli_exe = cli_path or "kicad-cli"
    mode_tag = "PCBA-ONLY" if pcba_only else f"FULL FAB ({ver_str}, dry_run={dry_run})"
    print(f"=== MANUFACTURING RELEASE PIPELINE [{mode_tag}] ===")

    for proj_name, pdir, sch_path, pcb_path in projects:
        proj_out = out_dir.resolve() / proj_name
        gerb_dir = proj_out / "gerbers"
        docs_dir = proj_out / "docs"
        pcba_dir = proj_out / "pcba"
        step_dir = proj_out / "3d"

        print(f"\n--- Exporting {proj_name} -> {proj_out} ---")

        # Always generate verified PCBA Normalized BOM, JLCPCB Grouped BOM, DNP List & CPL Centroids
        pop_cnt, uniq_cnt, dnp_cnt = generate_pcba_tables(proj_name, pdir, pcb_path, pcba_dir)
        print(
            f"  [PCBA] {pop_cnt} populated parts ({uniq_cnt} unique lines, {dnp_cnt} DNP) -> "
            f"{pcba_dir.name}/{proj_name}_JLCPCB_BOM.csv & {proj_name}_JLCPCB_CPL.csv"
        )

        if pcba_only:
            continue

        for d in (gerb_dir, docs_dir):
            d.mkdir(parents=True, exist_ok=True)

        refill_zones_via_pcbnew(pcb_path, dry_run=dry_run)

        # 1. 4-Layer Gerbers
        run_cli_cmd(
            [
                cli_exe, "pcb", "export", "gerbers",
                "--layers", GERBER_LAYERS_4L,
                "--subtract-soldermask",
                "-o", str(gerb_dir) + "/",
                str(pcb_path),
            ],
            dry_run=dry_run,
        )

        # 2. Excellon PTH + NPTH Drill files + PDF Drill Map
        run_cli_cmd(
            [
                cli_exe, "pcb", "export", "drill",
                "--format", "excellon",
                "--excellon-units", "mm",
                "--excellon-separate-th",
                "--generate-map",
                "--map-format", "pdf",
                "-o", str(gerb_dir) + "/",
                str(pcb_path),
            ],
            dry_run=dry_run,
        )

        # 3. Native KiCad Pos CSV export
        run_cli_cmd(
            [
                cli_exe, "pcb", "export", "pos",
                "--format", "csv",
                "--units", "mm",
                "--side", "both",
                "--exclude-dnp" if "9." in ver_str else "--smd-only",
                "-o", str(pcba_dir / f"{proj_name}_KiCad_Pos.csv"),
                str(pcb_path),
            ],
            dry_run=dry_run,
        )

        # 4. Multi-page Vector Schematic PDF & Assembly Fab PDF
        run_cli_cmd(
            [cli_exe, "sch", "export", "pdf", "-o", str(docs_dir / f"{proj_name}_Schematics.pdf"), str(sch_path)],
            dry_run=dry_run,
        )
        run_cli_cmd(
            [
                cli_exe, "pcb", "export", "pdf",
                "--layers", "F.Fab,B.Fab,F.SilkS,Edge.Cuts",
                "--include-border-title",
                "-o", str(docs_dir / f"{proj_name}_Assembly_Fab.pdf"),
                str(pcb_path),
            ],
            dry_run=dry_run,
        )

        # 5. Optional 3D STEP model
        if with_step:
            step_dir.mkdir(parents=True, exist_ok=True)
            run_cli_cmd(
                [
                    cli_exe, "pcb", "export", "step",
                    "--subst-models",
                    "--force",
                    "-o", str(step_dir / f"{proj_name}.step"),
                    str(pcb_path),
                ],
                dry_run=dry_run,
            )

        # 6. Zip Gerbers + Drills into single turnkey fab upload archive
        if not dry_run:
            gerb_zip = proj_out / f"{proj_name}_Gerbers_4Layer_ENIG.zip"
            gfiles = sorted(p for p in gerb_dir.iterdir() if p.is_file())
            with zipfile.ZipFile(gerb_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
                for gp in gfiles:
                    zf.writestr(gp.name, gp.read_bytes())
            print(f"  [GERBER-ZIP] Packaged {len(gfiles)} Gerber/Drill files -> {gerb_zip} ({gerb_zip.stat().st_size:,d} B)")


# ==============================================================================
# 6. CLI ENTRYPOINT
# ==============================================================================
def main() -> int:
    parser = argparse.ArgumentParser(description="KiCad 7/8/9 CLI ERC/DRC, Turnkey Gerber/PCBA Runner & Git Initializer")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_git = sub.add_parser("init-git", help="Write clean KiCad + Python .gitignore and optionally run `git init`")
    p_git.add_argument("--dir", type=Path, default=Path("."), help="Target repository root directory (default: .)")
    p_git.add_argument("--git-init", action="store_true", help="Also run `git init` if .git does not exist")

    for cname, chelp in [
        ("check", "Run batch KiCad-CLI ERC + DRC reports across workspace or project-dir"),
        ("fab", "Export 4-Layer Gerbers, Drills, Schematic PDFs, JLCPCB BOM/CPL & optional STEP"),
        ("pcba-only", "Generate normalized BOMs & JLCPCB Pick-and-Place CPL CSVs without kicad-cli"),
    ]:
        p = sub.add_parser(cname, help=chelp)
        p.add_argument("--workspace", type=Path, default=Path("./frdm_imx9x_hw"), help="Root unpacked bundle directory")
        p.add_argument("--project-dir", type=Path, default=None, help="Single unpacked KiCad project folder override")
        p.add_argument("--out-dir", type=Path, default=Path("./fab_out"), help="Output directory for reports/fab files")
        p.add_argument("--kicad-cli", type=str, default="kicad-cli", help="Path or name of kicad-cli binary")
        p.add_argument("--dry-run", action="store_true", help="Print kicad-cli commands without executing them")
        if cname == "fab":
            p.add_argument("--with-step", action="store_true", help="Also export 3D STEP assembly via kicad-cli")

    args = parser.parse_args()
    if args.cmd == "init-git":
        init_git_command(args.dir, run_git_init=args.git_init)
        return 0

    projects = resolve_projects(args.workspace, args.project_dir)
    if args.cmd == "check":
        check_command(projects, args.out_dir, args.kicad_cli, args.dry_run)
    elif args.cmd == "fab":
        fab_command(projects, args.out_dir, args.kicad_cli, args.with_step, args.dry_run, pcba_only=False)
    elif args.cmd == "pcba-only":
        fab_command(projects, args.out_dir, args.kicad_cli, False, False, pcba_only=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
