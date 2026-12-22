#!/usr/bin/env python3
"""
Read-only audit of all remaining Board 1 (5 blocks) and Board 2 (7 blocks)
from modular_test_hw/_source_v5.1/ to extract exact symbols, MPNs, footprints,
and flattened pin-to-net mappings before generating the remaining 12 mikroBUS+2 modules.

Writes modular_test_hw/remaining_blocks_audit.json and prints a concise summary.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path


def get_block(txt: str, idx: int) -> str:
    depth, in_str, esc = 0, False, False
    for i in range(idx, len(txt)):
        ch = txt[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        else:
            if ch == '"':
                in_str = True
            elif ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    return txt[idx : i + 1]
    raise ValueError("Unbalanced S-expression")


def iter_blocks(txt: str, prefix: str):
    pos, n = 0, len(txt)
    while True:
        idx = txt.find(prefix, pos)
        if idx == -1:
            break
        prev_ok = (idx == 0) or (txt[idx - 1] in " \t\r\n(")
        nxt = txt[idx + len(prefix)] if (idx + len(prefix) < n) else " "
        if not (prev_ok and nxt in " \t\r\n)"):
            pos = idx + len(prefix)
            continue
        blk = get_block(txt, idx)
        yield blk
        pos = idx + len(blk)


BOARDS = [
    (
        "Board1",
        Path("modular_test_hw/_source_v5.1/Board1_Industrial_Carrier"),
        "Board1_Industrial_Carrier.kicad_sch",
        [
            "BLK0A_Main_Buck.kicad_sch",
            "BLK2_Isolated_RS485.kicad_sch",
            "BLK3_Isolated_RS232.kicad_sch",
            "BLK8_PLC_IO.kicad_sch",
            "BLK10_Isolated_Fan_Controller.kicad_sch",
        ],
    ),
    (
        "Board2",
        Path("modular_test_hw/_source_v5.1/Board2_Sensor_Mezzanine"),
        "Board2_Sensor_Mezzanine.kicad_sch",
        [
            "BLK0B_Sensor_Iso_DCDC.kicad_sch",
            "BLK4_Isolated_I2C_Mux.kicad_sch",
            "BLK5_1Wire_Master.kicad_sch",
            "BLK6_Isolated_SPI.kicad_sch",
            "BLK7_eFuse_Power_Manager.kicad_sch",
            "BLK9_TTL_IO.kicad_sch",
            "BLK11_Power_Control_Driver.kicad_sch",
        ],
    ),
]


def export_pin_map(cli: str, root_sch: Path) -> dict[str, dict[str, list[str]]]:
    with tempfile.TemporaryDirectory() as td:
        net_path = Path(td) / "flat.net"
        subprocess.run(
            [cli, "sch", "export", "netlist", "--format", "kicadsexpr", "-o", str(net_path), str(root_sch)],
            check=True,
            capture_output=True,
        )
        ntxt = net_path.read_text(encoding="utf-8")

    nets_blk = get_block(ntxt, ntxt.find("(nets"))
    pin_map: dict[str, dict[str, list[str]]] = {}
    for nblk in iter_blocks(nets_blk[len("(nets") : -1], "(net"):
        nm = re.search(r'\(name\s+"([^"]*)"\)', nblk)
        if not nm:
            continue
        net_name = nm.group(1)
        for nd in iter_blocks(nblk, "(node"):
            rm = re.search(r'\(ref\s+"([^"]+)"\)', nd)
            pm = re.search(r'\(pin\s+"([^"]+)"\)', nd)
            fm = re.search(r'\(pinfunction\s+"([^"]*)"\)', nd)
            if rm and pm:
                pin_map.setdefault(rm.group(1), {})[pm.group(1)] = [
                    fm.group(1) if fm else "",
                    net_name,
                ]
    return pin_map


def main() -> None:
    cli = shutil.which("kicad-cli") or "/usr/bin/kicad-cli"
    report = {}

    for bname, bdir, root_name, sheets in BOARDS:
        pin_map = export_pin_map(cli, bdir / root_name)
        report[bname] = {}
        for sname in sheets:
            stxt = (bdir / sname).read_text(encoding="utf-8")
            lidx = stxt.find("(lib_symbols")
            lblk = get_block(stxt, lidx)
            body = stxt[lidx + len(lblk) :]

            parts = {}
            for sblk in iter_blocks(body, "(symbol"):
                ref_m = re.search(r'\(property\s+"Reference"\s+"([^"]+)"', sblk)
                if not ref_m or ref_m.group(1).startswith("#"):
                    continue
                ref = ref_m.group(1)
                val_m = re.search(r'\(property\s+"Value"\s+"([^"]*)"', sblk)
                fp_m = re.search(r'\(property\s+"Footprint"\s+"([^"]*)"', sblk)
                mpn_m = re.search(r'\(property\s+"MPN"\s+"([^"]*)"', sblk)
                dnp_m = re.search(r'\(dnp\s+(yes|no)\)', sblk)
                parts[ref] = {
                    "val": val_m.group(1) if val_m else "",
                    "mpn": mpn_m.group(1) if mpn_m else "",
                    "fp": fp_m.group(1) if fp_m else "",
                    "dnp": (dnp_m.group(1) == "yes") if dnp_m else False,
                    "pins": pin_map.get(ref, {}),
                }

            h_labels = sorted(set(re.findall(r'\(hierarchical_label\s+"([^"]+)"', body)))
            blk_key = sname.replace(".kicad_sch", "")
            report[bname][blk_key] = {"h_labels": h_labels, "parts": parts}
            ic_refs = [r for r in sorted(parts) if r.startswith(("U", "Q", "T", "J", "L"))]
            print(f"[{bname}] {blk_key:<35} | parts={len(parts):2d} | key={','.join(ic_refs)}")
            print(f"         h_labels={h_labels}")

    out_json = Path("modular_test_hw/remaining_blocks_audit.json")
    out_json.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"\n[SAVED] {out_json} ({out_json.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
