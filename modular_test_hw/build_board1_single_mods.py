#!/usr/bin/env python3
"""
Generate the 3 remaining single-width (30.48 x 71.12 mm) Board 1 mikroBUS+2 modules:
  1. modular_test_hw/MOD00_BLK0A_MAIN_BUCK/  (9-36V -> 5V_MAIN 3A Buck, J10 + 0.1" bench input)
  2. modular_test_hw/MOD02_BLK2_RS485/       (Isolated RS-485 w/ ADM2587E isoPower + isolated bench power)
  3. modular_test_hw/MOD03_BLK3_RS232/       (5 kVrms Isolated RS-232 w/ UCC12050 + ISO7721 + MAX3232 + bench power)

Reads ONLY from modular_test_hw/_source_v5.1/Board1_Industrial_Carrier/Board1_Industrial_Carrier.kicad_pcb
and writes ONLY inside modular_test_hw/MOD00_*, MOD02_*, MOD03_*.
"""
from __future__ import annotations

import csv
import heapq
import json
import math
import re
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

NS = uuid.UUID("b151a91e-2026-4c8d-9e31-000203b0a3d1")

BOARD_W = 30.48  # 1.200 in (exact single-slot mikroBUS+2 width)
BOARD_H = 71.12  # 2.800 in (matches MOD01_BLK1_CAN_FD & CARRIER_3SLOT_98x98)
MOAT_Y = 35.56   # Aligns directly over CARRIER_3SLOT_98x98's 8.0 mm moat
MOAT_Y0 = 31.85
MOAT_Y1 = 39.25


def det_uuid(key: str) -> str:
    return str(uuid.uuid5(NS, key))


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


def replace_blocks(txt: str, prefix: str, fn) -> str:
    out, pos, n = [], 0, len(txt)
    while True:
        idx = txt.find(prefix, pos)
        if idx == -1:
            out.append(txt[pos:])
            break
        prev_ok = (idx == 0) or (txt[idx - 1] in " \t\r\n(")
        nxt = txt[idx + len(prefix)] if (idx + len(prefix) < n) else " "
        if not (prev_ok and nxt in " \t\r\n)"):
            out.append(txt[pos : idx + len(prefix)])
            pos = idx + len(prefix)
            continue
        blk = get_block(txt, idx)
        out.append(txt[pos:idx])
        out.append(fn(blk))
        pos = idx + len(blk)
    return "".join(out)


def verify_sexp_balance(txt: str, label: str) -> None:
    depth, in_str, esc = 0, False, False
    for ch in txt:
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
                if depth < 0:
                    raise ValueError(f"{label}: negative S-expr depth")
    if depth != 0 or in_str:
        raise ValueError(f"{label}: unbalanced S-expr (depth={depth}, in_str={in_str})")


def kicad_rot(lx: float, ly: float, rot_deg: float) -> tuple[float, float]:
    rad = math.radians(rot_deg)
    c, s = math.cos(rad), math.sin(rad)
    return (lx * c + ly * s, -lx * s + ly * c)


# ==============================================================================
# 1. MODULE SPECIFICATIONS (EXACT PINOUTS FROM _source_v5.1 NETLIST AUDIT)
# ==============================================================================
MODULES = [
    # --------------------------------------------------------------------------
    # MODULE 00: BLK0A Main 24V -> 5V_MAIN (3A) Synchronous Buck
    # --------------------------------------------------------------------------
    dict(
        proj="MOD00_BLK0A_MAIN_BUCK",
        title="MOD00_BLK0A_MAIN_BUCK — 9-36V to 5V_MAIN (3A) Buck Module (mikroBUS+2)",
        comment="Dual +5V / Triple GND Pins | BAT54WS Host EN Clamp | Parallel 0.1in 24V Bench Header",
        bom_block="MOD00_BLK0A",
        has_moat=False,
        iso_class=None,
        dru_min_mm=None,
        dom_iso_nets=set(),
        plane_nets={"GND_SOC", "VCC_3V3"},
        power_routed_nets={"5V_MAIN", "VIN_RAW", "VIN_FUSED", "VIN_PROT", "BUCK_SW"},
        silk_title="MOD00 BLK0A 24V->5V BUCK",
        banners=[
            (25.40, 20.32, "MOD00_BLK0A_MAIN_BUCK — 9-36V to 5V_MAIN (3A) Buck | mikroBUS+2"),
            (25.40, 33.02, "ZONE 1: mikroBUS+2 HOST PLUG & PROTECTED ENABLE / IGN JUMPERS"),
            (139.70, 33.02, "ZONE 2: LMR33630ADDAR 3A BUCK STAGE & 9-36V INPUT PROTECTION"),
        ],
        parts=[
            dict(
                ref="J_HOST_L", val="mikroBUS+2 Left", mpn="61301011121",
                fp="Connector_PinHeader_2.54mm:PinHeader_1x10_P2.54mm_Vertical",
                gen_fp=("hdr", 1, 10), lib_id="MOD:Conn_01x10",
                desc="mikroBUS+2 Left Header 1x10 (L1=PG_5V_MAIN, L2=BUCK_EN, L7=3V3, L9=+5V out, L8/L10=GND)",
                pins={
                    "1": ("L1_AN", "PG_5V_MAIN"), "2": ("L2_RST", "HOST_BUCK_EN"),
                    "3": ("L3_CS", "NC_L3"), "4": ("L4_SCK", "NC_L4"),
                    "5": ("L5_MISO", "NC_L5"), "6": ("L6_MOSI", "NC_L6"),
                    "7": ("L7_3V3", "VCC_3V3"), "8": ("L8_GND", "GND_SOC"),
                    "9": ("L9_5V", "5V_MAIN"), "10": ("L10_GND", "GND_SOC"),
                },
                sch=(45.72, 71.12), pcb=(3.81, 15.24, 0),
            ),
            dict(
                ref="J_HOST_R", val="mikroBUS Right", mpn="61300811121",
                fp="Connector_PinHeader_2.54mm:PinHeader_1x08_P2.54mm_Vertical",
                gen_fp=("hdr", 1, 8), lib_id="MOD:Conn_01x08",
                desc="mikroBUS+2 Right Header 1x8 (R1=Opt IGN_SENSE via J13, R7=+5V out, R8=GND)",
                pins={
                    "1": ("R1_PWM", "HOST_IGN_OUT"), "2": ("R2_INT", "NC_R2"),
                    "3": ("R3_RX", "NC_R3"), "4": ("R4_TX", "NC_R4"),
                    "5": ("R5_SCL", "NC_R5"), "6": ("R6_SDA", "NC_R6"),
                    "7": ("R7_5V", "5V_MAIN"), "8": ("R8_GND", "GND_SOC"),
                },
                sch=(45.72, 139.70), pcb=(26.67, 12.70, 0),
            ),
            dict(
                ref="J12", val="BUCK_EN 1x3", mpn="61300311121",
                fp="Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical",
                gen_fp=("hdr", 1, 3), lib_id="MOD:Conn_BuckEN",
                desc="Buck Enable: Open = Auto-ON (R10 to VIN); 1-2 = Host L2 Pull-Low (via D13); 2-3 = Force OFF",
                pins={"1": ("HOST_EN", "BUCK_EN_DIODE"), "2": ("BUCK_EN", "BUCK_EN"), "3": ("OFF_GND", "GND_SOC")},
                sch=(96.52, 55.88), pcb=(10.80, 5.08, 90),
            ),
            dict(
                ref="D13", val="BAT54WS", mpn="BAT54WS",
                fp="Diode_SMD:D_SOD-323",
                gen_fp=("sod323",), lib_id="MOD:BAT54WS",
                desc="Schottky Blocking Diode (protects 3.3V host L2_RST from 24V R10 pull-up on U10.EN)",
                pins={"1": ("K", "HOST_BUCK_EN"), "2": ("A", "BUCK_EN_DIODE")},
                sch=(96.52, 81.28), pcb=(10.80, 9.40, 0),
            ),
            dict(
                ref="J13", val="IGN_TAP 1x2", mpn="61300211121",
                fp="Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical",
                gen_fp=("hdr", 1, 2), lib_id="MOD:Conn_IgnTap",
                desc="3.3V Zener-Clamped 24V Input Presence Tap (Open = probe Pin 1; Closed = route to R1_PWM)",
                pins={"1": ("IGN_SNS", "IGN_SENSE"), "2": ("R1_PWM", "HOST_IGN_OUT")},
                sch=(96.52, 104.14), pcb=(20.32, 5.08, 90),
            ),
            dict(
                ref="R11", val="100k", mpn="RC0603FR-07100KL",
                fp="Resistor_SMD:R_0603_1608Metric", src_fp_ref="R10", lib_id="MOD:R",
                desc="Local 100k pull-up to VCC_3V3 for open-drain PG_5V_MAIN",
                pins={"1": ("1", "VCC_3V3"), "2": ("2", "PG_5V_MAIN")},
                sch=(96.52, 127.00), pcb=(10.80, 13.46, "AUTO_HORIZ"),
            ),
            dict(
                ref="C18", val="0.1uF", mpn="GRM188R71E104KA01D",
                fp="Capacitor_SMD:C_0603_1608Metric", src_fp_ref="C17", lib_id="MOD:C",
                desc="Host VCC_3V3 local HF bypass cap",
                pins={"1": ("1", "VCC_3V3"), "2": ("2", "GND_SOC")},
                sch=(96.52, 144.78), pcb=(10.80, 17.78, "AUTO_HORIZ"),
            ),
            dict(
                ref="J11", val="BENCH_24V 1x2", mpn="61300211121",
                fp="Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical",
                gen_fp=("hdr", 1, 2), lib_id="MOD:Conn_Bench24V",
                desc="Parallel 0.1in 9-36V Bench Supply Input Header (1=VIN+, 2=GND_SOC)",
                pins={"1": ("VIN_PLUS", "VIN_RAW"), "2": ("GND_SOC", "GND_SOC")},
                sch=(96.52, 167.64), pcb=(21.59, 61.60, 90),
            ),
            # --- Original 20 BLK0A Components ---
            dict(
                ref="J10", val="9-36V DC In", mpn="1757242",
                fp="Connector_Phoenix_MSTB:PhoenixContact_MSTBA_2,5_2-G-5,08_1x02_P5.08mm_Horizontal",
                src_fp_ref="J10", lib_id="MOD:MSTBA_1x02",
                desc="2-Pin 5.08mm Right-Angle Pluggable 9-36V Input Header (Phoenix MSTBA 2,5/ 2-G-5,08)",
                pins={"1": ("VIN+", "VIN_RAW"), "2": ("GND", "GND_SOC")},
                sch=(154.94, 55.88), pcb=(10.80, 61.60, "AUTO_MSTBA"),
            ),
            dict(
                ref="F10", val="3A 60V Fuse", mpn="0451003.MRL",
                fp="Fuse:Fuse_1812_4532Metric", src_fp_ref="F10", lib_id="MOD:FUSE",
                desc="3A 60V Fast-Acting SMD Input Fuse (1812)",
                pins={"1": ("1", "VIN_RAW"), "2": ("2", "VIN_FUSED")},
                sch=(154.94, 78.74), pcb=(16.51, 53.85, "AUTO_HORIZ"),
            ),
            dict(
                ref="D10", val="SMBJ33A", mpn="SMBJ33A",
                fp="Diode_SMD:D_SMB", src_fp_ref="D10", lib_id="MOD:D_TVS",
                desc="33V Unidirectional Input Surge TVS Diode (SMB)",
                pins={"1": ("K", "VIN_FUSED"), "2": ("A", "GND_SOC")},
                sch=(154.94, 96.52), pcb=(7.62, 53.85, "AUTO_HORIZ"),
            ),
            dict(
                ref="D11", val="SS56 (60V 5A)", mpn="SS56-E3/57T",
                fp="Diode_SMD:D_SMC", src_fp_ref="D11", lib_id="MOD:D_SCHOTTKY",
                desc="60V 5A Reverse-Polarity Series Schottky Diode (SMC)",
                pins={"1": ("K", "VIN_PROT"), "2": ("A", "VIN_FUSED")},
                sch=(154.94, 114.30), pcb=(8.89, 45.72, "AUTO_HORIZ"),
            ),
            dict(
                ref="R14", val="100k 1%", mpn="RC0603FR-07100KL",
                fp="Resistor_SMD:R_0603_1608Metric", src_fp_ref="R14", lib_id="MOD:R",
                desc="IGN_SENSE upper divider resistor",
                pins={"1": ("1", "VIN_FUSED"), "2": ("2", "IGN_SENSE")},
                sch=(154.94, 134.62), pcb=(24.77, 51.82, "AUTO_HORIZ"),
            ),
            dict(
                ref="R15", val="15k 1%", mpn="RC0603FR-0715KL",
                fp="Resistor_SMD:R_0603_1608Metric", src_fp_ref="R15", lib_id="MOD:R",
                desc="IGN_SENSE lower divider resistor",
                pins={"1": ("1", "IGN_SENSE"), "2": ("2", "GND_SOC")},
                sch=(154.94, 152.40), pcb=(24.77, 54.61, "AUTO_HORIZ"),
            ),
            dict(
                ref="D12", val="BZT52C3V3", mpn="BZT52C3V3-7-F",
                fp="Diode_SMD:D_SOD-123", src_fp_ref="D12", lib_id="MOD:D_ZENER",
                desc="3.3V Zener Clamp on IGN_SENSE (SOD-123)",
                pins={"1": ("K", "IGN_SENSE"), "2": ("A", "GND_SOC")},
                sch=(154.94, 170.18), pcb=(24.77, 57.66, "AUTO_HORIZ"),
            ),
            dict(
                ref="C10", val="10uF 50V", mpn="GRM32ER71H106KA12L",
                fp="Capacitor_SMD:C_1210_3225Metric", src_fp_ref="C10", lib_id="MOD:C",
                desc="LMR33630 VIN ceramic input bulk cap 1 (1210)",
                pins={"1": ("1", "VIN_PROT"), "2": ("2", "GND_SOC")},
                sch=(154.94, 190.50), pcb=(20.32, 46.99, "AUTO_HORIZ"),
            ),
            dict(
                ref="C11", val="10uF 50V", mpn="GRM32ER71H106KA12L",
                fp="Capacitor_SMD:C_1210_3225Metric", src_fp_ref="C11", lib_id="MOD:C",
                desc="LMR33630 VIN ceramic input bulk cap 2 (1210)",
                pins={"1": ("1", "VIN_PROT"), "2": ("2", "GND_SOC")},
                sch=(154.94, 208.28), pcb=(26.04, 46.99, "AUTO_HORIZ"),
            ),
            dict(
                ref="C12", val="0.1uF 50V", mpn="GRM188R71H104KA93D",
                fp="Capacitor_SMD:C_0603_1608Metric", src_fp_ref="C12", lib_id="MOD:C",
                desc="LMR33630 VIN HF ceramic bypass cap",
                pins={"1": ("1", "VIN_PROT"), "2": ("2", "GND_SOC")},
                sch=(154.94, 226.06), pcb=(16.51, 42.67, "AUTO_HORIZ"),
            ),
            dict(
                ref="R10", val="100k", mpn="RC0603FR-07100KL",
                fp="Resistor_SMD:R_0603_1608Metric", src_fp_ref="R10", lib_id="MOD:R",
                desc="LMR33630 EN auto-start pull-up to VIN_PROT",
                pins={"1": ("1", "VIN_PROT"), "2": ("2", "BUCK_EN")},
                sch=(218.44, 55.88), pcb=(26.67, 40.64, "AUTO_HORIZ"),
            ),
            dict(
                ref="U10", val="LMR33630ADDAR", mpn="LMR33630ADDAR",
                fp="Package_SO:SOIC-8-1EP_3.9x4.9mm_P1.27mm_EP2.95x4.9mm",
                src_fp_ref="U10", lib_id="MOD:LMR33630",
                desc="3.8V-36V, 3A Synchronous Step-Down Converter (400 kHz, SOIC-8-1EP)",
                pins={
                    "1": ("PGND", "GND_SOC"), "2": ("VIN", "VIN_PROT"), "3": ("EN", "BUCK_EN"),
                    "4": ("PG", "PG_5V_MAIN"), "5": ("FB", "BUCK_FB"), "6": ("VCC", "BUCK_VCC"),
                    "7": ("BOOT", "BUCK_BOOT"), "8": ("SW", "BUCK_SW"), "9": ("AGND_EP", "GND_SOC"),
                },
                sch=(218.44, 91.44), pcb=(21.59, 35.56, 180),
            ),
            dict(
                ref="C13", val="0.1uF 50V", mpn="GRM188R71H104KA93D",
                fp="Capacitor_SMD:C_0603_1608Metric", src_fp_ref="C13", lib_id="MOD:C",
                desc="LMR33630 BOOT-to-SW charge pump capacitor",
                pins={"1": ("1", "BUCK_BOOT"), "2": ("2", "BUCK_SW")},
                sch=(218.44, 129.54), pcb=(14.61, 33.02, "AUTO_HORIZ"),
            ),
            dict(
                ref="C14", val="1uF 16V", mpn="GRM188R71C105KA12D",
                fp="Capacitor_SMD:C_0603_1608Metric", src_fp_ref="C14", lib_id="MOD:C",
                desc="LMR33630 internal LDO VCC bypass cap",
                pins={"1": ("1", "BUCK_VCC"), "2": ("2", "GND_SOC")},
                sch=(218.44, 147.32), pcb=(14.61, 36.83, "AUTO_HORIZ"),
            ),
            dict(
                ref="L10", val="6.8uH 4.5A", mpn="SRP6540-6R8M",
                fp="Inductor_SMD:L_Bourns_SRP6540", src_fp_ref="L10", lib_id="MOD:L",
                desc="6.8uH Shielded Power Inductor (4.5A Irms, Bourns SRP6540)",
                pins={"1": ("1", "BUCK_SW"), "2": ("2", "5V_MAIN")},
                sch=(218.44, 165.10), pcb=(8.26, 34.80, "AUTO_VERT"),
            ),
            dict(
                ref="R12", val="100k 1%", mpn="RC0603FR-07100KL",
                fp="Resistor_SMD:R_0603_1608Metric", src_fp_ref="R12", lib_id="MOD:R",
                desc="5.0V feedback upper resistor (100k 1%)",
                pins={"1": ("1", "5V_MAIN"), "2": ("2", "BUCK_FB")},
                sch=(218.44, 185.42), pcb=(14.61, 28.45, "AUTO_HORIZ"),
            ),
            dict(
                ref="R13", val="24.9k 1%", mpn="RC0603FR-0724K9L",
                fp="Resistor_SMD:R_0603_1608Metric", src_fp_ref="R13", lib_id="MOD:R",
                desc="5.0V feedback lower resistor (24.9k 1%)",
                pins={"1": ("1", "BUCK_FB"), "2": ("2", "GND_SOC")},
                sch=(218.44, 203.20), pcb=(20.96, 28.45, "AUTO_HORIZ"),
            ),
            dict(
                ref="C15", val="22uF 16V", mpn="GRM21BR61C226ME44L",
                fp="Capacitor_SMD:C_0805_2012Metric", src_fp_ref="C15", lib_id="MOD:C",
                desc="5V_MAIN output bulk capacitor 1 (0805)",
                pins={"1": ("1", "5V_MAIN"), "2": ("2", "GND_SOC")},
                sch=(279.40, 55.88), pcb=(10.80, 22.86, "AUTO_HORIZ"),
            ),
            dict(
                ref="C16", val="22uF 16V", mpn="GRM21BR61C226ME44L",
                fp="Capacitor_SMD:C_0805_2012Metric", src_fp_ref="C16", lib_id="MOD:C",
                desc="5V_MAIN output bulk capacitor 2 (0805)",
                pins={"1": ("1", "5V_MAIN"), "2": ("2", "GND_SOC")},
                sch=(279.40, 73.66), pcb=(17.15, 22.86, "AUTO_HORIZ"),
            ),
            dict(
                ref="C17", val="0.1uF", mpn="GRM188R71E104KA01D",
                fp="Capacitor_SMD:C_0603_1608Metric", src_fp_ref="C17", lib_id="MOD:C",
                desc="5V_MAIN HF output bypass capacitor",
                pins={"1": ("1", "5V_MAIN"), "2": ("2", "GND_SOC")},
                sch=(279.40, 91.44), pcb=(21.59, 22.86, "AUTO_VERT"),
            ),
        ],
    ),

    # --------------------------------------------------------------------------
    # MODULE 02: BLK2 Isolated RS-485 (ADM2587EBRWZ isoPower + Bench 3.3V Iso)
    # --------------------------------------------------------------------------
    dict(
        proj="MOD02_BLK2_RS485",
        title="MOD02_BLK2_RS485 — Isolated RS-485 Module (ADM2587E isoPower + Bench Power, mikroBUS+2)",
        comment="Default Carrier Slot 2 (UART0 + BCM17 DE) | 7.5 mm SOIC-20W Barrier | Isolated 3.3V Bench Tap",
        bom_block="MOD02_BLK2",
        has_moat=True,
        iso_class="DOM_485",
        dru_min_mm=7.45,
        dom_iso_nets={
            "GND_485", "3V3_485", "VISO_RAW", "VISO_FILT", "3V3_EXT_485",
            "RS485_A_INT", "RS485_B_INT", "RS485_A_BUS", "RS485_B_BUS", "TERM_485",
        },
        plane_nets={"GND_SOC", "VCC_3V3", "GND_485", "3V3_485"},
        power_routed_nets={"VCC_485_SW", "VISO_RAW", "VISO_FILT", "3V3_EXT_485"},
        silk_title="MOD02 BLK2 ISO RS-485",
        banners=[
            (25.40, 20.32, "MOD02_BLK2_RS485 — Isolated RS-485 (ADM2587E isoPower) | mikroBUS+2"),
            (25.40, 33.02, "ZONE 1: mikroBUS+2 HOST INTERFACE & TPS22918 LOAD SWITCH (DOM_HOST)"),
            (139.70, 33.02, "ZONE 2: ADM2587EBRWZ BARRIER, BENCH 3.3V_ISO & RS-485 FIELD (DOM_485)"),
        ],
        parts=[
            dict(
                ref="J_HOST_L", val="mikroBUS+2 Left", mpn="61301011121",
                fp="Connector_PinHeader_2.54mm:PinHeader_1x10_P2.54mm_Vertical",
                gen_fp=("hdr", 1, 10), lib_id="MOD:Conn_01x10",
                desc="mikroBUS+2 Left Header 1x10 (L2=RS485_DE, L7=3V3, L8/L10=GND, L9/L10 keying)",
                pins={
                    "1": ("L1_AN", "NC_L1"), "2": ("L2_RST", "EXPI_RS485_DE"),
                    "3": ("L3_CS", "NC_L3"), "4": ("L4_SCK", "NC_L4"),
                    "5": ("L5_MISO", "NC_L5"), "6": ("L6_MOSI", "NC_L6"),
                    "7": ("L7_3V3", "VCC_3V3"), "8": ("L8_GND", "GND_SOC"),
                    "9": ("L9_5V", "NC_L9"), "10": ("L10_GND", "GND_SOC"),
                },
                sch=(45.72, 71.12), pcb=(3.81, 15.24, 0),
            ),
            dict(
                ref="J_HOST_R", val="mikroBUS Right", mpn="61300811121",
                fp="Connector_PinHeader_2.54mm:PinHeader_1x08_P2.54mm_Vertical",
                gen_fp=("hdr", 1, 8), lib_id="MOD:Conn_01x08",
                desc="mikroBUS+2 Right Header 1x8 (R1=Opt 485_EN, R3=RS485_RX, R4=RS485_TX, R8=GND)",
                pins={
                    "1": ("R1_PWM", "HOST_485_EN"), "2": ("R2_INT", "NC_R2"),
                    "3": ("R3_RX", "EXPI_RS485_RX"), "4": ("R4_TX", "EXPI_RS485_TX"),
                    "5": ("R5_SCL", "NC_R5"), "6": ("R6_SDA", "NC_R6"),
                    "7": ("R7_5V", "NC_R7"), "8": ("R8_GND", "GND_SOC"),
                },
                sch=(45.72, 139.70), pcb=(26.67, 12.70, 0),
            ),
            dict(
                ref="C211", val="10uF 16V", mpn="GRM21BR71C106KE15L",
                fp="Capacitor_SMD:C_0805_2012Metric", src_fp_ref="C205", lib_id="MOD:C",
                desc="Host VCC_3V3 entry bulk capacitor",
                pins={"1": ("1", "VCC_3V3"), "2": ("2", "GND_SOC")},
                sch=(45.72, 185.42), pcb=(10.80, 4.06, "AUTO_HORIZ"),
            ),
            dict(
                ref="J203", val="485_EN 1x3", mpn="61300311121",
                fp="Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical",
                gen_fp=("hdr", 1, 3), lib_id="MOD:Conn_485EN",
                desc="TPS22918 Enable: Open = Default ON (R201); 1-2 = Host R1_PWM; 2-3 = Force OFF (Bench Power)",
                pins={"1": ("HOST_EN", "HOST_485_EN"), "2": ("RS485_EN", "RS485_EN"), "3": ("OFF_GND", "GND_SOC")},
                sch=(96.52, 55.88), pcb=(19.05, 8.38, 90),
            ),
            dict(
                ref="J204", val="ISO_3V3_SRC 1x3", mpn="61300311121",
                fp="Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical",
                gen_fp=("hdr", 1, 3), lib_id="MOD:Conn_Iso3V3Src",
                desc="Isolated 3.3V Source: 1-2 = ADM2587E VISOOUT (via FB201); 2-3 = Bench J205; Open = Ammeter",
                pins={"1": ("VISO_FILT", "VISO_FILT"), "2": ("3V3_485", "3V3_485"), "3": ("EXT_3V3", "3V3_EXT_485")},
                sch=(218.44, 55.88), pcb=(7.62, 48.26, 90),
            ),
            dict(
                ref="J205", val="BENCH_3V3_ISO 1x2", mpn="61300211121",
                fp="Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical",
                gen_fp=("hdr", 1, 2), lib_id="MOD:Conn_Bench3V3Iso",
                desc="External Isolated 3.3V Bench Input Header (1=+3V3_EXT_485, 2=GND_485)",
                pins={"1": ("3V3_EXT", "3V3_EXT_485"), "2": ("GND_485", "GND_485")},
                sch=(218.44, 83.82), pcb=(6.35, 52.83, 90),
            ),
            # --- Original 28 BLK2 Components ---
            dict(
                ref="R201", val="10k", mpn="RC0603FR-0710KL",
                fp="Resistor_SMD:R_0603_1608Metric", src_fp_ref="R201", lib_id="MOD:R",
                desc="RS485_EN default-ON pull-up",
                pins={"1": ("1", "VCC_3V3"), "2": ("2", "RS485_EN")},
                sch=(96.52, 83.82), pcb=(10.80, 8.38, "AUTO_HORIZ"),
            ),
            dict(
                ref="C201", val="1uF 16V", mpn="GRM188R71C105KA12D",
                fp="Capacitor_SMD:C_0603_1608Metric", src_fp_ref="C201", lib_id="MOD:C",
                desc="U201 VIN bypass capacitor",
                pins={"1": ("1", "VCC_3V3"), "2": ("2", "GND_SOC")},
                sch=(96.52, 101.60), pcb=(17.78, 4.06, "AUTO_HORIZ"),
            ),
            dict(
                ref="U201", val="TPS22918DBVR", mpn="TPS22918DBVR",
                fp="Package_TO_SOT_SMD:SOT-23-6", src_fp_ref="U201", lib_id="MOD:TPS22918",
                desc="5.5V 2A Slew-Rate Controlled Load Switch for ADM2587E isoPower",
                pins={
                    "1": ("VIN", "VCC_3V3"), "2": ("GND", "GND_SOC"), "3": ("ON", "RS485_EN"),
                    "4": ("CT", "U201_CT"), "5": ("QOD", "VCC_485_SW"), "6": ("VOUT", "VCC_485_SW"),
                },
                sch=(96.52, 127.00), pcb=(11.43, 13.46, 0),
            ),
            dict(
                ref="C200", val="1nF 50V", mpn="GRM188R71H102KA01D",
                fp="Capacitor_SMD:C_0603_1608Metric", src_fp_ref="C200", lib_id="MOD:C",
                desc="U201 soft-start slew-rate CT capacitor",
                pins={"1": ("1", "U201_CT"), "2": ("2", "GND_SOC")},
                sch=(96.52, 154.94), pcb=(17.78, 13.46, "AUTO_HORIZ"),
            ),
            dict(
                ref="C202", val="1uF 16V", mpn="GRM188R71C105KA12D",
                fp="Capacitor_SMD:C_0603_1608Metric", src_fp_ref="C202", lib_id="MOD:C",
                desc="U201 VOUT bypass capacitor",
                pins={"1": ("1", "VCC_485_SW"), "2": ("2", "GND_SOC")},
                sch=(96.52, 172.72), pcb=(10.16, 18.54, "AUTO_HORIZ"),
            ),
            dict(
                ref="C203", val="10nF", mpn="GRM188R71H103KA01D",
                fp="Capacitor_SMD:C_0603_1608Metric", src_fp_ref="C203", lib_id="MOD:C",
                desc="U202 VCC_LOG HF bypass capacitor",
                pins={"1": ("1", "VCC_485_SW"), "2": ("2", "GND_SOC")},
                sch=(96.52, 190.50), pcb=(9.53, 27.18, "AUTO_HORIZ"),
            ),
            dict(
                ref="C204", val="0.1uF", mpn="GRM188R71E104KA01D",
                fp="Capacitor_SMD:C_0603_1608Metric", src_fp_ref="C204", lib_id="MOD:C",
                desc="U202 VCC_LOG 0.1uF bypass capacitor",
                pins={"1": ("1", "VCC_485_SW"), "2": ("2", "GND_SOC")},
                sch=(96.52, 208.28), pcb=(14.61, 27.18, "AUTO_HORIZ"),
            ),
            dict(
                ref="C205", val="10uF 16V", mpn="GRM21BR71C106KE15L",
                fp="Capacitor_SMD:C_0805_2012Metric", src_fp_ref="C205", lib_id="MOD:C",
                desc="U202 VCC_ISO reservoir bulk capacitor",
                pins={"1": ("1", "VCC_485_SW"), "2": ("2", "GND_SOC")},
                sch=(96.52, 226.06), pcb=(16.51, 18.54, "AUTO_HORIZ"),
            ),
            dict(
                ref="C206", val="0.1uF", mpn="GRM188R71E104KA01D",
                fp="Capacitor_SMD:C_0603_1608Metric", src_fp_ref="C206", lib_id="MOD:C",
                desc="U202 VCC_ISO HF bypass capacitor",
                pins={"1": ("1", "VCC_485_SW"), "2": ("2", "GND_SOC")},
                sch=(96.52, 243.84), pcb=(19.69, 27.18, "AUTO_HORIZ"),
            ),
            dict(
                ref="R202", val="100R", mpn="RC0603FR-07100RL",
                fp="Resistor_SMD:R_0603_1608Metric", src_fp_ref="R202", lib_id="MOD:R",
                desc="RS485_TX series damping resistor",
                pins={"1": ("1", "EXPI_RS485_TX"), "2": ("2", "U202_TXD")},
                sch=(154.94, 55.88), pcb=(21.59, 20.32, "AUTO_HORIZ"),
            ),
            dict(
                ref="R203", val="10k", mpn="RC0603FR-0710KL",
                fp="Resistor_SMD:R_0603_1608Metric", src_fp_ref="R203", lib_id="MOD:R",
                desc="U202 TxD idle-high pull-up",
                pins={"1": ("1", "VCC_485_SW"), "2": ("2", "U202_TXD")},
                sch=(154.94, 73.66), pcb=(21.59, 23.37, "AUTO_HORIZ"),
            ),
            dict(
                ref="R204", val="33R", mpn="RC0603FR-0733RL",
                fp="Resistor_SMD:R_0603_1608Metric", src_fp_ref="R204", lib_id="MOD:R",
                desc="RS485_RX series damping resistor",
                pins={"1": ("1", "EXPI_RS485_RX"), "2": ("2", "U202_RXD")},
                sch=(154.94, 91.44), pcb=(21.59, 17.27, "AUTO_HORIZ"),
            ),
            dict(
                ref="R205", val="100R", mpn="RC0603FR-07100RL",
                fp="Resistor_SMD:R_0603_1608Metric", src_fp_ref="R205", lib_id="MOD:R",
                desc="RS485_DE series damping resistor",
                pins={"1": ("1", "EXPI_RS485_DE"), "2": ("2", "U202_DE")},
                sch=(154.94, 109.22), pcb=(10.80, 22.86, "AUTO_HORIZ"),
            ),
            dict(
                ref="R206", val="10k", mpn="RC0603FR-0710KL",
                fp="Resistor_SMD:R_0603_1608Metric", src_fp_ref="R206", lib_id="MOD:R",
                desc="RS485_DE default-receive pull-down",
                pins={"1": ("1", "U202_DE"), "2": ("2", "GND_SOC")},
                sch=(154.94, 127.00), pcb=(16.00, 22.86, "AUTO_HORIZ"),
            ),
            dict(
                ref="U202", val="ADM2587EBRWZ", mpn="ADM2587EBRWZ",
                fp="Package_SO:SOIC-20W_7.5x12.8mm_P1.27mm", src_fp_ref="U202", lib_id="MOD:ADM2587E",
                desc="2.5 kVrms Signal & Power Isolated RS-485/RS-422 Transceiver (+/-15kV ESD, SOIC-20W)",
                pins={
                    "1": ("GND1", "GND_SOC"), "2": ("VCC_LOG", "VCC_485_SW"), "3": ("GND1", "GND_SOC"),
                    "4": ("RxD", "U202_RXD"), "5": ("~{RE}", "U202_DE"), "6": ("DE", "U202_DE"),
                    "7": ("TxD", "U202_TXD"), "8": ("VCC_ISO", "VCC_485_SW"), "9": ("GND1", "GND_SOC"),
                    "10": ("GND1", "GND_SOC"), "11": ("GND2", "GND_485"), "12": ("VISOOUT", "VISO_RAW"),
                    "13": ("Y", "RS485_A_INT"), "14": ("GND2", "GND_485"), "15": ("Z", "RS485_B_INT"),
                    "16": ("GND2", "GND_485"), "17": ("B", "RS485_B_INT"), "18": ("A", "RS485_A_INT"),
                    "19": ("VISOIN", "3V3_485"), "20": ("GND2", "GND_485"),
                },
                sch=(154.94, 185.42), pcb=(15.24, MOAT_Y, "AUTO_BARRIER"),
            ),
            dict(
                ref="C207", val="10uF 16V", mpn="GRM21BR71C106KE15L",
                fp="Capacitor_SMD:C_0805_2012Metric", src_fp_ref="C207", lib_id="MOD:C",
                desc="U202 VISOOUT bulk capacitor",
                pins={"1": ("1", "VISO_RAW"), "2": ("2", "GND_485")},
                sch=(218.44, 106.68), pcb=(26.42, 43.94, "AUTO_HORIZ"),
            ),
            dict(
                ref="C208", val="0.1uF", mpn="GRM188R71E104KA01D",
                fp="Capacitor_SMD:C_0603_1608Metric", src_fp_ref="C208", lib_id="MOD:C",
                desc="U202 VISOOUT HF bypass capacitor",
                pins={"1": ("1", "VISO_RAW"), "2": ("2", "GND_485")},
                sch=(218.44, 124.46), pcb=(22.10, 43.94, "AUTO_HORIZ"),
            ),
            dict(
                ref="FB201", val="600R @ 100MHz", mpn="BLM18PG601SN1D",
                fp="Inductor_SMD:L_0603_1608Metric", src_fp_ref="FB201", lib_id="MOD:FB",
                desc="isoPower VISOOUT ferrite bead filter",
                pins={"1": ("1", "VISO_RAW"), "2": ("2", "VISO_FILT")},
                sch=(218.44, 142.24), pcb=(18.03, 43.94, "AUTO_HORIZ"),
            ),
            dict(
                ref="C209", val="0.1uF", mpn="GRM188R71E104KA01D",
                fp="Capacitor_SMD:C_0603_1608Metric", src_fp_ref="C209", lib_id="MOD:C",
                desc="U202 VISOIN 0.1uF bypass capacitor",
                pins={"1": ("1", "3V3_485"), "2": ("2", "GND_485")},
                sch=(218.44, 160.02), pcb=(8.89, 43.94, "AUTO_HORIZ"),
            ),
            dict(
                ref="C210", val="10nF", mpn="GRM188R71H103KA01D",
                fp="Capacitor_SMD:C_0603_1608Metric", src_fp_ref="C210", lib_id="MOD:C",
                desc="U202 VISOIN 10nF HF bypass capacitor",
                pins={"1": ("1", "3V3_485"), "2": ("2", "GND_485")},
                sch=(218.44, 177.80), pcb=(13.46, 43.94, "AUTO_HORIZ"),
            ),
            dict(
                ref="R207", val="560R", mpn="RC0603FR-07560RL",
                fp="Resistor_SMD:R_0603_1608Metric", src_fp_ref="R207", lib_id="MOD:R",
                desc="RS-485 A fail-safe pull-up resistor",
                pins={"1": ("1", "3V3_485"), "2": ("2", "RS485_A_INT")},
                sch=(279.40, 55.88), pcb=(14.61, 47.75, "AUTO_HORIZ"),
            ),
            dict(
                ref="R208", val="560R", mpn="RC0603FR-07560RL",
                fp="Resistor_SMD:R_0603_1608Metric", src_fp_ref="R208", lib_id="MOD:R",
                desc="RS-485 B fail-safe pull-down resistor",
                pins={"1": ("1", "RS485_B_INT"), "2": ("2", "GND_485")},
                sch=(279.40, 73.66), pcb=(14.61, 50.80, "AUTO_HORIZ"),
            ),
            dict(
                ref="R209", val="120R 1%", mpn="ERJ-6ENF1200V",
                fp="Resistor_SMD:R_0805_2012Metric", src_fp_ref="R209", lib_id="MOD:R",
                desc="120 Ohm RS-485 bus termination resistor (0805)",
                pins={"1": ("1", "RS485_A_INT"), "2": ("2", "TERM_485")},
                sch=(279.40, 91.44), pcb=(20.32, 48.26, "AUTO_HORIZ"),
            ),
            dict(
                ref="J201", val="120R Term", mpn="61300211121",
                fp="Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical", src_fp_ref="J201", lib_id="MOD:Conn_01x02",
                desc="Optional 120 Ohm RS-485 termination jumper",
                pins={"1": ("1", "TERM_485"), "2": ("2", "RS485_B_INT")},
                sch=(279.40, 114.30), pcb=(25.40, 49.53, "AUTO_VERT"),
            ),
            dict(
                ref="R210", val="10R Pulse-Proof", mpn="ERJ-6GEYJ100V",
                fp="Resistor_SMD:R_0805_2012Metric", src_fp_ref="R210", lib_id="MOD:R",
                desc="RS-485 A 10 Ohm surge coordination resistor",
                pins={"1": ("1", "RS485_A_INT"), "2": ("2", "RS485_A_BUS")},
                sch=(279.40, 137.16), pcb=(13.97, 54.61, "AUTO_HORIZ"),
            ),
            dict(
                ref="R211", val="10R Pulse-Proof", mpn="ERJ-6GEYJ100V",
                fp="Resistor_SMD:R_0805_2012Metric", src_fp_ref="R211", lib_id="MOD:R",
                desc="RS-485 B 10 Ohm surge coordination resistor",
                pins={"1": ("1", "RS485_B_INT"), "2": ("2", "RS485_B_BUS")},
                sch=(279.40, 154.94), pcb=(19.69, 54.61, "AUTO_HORIZ"),
            ),
            dict(
                ref="D201", val="SM712-02HTG", mpn="SM712-02HTG",
                fp="Package_TO_SOT_SMD:SOT-23", src_fp_ref="D201", lib_id="MOD:SM712",
                desc="Asymmetric -7V/+12V RS-485 ESD/TVS Protection Diode (SOT-23)",
                pins={"1": ("IO1_A", "RS485_A_BUS"), "2": ("IO2_B", "RS485_B_BUS"), "3": ("GND", "GND_485")},
                sch=(279.40, 177.80), pcb=(25.40, 54.86, 0),
            ),
            dict(
                ref="J202", val="3-Pin RS-485", mpn="1757255",
                fp="Connector_Phoenix_MSTB:PhoenixContact_MSTBA_2,5_3-G-5,08_1x03_P5.08mm_Horizontal",
                src_fp_ref="J202", lib_id="MOD:MSTBA_1x03",
                desc="3-Pin 5.08mm Right-Angle Pluggable RS-485 Header (Phoenix MSTBA 2,5/ 3-G-5,08)",
                pins={"1": ("RS485_A", "RS485_A_BUS"), "2": ("RS485_B", "RS485_B_BUS"), "3": ("GND_485", "GND_485")},
                sch=(279.40, 210.82), pcb=(15.24, 60.96, "AUTO_MSTBA"),
            ),
        ],
    ),

    # --------------------------------------------------------------------------
    # MODULE 03: BLK3 5 kVrms Isolated RS-232 (UCC12050 + ISO7721 + MAX3232)
    # --------------------------------------------------------------------------
    dict(
        proj="MOD03_BLK3_RS232",
        title="MOD03_BLK3_RS232 — 5 kVrms Isolated RS-232 Module (UCC12050 + ISO7721 + MAX3232, mikroBUS+2)",
        comment="Default Carrier Slot 3 (J_SL3_A=232) or Slot 2 (UART0) | 7.50 mm 5 kVrms Moat | Bench 3.3V_ISO",
        bom_block="MOD03_BLK3",
        has_moat=True,
        iso_class="DOM_232",
        dru_min_mm=7.45,
        dom_iso_nets={
            "GND_232", "3V3_232", "3V3_UCC_VISO", "3V3_EXT_232",
            "U302_OUTB", "U302_INA", "U303_C1P", "U303_C1N",
            "U303_C2P", "U303_C2N", "U303_VP", "U303_VN",
            "RS232_TX_BUS", "RS232_RX_BUS",
        },
        plane_nets={"GND_SOC", "VCC_3V3", "GND_232", "3V3_232"},
        power_routed_nets={"5V_MAIN", "3V3_UCC_VISO", "3V3_EXT_232"},
        silk_title="MOD03 BLK3 ISO RS-232",
        banners=[
            (25.40, 20.32, "MOD03_BLK3_RS232 — 5 kVrms Isolated RS-232 (UCC12050 + ISO7721 + MAX3232) | mikroBUS+2"),
            (25.40, 33.02, "ZONE 1: mikroBUS+2 HOST PLUG & UCC12050/ISO7721 PRIMARY (DOM_HOST)"),
            (152.40, 33.02, "ZONE 2: ISOLATED 3.3V BENCH HEADER, MAX3232EIDR & RS-232 FIELD (DOM_232)"),
        ],
        parts=[
            dict(
                ref="J_HOST_L", val="mikroBUS+2 Left", mpn="61301011121",
                fp="Connector_PinHeader_2.54mm:PinHeader_1x10_P2.54mm_Vertical",
                gen_fp=("hdr", 1, 10), lib_id="MOD:Conn_01x10",
                desc="mikroBUS+2 Left Header 1x10 (L2=232_EN, L7=3V3, L9=5V_MAIN, L8/L10=GND)",
                pins={
                    "1": ("L1_AN", "NC_L1"), "2": ("L2_RST", "HOST_232_EN"),
                    "3": ("L3_CS", "NC_L3"), "4": ("L4_SCK", "NC_L4"),
                    "5": ("L5_MISO", "NC_L5"), "6": ("L6_MOSI", "NC_L6"),
                    "7": ("L7_3V3", "VCC_3V3"), "8": ("L8_GND", "GND_SOC"),
                    "9": ("L9_5V", "5V_MAIN"), "10": ("L10_GND", "GND_SOC"),
                },
                sch=(45.72, 71.12), pcb=(3.81, 15.24, 0),
            ),
            dict(
                ref="J_HOST_R", val="mikroBUS Right", mpn="61300811121",
                fp="Connector_PinHeader_2.54mm:PinHeader_1x08_P2.54mm_Vertical",
                gen_fp=("hdr", 1, 8), lib_id="MOD:Conn_01x08",
                desc="mikroBUS+2 Right Header 1x8 (R3=RS232_RX, R4=RS232_TX, R7=5V_MAIN, R8=GND)",
                pins={
                    "1": ("R1_PWM", "NC_R1"), "2": ("R2_INT", "NC_R2"),
                    "3": ("R3_RX", "EXPI_RS232_RX"), "4": ("R4_TX", "EXPI_RS232_TX"),
                    "5": ("R5_SCL", "NC_R5"), "6": ("R6_SDA", "NC_R6"),
                    "7": ("R7_5V", "5V_MAIN"), "8": ("R8_GND", "GND_SOC"),
                },
                sch=(45.72, 139.70), pcb=(26.67, 12.70, 0),
            ),
            dict(
                ref="C313", val="10uF 16V", mpn="GRM21BR71C106KE15L",
                fp="Capacitor_SMD:C_0805_2012Metric", src_fp_ref="C301", lib_id="MOD:C",
                desc="Host VCC_3V3 entry bulk capacitor",
                pins={"1": ("1", "VCC_3V3"), "2": ("2", "GND_SOC")},
                sch=(45.72, 185.42), pcb=(11.43, 4.57, "AUTO_HORIZ"),
            ),
            dict(
                ref="J302", val="232_EN 1x3", mpn="61300311121",
                fp="Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical",
                gen_fp=("hdr", 1, 3), lib_id="MOD:Conn_232EN",
                desc="UCC12050 Enable: Open = Default ON (R301); 1-2 = Host L2_RST; 2-3 = Force OFF (Bench Power)",
                pins={"1": ("HOST_EN", "HOST_232_EN"), "2": ("UCC_EN", "UCC_232_EN"), "3": ("OFF_GND", "GND_SOC")},
                sch=(96.52, 55.88), pcb=(11.43, 11.43, 90),
            ),
            dict(
                ref="J303", val="ISO_3V3_SRC 1x3", mpn="61300311121",
                fp="Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical",
                gen_fp=("hdr", 1, 3), lib_id="MOD:Conn_Iso3V3Src",
                desc="Isolated 3.3V Source: 1-2 = UCC12050 VISO; 2-3 = External Bench J304; Open = Ammeter",
                pins={"1": ("UCC_3V3", "3V3_UCC_VISO"), "2": ("3V3_232", "3V3_232"), "3": ("EXT_3V3", "3V3_EXT_232")},
                sch=(218.44, 55.88), pcb=(7.62, 48.26, 90),
            ),
            dict(
                ref="J304", val="BENCH_3V3_ISO 1x2", mpn="61300211121",
                fp="Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical",
                gen_fp=("hdr", 1, 2), lib_id="MOD:Conn_Bench3V3Iso",
                desc="External Isolated 3.3V Bench Supply Header (1=+3V3_EXT_232, 2=GND_232)",
                pins={"1": ("3V3_EXT", "3V3_EXT_232"), "2": ("GND_232", "GND_232")},
                sch=(218.44, 83.82), pcb=(6.35, 52.83, 90),
            ),
            # --- Original 20 BLK3 Components ---
            dict(
                ref="C301", val="10uF 16V", mpn="GRM21BR71C106KE15L",
                fp="Capacitor_SMD:C_0805_2012Metric", src_fp_ref="C301", lib_id="MOD:C",
                desc="U301 VINP bulk capacitor",
                pins={"1": ("1", "5V_MAIN"), "2": ("2", "GND_SOC")},
                sch=(96.52, 83.82), pcb=(11.43, 24.13, "AUTO_HORIZ"),
            ),
            dict(
                ref="C302", val="0.1uF", mpn="GRM188R71E104KA01D",
                fp="Capacitor_SMD:C_0603_1608Metric", src_fp_ref="C302", lib_id="MOD:C",
                desc="U301 VINP HF bypass capacitor",
                pins={"1": ("1", "5V_MAIN"), "2": ("2", "GND_SOC")},
                sch=(96.52, 101.60), pcb=(17.78, 24.13, "AUTO_HORIZ"),
            ),
            dict(
                ref="C305", val="0.1uF", mpn="GRM188R71E104KA01D",
                fp="Capacitor_SMD:C_0603_1608Metric", src_fp_ref="C305", lib_id="MOD:C",
                desc="U302 VCC1 HF bypass capacitor",
                pins={"1": ("1", "VCC_3V3"), "2": ("2", "GND_SOC")},
                sch=(96.52, 119.38), pcb=(18.29, 4.57, "AUTO_HORIZ"),
            ),
            dict(
                ref="R301", val="10k", mpn="RC0603FR-0710KL",
                fp="Resistor_SMD:R_0603_1608Metric", src_fp_ref="R301", lib_id="MOD:R",
                desc="RS232_EN default-ON pull-up",
                pins={"1": ("1", "VCC_3V3"), "2": ("2", "UCC_232_EN")},
                sch=(96.52, 137.16), pcb=(11.43, 16.51, "AUTO_HORIZ"),
            ),
            dict(
                ref="R302", val="10k", mpn="RC0603FR-0710KL",
                fp="Resistor_SMD:R_0603_1608Metric", src_fp_ref="R302", lib_id="MOD:R",
                desc="RS232_TX idle-mark pull-up",
                pins={"1": ("1", "VCC_3V3"), "2": ("2", "EXPI_RS232_TX")},
                sch=(96.52, 154.94), pcb=(20.32, 15.24, "AUTO_HORIZ"),
            ),
            dict(
                ref="R303", val="33R", mpn="RC0603FR-0733RL",
                fp="Resistor_SMD:R_0603_1608Metric", src_fp_ref="R303", lib_id="MOD:R",
                desc="RS232_RX series damping resistor",
                pins={"1": ("1", "EXPI_RS232_RX"), "2": ("2", "U302_OUTA")},
                sch=(96.52, 172.72), pcb=(20.32, 19.05, "AUTO_HORIZ"),
            ),
            dict(
                ref="U301", val="UCC12050DVER", mpn="UCC12050DVER",
                fp="Package_SO:SOIC-16W_7.5x10.3mm_P1.27mm", src_fp_ref="U301", lib_id="MOD:UCC12050DVER",
                desc="500mW 5kVrms Isolated DC-DC Converter (SEL=GNDS -> 5V to 3.3V Mode)",
                pins={
                    "1": ("EN", "UCC_232_EN"), "2": ("GNDP", "GND_SOC"), "3": ("VINP", "5V_MAIN"),
                    "4": ("SYNC", "GND_SOC"), "5": ("SYNC_OK", "NC_U301_5"),
                    "6": ("NC_P6", "GND_SOC"), "7": ("NC_P7", "GND_SOC"), "8": ("NC_P8", "GND_SOC"),
                    "9": ("GNDS", "GND_232"), "10": ("NC_S10", "GND_232"), "11": ("NC_S11", "GND_232"),
                    "12": ("NC_S12", "GND_232"), "13": ("SEL", "GND_232"), "14": ("VISO", "3V3_UCC_VISO"),
                    "15": ("GNDS", "GND_232"), "16": ("GNDS", "GND_232"),
                },
                sch=(154.94, 106.68), pcb=(9.50, MOAT_Y, "AUTO_BARRIER"),
            ),
            dict(
                ref="U302", val="ISO7721DWV", mpn="ISO7721DWV",
                fp="Package_SO:SOIC-8W_7.5x5.85mm_P1.27mm", src_fp_ref="U302", lib_id="MOD:ISO7721DWV",
                desc="5 kVrms 100 Mbps Dual-Channel 1/1 Digital Isolator (SOIC-8W)",
                pins={
                    "1": ("VCC1", "VCC_3V3"), "2": ("OUTA", "U302_OUTA"),
                    "3": ("INB", "EXPI_RS232_TX"), "4": ("GND1", "GND_SOC"),
                    "5": ("GND2", "GND_232"), "6": ("OUTB", "U302_OUTB"),
                    "7": ("INA", "U302_INA"), "8": ("VCC2", "3V3_232"),
                },
                sch=(154.94, 177.80), pcb=(22.00, MOAT_Y, "AUTO_BARRIER"),
            ),
            dict(
                ref="C303", val="10uF 16V", mpn="GRM21BR71C106KE15L",
                fp="Capacitor_SMD:C_0805_2012Metric", src_fp_ref="C303", lib_id="MOD:C",
                desc="U301 VISO 3.3V bulk capacitor",
                pins={"1": ("1", "3V3_UCC_VISO"), "2": ("2", "GND_232")},
                sch=(218.44, 106.68), pcb=(6.35, 43.94, "AUTO_HORIZ"),
            ),
            dict(
                ref="C304", val="0.1uF", mpn="GRM188R71E104KA01D",
                fp="Capacitor_SMD:C_0603_1608Metric", src_fp_ref="C304", lib_id="MOD:C",
                desc="U301 VISO HF bypass capacitor",
                pins={"1": ("1", "3V3_UCC_VISO"), "2": ("2", "GND_232")},
                sch=(218.44, 124.46), pcb=(11.18, 43.94, "AUTO_HORIZ"),
            ),
            dict(
                ref="C306", val="0.1uF", mpn="GRM188R71E104KA01D",
                fp="Capacitor_SMD:C_0603_1608Metric", src_fp_ref="C306", lib_id="MOD:C",
                desc="U302 VCC2 HF bypass capacitor",
                pins={"1": ("1", "3V3_232"), "2": ("2", "GND_232")},
                sch=(218.44, 142.24), pcb=(19.81, 43.94, "AUTO_HORIZ"),
            ),
            dict(
                ref="C307", val="1uF 16V", mpn="GRM188R71C105KA12D",
                fp="Capacitor_SMD:C_0603_1608Metric", src_fp_ref="C307", lib_id="MOD:C",
                desc="U302 VCC2 bulk capacitor",
                pins={"1": ("1", "3V3_232"), "2": ("2", "GND_232")},
                sch=(218.44, 160.02), pcb=(24.64, 43.94, "AUTO_HORIZ"),
            ),
            dict(
                ref="C312", val="0.1uF", mpn="GRM188R71E104KA01D",
                fp="Capacitor_SMD:C_0603_1608Metric", src_fp_ref="C312", lib_id="MOD:C",
                desc="U303 MAX3232 VCC HF bypass capacitor",
                pins={"1": ("1", "3V3_232"), "2": ("2", "GND_232")},
                sch=(218.44, 177.80), pcb=(25.65, 47.24, "AUTO_VERT"),
            ),
            dict(
                ref="U303", val="MAX3232EIDR", mpn="MAX3232EIDR",
                fp="Package_SO:SOIC-16_3.9x9.9mm_P1.27mm", src_fp_ref="U303", lib_id="MOD:MAX3232",
                desc="3.3V Dual RS-232 Line Driver/Receiver (+/-15kV ESD, SOIC-16)",
                pins={
                    "1": ("C1+", "U303_C1P"), "2": ("V+", "U303_VP"), "3": ("C1-", "U303_C1N"),
                    "4": ("C2+", "U303_C2P"), "5": ("C2-", "U303_C2N"), "6": ("V-", "U303_VN"),
                    "7": ("DOUT2", "NC_U303_7"), "8": ("RIN2", "NC_U303_8"), "9": ("ROUT2", "NC_U303_9"),
                    "10": ("DIN2", "GND_232"), "11": ("DIN1", "U302_OUTB"), "12": ("ROUT1", "U302_INA"),
                    "13": ("RIN1", "RS232_RX_BUS"), "14": ("DOUT1", "RS232_TX_BUS"),
                    "15": ("GND", "GND_232"), "16": ("VCC", "3V3_232"),
                },
                sch=(279.40, 81.28), pcb=(19.05, 50.80, 0),
            ),
            dict(
                ref="C308", val="0.1uF 25V", mpn="GRM188R71E104KA01D",
                fp="Capacitor_SMD:C_0603_1608Metric", src_fp_ref="C308", lib_id="MOD:C",
                desc="MAX3232 C1 charge-pump flying capacitor",
                pins={"1": ("1", "U303_C1P"), "2": ("2", "U303_C1N")},
                sch=(279.40, 129.54), pcb=(13.21, 47.24, "AUTO_VERT"),
            ),
            dict(
                ref="C309", val="0.1uF 25V", mpn="GRM188R71E104KA01D",
                fp="Capacitor_SMD:C_0603_1608Metric", src_fp_ref="C309", lib_id="MOD:C",
                desc="MAX3232 C2 charge-pump flying capacitor",
                pins={"1": ("1", "U303_C2P"), "2": ("2", "U303_C2N")},
                sch=(279.40, 147.32), pcb=(13.21, 51.05, "AUTO_VERT"),
            ),
            dict(
                ref="C310", val="0.1uF 25V", mpn="GRM188R71E104KA01D",
                fp="Capacitor_SMD:C_0603_1608Metric", src_fp_ref="C310", lib_id="MOD:C",
                desc="MAX3232 V+ charge-pump storage capacitor",
                pins={"1": ("1", "U303_VP"), "2": ("2", "GND_232")},
                sch=(279.40, 165.10), pcb=(13.21, 54.86, "AUTO_HORIZ"),
            ),
            dict(
                ref="C311", val="0.1uF 25V", mpn="GRM188R71E104KA01D",
                fp="Capacitor_SMD:C_0603_1608Metric", src_fp_ref="C311", lib_id="MOD:C",
                desc="MAX3232 V- charge-pump storage capacitor",
                pins={"1": ("1", "U303_VN"), "2": ("2", "GND_232")},
                sch=(279.40, 182.88), pcb=(15.49, 43.94, "AUTO_HORIZ"),
            ),
            dict(
                ref="D301", val="TPD2E007DCKR", mpn="TPD2E007DCKR",
                fp="Package_TO_SOT_SMD:SOT-323_SC-70", src_fp_ref="D301", lib_id="MOD:TPD2E007",
                desc="2-Channel +/-14V Bidirectional RS-232 ESD Protection Array (SC-70)",
                pins={"1": ("IO1", "RS232_TX_BUS"), "2": ("IO2", "RS232_RX_BUS"), "3": ("GND", "GND_232")},
                sch=(279.40, 203.20), pcb=(25.65, 53.34, 0),
            ),
            dict(
                ref="J301", val="3-Pin RS-232", mpn="1757255",
                fp="Connector_Phoenix_MSTB:PhoenixContact_MSTBA_2,5_3-G-5,08_1x03_P5.08mm_Horizontal",
                src_fp_ref="J301", lib_id="MOD:MSTBA_1x03",
                desc="3-Pin 5.08mm Right-Angle Pluggable RS-232 Header (Phoenix MSTBA 2,5/ 3-G-5,08)",
                pins={"1": ("RS232_TX", "RS232_TX_BUS"), "2": ("RS232_RX", "RS232_RX_BUS"), "3": ("GND_232", "GND_232")},
                sch=(279.40, 233.68), pcb=(15.24, 60.96, "AUTO_MSTBA"),
            ),
        ],
    ),
]


# ==============================================================================
# 2. SCHEMATIC GENERATOR
# ==============================================================================
def build_lib_symbol(lib_id: str, ref_prefix: str, left_pins: list[tuple[str, str]], right_pins: list[tuple[str, str]]):
    unit_base = lib_id.split(":", 1)[-1]
    half_w = 8.89 if (len(left_pins) + len(right_pins) > 10) else (7.62 if (len(left_pins) + len(right_pins) > 4) else 5.08)
    pin_pos, pin_lines = {}, []

    def place_side(plist, side):
        n = len(plist)
        for i, (pnum, pname) in enumerate(plist):
            ly = round(((n - 1) / 2.0 - i) * 2.54, 4)
            if n % 2 == 0:
                ly = round(ly + 1.27, 4)
            lx, ang = (round(-half_w - 2.54, 4), 0) if side == "L" else (round(half_w + 2.54, 4), 180)
            pin_pos[pnum] = (lx, ly, side)
            pin_lines.append(
                f'      (pin passive line (at {lx:.2f} {ly:.2f} {ang}) (length 2.54)\n'
                f'        (name "{pname}" (effects (font (size 1.05 1.05))))\n'
                f'        (number "{pnum}" (effects (font (size 1.05 1.05))))\n'
                f'      )'
            )

    place_side(left_pins, "L")
    place_side(right_pins, "R")
    top_y = max([p[1] for p in pin_pos.values()] + [0.0]) + 2.54
    bot_y = min([p[1] for p in pin_pos.values()] + [0.0]) - 2.54

    sexp = (
        f'    (symbol "{lib_id}"\n'
        f'      (pin_names (offset 1.016))\n'
        f'      (exclude_from_sim no)\n'
        f'      (in_bom yes)\n'
        f'      (on_board yes)\n'
        f'      (property "Reference" "{ref_prefix}" (at 0 {top_y + 1.8:.2f} 0) (effects (font (size 1.27 1.27))))\n'
        f'      (property "Value" "{unit_base}" (at 0 {bot_y - 1.8:.2f} 0) (effects (font (size 1.27 1.27))))\n'
        f'      (property "Footprint" "" (at 0 {bot_y - 3.6:.2f} 0) (effects (font (size 1.27 1.27)) hide))\n'
        f'      (property "Datasheet" "" (at 0 {bot_y - 5.4:.2f} 0) (effects (font (size 1.27 1.27)) hide))\n'
        f'      (symbol "{unit_base}_0_1"\n'
        f'        (rectangle (start {-half_w:.2f} {top_y:.2f}) (end {half_w:.2f} {bot_y:.2f})\n'
        f'          (stroke (width 0.254) (type default)) (fill (type background)))\n'
        f'      )\n'
        f'      (symbol "{unit_base}_1_1"\n'
        + "\n".join(pin_lines) + "\n"
        f'      )\n'
        f'    )'
    )
    return sexp, pin_pos


def generate_schematic(mod: dict, out_sch: Path) -> tuple[str, dict[str, str]]:
    proj = mod["proj"]
    root_uuid = det_uuid(f"{proj}:ROOT_SCH")
    lib_defs, lib_pins = {}, {}

    for part in mod["parts"]:
        lid = part["lib_id"]
        if lid in lib_defs:
            continue
        pitems = sorted(part["pins"].items(), key=lambda kv: int(kv[0]))
        n_total = len(pitems)
        if lid in ("MOD:UCC12050DVER", "MOD:MAX3232"):
            lp = [(p, n) for p, (n, _) in pitems if int(p) <= 8]
            rp = [(p, n) for p, (n, _) in pitems if int(p) >= 9]
        elif lid == "MOD:ADM2587E":
            lp = [(p, n) for p, (n, _) in pitems if int(p) <= 10]
            rp = [(p, n) for p, (n, _) in pitems if int(p) >= 11]
        elif lid == "MOD:ISO7721DWV":
            lp = [(p, n) for p, (n, _) in pitems if int(p) <= 4]
            rp = [(p, n) for p, (n, _) in pitems if int(p) >= 5]
        elif lid == "MOD:LMR33630":
            lp = [(p, n) for p, (n, _) in pitems if int(p) in (2, 3, 4, 1, 9)]
            rp = [(p, n) for p, (n, _) in pitems if int(p) in (8, 7, 6, 5)]
        elif lid == "MOD:TPS22918":
            lp = [(p, n) for p, (n, _) in pitems if int(p) <= 3]
            rp = [(p, n) for p, (n, _) in pitems if int(p) >= 4]
        elif n_total == 2:
            lp = [(pitems[0][0], pitems[0][1][0])]
            rp = [(pitems[1][0], pitems[1][1][0])]
        else:
            lp = [(p, n) for p, (n, _) in pitems]
            rp = []
        ref_pfx = re.sub(r"[0-9_]+.*$", "", part["ref"]) or "U"
        lib_defs[lid], lib_pins[lid] = build_lib_symbol(lid, ref_pfx, lp, rp)

    sym_uuids, body_items = {}, []
    for bx, by, btxt in mod["banners"]:
        body_items.append(
            f'  (text "{btxt}" (exclude_from_sim no) (at {bx:.2f} {by:.2f} 0)\n'
            f'    (effects (font (size 2.0 2.0) bold) (justify left))\n'
            f'    (uuid "{det_uuid(f"{proj}:TXT:{btxt}")}")\n'
            f'  )'
        )

    for part in mod["parts"]:
        ref, lid = part["ref"], part["lib_id"]
        sx, sy = part["sch"]
        suuid = det_uuid(f"{proj}:SYM:{ref}")
        sym_uuids[ref] = suuid
        pmap = lib_pins[lid]
        top_y = sy - (max([p[1] for p in pmap.values()] + [0.0]) + 4.3)
        bot_y = sy - (min([p[1] for p in pmap.values()] + [0.0]) - 4.3)

        pin_uuid_lines = "\n".join(
            f'    (pin "{pnum}" (uuid "{det_uuid(f"{proj}:SYMPIN:{ref}:{pnum}")}"))'
            for pnum in sorted(part["pins"].keys(), key=int)
        )
        body_items.append(
            f'  (symbol (lib_id "{lid}") (at {sx:.2f} {sy:.2f} 0) (unit 1)\n'
            f'    (exclude_from_sim no) (in_bom yes) (on_board yes) (dnp no)\n'
            f'    (uuid "{suuid}")\n'
            f'    (property "Reference" "{ref}" (at {sx:.2f} {top_y:.2f} 0) (effects (font (size 1.27 1.27))))\n'
            f'    (property "Value" "{part["val"]}" (at {sx:.2f} {bot_y:.2f} 0) (effects (font (size 1.27 1.27))))\n'
            f'    (property "Footprint" "{part["fp"]}" (at {sx:.2f} {bot_y + 2.0:.2f} 0) (effects (font (size 1.27 1.27)) hide))\n'
            f'    (property "Datasheet" "" (at {sx:.2f} {bot_y + 3.5:.2f} 0) (effects (font (size 1.27 1.27)) hide))\n'
            f'    (property "MPN" "{part["mpn"]}" (at {sx:.2f} {bot_y + 5.0:.2f} 0) (effects (font (size 1.27 1.27)) hide))\n'
            f'    (property "Description" "{part["desc"]}" (at {sx:.2f} {bot_y + 6.5:.2f} 0) (effects (font (size 1.27 1.27)) hide))\n'
            f'{pin_uuid_lines}\n'
            f'    (instances\n'
            f'      (project "{proj}"\n'
            f'        (path "/{root_uuid}" (reference "{ref}") (unit 1))\n'
            f'      )\n'
            f'    )\n'
            f'  )'
        )

        for pnum, (_, net) in sorted(part["pins"].items(), key=lambda kv: int(kv[0])):
            lx, ly_lib, side = pmap[pnum]
            tx, ty = round(sx + lx, 4), round(sy - ly_lib, 4)
            if net.startswith("NC_"):
                body_items.append(f'  (no_connect (at {tx:.2f} {ty:.2f}) (uuid "{det_uuid(f"{proj}:NC:{ref}:{pnum}")}"))')
            else:
                ex = round(tx + (-7.62 if side == "L" else 7.62), 4)
                justify = "right" if side == "L" else "left"
                body_items.append(
                    f'  (wire (pts (xy {tx:.2f} {ty:.2f}) (xy {ex:.2f} {ty:.2f}))\n'
                    f'    (stroke (width 0) (type default)) (uuid "{det_uuid(f"{proj}:W:{ref}:{pnum}")}"))'
                )
                body_items.append(
                    f'  (label "{net}" (at {ex:.2f} {ty:.2f} 0)\n'
                    f'    (effects (font (size 1.05 1.05)) (justify {justify} bottom))\n'
                    f'    (uuid "{det_uuid(f"{proj}:LBL:{ref}:{pnum}")}")\n'
                    f'  )'
                )

    sch_txt = (
        f'(kicad_sch\n'
        f'  (version 20250114)\n'
        f'  (generator "b1_single_mod_gen")\n'
        f'  (generator_version "9.0")\n'
        f'  (uuid "{root_uuid}")\n'
        f'  (paper "A3")\n'
        f'  (title_block\n'
        f'    (title "{mod["title"]}")\n'
        f'    (rev "1.0")\n'
        f'    (comment 1 "{mod["comment"]}")\n'
        f'  )\n'
        f'  (lib_symbols\n'
        + "\n".join(lib_defs.values()) + "\n"
        f'  )\n'
        + "\n".join(body_items) + "\n"
        f'  (sheet_instances\n'
        f'    (path "/" (page "1"))\n'
        f'  )\n'
        f')\n'
    )
    verify_sexp_balance(sch_txt, out_sch.name)
    out_sch.write_text(sch_txt, encoding="utf-8")
    return root_uuid, sym_uuids


# ==============================================================================
# 3. FOOTPRINT CLONING & SYNTHESIS
# ==============================================================================
def get_fp_rot(fblk: str) -> float:
    head = re.split(r'\((?:property|fp_|pad)\b', fblk, maxsplit=1)[0]
    m = re.search(r'\(at\s+[\d\.\-]+\s+[\d\.\-]+(?:\s+([\d\.\-]+))?\)', head)
    return float(m.group(1)) if (m and m.group(1)) else 0.0


def reorient_fp_pads(fblk: str, old_frot: float, new_rot: float) -> str:
    def xf_p(pblk: str) -> str:
        def repl_at(m):
            px, py = m.group(1), m.group(2)
            old_p = float(m.group(3)) if m.group(3) else 0.0
            new_p = (old_p - old_frot + new_rot) % 360.0
            return f'(at {px} {py})' if abs(new_p) < 1e-6 else f'(at {px} {py} {new_p:g})'
        return re.sub(r'\(at\s+([\d\.\-]+)\s+([\d\.\-]+)(?:\s+([\d\.\-]+))?\)', repl_at, pblk, count=1)
    return replace_blocks(fblk, "(pad", xf_p)


def parse_local_pads(fblk: str) -> list[tuple[str, float, float, float, float, str, str, float]]:
    old_frot = get_fp_rot(fblk)
    out = []
    for pblk in iter_blocks(fblk, "(pad"):
        hm = re.match(r'\(pad\s+"([^"]*)"\s+(\S+)\s+(\S+)', pblk)
        am = re.search(r'\(at\s+([\d\.\-]+)\s+([\d\.\-]+)(?:\s+([\d\.\-]+))?\)', pblk)
        sm = re.search(r'\(size\s+([\d\.\-]+)\s+([\d\.\-]+)\)', pblk)
        dm = re.search(r'\(drill\s+([\d\.\-]+)\)', pblk)
        if not (hm and am and sm):
            continue
        pnum, ptype, pshape = hm.group(1), hm.group(2), hm.group(3)
        if not pnum:
            continue
        lx, ly = float(am.group(1)), float(am.group(2))
        old_prot = float(am.group(3)) if am.group(3) else 0.0
        local_prot = (old_prot - old_frot) % 360.0
        pw, ph = float(sm.group(1)), float(sm.group(2))
        if int(round(local_prot)) % 180 == 90:
            pw, ph = ph, pw
        dr = float(dm.group(1)) if dm else 0.0
        out.append((pnum, lx, ly, pw, ph, ptype, pshape, dr))
    return out


def synth_footprint(proj: str, fp_name: str, spec: tuple, ref: str, val: str, suuid: str, net_ids: dict[str, int], pins: dict) -> str:
    kind = spec[0]
    pads_out, silk_out = [], []
    if kind == "hdr":
        _, nx, ny = spec
        pnum = 1
        for iy in range(ny):
            for ix in range(nx):
                pstr = str(pnum)
                net = pins[pstr][1]
                net_clause = "" if net.startswith("NC_") else f' (net {net_ids[net]} "/{net}")'
                shape = "rect" if pnum == 1 else "circle"
                pads_out.append(
                    f'    (pad "{pstr}" thru_hole {shape} (at {ix*2.54:.3f} {iy*2.54:.3f}) (size 1.65 1.65) (drill 1.0)\n'
                    f'      (layers "*.Cu" "*.Mask"){net_clause} (uuid "{det_uuid(f"{proj}:PAD:{ref}:{pstr}")}"))'
                )
                pnum += 1
        x1, y1 = (nx - 1) * 2.54 + 1.27, (ny - 1) * 2.54 + 1.27
        silk_out.append(
            f'    (fp_rect (start -1.27 -1.27) (end {x1:.2f} {y1:.2f}) '
            f'(stroke (width 0.12) (type solid)) (fill none) (layer "F.Fab") (uuid "{det_uuid(f"{proj}:FAB:{ref}")}"))'
        )
    elif kind == "sod323":
        for pstr, px in (("1", -1.10), ("2", 1.10)):
            net = pins[pstr][1]
            net_clause = "" if net.startswith("NC_") else f' (net {net_ids[net]} "/{net}")'
            pads_out.append(
                f'    (pad "{pstr}" smd roundrect (at {px:.3f} 0.000) (size 0.80 0.80) (layers "F.Cu" "F.Paste" "F.Mask")\n'
                f'      (roundrect_rratio 0.2){net_clause} (uuid "{det_uuid(f"{proj}:PAD:{ref}:{pstr}")}"))'
            )
        silk_out.append(
            f'    (fp_rect (start -0.85 -0.65) (end 0.85 0.65) '
            f'(stroke (width 0.12) (type solid)) (fill none) (layer "F.Fab") (uuid "{det_uuid(f"{proj}:FAB:{ref}")}"))'
        )
    else:
        raise ValueError(f"Unknown gen_fp: {spec}")

    return (
        f'  (footprint "{fp_name}"\n'
        f'    (layer "F.Cu")\n'
        f'    (uuid "{det_uuid(f"{proj}:FP:{ref}")}")\n'
        f'    (at 0 0 0)\n'
        f'    (property "Reference" "{ref}" (at 0 -2.0 0) (layer "F.SilkS") (uuid "{det_uuid(f"{proj}:FPR:{ref}")}") (effects (font (size 0.8 0.8) (thickness 0.12))))\n'
        f'    (property "Value" "{val}" (at 0 2.0 0) (layer "F.Fab") (uuid "{det_uuid(f"{proj}:FPV:{ref}")}") (effects (font (size 0.8 0.8) (thickness 0.12))))\n'
        f'    (path "/{suuid}")\n'
        + "\n".join(silk_out) + "\n"
        + "\n".join(pads_out) + "\n"
        f'  )'
    )


def adapt_copied_footprint(proj: str, src_fblk: str, ref: str, val: str, suuid: str, net_ids: dict[str, int], pins: dict, ox: float, oy: float, rot: float) -> str:
    old_frot = get_fp_rot(src_fblk)
    fblk = reorient_fp_pads(src_fblk, old_frot, rot)
    m_at = re.search(r'\(at\s+[\d\.\-]+\s+[\d\.\-]+(?:\s+[\d\.\-]+)?\)', fblk)
    if m_at:
        fblk = fblk[: m_at.start()] + f'(at {ox:.4f} {oy:.4f} {rot:g})' + fblk[m_at.end() :]

    def xf_prop(pblk: str) -> str:
        if re.match(r'\(property\s+"Reference"\s+', pblk):
            return re.sub(r'^(\(property\s+"Reference"\s+)"[^"]*"', rf'\1"{ref}"', pblk, count=1)
        if re.match(r'\(property\s+"Value"\s+', pblk):
            return re.sub(r'^(\(property\s+"Value"\s+)"[^"]*"', rf'\1"{val}"', pblk, count=1)
        if re.match(r'\(property\s+"(?:Sheetfile|Sheetname)"', pblk):
            return ""
        return pblk

    fblk = replace_blocks(fblk, "(property", xf_prop)
    fblk = re.sub(r'(\(fp_text\s+reference\s+)"[^"]*"', rf'\1"{ref}"', fblk, count=1)
    fblk = re.sub(r'(\(fp_text\s+value\s+)"[^"]*"', rf'\1"{val}"', fblk, count=1)
    fblk = re.sub(r'\s*\((?:sheetname|sheetfile|tstamp)\s+"?[^")]*"?\)', "", fblk)
    if re.search(r'\(path\s+"[^"]*"\)', fblk):
        fblk = re.sub(r'\(path\s+"[^"]*"\)', f'(path "/{suuid}")', fblk, count=1)
    else:
        fblk = fblk[:-1] + f'\n    (path "/{suuid}")\n  )'

    def xf_pad(pblk: str) -> str:
        pm = re.match(r'\(pad\s+"([^"]*)"', pblk)
        if not pm:
            return pblk
        pnum = pm.group(1)
        pblk = re.sub(r'\s*\(net\s+\d+\s+"[^"]*"\)', "", pblk)
        pblk = re.sub(r'\s*\(uuid\s+"[^"]*"\)', "", pblk)
        net = pins.get(pnum, ("", "NC_UNK"))[1]
        net_s = "" if net.startswith("NC_") else f' (net {net_ids[net]} "/{net}")'
        return pblk[:-1] + f'{net_s} (uuid "{det_uuid(f"{proj}:PAD:{ref}:{pnum}")}"))'

    fblk = replace_blocks(fblk, "(pad", xf_pad)
    uid_ctr = [0]

    def repl_uid(_m):
        uid_ctr[0] += 1
        return f'(uuid "{det_uuid(f"{proj}:FPI:{ref}:{uid_ctr[0]}")}")'

    return re.sub(r'\(uuid\s+"[^"]+"\)', repl_uid, fblk)


def pick_rotation(fblk: str, rot_spec, lpads: list) -> float:
    if isinstance(rot_spec, (int, float)):
        return float(rot_spec)
    if rot_spec == "AUTO_BARRIER":
        p1 = next(p for p in lpads if p[0] == "1")
        plast = max(lpads, key=lambda p: int(p[0]) if p[0].isdigit() else -1)
        for cand in (270.0, 90.0, 0.0, 180.0):
            _, y1 = kicad_rot(p1[1], p1[2], cand)
            _, y2 = kicad_rot(plast[1], plast[2], cand)
            if y2 - y1 > 6.0:
                return cand
        return 270.0
    if rot_spec == "AUTO_HORIZ":
        for cand in (0.0, 90.0):
            pts = [kicad_rot(p[1], p[2], cand) for p in lpads]
            if max(p[0] for p in pts) - min(p[0] for p in pts) >= max(p[1] for p in pts) - min(p[1] for p in pts):
                return cand
        return 0.0
    if rot_spec == "AUTO_VERT":
        for cand in (0.0, 90.0):
            pts = [kicad_rot(p[1], p[2], cand) for p in lpads]
            if max(p[1] for p in pts) - min(p[1] for p in pts) >= max(p[0] for p in pts) - min(p[0] for p in pts):
                return cand
        return 90.0
    if rot_spec == "AUTO_MSTBA":
        pts_xy = re.findall(r'\((?:start|end)\s+([\d\.\-]+)\s+([\d\.\-]+)\)', fblk)
        body_pts = [(float(a), float(b)) for a, b in pts_xy]
        best_cand, best_score = 0.0, -1e9
        for cand in (0.0, 90.0, 180.0, 270.0):
            r_pads = [kicad_rot(p[1], p[2], cand) for p in lpads]
            dx = max(p[0] for p in r_pads) - min(p[0] for p in r_pads)
            dy = max(p[1] for p in r_pads) - min(p[1] for p in r_pads)
            if dx > 4.0 and dy < 0.5:
                pad_yc = sum(p[1] for p in r_pads) / len(r_pads)
                body_yc = (sum(kicad_rot(bx, by, cand)[1] for bx, by in body_pts) / len(body_pts)) if body_pts else (pad_yc + 1.0)
                if body_yc - pad_yc > best_score:
                    best_score = body_yc - pad_yc
                    best_cand = cand
        return best_cand
    return 0.0


# ==============================================================================
# 4. EUCLIDEAN-EXACT 2-LAYER A* ROUTER + PLANE VIA FANOUT
# ==============================================================================
def route_module(mod: dict, world_pads: list):
    STEP = 0.254
    NX = int(round(BOARD_W / STEP)) + 1
    NY = int(round(BOARD_H / STEP)) + 1
    has_moat = mod["has_moat"]
    plane_nets = mod["plane_nets"]
    pwr_nets = mod["power_routed_nets"]

    by_net = {}
    for item in world_pads:
        if item[2].startswith("NC_") or item[2] in plane_nets:
            continue
        by_net.setdefault(item[2], []).append(item)

    def net_span(items):
        xs = [i[3] for i in items]
        ys = [i[4] for i in items]
        return (max(xs) - min(xs)) + (max(ys) - min(ys))

    def run_pass(order_nets: list[str]):
        occ_f = [[set() for _ in range(NY)] for _ in range(NX)]
        occ_b = [[set() for _ in range(NY)] for _ in range(NX)]
        via_blk = [[set() for _ in range(NY)] for _ in range(NX)]

        def mark_rrect(grid, cx, cy, hw, hh, r, tag):
            gx0 = max(0, int(math.ceil((cx - hw - r) / STEP)))
            gx1 = min(NX - 1, int(math.floor((cx + hw + r) / STEP)))
            gy0 = max(0, int(math.ceil((cy - hh - r) / STEP)))
            gy1 = min(NY - 1, int(math.floor((cy + hh + r) / STEP)))
            r2 = r * r
            for gx in range(gx0, gx1 + 1):
                dx = max(0.0, abs(gx * STEP - cx) - hw)
                for gy in range(gy0, gy1 + 1):
                    dy = max(0.0, abs(gy * STEP - cy) - hh)
                    if dx * dx + dy * dy <= r2:
                        grid[gx][gy].add(tag)

        for gx in range(NX):
            x = gx * STEP
            for gy in range(NY):
                y = gy * STEP
                if x < 0.70 or x > BOARD_W - 0.70 or y < 0.70 or y > BOARD_H - 0.70:
                    occ_f[gx][gy].add("__EDGE__")
                    occ_b[gx][gy].add("__EDGE__")
                    via_blk[gx][gy].add("__EDGE__")
                if has_moat and (MOAT_Y0 - 0.35 <= y <= MOAT_Y1 + 0.35):
                    occ_f[gx][gy].add("__MOAT__")
                    occ_b[gx][gy].add("__MOAT__")
                    via_blk[gx][gy].add("__MOAT__")

        for ref, pnum, net, wx, wy, pw, ph, ptype, pshape, dr in world_pads:
            r_pad = 0.43 if (pw >= 0.75 and ph >= 0.75) else 0.37
            if pshape == "circle":
                mark_rrect(occ_f, wx, wy, 0.0, 0.0, pw / 2 + 0.43, net)
                if ptype == "thru_hole":
                    mark_rrect(occ_b, wx, wy, 0.0, 0.0, pw / 2 + 0.43, net)
                    mark_rrect(via_blk, wx, wy, 0.0, 0.0, dr / 2 + 0.45, "__HOLE__")
                mark_rrect(via_blk, wx, wy, 0.0, 0.0, pw / 2 + 0.56, net)
            else:
                mark_rrect(occ_f, wx, wy, pw / 2, ph / 2, r_pad, net)
                if ptype == "thru_hole":
                    mark_rrect(occ_b, wx, wy, pw / 2, ph / 2, 0.43, net)
                    mark_rrect(via_blk, wx, wy, 0.0, 0.0, dr / 2 + 0.45, "__HOLE__")
                mark_rrect(via_blk, wx, wy, pw / 2, ph / 2, 0.56, net)

        segs, vias, fails, fnames = [], [], [], []

        def stub_clear_f(x1, y1, x2, y2, net):
            steps = max(4, int(math.hypot(x2 - x1, y2 - y1) / 0.12))
            for k in range(1, steps + 1):
                t = k / steps
                gx = int(round((x1 + (x2 - x1) * t) / STEP))
                gy = int(round((y1 + (y2 - y1) * t) / STEP))
                if not (1 <= gx < NX - 1 and 1 <= gy < NY - 1):
                    return False
                if any(tag != net for tag in occ_f[gx][gy]):
                    return False
            return True

        for ref, pnum, net, wx, wy, pw, ph, ptype, pshape, dr in world_pads:
            if net not in plane_nets or ptype == "thru_hole":
                continue
            pgx, pgy = int(round(wx / STEP)), int(round(wy / STEP))
            best = None
            max_r = 22 if (pw >= 2.0 or ph >= 2.0) else 18
            for r in range(3, max_r):
                for dx in range(-r, r + 1):
                    for dy in range(-r, r + 1):
                        if abs(dx) != r and abs(dy) != r:
                            continue
                        gx, gy = pgx + dx, pgy + dy
                        if not (2 <= gx < NX - 2 and 2 <= gy < NY - 2):
                            continue
                        if any(t != net for t in via_blk[gx][gy]):
                            continue
                        vx, vy = gx * STEP, gy * STEP
                        if has_moat and ((wy < MOAT_Y and vy > MOAT_Y0 - 0.55) or (wy > MOAT_Y and vy < MOAT_Y1 + 0.55)):
                            continue
                        if not stub_clear_f(wx, wy, vx, vy, net):
                            continue
                        score = math.hypot(vx - wx, vy - wy) + (0.0 if (dx == 0 or dy == 0) else 0.4)
                        if best is None or score < best[0]:
                            best = (score, vx, vy)
                if best is not None:
                    break
            if best is None:
                fails.append(f"PLANE_VIA:{ref}.{pnum}({net})")
            else:
                _, vx, vy = best
                vias.append((net, vx, vy))
                segs.append((net, "F.Cu", 0.25, wx, wy, vx, vy))
                steps = max(4, int(math.hypot(vx - wx, vy - wy) / 0.12))
                for k in range(steps + 1):
                    t = k / steps
                    sx, sy = wx + (vx - wx) * t, wy + (vy - wy) * t
                    mark_rrect(occ_f, sx, sy, 0.0, 0.0, 0.56, net)
                    mark_rrect(via_blk, sx, sy, 0.0, 0.0, 0.66, net)
                mark_rrect(occ_f, vx, vy, 0.0, 0.0, 0.74, net)
                mark_rrect(occ_b, vx, vy, 0.0, 0.0, 0.74, net)
                mark_rrect(via_blk, vx, vy, 0.0, 0.0, 0.86, net)
                mark_rrect(via_blk, vx, vy, 0.0, 0.0, 0.60, "__HOLE__")

        def can_step(l, gx, gy, net):
            g = occ_f if l == 0 else occ_b
            return all(t == net for t in g[gx][gy])

        def can_via(gx, gy, net):
            return all(t == net for t in via_blk[gx][gy]) and can_step(0, gx, gy, net) and can_step(1, gx, gy, net)

        def pad_entries(wx, wy, ptype, net):
            pgx, pgy = int(round(wx / STEP)), int(round(wy / STEP))
            layers = [0, 1] if ptype == "thru_hole" else [0]
            ent = [(l, pgx, pgy) for l in layers if can_step(l, pgx, pgy, net)]
            if not ent:
                for r in range(1, 5):
                    for dx in range(-r, r + 1):
                        for dy in range(-r, r + 1):
                            gx, gy = pgx + dx, pgy + dy
                            if 1 <= gx < NX - 1 and 1 <= gy < NY - 1:
                                for l in layers:
                                    if can_step(l, gx, gy, net):
                                        ent.append((l, gx, gy))
                    if ent:
                        break
            return ent

        def astar(src_ent, dst_ent, net):
            dst_set = set(dst_ent)
            tx = sum(d[1] for d in dst_ent) / len(dst_ent)
            ty = sum(d[2] for d in dst_ent) / len(dst_ent)
            pq, gscore, parent = [], {}, {}
            for s in src_ent:
                gscore[s] = 0.0
                heapq.heappush(pq, (abs(s[1] - tx) + abs(s[2] - ty), 0.0, s))
            while pq:
                _, gc, cur = heapq.heappop(pq)
                if gc > gscore.get(cur, 1e18):
                    continue
                if cur in dst_set:
                    path = [cur]
                    while cur in parent:
                        cur = parent[cur]
                        path.append(cur)
                    path.reverse()
                    return path
                cl, cx, cy = cur
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    nx_, ny_ = cx + dx, cy + dy
                    if not (1 <= nx_ < NX - 1 and 1 <= ny_ < NY - 1):
                        continue
                    nxt = (cl, nx_, ny_)
                    if nxt not in dst_set and not can_step(cl, nx_, ny_, net):
                        continue
                    ng = gc + 1.0 + (0.05 if (cl == 0 and dy != 0) or (cl == 1 and dx != 0) else 0.0)
                    if ng < gscore.get(nxt, 1e18):
                        gscore[nxt] = ng
                        parent[nxt] = cur
                        heapq.heappush(pq, (ng + abs(nx_ - tx) + abs(ny_ - ty), ng, nxt))
                if can_via(cx, cy, net):
                    nxt = (1 - cl, cx, cy)
                    ng = gc + 10.0
                    if ng < gscore.get(nxt, 1e18):
                        gscore[nxt] = ng
                        parent[nxt] = cur
                        heapq.heappush(pq, (ng + abs(cx - tx) + abs(cy - ty), ng, nxt))
            return None

        for net in order_nets:
            pads = by_net[net]
            w_trk = 0.40 if net in pwr_nets else 0.25
            clr_r = w_trk / 2.0 + 0.44
            connected, remaining = [pads[0]], list(pads[1:])
            while remaining:
                _, pa, pb = min(
                    ((math.hypot(a[3] - b[3], a[4] - b[4]), a, b) for a in connected for b in remaining),
                    key=lambda t: t[0],
                )
                path = astar(pad_entries(pa[3], pa[4], pa[7], net), pad_entries(pb[3], pb[4], pb[7], net), net)
                if path is None:
                    fails.append(f"ROUTE:{net}:{pa[0]}.{pa[1]}->{pb[0]}.{pb[1]}")
                    if net not in fnames:
                        fnames.append(net)
                else:
                    l0, gx0, gy0 = path[0]
                    ln, gxn, gyn = path[-1]
                    if math.hypot(pa[3] - gx0 * STEP, pa[4] - gy0 * STEP) > 0.01:
                        segs.append((net, "F.Cu" if l0 == 0 else "B.Cu", w_trk, pa[3], pa[4], gx0 * STEP, gy0 * STEP))
                    seg_start, prev_dir = path[0], None
                    for i in range(1, len(path)):
                        cl, cx, cy = path[i]
                        pl, px, py = path[i - 1]
                        if cl != pl:
                            if (pl, px, py) != seg_start:
                                segs.append((net, "F.Cu" if pl == 0 else "B.Cu", w_trk,
                                             seg_start[1] * STEP, seg_start[2] * STEP, px * STEP, py * STEP))
                            vias.append((net, cx * STEP, cy * STEP))
                            seg_start, prev_dir = (cl, cx, cy), None
                        else:
                            d = (cx - px, cy - py)
                            if prev_dir is not None and d != prev_dir:
                                segs.append((net, "F.Cu" if cl == 0 else "B.Cu", w_trk,
                                             seg_start[1] * STEP, seg_start[2] * STEP, px * STEP, py * STEP))
                                seg_start = (pl, px, py)
                            prev_dir = d
                    if path[-1] != seg_start:
                        segs.append((net, "F.Cu" if ln == 0 else "B.Cu", w_trk,
                                     seg_start[1] * STEP, seg_start[2] * STEP, gxn * STEP, gyn * STEP))
                    if math.hypot(pb[3] - gxn * STEP, pb[4] - gyn * STEP) > 0.01:
                        segs.append((net, "F.Cu" if ln == 0 else "B.Cu", w_trk, gxn * STEP, gyn * STEP, pb[3], pb[4]))
                    for i, (l, gx, gy) in enumerate(path):
                        x, y = gx * STEP, gy * STEP
                        mark_rrect(occ_f if l == 0 else occ_b, x, y, 0.0, 0.0, clr_r, net)
                        mark_rrect(via_blk, x, y, 0.0, 0.0, w_trk / 2 + 0.56, net)
                        if i > 0 and path[i - 1][0] != l:
                            mark_rrect(occ_f, x, y, 0.0, 0.0, 0.74, net)
                            mark_rrect(occ_b, x, y, 0.0, 0.0, 0.74, net)
                            mark_rrect(via_blk, x, y, 0.0, 0.0, 0.86, net)
                            mark_rrect(via_blk, x, y, 0.0, 0.0, 0.60, "__HOLE__")
                connected.append(pb)
                remaining.remove(pb)
        return segs, vias, fails, fnames

    order = sorted(by_net.keys(), key=lambda n: (net_span(by_net[n]), 0 if n in pwr_nets else 1))
    best_res = None
    for _ in range(5):
        segs, vias, fails, fnames = run_pass(order)
        if best_res is None or len(fails) < len(best_res[2]):
            best_res = (segs, vias, fails)
        if not fails:
            return segs, vias, []
        order = fnames + [n for n in order if n not in fnames]
    return best_res


# ==============================================================================
# 5. PCB, PROJECT, DRU, BOM & NC PARITY SYNC
# ==============================================================================
def make_zone(proj: str, net_id: int, net_name: str, layer: str, x0: float, y0: float, x1: float, y1: float, tag: str) -> str:
    return (
        f'  (zone (net {net_id}) (net_name "/{net_name}") (layer "{layer}") (uuid "{det_uuid(f"{proj}:Z:{tag}")}")\n'
        f'    (hatch edge 0.5)\n'
        f'    (connect_pads (clearance 0.28))\n'
        f'    (min_thickness 0.2)\n'
        f'    (filled_areas_thickness no)\n'
        f'    (fill (thermal_gap 0.3) (thermal_bridge_width 0.3))\n'
        f'    (polygon (pts (xy {x0:.2f} {y0:.2f}) (xy {x1:.2f} {y0:.2f}) (xy {x1:.2f} {y1:.2f}) (xy {x0:.2f} {y1:.2f})))\n'
        f'  )'
    )


def make_moat_keepout(proj: str) -> str:
    return (
        f'  (zone (net 0) (net_name "") (layers "F.Cu" "In1.Cu" "In2.Cu" "B.Cu") (uuid "{det_uuid(f"{proj}:KO:MOAT")}")\n'
        f'    (name "MOAT_ISO")\n'
        f'    (hatch edge 0.5)\n'
        f'    (keepout (tracks not_allowed) (vias not_allowed) (pads allowed) (copperpour not_allowed) (footprints allowed))\n'
        f'    (polygon (pts (xy 0.00 {MOAT_Y0:.2f}) (xy {BOARD_W:.2f} {MOAT_Y0:.2f}) (xy {BOARD_W:.2f} {MOAT_Y1:.2f}) (xy 0.00 {MOAT_Y1:.2f})))\n'
        f'  )'
    )


def build_project_and_dru(mod: dict, out_dir: Path, net_names: list[str]) -> None:
    proj = mod["proj"]
    classes = [
        {"bus_width": 12, "clearance": 0.2, "diff_pair_gap": 0.25, "diff_pair_via_gap": 0.25, "diff_pair_width": 0.2,
         "line_style": 0, "microvia_diameter": 0.3, "microvia_drill": 0.1, "name": "Default",
         "pcb_color": "rgba(0, 0, 0, 0.000)", "priority": 2147483647, "schematic_color": "rgba(0, 0, 0, 0.000)",
         "track_width": 0.25, "via_diameter": 0.6, "via_drill": 0.3, "wire_width": 6},
        {"bus_width": 12, "clearance": 0.2, "diff_pair_gap": 0.25, "diff_pair_via_gap": 0.25, "diff_pair_width": 0.2,
         "line_style": 0, "microvia_diameter": 0.3, "microvia_drill": 0.1, "name": "DOM_HOST",
         "pcb_color": "rgba(0, 0, 0, 0.000)", "priority": 1, "schematic_color": "rgba(0, 0, 0, 0.000)",
         "track_width": 0.25, "via_diameter": 0.6, "via_drill": 0.3, "wire_width": 6},
    ]
    iso_cls = mod["iso_class"]
    if iso_cls:
        classes.append(
            {"bus_width": 12, "clearance": 0.2, "diff_pair_gap": 0.25, "diff_pair_via_gap": 0.25, "diff_pair_width": 0.2,
             "line_style": 0, "microvia_diameter": 0.3, "microvia_drill": 0.1, "name": iso_cls,
             "pcb_color": "rgba(0, 0, 0, 0.000)", "priority": 2, "schematic_color": "rgba(0, 0, 0, 0.000)",
             "track_width": 0.25, "via_diameter": 0.6, "via_drill": 0.3, "wire_width": 6}
        )

    pro = {
        "board": {
            "design_settings": {
                "defaults": {"board_outline_line_width": 0.1, "copper_line_width": 0.25, "silk_line_width": 0.12},
                "rules": {
                    "min_clearance": 0.2,
                    "min_copper_edge_clearance": 0.35,
                    "min_hole_clearance": 0.25,
                    "min_hole_to_hole": 0.25,
                    "min_silk_clearance": 0.15,
                    "min_through_hole_diameter": 0.3,
                    "min_track_width": 0.2,
                    "min_via_annular_width": 0.125,
                    "min_via_diameter": 0.55,
                    "solder_mask_clearance": 0.0,
                    "solder_mask_min_width": 0.1,
                },
            }
        },
        "meta": {"filename": f"{proj}.kicad_pro", "version": 3},
        "net_settings": {
            "classes": classes,
            "netclass_assignments": {
                f"/{n}": (iso_cls if (iso_cls and n in mod["dom_iso_nets"]) else "DOM_HOST")
                for n in net_names
            },
        },
        "schematic": {"drawing": {"default_line_thickness": 6.0}},
    }
    (out_dir / f"{proj}.kicad_pro").write_text(json.dumps(pro, indent=2) + "\n", encoding="utf-8")

    if iso_cls and mod["dru_min_mm"]:
        dru = (
            '(version 1)\n'
            f'(rule "Galvanic_DOM_HOST_to_{iso_cls}"\n'
            f'  (constraint clearance (min {mod["dru_min_mm"]:.2f}mm))\n'
            f'  (condition "A.NetClass == \'DOM_HOST\' && B.NetClass == \'{iso_cls}\'")\n'
            ')\n'
        )
    else:
        dru = "(version 1)\n"
    (out_dir / f"{proj}.kicad_dru").write_text(dru, encoding="utf-8")


def sync_nc_nets_from_sch(mod: dict, out_dir: Path) -> int:
    proj = mod["proj"]
    sch_path = out_dir / f"{proj}.kicad_sch"
    pcb_path = out_dir / f"{proj}.kicad_pcb"
    pro_path = out_dir / f"{proj}.kicad_pro"
    cli = shutil.which("kicad-cli") or "/usr/bin/kicad-cli"
    if not Path(cli).exists():
        return 0
    with tempfile.TemporaryDirectory() as td:
        net_path = Path(td) / f"{proj}.net"
        subprocess.run(
            [cli, "sch", "export", "netlist", "--format", "kicadsexpr", "-o", str(net_path), str(sch_path)],
            check=True, capture_output=True,
        )
        ntxt = net_path.read_text(encoding="utf-8")

    nets_blk = get_block(ntxt, ntxt.find("(nets"))
    nc_map = {}
    for nblk in iter_blocks(nets_blk[len("(nets") : -1], "(net"):
        nm = re.search(r'\(name\s+"(unconnected-[^"]+)"\)', nblk)
        if not nm:
            continue
        nname = nm.group(1)
        for nd in iter_blocks(nblk, "(node"):
            rm = re.search(r'\(ref\s+"([^"]+)"\)', nd)
            pm = re.search(r'\(pin\s+"([^"]+)"\)', nd)
            if rm and pm:
                nc_map[(rm.group(1), pm.group(1))] = nname
    if not nc_map:
        return 0

    ptxt = pcb_path.read_text(encoding="utf-8")
    max_id = max(int(m) for m in re.findall(r'^\s*\(net\s+(\d+)\s+"', ptxt, flags=re.M))
    uniq_nc = sorted(set(nc_map.values()))
    nc_ids = {n: max_id + i + 1 for i, n in enumerate(uniq_nc)}

    ins = ptxt.find("\n  (footprint ")
    decls = "\n".join(f'  (net {nc_ids[n]} "{n}")' for n in uniq_nc)
    ptxt = ptxt[:ins] + "\n" + decls + ptxt[ins:]
    target_refs = {r for r, _ in nc_map}

    def xf_fp(fblk: str) -> str:
        rm = re.search(r'\(property\s+"Reference"\s+"([^"]+)"|\(fp_text\s+reference\s+"([^"]+)"', fblk)
        ref = (rm.group(1) or rm.group(2)) if rm else ""
        if ref not in target_refs:
            return fblk

        def xf_pad(pblk: str) -> str:
            pm = re.match(r'\(pad\s+"([^"]+)"', pblk)
            if not pm or (ref, pm.group(1)) not in nc_map or re.search(r'\(net\s+\d+\s+"', pblk):
                return pblk
            nname = nc_map[(ref, pm.group(1))]
            return pblk[:-1] + f' (net {nc_ids[nname]} "{nname}"))'

        return replace_blocks(fblk, "(pad", xf_pad)

    ptxt = replace_blocks(ptxt, "(footprint", xf_fp)
    verify_sexp_balance(ptxt, pcb_path.name)
    pcb_path.write_text(ptxt, encoding="utf-8")

    # Classify secondary-side NC pins (e.g., U303 DOUT2/RIN2/ROUT2) into iso_class so 7.45 mm rule holds cleanly!
    pro = json.loads(pro_path.read_text(encoding="utf-8"))
    assigns = pro["net_settings"]["netclass_assignments"]
    iso_cls = mod["iso_class"]
    iso_nc_refs = {"U303"}
    for (ref, _), nname in nc_map.items():
        assigns[nname] = iso_cls if (iso_cls and ref in iso_nc_refs) else "DOM_HOST"
    pro_path.write_text(json.dumps(pro, indent=2) + "\n", encoding="utf-8")
    return len(uniq_nc)


def build_single_module(mod: dict, src_fps: dict[str, str]) -> None:
    proj = mod["proj"]
    out_dir = Path("modular_test_hw") / proj
    out_dir.mkdir(parents=True, exist_ok=True)

    _, sym_uuids = generate_schematic(mod, out_dir / f"{proj}.kicad_sch")

    all_nets = sorted({net for p in mod["parts"] for (_, net) in p["pins"].values() if not net.startswith("NC_")})
    net_ids = {n: i + 1 for i, n in enumerate(all_nets)}

    fp_blocks, world_pads = [], []
    for p in mod["parts"]:
        ref = p["ref"]
        cx, cy, rot_spec = p["pcb"]
        if "src_fp_ref" in p:
            raw_fp = src_fps[p["src_fp_ref"]]
            lpads = parse_local_pads(raw_fp)
            rot = pick_rotation(raw_fp, rot_spec, lpads)
            rot_pts = [kicad_rot(lp[1], lp[2], rot) for lp in lpads]
            ox = cx - (min(pt[0] for pt in rot_pts) + max(pt[0] for pt in rot_pts)) / 2.0
            oy = cy - (min(pt[1] for pt in rot_pts) + max(pt[1] for pt in rot_pts)) / 2.0
            fp_blocks.append(adapt_copied_footprint(proj, raw_fp, ref, p["val"], sym_uuids[ref], net_ids, p["pins"], ox, oy, rot))
        else:
            raw_fp = synth_footprint(proj, p["fp"], p["gen_fp"], ref, p["val"], sym_uuids[ref], net_ids, p["pins"])
            lpads = parse_local_pads(raw_fp)
            rot = pick_rotation(raw_fp, rot_spec, lpads)
            rot_pts = [kicad_rot(lp[1], lp[2], rot) for lp in lpads]
            ox = cx - (min(pt[0] for pt in rot_pts) + max(pt[0] for pt in rot_pts)) / 2.0
            oy = cy - (min(pt[1] for pt in rot_pts) + max(pt[1] for pt in rot_pts)) / 2.0
            placed = reorient_fp_pads(re.sub(r'\(at 0 0 0\)', f'(at {ox:.4f} {oy:.4f} {rot:g})', raw_fp, count=1), 0.0, rot)
            fp_blocks.append(placed)

        for (pnum, lx, ly, pw, ph, ptype, pshape, dr), (rx, ry) in zip(lpads, rot_pts):
            if int(round(rot)) % 180 == 90:
                pw, ph = ph, pw
            world_pads.append((ref, pnum, p["pins"][pnum][1], ox + rx, oy + ry, pw, ph, ptype, pshape, dr))

    segments, vias, failures = route_module(mod, world_pads)
    if failures:
        raise RuntimeError(f"{proj}: Routing incomplete ({len(failures)}): {failures}")

    net_decls = ['  (net 0 "")'] + [f'  (net {net_ids[n]} "/{n}")' for n in all_nets]
    seg_lines = [
        f'  (segment (start {x1:.4f} {y1:.4f}) (end {x2:.4f} {y2:.4f}) (width {w:.3f}) (layer "{lay}") (net {net_ids[n]}) (uuid "{det_uuid(f"{proj}:SEG:{i}")}"))'
        for i, (n, lay, w, x1, y1, x2, y2) in enumerate(segments)
    ]
    via_lines = [
        f'  (via (at {vx:.4f} {vy:.4f}) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net {net_ids[n]}) (uuid "{det_uuid(f"{proj}:VIA:{i}")}"))'
        for i, (n, vx, vy) in enumerate(vias)
    ]

    if not mod["has_moat"]:
        zones = [
            make_zone(proj, net_ids["GND_SOC"], "GND_SOC", "In1.Cu", 0.50, 0.50, BOARD_W - 0.50, BOARD_H - 0.50, "GND_L2"),
            make_zone(proj, net_ids["VCC_3V3"], "VCC_3V3", "In2.Cu", 0.50, 0.50, BOARD_W - 0.50, BOARD_H - 0.50, "3V3_L3"),
        ]
    else:
        iso_gnd = "GND_485" if mod["iso_class"] == "DOM_485" else "GND_232"
        iso_vcc = "3V3_485" if mod["iso_class"] == "DOM_485" else "3V3_232"
        zones = [
            make_zone(proj, net_ids["GND_SOC"], "GND_SOC", "In1.Cu", 0.50, 0.50, BOARD_W - 0.50, MOAT_Y0 - 0.45, "GND_HOST_L2"),
            make_zone(proj, net_ids["VCC_3V3"], "VCC_3V3", "In2.Cu", 0.50, 0.50, BOARD_W - 0.50, MOAT_Y0 - 0.45, "3V3_HOST_L3"),
            make_zone(proj, net_ids[iso_gnd],   iso_gnd,   "In1.Cu", 0.50, MOAT_Y1 + 0.45, BOARD_W - 0.50, BOARD_H - 0.50, "GND_ISO_L2"),
            make_zone(proj, net_ids[iso_vcc],   iso_vcc,   "In2.Cu", 0.50, MOAT_Y1 + 0.45, BOARD_W - 0.50, BOARD_H - 0.50, "VCC_ISO_L3"),
            make_moat_keepout(proj),
        ]

    silk_notes = [
        f'  (gr_rect (start 0.00 0.00) (end {BOARD_W:.2f} {BOARD_H:.2f}) (stroke (width 0.1) (type solid)) (fill none) (layer "Edge.Cuts") (uuid "{det_uuid(f"{proj}:EDGE")}"))',
        f'  (gr_text "{mod["silk_title"]} v1.0" (at {BOARD_W/2:.2f} 1.60 0) (layer "F.SilkS") (uuid "{det_uuid(f"{proj}:SHDR")}") (effects (font (size 0.9 0.9) (thickness 0.15))))',
    ]
    if mod["has_moat"]:
        silk_notes.extend([
            f'  (gr_line (start 0.50 {MOAT_Y:.2f}) (end {BOARD_W - 0.50:.2f} {MOAT_Y:.2f}) (stroke (width 0.15) (type dash)) (layer "B.SilkS") (uuid "{det_uuid(f"{proj}:MLINE")}"))',
            f'  (gr_text "GALVANIC ISO BARRIER" (at {BOARD_W/2:.2f} {MOAT_Y:.2f} 0) (layer "B.SilkS") (uuid "{det_uuid(f"{proj}:MISO")}") (effects (font (size 1.0 1.0) (thickness 0.15)) (justify mirror)))',
        ])

    pcb_txt = (
        '(kicad_pcb\n'
        '  (version 20241229)\n'
        '  (generator "b1_single_mod_gen")\n'
        '  (generator_version "9.0")\n'
        '  (general (thickness 1.6) (legacy_teardrops no))\n'
        '  (paper "A4")\n'
        '  (layers\n'
        '    (0 "F.Cu" signal)\n'
        '    (1 "In1.Cu" power)\n'
        '    (2 "In2.Cu" power)\n'
        '    (31 "B.Cu" signal)\n'
        '    (32 "B.Adhes" user "B.Adhesive")\n'
        '    (33 "F.Adhes" user "F.Adhesive")\n'
        '    (34 "B.Paste" user)\n'
        '    (35 "F.Paste" user)\n'
        '    (36 "B.SilkS" user "B.Silkscreen")\n'
        '    (37 "F.SilkS" user "F.Silkscreen")\n'
        '    (38 "B.Mask" user)\n'
        '    (39 "F.Mask" user)\n'
        '    (44 "Edge.Cuts" user)\n'
        '    (46 "B.CrtYd" user "B.Courtyard")\n'
        '    (47 "F.CrtYd" user "F.Courtyard")\n'
        '    (48 "B.Fab" user)\n'
        '    (49 "F.Fab" user)\n'
        '  )\n'
        '  (setup\n'
        '    (stackup\n'
        '      (layer "F.SilkS" (type "Top Silk Screen"))\n'
        '      (layer "F.Paste" (type "Top Solder Paste"))\n'
        '      (layer "F.Mask" (type "Top Solder Mask") (thickness 0.01))\n'
        '      (layer "F.Cu" (type "copper") (thickness 0.035))\n'
        '      (layer "dielectric 1" (type "prepreg") (thickness 0.2104) (material "FR4") (epsilon_r 4.5) (loss_tangent 0.02))\n'
        '      (layer "In1.Cu" (type "copper") (thickness 0.0152))\n'
        '      (layer "dielectric 2" (type "core") (thickness 1.065) (material "FR4") (epsilon_r 4.5) (loss_tangent 0.02))\n'
        '      (layer "In2.Cu" (type "copper") (thickness 0.0152))\n'
        '      (layer "dielectric 3" (type "prepreg") (thickness 0.2104) (material "FR4") (epsilon_r 4.5) (loss_tangent 0.02))\n'
        '      (layer "B.Cu" (type "copper") (thickness 0.035))\n'
        '      (layer "B.Mask" (type "Bottom Solder Mask") (thickness 0.01))\n'
        '      (layer "B.Paste" (type "Bottom Solder Paste"))\n'
        '      (layer "B.SilkS" (type "Bottom Silk Screen"))\n'
        '      (copper_finish "ENIG")\n'
        '    )\n'
        '    (pad_to_mask_clearance 0)\n'
        '    (allow_soldermask_bridges_in_footprints no)\n'
        '    (pcbplotparams (layerselection 0x00010fc_ffffffff) (plot_on_all_layers_selection 0x0000000_00000000))\n'
        '  )\n'
        + "\n".join(net_decls) + "\n"
        + "\n".join(fp_blocks) + "\n"
        + "\n".join(silk_notes) + "\n"
        + "\n".join(seg_lines) + "\n"
        + "\n".join(via_lines) + "\n"
        + "\n".join(zones) + "\n"
        ')\n'
    )
    out_pcb = out_dir / f"{proj}.kicad_pcb"
    verify_sexp_balance(pcb_txt, out_pcb.name)
    out_pcb.write_text(pcb_txt, encoding="utf-8")

    build_project_and_dru(mod, out_dir, all_nets)
    with (out_dir / f"{proj}_BOM.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Block", "Ref", "Value", "MPN", "Footprint", "DNP", "Description"])
        for p in mod["parts"]:
            w.writerow([mod["bom_block"], p["ref"], p["val"], p["mpn"], p["fp"], "", p["desc"]])

    nc_cnt = sync_nc_nets_from_sch(mod, out_dir)
    if mod["has_moat"]:
        iso_nets = mod["dom_iso_nets"]
        h_max = max(
            [p[4] + p[6] / 2 for p in world_pads if not p[2].startswith("NC_") and p[2] not in iso_nets]
            + [vy + 0.30 for n, _, vy in vias if n not in iso_nets]
            + [max(y1, y2) + w / 2 for n, _, w, _, y1, _, y2 in segments if n not in iso_nets]
        )
        i_min = min(
            [p[4] - p[6] / 2 for p in world_pads if p[2] in iso_nets]
            + [vy - 0.30 for n, _, vy in vias if n in iso_nets]
            + [min(y1, y2) - w / 2 for n, _, w, _, y1, _, y2 in segments if n in iso_nets]
        )
        moat_msg = f"Moat gap={i_min - h_max:.2f} mm ({h_max:.2f}..{i_min:.2f})"
    else:
        moat_msg = "Non-isolated continuous GND_SOC"

    print(f"[OK] {proj:<24} | parts={len(mod['parts']):2d} nets={len(all_nets):2d} segs={len(segments):3d} vias={len(vias):2d} nc={nc_cnt:2d} | {moat_msg}")


def main() -> None:
    src_pcb = Path("modular_test_hw/_source_v5.1/Board1_Industrial_Carrier/Board1_Industrial_Carrier.kicad_pcb")
    src_txt = src_pcb.read_text(encoding="utf-8")
    src_fps = {}
    for fblk in iter_blocks(src_txt, "(footprint"):
        rm = re.search(r'\(property\s+"Reference"\s+"([^"]+)"|\(fp_text\s+reference\s+"([^"]+)"', fblk)
        r = (rm.group(1) or rm.group(2)) if rm else ""
        if r:
            src_fps[r] = fblk

    for mod in MODULES:
        build_single_module(mod, src_fps)


if __name__ == "__main__":
    main()
