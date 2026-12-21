#!/usr/bin/env python3
"""
kicad_phase4_signoff.py — KiCad 9 Native Zone Refiller & Grouped ERC/DRC Violation Inspector
Project: NXP FRDM-IMX93 / FRDM-IMX95 / FRDM-IMX95-PRO Dual-Board Modular Expansion

Why this tool is essential in KiCad 9.0:
  - `kicad-cli 9.0.x` has no `--refill-zones` flag on `pcb drc` or `pcb export gerbers`; it checks and
    plots only the `(filled_polygon ...)` copper pours saved inside the `.kicad_pcb` file.
  - Step 1 runs KiCad's headless Python C++ API (`pcbnew.ZONE_FILLER(board).Fill(board.Zones())`) to
    compute and save real copper pours on `In1.Cu` and `In2.Cu` across Board 1 (14 zones + keepouts)
    and Board 2 (3 zones + keepouts).
  - Step 2 re-runs `kicad_fab_runner.py check` to generate fresh `*_ERC.json` and `*_DRC.json` reports.
  - Step 3 groups every ERC and DRC violation by `(severity, type)` with counts and concrete sample
    locations so real electrical/layout fixes can be distinguished from schematic symbol metadata warnings.

Usage:
  python3 kicad_phase4_signoff.py --workspace ./frdm_imx9x_hw --out-dir ./fab_out
"""

import argparse
import json
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Tuple


def refill_board_zones(pcb_path: Path) -> None:
    """Invoke system Python's `pcbnew` binding to fill all copper zones and save `.kicad_pcb`."""
    helper = """
import sys, pcbnew
pcb_file = sys.argv[1]
board = pcbnew.LoadBoard(pcb_file)
zones = board.Zones()
filler = pcbnew.ZONE_FILLER(board)
filler.Fill(zones)
copper_count = 0
keepout_count = 0
for z in zones:
    if z.GetIsRuleArea():
        keepout_count += 1
    else:
        copper_count += 1
pcbnew.SaveBoard(pcb_file, board)
print(f"  [PCBNEW] Filled & saved {pcb_file}: {copper_count} copper zones, {keepout_count} keepout rule areas")
"""
    # Use /usr/bin/python3 explicitly if current python is a venv without pcbnew
    py_candidates = [sys.executable, "/usr/bin/python3"]
    last_err = ""
    for py_exe in py_candidates:
        if not Path(py_exe).exists():
            continue
        res = subprocess.run([py_exe, "-c", helper, str(pcb_path)], capture_output=True, text=True)
        if res.returncode == 0:
            print(res.stdout.strip())
            return
        last_err = res.stderr.strip() or res.stdout.strip()
    print(f"  [WARN] Could not import `pcbnew` ({last_err}); continuing with existing zone fills.")


def format_pos(pos_obj: Any) -> str:
    if isinstance(pos_obj, dict) and "x" in pos_obj and "y" in pos_obj:
        return f"({pos_obj['x']:.2f}, {pos_obj['y']:.2f})"
    return ""


def inspect_erc_json(erc_path: Path, max_samples: int = 2) -> None:
    if not erc_path.exists():
        print(f"  [ERC] Report not found: {erc_path}")
        return
    data = json.loads(erc_path.read_text(encoding="utf-8"))
    counts: Counter = Counter()
    samples: Dict[Tuple[str, str], List[str]] = defaultdict(list)

    for sheet in data.get("sheets", []):
        sname = sheet.get("path", "/")
        for v in sheet.get("violations", []):
            if v.get("excluded"):
                continue
            sev = v.get("severity", "unknown")
            vtype = v.get("type", "unknown")
            key = (sev, vtype)
            counts[key] += 1
            if len(samples[key]) < max_samples:
                items_str = " | ".join(
                    f"{it.get('description', '')} @{format_pos(it.get('pos'))}"
                    for it in v.get("items", [])[:2]
                )
                samples[key].append(f"[{sname}] {v.get('description', '')} -> {items_str}")

    total_err = sum(c for (s, _), c in counts.items() if s == "error")
    total_warn = sum(c for (s, _), c in counts.items() if s == "warning")
    print(f"\n  === ERC BREAKDOWN: {erc_path.name} (Errors: {total_err}, Warnings: {total_warn}) ===")
    for (sev, vtype), cnt in sorted(counts.items(), key=lambda x: (0 if x[0][0] == "error" else 1, -x[1])):
        print(f"    [{sev.upper():7s}] {cnt:4d}x  {vtype}")
        for ex in samples[(sev, vtype)]:
            print(f"               e.g. {ex[:135]}")


def inspect_drc_json(drc_path: Path, max_samples: int = 3) -> None:
    if not drc_path.exists():
        print(f"  [DRC] Report not found: {drc_path}")
        return
    data = json.loads(drc_path.read_text(encoding="utf-8"))

    for section_label, section_key in [
        ("DRC VIOLATIONS", "violations"),
        ("SCHEMATIC PARITY", "schematic_parity"),
        ("UNCONNECTED ITEMS", "unconnected_items"),
    ]:
        items_list = [v for v in data.get(section_key, []) if not v.get("excluded")]
        counts: Counter = Counter()
        samples: Dict[Tuple[str, str], List[str]] = defaultdict(list)

        for v in items_list:
            sev = v.get("severity", "error" if section_key == "unconnected_items" else "unknown")
            vtype = v.get("type", "unconnected")
            key = (sev, vtype)
            counts[key] += 1
            if len(samples[key]) < max_samples:
                its = " <-> ".join(
                    f"{it.get('description', '')} @{format_pos(it.get('pos'))}"
                    for it in v.get("items", [])[:2]
                )
                samples[key].append(f"{v.get('description', '')}: {its}")

        total_sec = sum(counts.values())
        print(f"\n  === {section_label}: {drc_path.name} (Total: {total_sec}) ===")
        if not counts:
            print("    (0 items)")
            continue
        for (sev, vtype), cnt in sorted(counts.items(), key=lambda x: (0 if x[0][0] == "error" else 1, -x[1])):
            print(f"    [{sev.upper():7s}] {cnt:4d}x  {vtype}")
            for ex in samples[(sev, vtype)]:
                print(f"               e.g. {ex[:135]}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Refill KiCad 9 PCB zones via pcbnew and inspect grouped ERC/DRC JSON reports")
    parser.add_argument("--workspace", type=Path, default=Path("./frdm_imx9x_hw"), help="Root unpacked hardware directory")
    parser.add_argument("--out-dir", type=Path, default=Path("./fab_out"), help="Output directory for ERC/DRC reports")
    parser.add_argument("--skip-fill", action="store_true", help="Skip pcbnew zone refill and only run check + report summary")
    parser.add_argument("--reports-only", action="store_true", help="Only parse existing *_ERC.json and *_DRC.json files")
    args = parser.parse_args()

    b1_pcb = args.workspace / "00_Board1_Final_Carrier" / "unpacked" / "Board1_Industrial_Carrier.kicad_pcb"
    b2_pcb = args.workspace / "01_Board2_Final_Mezzanine" / "unpacked" / "Board2_Sensor_Mezzanine.kicad_pcb"

    if not args.reports_only:
        if not args.skip_fill:
            print("=== STEP 1: NATIVE KICAD 9 HEADLESS ZONE REFILL (`pcbnew.ZONE_FILLER`) ===")
            for pcb in (b1_pcb, b2_pcb):
                if pcb.exists():
                    refill_board_zones(pcb)

        print("\n=== STEP 2: RUNNING `kicad_fab_runner.py check` ON REFILLED BOARDS ===")
        runner = Path(__file__).resolve().parent / "kicad_fab_runner.py"
        subprocess.run(
            [sys.executable, str(runner), "check", "--workspace", str(args.workspace), "--out-dir", str(args.out_dir)],
            check=True,
        )

    print("\n=== STEP 3: GROUPED ERC & DRC VIOLATION SUMMARY ===")
    for proj in ("Board1_Industrial_Carrier", "Board2_Sensor_Mezzanine"):
        print("\n" + "=" * 82)
        print(f"PROJECT: {proj}")
        print("=" * 82)
        rep_dir = args.out_dir / proj / "reports"
        inspect_erc_json(rep_dir / f"{proj}_ERC.json")
        inspect_drc_json(rep_dir / f"{proj}_DRC.json")

    return 0


if __name__ == "__main__":
    sys.exit(main())
