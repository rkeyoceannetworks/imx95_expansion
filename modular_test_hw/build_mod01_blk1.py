#!/usr/bin/env python3
"""
Generate standalone modular KiCad 9.0.2 project:
  modular_test_hw/MOD01_BLK1_CAN_FD/
    - MOD01_BLK1_CAN_FD.kicad_sch  (Option B: Native CAN + SPI MCP2518FD + isolated bench power)
    - MOD01_BLK1_CAN_FD.kicad_pcb  (4-layer 30.48 x 71.12 mm, mikroBUS+2, 5 kVrms moat)
    - MOD01_BLK1_CAN_FD.kicad_pro  (min drill 0.30 mm, netclasses DOM_HOST / DOM_CAN)
    - MOD01_BLK1_CAN_FD.kicad_dru  (7.45 mm DOM_HOST <-> DOM_CAN creepage rule)
    - MOD01_BLK1_CAN_FD_BOM.csv    (complete normalized BOM)

Reads ONLY from modular_test_hw/_source_v5.1/Board1_Industrial_Carrier/
and writes ONLY to modular_test_hw/MOD01_BLK1_CAN_FD/.
"""
from __future__ import annotations

import csv
import heapq
import json
import math
import re
import uuid
from pathlib import Path

NS = uuid.UUID("c1a01b10-5011-4f9e-9b2a-8d7e6c5a4b30")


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
# 1. COMPONENT CATALOG & COMPLETE NETLIST (36 COMPONENTS, 31 ACTIVE NETS)
# ==============================================================================
BOARD_W = 30.48  # 1.200 in (12 x 2.54 mm)
BOARD_H = 71.12  # 2.800 in (28 x 2.54 mm)
MOAT_Y = 35.56   # Horizontal center of 5 kVrms barrier (14 x 2.54 mm)
MOAT_Y0 = 31.85  # North edge of keepout moat (clear of U101/U102 North pads)
MOAT_Y1 = 39.25  # South edge of keepout moat (clear of U101/U102 South pads)

PARTS = [
    # --- DOM_HOST Connectors & Mode Jumpers ---
    dict(
        ref="J_HOST_L", val="mikroBUS+2 Left", mpn="61301011121",
        fp="Connector_PinHeader_2.54mm:PinHeader_1x10_P2.54mm_Vertical",
        gen_fp=("hdr", 1, 10), lib_id="MOD:Conn_01x10",
        desc="mikroBUS+2 Left Header 1x10 (L1-L8 std + L9=+5V L10=GND keying)",
        pins={
            "1": ("L1_AN", "NC_L1"), "2": ("L2_RST", "HOST_CAN_EN"),
            "3": ("L3_CS", "SPI_CS0"), "4": ("L4_SCK", "SPI_SCK"),
            "5": ("L5_MISO", "SPI_MISO"), "6": ("L6_MOSI", "SPI_MOSI"),
            "7": ("L7_3V3", "VCC_3V3"), "8": ("L8_GND", "GND_SOC"),
            "9": ("L9_5V", "5V_MAIN"), "10": ("L10_GND", "GND_SOC"),
        },
        sch=(45.72, 68.58), pcb=(3.81, 15.24, 0),
    ),
    dict(
        ref="J_HOST_R", val="mikroBUS Right", mpn="61300811121",
        fp="Connector_PinHeader_2.54mm:PinHeader_1x08_P2.54mm_Vertical",
        gen_fp=("hdr", 1, 8), lib_id="MOD:Conn_01x08",
        desc="mikroBUS+2 Right Header 1x8 (R9-R10 omitted on carrier for reversal keying)",
        pins={
            "1": ("R1_PWM", "NC_R1"), "2": ("R2_INT", "EXP_nINT"),
            "3": ("R3_RX", "HOST_CAN_RX"), "4": ("R4_TX", "HOST_CAN_TX"),
            "5": ("R5_SCL", "NC_R5"), "6": ("R6_SDA", "NC_R6"),
            "7": ("R7_5V", "5V_MAIN"), "8": ("R8_GND", "GND_SOC"),
        },
        sch=(45.72, 134.62), pcb=(26.67, 12.70, 0),
    ),
    dict(
        ref="J103", val="CAN_IN Mode 2x3", mpn="61300621121",
        fp="Connector_PinHeader_2.54mm:PinHeader_2x03_P2.54mm_Vertical",
        gen_fp=("hdr", 2, 3), lib_id="MOD:Conn_02x03",
        desc="CAN Input Select: 1-3 & 2-4 = Native CAN (i.MX9x); 3-5 & 4-6 = SPI MCP2518FD (Pi Zero 2W)",
        pins={
            "1": ("NAT_TX", "HOST_CAN_TX"), "2": ("NAT_RX", "HOST_CAN_RX"),
            "3": ("SEL_TX", "CAN_TX_SEL"), "4": ("SEL_RX", "CAN_RX_SEL"),
            "5": ("SPI_TX", "MCP_TXCAN"), "6": ("SPI_RX", "MCP_RXCAN"),
        },
        sch=(182.88, 63.50), pcb=(21.59, 10.16, 0),
    ),
    dict(
        ref="J104", val="UCC_EN 1x3", mpn="61300311121",
        fp="Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical",
        gen_fp=("hdr", 1, 3), lib_id="MOD:Conn_UCC_EN",
        desc="UCC12050 Enable: 1-2 = Host EN; Open = Default ON (R101); 2-3 = Force OFF (Bench Power)",
        pins={"1": ("HOST_EN", "HOST_CAN_EN"), "2": ("UCC_EN", "UCC_EN"), "3": ("OFF_GND", "GND_SOC")},
        sch=(182.88, 104.14), pcb=(9.65, 24.64, 90),
    ),
    # --- DOM_HOST Option B: MCP2518FD + 40 MHz Osc + Open-Drain IRQ ---
    dict(
        ref="U103", val="MCP2518FD-E/SL", mpn="MCP2518FD-E/SL",
        fp="Package_SO:SOIC-14_3.9x8.7mm_P1.27mm",
        gen_fp=("soic14",), lib_id="MOD:MCP2518FD_SOIC14",
        desc="SPI-to-CAN-FD Controller (Option B host bridge for RPi Zero 2W / SPI hosts)",
        pins={
            "1": ("TXCAN", "MCP_TXCAN"), "2": ("RXCAN", "MCP_RXCAN"),
            "3": ("CLKO", "NC_U103_3"), "4": ("~{INT}", "MCP_nINT"),
            "5": ("OSC2", "NC_U103_5"), "6": ("OSC1", "MCP_CLKIN"),
            "7": ("VSS", "GND_SOC"), "8": ("~{INT1}", "NC_U103_8"),
            "9": ("~{INT0}", "NC_U103_9"), "10": ("SCK", "SPI_SCK"),
            "11": ("SDI", "SPI_MOSI"), "12": ("SDO", "SPI_MISO"),
            "13": ("~{CS}", "SPI_CS0"), "14": ("VDD", "VCC_3V3"),
        },
        sch=(127.00, 68.58), pcb=(11.43, 11.43, 180),
    ),
    dict(
        ref="Y101", val="40MHz 3.3V OSC", mpn="ECS-3225MV-400-BN-TR",
        fp="Oscillator:Oscillator_SMD_3225-4Pin_3.2x2.5mm",
        gen_fp=("osc3225",), lib_id="MOD:OSC_40MHz_3225",
        desc="40 MHz 3.3V CMOS SMD Oscillator (3225) for MCP2518FD",
        pins={"1": ("EN", "OSC_EN"), "2": ("GND", "GND_SOC"), "3": ("OUT", "OSC_OUT"), "4": ("VDD", "VCC_3V3")},
        sch=(127.00, 109.22), pcb=(14.48, 20.32, 0),
    ),
    dict(
        ref="D102", val="BAT54WS", mpn="BAT54WS",
        fp="Diode_SMD:D_SOD-323",
        gen_fp=("sod323",), lib_id="MOD:BAT54WS",
        desc="Schottky Wire-OR Diode (makes MCP2518FD ~INT open-drain safe on shared EXP_nINT)",
        pins={"1": ("K", "MCP_nINT"), "2": ("A", "EXP_nINT")},
        sch=(182.88, 127.00), pcb=(18.29, 15.24, 0),
    ),
    dict(
        ref="R106", val="10k", mpn="RC0603FR-0710KL",
        fp="Resistor_SMD:R_0603_1608Metric", src_fp_ref="R101", lib_id="MOD:R",
        desc="MCP2518FD ~CS pull-up (keeps SDO high-Z when unused)",
        pins={"1": ("1", "VCC_3V3"), "2": ("2", "SPI_CS0")},
        sch=(88.90, 50.80), pcb=(8.89, 5.84, 0),
    ),
    dict(
        ref="R107", val="10k", mpn="RC0603FR-0710KL",
        fp="Resistor_SMD:R_0603_1608Metric", src_fp_ref="R101", lib_id="MOD:R",
        desc="40 MHz oscillator EN pull-up",
        pins={"1": ("1", "VCC_3V3"), "2": ("2", "OSC_EN")},
        sch=(88.90, 68.58), pcb=(18.29, 20.32, 90),
    ),
    dict(
        ref="R109", val="33R", mpn="RC0603FR-0733RL",
        fp="Resistor_SMD:R_0603_1608Metric", src_fp_ref="R103", lib_id="MOD:R",
        desc="40 MHz clock series damping resistor",
        pins={"1": ("1", "OSC_OUT"), "2": ("2", "MCP_CLKIN")},
        sch=(88.90, 86.36), pcb=(15.75, 16.51, 90),
    ),
    dict(
        ref="C110", val="10uF 16V", mpn="GRM21BR71C106KE15L",
        fp="Capacitor_SMD:C_0805_2012Metric", src_fp_ref="C101", lib_id="MOD:C",
        desc="Module VCC_3V3 entry bulk decoupling cap",
        pins={"1": ("1", "VCC_3V3"), "2": ("2", "GND_SOC")},
        sch=(45.72, 177.80), pcb=(11.43, 3.81, 0),
    ),
    dict(
        ref="C111", val="0.1uF", mpn="GRM188R71E104KA01D",
        fp="Capacitor_SMD:C_0603_1608Metric", src_fp_ref="C102", lib_id="MOD:C",
        desc="U103 MCP2518FD VDD HF bypass cap",
        pins={"1": ("1", "VCC_3V3"), "2": ("2", "GND_SOC")},
        sch=(88.90, 104.14), pcb=(7.11, 17.50, 90),
    ),
    dict(
        ref="C112", val="1uF 16V", mpn="GRM188R71C105KA12D",
        fp="Capacitor_SMD:C_0603_1608Metric", src_fp_ref="C106", lib_id="MOD:C",
        desc="U103 MCP2518FD VDD bulk bypass cap",
        pins={"1": ("1", "VCC_3V3"), "2": ("2", "GND_SOC")},
        sch=(88.90, 121.92), pcb=(7.11, 20.80, 90),
    ),
    dict(
        ref="C113", val="0.1uF", mpn="GRM188R71E104KA01D",
        fp="Capacitor_SMD:C_0603_1608Metric", src_fp_ref="C102", lib_id="MOD:C",
        desc="Y101 40 MHz oscillator VDD bypass cap",
        pins={"1": ("1", "VCC_3V3"), "2": ("2", "GND_SOC")},
        sch=(88.90, 139.70), pcb=(10.67, 20.32, 90),
    ),
    # --- DOM_HOST Original BLK1 Passives ---
    dict(
        ref="C101", val="10uF 16V", mpn="GRM21BR71C106KE15L",
        fp="Capacitor_SMD:C_0805_2012Metric", src_fp_ref="C101", lib_id="MOD:C",
        desc="U101 VINP bulk cap close to Pin 3-2",
        pins={"1": ("1", "5V_MAIN"), "2": ("2", "GND_SOC")},
        sch=(45.72, 198.12), pcb=(17.53, 24.64, 90),
    ),
    dict(
        ref="C102", val="0.1uF", mpn="GRM188R71E104KA01D",
        fp="Capacitor_SMD:C_0603_1608Metric", src_fp_ref="C102", lib_id="MOD:C",
        desc="U101 VINP HF bypass cap",
        pins={"1": ("1", "5V_MAIN"), "2": ("2", "GND_SOC")},
        sch=(45.72, 215.90), pcb=(15.24, 24.64, 90),
    ),
    dict(
        ref="R101", val="10k", mpn="RC0603FR-0710KL",
        fp="Resistor_SMD:R_0603_1608Metric", src_fp_ref="R101", lib_id="MOD:R",
        desc="UCC12050 EN default-ON pull-up",
        pins={"1": ("1", "VCC_3V3"), "2": ("2", "UCC_EN")},
        sch=(88.90, 162.56), pcb=(11.43, 27.69, 0),
    ),
    dict(
        ref="C105", val="0.1uF", mpn="GRM188R71E104KA01D",
        fp="Capacitor_SMD:C_0603_1608Metric", src_fp_ref="C105", lib_id="MOD:C",
        desc="U102 VCC1 HF bypass",
        pins={"1": ("1", "VCC_3V3"), "2": ("2", "GND_SOC")},
        sch=(88.90, 180.34), pcb=(23.11, 24.64, 90),
    ),
    dict(
        ref="C106", val="1uF 16V", mpn="GRM188R71C105KA12D",
        fp="Capacitor_SMD:C_0603_1608Metric", src_fp_ref="C106", lib_id="MOD:C",
        desc="U102 VCC1 bulk bypass",
        pins={"1": ("1", "VCC_3V3"), "2": ("2", "GND_SOC")},
        sch=(88.90, 198.12), pcb=(20.57, 24.64, 90),
    ),
    dict(
        ref="R102", val="10k", mpn="RC0603FR-0710KL",
        fp="Resistor_SMD:R_0603_1608Metric", src_fp_ref="R102", lib_id="MOD:R",
        desc="CAN_TX idle recessive pull-up",
        pins={"1": ("1", "VCC_3V3"), "2": ("2", "CAN_TX_SEL")},
        sch=(88.90, 215.90), pcb=(22.35, 16.76, 0),
    ),
    dict(
        ref="R103", val="33R", mpn="RC0603FR-0733RL",
        fp="Resistor_SMD:R_0603_1608Metric", src_fp_ref="R103", lib_id="MOD:R",
        desc="CAN_RX series damping resistor",
        pins={"1": ("1", "CAN_RX_SEL"), "2": ("2", "ISO_RXD")},
        sch=(88.90, 233.68), pcb=(22.35, 19.56, 0),
    ),
    # --- 5 kVrms GALVANIC BARRIER ICs (Exact BLK1 Pinouts & Footprints) ---
    dict(
        ref="U101", val="UCC12050DVER", mpn="UCC12050DVER",
        fp="Package_SO:SOIC-16W_7.5x10.3mm_P1.27mm", src_fp_ref="U101", lib_id="MOD:UCC12050DVER",
        desc="500mW 5kVrms Isolated DC-DC Converter (5V to 5V)",
        pins={
            "1": ("EN", "UCC_EN"), "2": ("GNDP", "GND_SOC"), "3": ("VINP", "5V_MAIN"),
            "4": ("SYNC", "GND_SOC"), "5": ("SYNC_OK", "NC_U101_5"),
            "6": ("NC_P6", "GND_SOC"), "7": ("NC_P7", "GND_SOC"), "8": ("NC_P8", "GND_SOC"),
            "9": ("GNDS", "GND_CAN"), "10": ("NC_S10", "GND_CAN"), "11": ("NC_S11", "GND_CAN"),
            "12": ("NC_S12", "GND_CAN"), "13": ("SEL", "5V_UCC_VISO"), "14": ("VISO", "5V_UCC_VISO"),
            "15": ("GNDS", "GND_CAN"), "16": ("GNDS", "GND_CAN"),
        },
        sch=(149.86, 177.80), pcb=(9.50, MOAT_Y, "AUTO_BARRIER"),
    ),
    dict(
        ref="U102", val="ISO1042DWVR", mpn="ISO1042DWVR",
        fp="Package_SO:SOIC-8W_7.5x5.85mm_P1.27mm", src_fp_ref="U102", lib_id="MOD:ISO1042DWVR",
        desc="5 Mbps Isolated CAN FD Transceiver (+/-70V Fault, 5kVrms)",
        pins={
            "1": ("VCC1", "VCC_3V3"), "2": ("TXD", "CAN_TX_SEL"),
            "3": ("RXD", "ISO_RXD"), "4": ("GND1", "GND_SOC"),
            "5": ("GND2", "GND_CAN"), "6": ("CANL", "CANL_INT"),
            "7": ("CANH", "CANH_INT"), "8": ("VCC2", "5V_CAN"),
        },
        sch=(149.86, 236.22), pcb=(22.00, MOAT_Y, "AUTO_BARRIER"),
    ),
    # --- DOM_CAN Isolated Bench Power Injection ---
    dict(
        ref="J105", val="ISO_5V_SRC 1x3", mpn="61300311121",
        fp="Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical",
        gen_fp=("hdr", 1, 3), lib_id="MOD:Conn_ISO_SRC",
        desc="Isolated 5V Source Select: 1-2 = UCC12050 VISO; 2-3 = External Bench J106; Open = Ammeter",
        pins={"1": ("UCC_5V", "5V_UCC_VISO"), "2": ("5V_CAN", "5V_CAN"), "3": ("EXT_5V", "5V_EXT_CAN")},
        sch=(238.76, 63.50), pcb=(7.62, 48.26, 90),
    ),
    dict(
        ref="J106", val="BENCH_5V_ISO 1x2", mpn="61300211121",
        fp="Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical",
        gen_fp=("hdr", 1, 2), lib_id="MOD:Conn_BENCH_ISO",
        desc="External Isolated 5V Bench Supply Header (Pin 1 = +5V_EXT_CAN, Pin 2 = GND_CAN)",
        pins={"1": ("5V_EXT", "5V_EXT_CAN"), "2": ("GND_CAN", "GND_CAN")},
        sch=(238.76, 96.52), pcb=(6.35, 52.83, 90),
    ),
    # --- DOM_CAN Original BLK1 Circuitry ---
    dict(
        ref="C103", val="10uF 16V", mpn="GRM21BR71C106KE15L",
        fp="Capacitor_SMD:C_0805_2012Metric", src_fp_ref="C103", lib_id="MOD:C",
        desc="U101 VISO bulk cap close to Pin 14-15",
        pins={"1": ("1", "5V_UCC_VISO"), "2": ("2", "GND_CAN")},
        sch=(238.76, 127.00), pcb=(6.35, 43.94, 0),
    ),
    dict(
        ref="C104", val="0.1uF", mpn="GRM188R71E104KA01D",
        fp="Capacitor_SMD:C_0603_1608Metric", src_fp_ref="C104", lib_id="MOD:C",
        desc="U101 VISO HF bypass cap",
        pins={"1": ("1", "5V_UCC_VISO"), "2": ("2", "GND_CAN")},
        sch=(238.76, 144.78), pcb=(10.67, 43.94, 0),
    ),
    dict(
        ref="C107", val="0.1uF", mpn="GRM188R71E104KA01D",
        fp="Capacitor_SMD:C_0603_1608Metric", src_fp_ref="C107", lib_id="MOD:C",
        desc="U102 VCC2 HF bypass",
        pins={"1": ("1", "5V_CAN"), "2": ("2", "GND_CAN")},
        sch=(238.76, 162.56), pcb=(20.32, 43.94, 0),
    ),
    dict(
        ref="C108", val="10uF 16V", mpn="GRM21BR71C106KE15L",
        fp="Capacitor_SMD:C_0805_2012Metric", src_fp_ref="C108", lib_id="MOD:C",
        desc="U102 VCC2 bulk bypass",
        pins={"1": ("1", "5V_CAN"), "2": ("2", "GND_CAN")},
        sch=(238.76, 180.34), pcb=(24.64, 43.94, 0),
    ),
    dict(
        ref="L101", val="51uH CMC", mpn="ACT45B-510-2P",
        fp="Inductor_SMD:L_CommonMode_TDK_ACT45B", src_fp_ref="L101", lib_id="MOD:ACT45B_CMC",
        desc="51uH Automotive CAN FD Common-Mode Choke",
        pins={"1": ("IN1", "CANH_INT"), "2": ("IN2", "CANL_INT"), "3": ("OUT2", "CANL_BUS"), "4": ("OUT1", "CANH_BUS")},
        sch=(297.18, 68.58), pcb=(24.38, 49.02, 0),
    ),
    dict(
        ref="R104", val="60.4R 1%", mpn="ERJ-6ENF60R4V",
        fp="Resistor_SMD:R_0805_2012Metric", src_fp_ref="R104", lib_id="MOD:R",
        desc="Split termination upper 60.4 Ohm 0.25W",
        pins={"1": ("1", "CANH_BUS"), "2": ("2", "TERM_MID")},
        sch=(297.18, 101.60), pcb=(18.29, 47.75, 0),
    ),
    dict(
        ref="R105", val="60.4R 1%", mpn="ERJ-6ENF60R4V",
        fp="Resistor_SMD:R_0805_2012Metric", src_fp_ref="R105", lib_id="MOD:R",
        desc="Split termination lower 60.4 Ohm 0.25W",
        pins={"1": ("1", "TERM_LOW"), "2": ("2", "CANL_BUS")},
        sch=(297.18, 119.38), pcb=(18.29, 51.05, 0),
    ),
    dict(
        ref="J101", val="120R Term", mpn="61300211121",
        fp="Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical", src_fp_ref="J101", lib_id="MOD:Conn_01x02",
        desc="Optional 120 Ohm termination jumper",
        pins={"1": ("1", "TERM_MID"), "2": ("2", "TERM_LOW")},
        sch=(297.18, 144.78), pcb=(13.97, 49.53, "AUTO_VERT"),
    ),
    dict(
        ref="C109", val="4.7nF 100V C0G", mpn="C0805C472J1GACTU",
        fp="Capacitor_SMD:C_0805_2012Metric", src_fp_ref="C109", lib_id="MOD:C",
        desc="Split termination CM noise bypass cap (C0G/NP0)",
        pins={"1": ("1", "TERM_MID"), "2": ("2", "GND_CAN")},
        sch=(297.18, 172.72), pcb=(13.21, 54.61, 0),
    ),
    dict(
        ref="D101", val="PESD2CANFD24V-UX", mpn="PESD2CANFD24V-UX",
        fp="Package_TO_SOT_SMD:SOT-23", src_fp_ref="D101", lib_id="MOD:PESD2CANFD24V",
        desc="24V Bidirectional CAN FD ESD/TVS Protection Diode",
        pins={"1": ("CANH", "CANH_BUS"), "2": ("CANL", "CANL_BUS"), "3": ("GND", "GND_CAN")},
        sch=(297.18, 200.66), pcb=(23.88, 54.61, 0),
    ),
    dict(
        ref="J102", val="3-Pin CAN Field", mpn="1757255",
        fp="Connector_Phoenix_MSTB:PhoenixContact_MSTBA_2,5_3-G-5,08_1x03_P5.08mm_Horizontal",
        src_fp_ref="J102", lib_id="MOD:MSTBA_1x03",
        desc="3-Pin 5.08mm Right-Angle Pluggable CAN Header (Phoenix MSTBA 2,5/ 3-G-5,08; mates w/ 1757022)",
        pins={"1": ("CAN_H", "CANH_BUS"), "2": ("CAN_L", "CANL_BUS"), "3": ("GND_CAN", "GND_CAN")},
        sch=(297.18, 236.22), pcb=(15.24, 60.96, "AUTO_MSTBA"),
    ),
]

DOM_HOST_NETS = {
    "VCC_3V3", "5V_MAIN", "GND_SOC", "HOST_CAN_EN", "UCC_EN", "SPI_CS0", "SPI_SCK",
    "SPI_MISO", "SPI_MOSI", "EXP_nINT", "MCP_nINT", "HOST_CAN_RX", "HOST_CAN_TX",
    "CAN_TX_SEL", "CAN_RX_SEL", "MCP_TXCAN", "MCP_RXCAN", "ISO_RXD", "OSC_EN",
    "OSC_OUT", "MCP_CLKIN",
}
DOM_CAN_NETS = {
    "5V_UCC_VISO", "5V_CAN", "5V_EXT_CAN", "GND_CAN",
    "CANH_INT", "CANL_INT", "CANH_BUS", "CANL_BUS", "TERM_MID", "TERM_LOW",
}
PLANE_NETS = {"GND_SOC", "VCC_3V3", "GND_CAN", "5V_CAN"}
POWER_ROUTED_NETS = {"5V_MAIN", "5V_UCC_VISO", "5V_EXT_CAN"}


# ==============================================================================
# 2. SCHEMATIC GENERATOR (SELF-CONTAINED KICAD 9 SYMBOLS -> 0 ERC / 0 PARITY)
# ==============================================================================
def build_lib_symbol(lib_id: str, ref_prefix: str, left_pins: list[tuple[str, str]], right_pins: list[tuple[str, str]]):
    half_w = 7.62 if (len(left_pins) + len(right_pins) > 4) else 5.08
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
                f'        (name "{pname}" (effects (font (size 1.1 1.1))))\n'
                f'        (number "{pnum}" (effects (font (size 1.1 1.1))))\n'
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
        f'      (property "Value" "{lib_id.split(":")[-1]}" (at 0 {bot_y - 1.8:.2f} 0) (effects (font (size 1.27 1.27))))\n'
        f'      (property "Footprint" "" (at 0 {bot_y - 3.6:.2f} 0) (effects (font (size 1.27 1.27)) hide))\n'
        f'      (property "Datasheet" "" (at 0 {bot_y - 5.4:.2f} 0) (effects (font (size 1.27 1.27)) hide))\n'
        f'      (symbol "{lib_id.split(":", 1)[-1]}_0_1"\n'
        f'        (rectangle (start {-half_w:.2f} {top_y:.2f}) (end {half_w:.2f} {bot_y:.2f})\n'
        f'          (stroke (width 0.254) (type default)) (fill (type background)))\n'
        f'      )\n'
        f'      (symbol "{lib_id.split(":", 1)[-1]}_1_1"\n'
        + "\n".join(pin_lines) + "\n"
        f'      )\n'
        f'    )'
    )
    return sexp, pin_pos


def generate_schematic(out_sch: Path) -> tuple[str, dict[str, str]]:
    root_uuid = det_uuid("MOD01_BLK1_ROOT_SCH")
    lib_defs, lib_pins = {}, {}

    for part in PARTS:
        lid = part["lib_id"]
        if lid in lib_defs:
            continue
        pitems = sorted(part["pins"].items(), key=lambda kv: int(kv[0]))
        if lid == "MOD:UCC12050DVER":
            lp = [(p, n) for p, (n, _) in pitems if int(p) <= 8]
            rp = [(p, n) for p, (n, _) in pitems if int(p) >= 9]
        elif lid == "MOD:ISO1042DWVR":
            lp = [(p, n) for p, (n, _) in pitems if int(p) <= 4]
            rp = [(p, n) for p, (n, _) in pitems if int(p) >= 5]
        elif lid == "MOD:MCP2518FD_SOIC14":
            lp = [(p, n) for p, (n, _) in pitems if int(p) in (10, 11, 12, 13, 14, 7, 6)]
            rp = [(p, n) for p, (n, _) in pitems if int(p) in (1, 2, 4, 3, 5, 8, 9)]
        elif lid == "MOD:OSC_40MHz_3225":
            lp = [(p, n) for p, (n, _) in pitems if int(p) in (4, 1, 2)]
            rp = [(p, n) for p, (n, _) in pitems if int(p) in (3,)]
        elif lid == "MOD:ACT45B_CMC":
            lp = [(p, n) for p, (n, _) in pitems if int(p) in (1, 2)]
            rp = [(p, n) for p, (n, _) in pitems if int(p) in (4, 3)]
        elif lid == "MOD:Conn_02x03":
            lp = [(p, n) for p, (n, _) in pitems if int(p) in (1, 3, 5)]
            rp = [(p, n) for p, (n, _) in pitems if int(p) in (2, 4, 6)]
        elif len(pitems) == 2:
            lp = [(pitems[0][0], pitems[0][1][0])]
            rp = [(pitems[1][0], pitems[1][1][0])]
        else:
            lp = [(p, n) for p, (n, _) in pitems]
            rp = []
        ref_pfx = re.sub(r"[0-9_]+.*$", "", part["ref"]) or "U"
        lib_defs[lid], lib_pins[lid] = build_lib_symbol(lid, ref_pfx, lp, rp)

    sym_uuids, body_items = {}, []
    banners = [
        (30.48, 20.32, "MOD01_BLK1_CAN_FD — Option B (Native CAN + SPI MCP2518FD) | mikroBUS+2 | 5 kVrms"),
        (30.48, 33.02, "ZONE 1: mikroBUS+2 HOST INTERFACE & ENTRY DECOUPLING (DOM_HOST)"),
        (114.30, 33.02, "ZONE 2: OPTION B SPI-TO-CAN (MCP2518FD + 40MHz) & MODE JUMPERS"),
        (114.30, 149.86, "ZONE 3: 5 kVrms GALVANIC BARRIER (UCC12050 + ISO1042)"),
        (228.60, 33.02, "ZONE 4: ISOLATED BENCH POWER (J105/J106) & CAN-FD FIELD (DOM_CAN)"),
    ]
    for bx, by, btxt in banners:
        body_items.append(
            f'  (text "{btxt}" (exclude_from_sim no) (at {bx:.2f} {by:.2f} 0)\n'
            f'    (effects (font (size 2.0 2.0) bold) (justify left))\n'
            f'    (uuid "{det_uuid("TXT:" + btxt)}")\n'
            f'  )'
        )

    for part in PARTS:
        ref, lid = part["ref"], part["lib_id"]
        sx, sy = part["sch"]
        suuid = det_uuid(f"SYM:{ref}")
        sym_uuids[ref] = suuid
        pmap = lib_pins[lid]
        top_y = sy - (max([p[1] for p in pmap.values()] + [0.0]) + 4.3)
        bot_y = sy - (min([p[1] for p in pmap.values()] + [0.0]) - 4.3)

        pin_uuid_lines = "\n".join(
            f'    (pin "{pnum}" (uuid "{det_uuid(f"SYMPIN:{ref}:{pnum}")}"))'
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
            f'      (project "MOD01_BLK1_CAN_FD"\n'
            f'        (path "/{root_uuid}" (reference "{ref}") (unit 1))\n'
            f'      )\n'
            f'    )\n'
            f'  )'
        )

        for pnum, (_, net) in sorted(part["pins"].items(), key=lambda kv: int(kv[0])):
            lx, ly_lib, side = pmap[pnum]
            tx, ty = round(sx + lx, 4), round(sy - ly_lib, 4)
            if net.startswith("NC_"):
                body_items.append(
                    f'  (no_connect (at {tx:.2f} {ty:.2f}) (uuid "{det_uuid(f"NC:{ref}:{pnum}")}"))'
                )
            else:
                ex = round(tx + (-7.62 if side == "L" else 7.62), 4)
                justify = "right" if side == "L" else "left"
                body_items.append(
                    f'  (wire (pts (xy {tx:.2f} {ty:.2f}) (xy {ex:.2f} {ty:.2f}))\n'
                    f'    (stroke (width 0) (type default)) (uuid "{det_uuid(f"W:{ref}:{pnum}")}"))'
                )
                body_items.append(
                    f'  (label "{net}" (at {ex:.2f} {ty:.2f} 0)\n'
                    f'    (effects (font (size 1.1 1.1)) (justify {justify} bottom))\n'
                    f'    (uuid "{det_uuid(f"LBL:{ref}:{pnum}")}")\n'
                    f'  )'
                )

    sch_txt = (
        f'(kicad_sch\n'
        f'  (version 20250114)\n'
        f'  (generator "mod01_blk1_gen")\n'
        f'  (generator_version "9.0")\n'
        f'  (uuid "{root_uuid}")\n'
        f'  (paper "A3")\n'
        f'  (title_block\n'
        f'    (title "MOD01_BLK1_CAN_FD — Modular Isolated CAN-FD (Option B: Native + SPI MCP2518FD)")\n'
        f'    (rev "1.0")\n'
        f'    (comment 1 "mikroBUS+2 Host Interface | 5 kVrms Barrier | Isolated Bench Power J105/J106")\n'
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
# 3. FOOTPRINT SYNTHESIS & EXTRACTION FROM _source_v5.1 BOARD 1 PCB
# ==============================================================================
def synth_footprint(fp_name: str, spec: tuple, ref: str, val: str, suuid: str, net_ids: dict[str, int], pins: dict) -> str:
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
                    f'    (pad "{pstr}" thru_hole {shape} (at {ix*2.54:.3f} {iy*2.54:.3f}) (size 1.7 1.7) (drill 1.0)\n'
                    f'      (layers "*.Cu" "*.Mask"){net_clause} (uuid "{det_uuid(f"PAD:{ref}:{pstr}")}"))'
                )
                pnum += 1
        x1, y1 = (nx - 1) * 2.54 + 1.27, (ny - 1) * 2.54 + 1.27
        silk_out.append(f'    (fp_rect (start -1.27 -1.27) (end {x1:.2f} {y1:.2f}) (stroke (width 0.12) (type solid)) (fill none) (layer "F.Fab") (uuid "{det_uuid(f"FAB:{ref}")}"))')
    elif kind == "soic14":
        y0 = -3.81
        for i in range(7):
            for pnum, px in ((str(i + 1), -2.70), (str(14 - i), 2.70)):
                py = y0 + i * 1.27
                net = pins[pnum][1]
                net_clause = "" if net.startswith("NC_") else f' (net {net_ids[net]} "/{net}")'
                pads_out.append(
                    f'    (pad "{pnum}" smd roundrect (at {px:.3f} {py:.3f}) (size 1.55 0.60) (layers "F.Cu" "F.Paste" "F.Mask")\n'
                    f'      (roundrect_rratio 0.25){net_clause} (uuid "{det_uuid(f"PAD:{ref}:{pnum}")}"))'
                )
        silk_out.append(f'    (fp_rect (start -1.95 -4.35) (end 1.95 4.35) (stroke (width 0.12) (type solid)) (fill none) (layer "F.Fab") (uuid "{det_uuid(f"FAB:{ref}")}"))')
        silk_out.append(f'    (fp_circle (center -1.2 -3.6) (end -0.9 -3.6) (stroke (width 0.15) (type solid)) (fill solid) (layer "F.SilkS") (uuid "{det_uuid(f"PIN1:{ref}")}"))')
    elif kind == "osc3225":
        for pstr, px, py in (("1", -1.10, 0.85), ("2", 1.10, 0.85), ("3", 1.10, -0.85), ("4", -1.10, -0.85)):
            net = pins[pstr][1]
            net_clause = "" if net.startswith("NC_") else f' (net {net_ids[net]} "/{net}")'
            pads_out.append(
                f'    (pad "{pstr}" smd roundrect (at {px:.3f} {py:.3f}) (size 1.20 1.00) (layers "F.Cu" "F.Paste" "F.Mask")\n'
                f'      (roundrect_rratio 0.2){net_clause} (uuid "{det_uuid(f"PAD:{ref}:{pstr}")}"))'
            )
        silk_out.append(f'    (fp_rect (start -1.6 -1.25) (end 1.6 1.25) (stroke (width 0.12) (type solid)) (fill none) (layer "F.Fab") (uuid "{det_uuid(f"FAB:{ref}")}"))')
    elif kind == "sod323":
        for pstr, px in (("1", -1.10), ("2", 1.10)):
            net = pins[pstr][1]
            net_clause = "" if net.startswith("NC_") else f' (net {net_ids[net]} "/{net}")'
            pads_out.append(
                f'    (pad "{pstr}" smd roundrect (at {px:.3f} 0.000) (size 0.80 0.80) (layers "F.Cu" "F.Paste" "F.Mask")\n'
                f'      (roundrect_rratio 0.2){net_clause} (uuid "{det_uuid(f"PAD:{ref}:{pstr}")}"))'
            )
        silk_out.append(f'    (fp_rect (start -0.85 -0.65) (end 0.85 0.65) (stroke (width 0.12) (type solid)) (fill none) (layer "F.Fab") (uuid "{det_uuid(f"FAB:{ref}")}"))')
    else:
        raise ValueError(f"Unknown gen_fp {spec}")

    return (
        f'  (footprint "{fp_name}"\n'
        f'    (layer "F.Cu")\n'
        f'    (uuid "{det_uuid(f"FP:{ref}")}")\n'
        f'    (at 0 0 0)\n'
        f'    (property "Reference" "{ref}" (at 0 -2.0 0) (layer "F.SilkS") (uuid "{det_uuid(f"FPR:{ref}")}") (effects (font (size 0.8 0.8) (thickness 0.12))))\n'
        f'    (property "Value" "{val}" (at 0 2.0 0) (layer "F.Fab") (uuid "{det_uuid(f"FPV:{ref}")}") (effects (font (size 0.8 0.8) (thickness 0.12))))\n'
        f'    (path "/{suuid}")\n'
        + "\n".join(silk_out) + "\n"
        + "\n".join(pads_out) + "\n"
        f'  )'
    )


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


def parse_local_pads(fblk: str) -> list[tuple[str, float, float, float, float, str]]:
    old_frot = get_fp_rot(fblk)
    out = []
    for pblk in iter_blocks(fblk, "(pad"):
        hm = re.match(r'\(pad\s+"([^"]*)"\s+(\S+)\s+\S+', pblk)
        am = re.search(r'\(at\s+([\d\.\-]+)\s+([\d\.\-]+)(?:\s+([\d\.\-]+))?\)', pblk)
        sm = re.search(r'\(size\s+([\d\.\-]+)\s+([\d\.\-]+)\)', pblk)
        if not (hm and am and sm):
            continue
        pnum, ptype = hm.group(1), hm.group(2)
        lx, ly = float(am.group(1)), float(am.group(2))
        old_prot = float(am.group(3)) if am.group(3) else 0.0
        local_prot = (old_prot - old_frot) % 360.0
        pw, ph = float(sm.group(1)), float(sm.group(2))
        if int(round(local_prot)) % 180 == 90:
            pw, ph = ph, pw
        out.append((pnum, lx, ly, pw, ph, ptype))
    return out


def adapt_copied_footprint(src_fblk: str, ref: str, val: str, suuid: str, net_ids: dict[str, int], pins: dict, ox: float, oy: float, rot: float) -> str:
    old_frot = get_fp_rot(src_fblk)
    fblk = reorient_fp_pads(src_fblk, old_frot, rot)
    m_at = re.search(r'\(at\s+[\d\.\-]+\s+[\d\.\-]+(?:\s+[\d\.\-]+)?\)', fblk)
    if m_at:
        fblk = fblk[:m_at.start()] + f'(at {ox:.4f} {oy:.4f} {rot:g})' + fblk[m_at.end():]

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
        return pblk[:-1] + f'{net_s} (uuid "{det_uuid(f"PAD:{ref}:{pnum}")}"))'

    fblk = replace_blocks(fblk, "(pad", xf_pad)
    uid_ctr = [0]

    def repl_uid(_m):
        uid_ctr[0] += 1
        return f'(uuid "{det_uuid(f"FPI:{ref}:{uid_ctr[0]}")}")'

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
    if rot_spec == "AUTO_VERT":
        for cand in (0.0, 90.0):
            pts = [kicad_rot(p[1], p[2], cand) for p in lpads]
            if max(p[1] for p in pts) - min(p[1] for p in pts) > max(p[0] for p in pts) - min(p[0] for p in pts):
                return cand
        return 0.0
    if rot_spec == "AUTO_MSTBA":
        pts_xy = re.findall(r'\((?:start|end)\s+([\d\.\-]+)\s+([\d\.\-]+)\)', fblk)
        body_pts = [(float(a), float(b)) for a, b in pts_xy]
        for cand in (0.0, 180.0, 90.0, 270.0):
            r_pads = [kicad_rot(p[1], p[2], cand) for p in lpads]
            dx = max(p[0] for p in r_pads) - min(p[0] for p in r_pads)
            dy = max(p[1] for p in r_pads) - min(p[1] for p in r_pads)
            if dx > 8.0 and dy < 0.5:
                pad_yc = sum(p[1] for p in r_pads) / len(r_pads)
                if not body_pts or (sum(kicad_rot(bx, by, cand)[1] for bx, by in body_pts) / len(body_pts)) >= pad_yc:
                    return cand
        return 0.0
    return 0.0


# ==============================================================================
# 4. OBSTACLE-AWARE 2-LAYER A* ROUTER + PLANE ESCAPE VIA PLACER
# ==============================================================================
def route_board(world_pads: list):
    STEP = 0.254
    NX = int(round(BOARD_W / STEP)) + 1
    NY = int(round(BOARD_H / STEP)) + 1

    occ_f = [[set() for _ in range(NY)] for _ in range(NX)]
    occ_b = [[set() for _ in range(NY)] for _ in range(NX)]
    via_blk = [[set() for _ in range(NY)] for _ in range(NX)]

    def mark_rect(grid, x0, x1, y0, y1, tag):
        for gx in range(max(0, int(math.floor(x0 / STEP))), min(NX - 1, int(math.ceil(x1 / STEP))) + 1):
            for gy in range(max(0, int(math.floor(y0 / STEP))), min(NY - 1, int(math.ceil(y1 / STEP))) + 1):
                grid[gx][gy].add(tag)

    for gx in range(NX):
        x = gx * STEP
        for gy in range(NY):
            y = gy * STEP
            if x < 0.70 or x > BOARD_W - 0.70 or y < 0.70 or y > BOARD_H - 0.70:
                occ_f[gx][gy].add("__EDGE__")
                occ_b[gx][gy].add("__EDGE__")
                via_blk[gx][gy].add("__EDGE__")
            if MOAT_Y0 - 0.35 <= y <= MOAT_Y1 + 0.35:
                occ_f[gx][gy].add("__MOAT__")
                occ_b[gx][gy].add("__MOAT__")
                via_blk[gx][gy].add("__MOAT__")

    for ref, pnum, net, wx, wy, pw, ph, ptype in world_pads:
        m_trk = 0.43
        mark_rect(occ_f, wx - pw / 2 - m_trk, wx + pw / 2 + m_trk, wy - ph / 2 - m_trk, wy + ph / 2 + m_trk, net)
        if ptype == "thru_hole":
            mark_rect(occ_b, wx - pw / 2 - m_trk, wx + pw / 2 + m_trk, wy - ph / 2 - m_trk, wy + ph / 2 + m_trk, net)
        m_via = 0.64
        mark_rect(via_blk, wx - pw / 2 - m_via, wx + pw / 2 + m_via, wy - ph / 2 - m_via, wy + ph / 2 + m_via, net)

    segments, vias, failures = [], [], []

    def stub_clear_f(x1, y1, x2, y2, net):
        steps = max(4, int(math.hypot(x2 - x1, y2 - y1) / 0.15))
        for k in range(1, steps + 1):
            t = k / steps
            gx = int(round((x1 + (x2 - x1) * t) / STEP))
            gy = int(round((y1 + (y2 - y1) * t) / STEP))
            if not (1 <= gx < NX - 1 and 1 <= gy < NY - 1):
                return False
            if any(tag != net for tag in occ_f[gx][gy]):
                return False
        return True

    for ref, pnum, net, wx, wy, pw, ph, ptype in world_pads:
        if net not in PLANE_NETS or ptype == "thru_hole":
            continue
        pgx, pgy = int(round(wx / STEP)), int(round(wy / STEP))
        best = None
        for r in range(3, 18):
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
                    if (wy < MOAT_Y and vy > MOAT_Y0 - 0.55) or (wy > MOAT_Y and vy < MOAT_Y1 + 0.55):
                        continue
                    if not stub_clear_f(wx, wy, vx, vy, net):
                        continue
                    score = math.hypot(vx - wx, vy - wy) + (0.0 if (dx == 0 or dy == 0) else 0.4)
                    if best is None or score < best[0]:
                        best = (score, vx, vy)
            if best is not None:
                break
        if best is None:
            failures.append(f"PLANE_VIA:{ref}.{pnum}({net})")
        else:
            _, vx, vy = best
            vias.append((net, vx, vy))
            segments.append((net, "F.Cu", 0.25, wx, wy, vx, vy))
            steps = max(4, int(math.hypot(vx - wx, vy - wy) / 0.15))
            for k in range(steps + 1):
                t = k / steps
                sx, sy = wx + (vx - wx) * t, wy + (vy - wy) * t
                mark_rect(occ_f, sx - 0.46, sx + 0.46, sy - 0.46, sy + 0.46, net)
                mark_rect(via_blk, sx - 0.68, sx + 0.68, sy - 0.68, sy + 0.68, net)
            mark_rect(occ_f, vx - 0.72, vx + 0.72, vy - 0.72, vy + 0.72, net)
            mark_rect(occ_b, vx - 0.72, vx + 0.72, vy - 0.72, vy + 0.72, net)
            mark_rect(via_blk, vx - 0.90, vx + 0.90, vy - 0.90, vy + 0.90, net)
            mark_rect(via_blk, vx - 0.62, vx + 0.62, vy - 0.62, vy + 0.62, '__HOLE__')

    def can_step(layer, gx, gy, net):
        g = occ_f if layer == 0 else occ_b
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
                ng = gc + 12.0
                if ng < gscore.get(nxt, 1e18):
                    gscore[nxt] = ng
                    parent[nxt] = cur
                    heapq.heappush(pq, (ng + abs(cx - tx) + abs(cy - ty), ng, nxt))
        return None

    by_net = {}
    for item in world_pads:
        if item[2].startswith("NC_") or item[2] in PLANE_NETS:
            continue
        by_net.setdefault(item[2], []).append(item)

    def net_span(items):
        xs = [i[3] for i in items]
        ys = [i[4] for i in items]
        return (max(xs) - min(xs)) + (max(ys) - min(ys))

    ordered = sorted(by_net.keys(), key=lambda n: (0 if n in POWER_ROUTED_NETS else 1, net_span(by_net[n])))

    for net in ordered:
        pads = by_net[net]
        w_trk = 0.40 if net in POWER_ROUTED_NETS else 0.25
        clr_r = w_trk / 2.0 + 0.36
        connected, remaining = [pads[0]], list(pads[1:])
        while remaining:
            _, pa, pb = min(
                ((math.hypot(a[3] - b[3], a[4] - b[4]), a, b) for a in connected for b in remaining),
                key=lambda t: t[0],
            )
            path = astar(pad_entries(pa[3], pa[4], pa[7], net), pad_entries(pb[3], pb[4], pb[7], net), net)
            if path is None:
                failures.append(f"ROUTE:{net}:{pa[0]}.{pa[1]}->{pb[0]}.{pb[1]}")
            else:
                l0, gx0, gy0 = path[0]
                ln, gxn, gyn = path[-1]
                lname0 = "F.Cu" if l0 == 0 else "B.Cu"
                lnamen = "F.Cu" if ln == 0 else "B.Cu"
                if math.hypot(pa[3] - gx0 * STEP, pa[4] - gy0 * STEP) > 0.01:
                    segments.append((net, lname0, w_trk, pa[3], pa[4], gx0 * STEP, gy0 * STEP))
                seg_start, prev_dir = path[0], None
                for i in range(1, len(path)):
                    cl, cx, cy = path[i]
                    pl, px, py = path[i - 1]
                    if cl != pl:
                        if (pl, px, py) != seg_start:
                            segments.append((net, "F.Cu" if pl == 0 else "B.Cu", w_trk,
                                             seg_start[1] * STEP, seg_start[2] * STEP, px * STEP, py * STEP))
                        vias.append((net, cx * STEP, cy * STEP))
                        seg_start, prev_dir = (cl, cx, cy), None
                    else:
                        d = (cx - px, cy - py)
                        if prev_dir is not None and d != prev_dir:
                            segments.append((net, "F.Cu" if cl == 0 else "B.Cu", w_trk,
                                             seg_start[1] * STEP, seg_start[2] * STEP, px * STEP, py * STEP))
                            seg_start = (pl, px, py)
                        prev_dir = d
                if path[-1] != seg_start:
                    segments.append((net, lnamen, w_trk,
                                     seg_start[1] * STEP, seg_start[2] * STEP, gxn * STEP, gyn * STEP))
                if math.hypot(pb[3] - gxn * STEP, pb[4] - gyn * STEP) > 0.01:
                    segments.append((net, lnamen, w_trk, gxn * STEP, gyn * STEP, pb[3], pb[4]))

                for i, (l, gx, gy) in enumerate(path):
                    x, y = gx * STEP, gy * STEP
                    g = occ_f if l == 0 else occ_b
                    mark_rect(g, x - clr_r, x + clr_r, y - clr_r, y + clr_r, net)
                    mark_rect(via_blk, x - (w_trk / 2 + 0.64), x + (w_trk / 2 + 0.64),
                              y - (w_trk / 2 + 0.64), y + (w_trk / 2 + 0.64), net)
                    if i > 0 and path[i - 1][0] != l:
                        mark_rect(occ_f, x - 0.72, x + 0.72, y - 0.72, y + 0.72, net)
                        mark_rect(occ_b, x - 0.72, x + 0.72, y - 0.72, y + 0.72, net)
                        mark_rect(via_blk, x - 0.90, x + 0.90, y - 0.90, y + 0.90, net)
                        mark_rect(via_blk, x - 0.62, x + 0.62, y - 0.62, y + 0.62, '__HOLE__')
            connected.append(pb)
            remaining.remove(pb)

    return segments, vias, failures


# ==============================================================================
# 5. PCB, PROJECT, DRU & BOM EMITTERS
# ==============================================================================
def make_zone(net_id: int, net_name: str, layer: str, x0: float, y0: float, x1: float, y1: float, tag: str) -> str:
    return (
        f'  (zone (net {net_id}) (net_name "/{net_name}") (layer "{layer}") (uuid "{det_uuid("Z:" + tag)}")\n'
        f'    (hatch edge 0.5)\n'
        f'    (connect_pads (clearance 0.28))\n'
        f'    (min_thickness 0.2)\n'
        f'    (filled_areas_thickness no)\n'
        f'    (fill (thermal_gap 0.3) (thermal_bridge_width 0.3))\n'
        f'    (polygon (pts (xy {x0:.2f} {y0:.2f}) (xy {x1:.2f} {y0:.2f}) (xy {x1:.2f} {y1:.2f}) (xy {x0:.2f} {y1:.2f})))\n'
        f'  )'
    )


def make_moat_keepout() -> str:
    return (
        f'  (zone (net 0) (net_name "") (layers "F.Cu" "In1.Cu" "In2.Cu" "B.Cu") (uuid "{det_uuid("Z:MOAT_5KV")}")\n'
        f'    (name "MOAT_5KV_CAN")\n'
        f'    (hatch edge 0.5)\n'
        f'    (keepout (tracks not_allowed) (vias not_allowed) (pads allowed) (copperpour not_allowed) (footprints allowed))\n'
        f'    (polygon (pts (xy 0.00 {MOAT_Y0:.2f}) (xy {BOARD_W:.2f} {MOAT_Y0:.2f}) (xy {BOARD_W:.2f} {MOAT_Y1:.2f}) (xy 0.00 {MOAT_Y1:.2f})))\n'
        f'  )'
    )


def build_project_and_dru(out_dir: Path, net_names: list[str]) -> None:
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
        "meta": {"filename": "MOD01_BLK1_CAN_FD.kicad_pro", "version": 3},
        "net_settings": {
            "classes": [
                {"bus_width": 12, "clearance": 0.2, "diff_pair_gap": 0.25, "diff_pair_via_gap": 0.25, "diff_pair_width": 0.2,
                 "line_style": 0, "microvia_diameter": 0.3, "microvia_drill": 0.1, "name": "Default",
                 "pcb_color": "rgba(0, 0, 0, 0.000)", "priority": 2147483647, "schematic_color": "rgba(0, 0, 0, 0.000)",
                 "track_width": 0.25, "via_diameter": 0.6, "via_drill": 0.3, "wire_width": 6},
                {"bus_width": 12, "clearance": 0.2, "diff_pair_gap": 0.25, "diff_pair_via_gap": 0.25, "diff_pair_width": 0.2,
                 "line_style": 0, "microvia_diameter": 0.3, "microvia_drill": 0.1, "name": "DOM_HOST",
                 "pcb_color": "rgba(0, 0, 0, 0.000)", "priority": 1, "schematic_color": "rgba(0, 0, 0, 0.000)",
                 "track_width": 0.25, "via_diameter": 0.6, "via_drill": 0.3, "wire_width": 6},
                {"bus_width": 12, "clearance": 0.2, "diff_pair_gap": 0.25, "diff_pair_via_gap": 0.25, "diff_pair_width": 0.2,
                 "line_style": 0, "microvia_diameter": 0.3, "microvia_drill": 0.1, "name": "DOM_CAN",
                 "pcb_color": "rgba(0, 0, 0, 0.000)", "priority": 2, "schematic_color": "rgba(0, 0, 0, 0.000)",
                 "track_width": 0.25, "via_diameter": 0.6, "via_drill": 0.3, "wire_width": 6},
            ],
            "netclass_assignments": {
                f"/{n}": ("DOM_HOST" if n in DOM_HOST_NETS else "DOM_CAN")
                for n in net_names
                if n in DOM_HOST_NETS or n in DOM_CAN_NETS
            },
        },
        "schematic": {"drawing": {"default_line_thickness": 6.0}},
    }
    (out_dir / "MOD01_BLK1_CAN_FD.kicad_pro").write_text(json.dumps(pro, indent=2) + "\n", encoding="utf-8")

    dru = (
        '(version 1)\n'
        '(rule "5kVrms_DOM_HOST_to_DOM_CAN"\n'
        '  (constraint clearance (min 7.45mm))\n'
        '  (condition "A.NetClass == \'DOM_HOST\' && B.NetClass == \'DOM_CAN\'")\n'
        ')\n'
    )
    (out_dir / "MOD01_BLK1_CAN_FD.kicad_dru").write_text(dru, encoding="utf-8")


def write_bom(out_bom: Path) -> None:
    with out_bom.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Block", "Ref", "Value", "MPN", "Footprint", "DNP", "Description"])
        for p in PARTS:
            w.writerow(["MOD01_BLK1", p["ref"], p["val"], p["mpn"], p["fp"], "", p["desc"]])


def main() -> None:
    src_pcb = Path("modular_test_hw/_source_v5.1/Board1_Industrial_Carrier/Board1_Industrial_Carrier.kicad_pcb")
    out_dir = Path("modular_test_hw/MOD01_BLK1_CAN_FD")
    out_dir.mkdir(parents=True, exist_ok=True)

    _, sym_uuids = generate_schematic(out_dir / "MOD01_BLK1_CAN_FD.kicad_sch")

    all_nets = sorted({net for p in PARTS for (_, net) in p["pins"].values() if not net.startswith("NC_")})
    net_ids = {n: i + 1 for i, n in enumerate(all_nets)}

    src_txt = src_pcb.read_text(encoding="utf-8")
    src_fps = {}
    for fblk in iter_blocks(src_txt, "(footprint"):
        rm = re.search(r'\(property\s+"Reference"\s+"([^"]+)"|\(fp_text\s+reference\s+"([^"]+)"', fblk)
        r = (rm.group(1) or rm.group(2)) if rm else ""
        if r:
            src_fps[r] = fblk

    fp_blocks, world_pads = [], []
    for p in PARTS:
        ref = p["ref"]
        cx, cy, rot_spec = p["pcb"]
        if "src_fp_ref" in p:
            raw_fp = src_fps[p["src_fp_ref"]]
            lpads = parse_local_pads(raw_fp)
            rot = pick_rotation(raw_fp, rot_spec, lpads)
            rot_pts = [kicad_rot(lp[1], lp[2], rot) for lp in lpads]
            ox = cx - (min(pt[0] for pt in rot_pts) + max(pt[0] for pt in rot_pts)) / 2.0
            oy = cy - (min(pt[1] for pt in rot_pts) + max(pt[1] for pt in rot_pts)) / 2.0
            fp_blocks.append(adapt_copied_footprint(raw_fp, ref, p["val"], sym_uuids[ref], net_ids, p["pins"], ox, oy, rot))
        else:
            raw_fp = synth_footprint(p["fp"], p["gen_fp"], ref, p["val"], sym_uuids[ref], net_ids, p["pins"])
            lpads = parse_local_pads(raw_fp)
            rot = pick_rotation(raw_fp, rot_spec, lpads)
            rot_pts = [kicad_rot(lp[1], lp[2], rot) for lp in lpads]
            ox = cx - (min(pt[0] for pt in rot_pts) + max(pt[0] for pt in rot_pts)) / 2.0
            oy = cy - (min(pt[1] for pt in rot_pts) + max(pt[1] for pt in rot_pts)) / 2.0
            fp_blocks.append(reorient_fp_pads(re.sub(r'\(at 0 0 0\)', f'(at {ox:.4f} {oy:.4f} {rot:g})', raw_fp, count=1), 0.0, rot))

        for (pnum, lx, ly, pw, ph, ptype), (rx, ry) in zip(lpads, rot_pts):
            if int(round(rot)) % 180 == 90:
                pw, ph = ph, pw
            world_pads.append((ref, pnum, p["pins"][pnum][1], ox + rx, oy + ry, pw, ph, ptype))

    segments, vias, failures = route_board(world_pads)
    if failures:
        raise RuntimeError(f"Routing incomplete ({len(failures)}): {failures}")

    net_decls = ['  (net 0 "")'] + [f'  (net {net_ids[n]} "/{n}")' for n in all_nets]
    seg_lines = [
        f'  (segment (start {x1:.4f} {y1:.4f}) (end {x2:.4f} {y2:.4f}) (width {w:.3f}) (layer "{lay}") (net {net_ids[n]}) (uuid "{det_uuid(f"SEG:{i}")}"))'
        for i, (n, lay, w, x1, y1, x2, y2) in enumerate(segments)
    ]
    via_lines = [
        f'  (via (at {vx:.4f} {vy:.4f}) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net {net_ids[n]}) (uuid "{det_uuid(f"VIA:{i}")}"))'
        for i, (n, vx, vy) in enumerate(vias)
    ]
    zones = [
        make_zone(net_ids["GND_SOC"], "GND_SOC", "In1.Cu", 0.50, 0.50, BOARD_W - 0.50, MOAT_Y0 - 0.45, "GND_SOC_L2"),
        make_zone(net_ids["VCC_3V3"], "VCC_3V3", "In2.Cu", 0.50, 0.50, BOARD_W - 0.50, MOAT_Y0 - 0.45, "VCC_3V3_L3"),
        make_zone(net_ids["GND_CAN"], "GND_CAN", "In1.Cu", 0.50, MOAT_Y1 + 0.45, BOARD_W - 0.50, BOARD_H - 0.50, "GND_CAN_L2"),
        make_zone(net_ids["5V_CAN"],  "5V_CAN",  "In2.Cu", 0.50, MOAT_Y1 + 0.45, BOARD_W - 0.50, BOARD_H - 0.50, "5V_CAN_L3"),
        make_moat_keepout(),
    ]
    silk_notes = [
        f'  (gr_rect (start 0.00 0.00) (end {BOARD_W:.2f} {BOARD_H:.2f}) (stroke (width 0.1) (type solid)) (fill none) (layer "Edge.Cuts") (uuid "{det_uuid("EDGE")}"))',
        f'  (gr_line (start 0.50 {MOAT_Y:.2f}) (end {BOARD_W - 0.50:.2f} {MOAT_Y:.2f}) (stroke (width 0.15) (type dash)) (layer "B.SilkS") (uuid "{det_uuid("MOAT_SILK")}"))',
        f'  (gr_text "MOD01 BLK1 CAN-FD v1.0 (mikroBUS+2)" (at {BOARD_W/2:.2f} 1.60 0) (layer "F.SilkS") (uuid "{det_uuid("SILK_HDR")}") (effects (font (size 0.9 0.9) (thickness 0.15))))',
        f'  (gr_text "5kVrms ISO BARRIER" (at {BOARD_W/2:.2f} {MOAT_Y:.2f} 0) (layer "B.SilkS") (uuid "{det_uuid("SILK_ISO")}") (effects (font (size 1.0 1.0) (thickness 0.15)) (justify mirror)))',
        f'  (gr_text "L9=5V L10=GND (KEY)" (at 15.24 29.00 0) (layer "B.SilkS") (uuid "{det_uuid("SILK_KEY")}") (effects (font (size 0.8 0.8) (thickness 0.14)) (justify mirror)))',
    ]

    pcb_txt = (
        '(kicad_pcb\n'
        '  (version 20241229)\n'
        '  (generator "mod01_blk1_gen")\n'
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
    out_pcb = out_dir / "MOD01_BLK1_CAN_FD.kicad_pcb"
    verify_sexp_balance(pcb_txt, out_pcb.name)
    out_pcb.write_text(pcb_txt, encoding="utf-8")

    build_project_and_dru(out_dir, all_nets)
    write_bom(out_dir / "MOD01_BLK1_CAN_FD_BOM.csv")

    host_y_max = max(
        [p[4] + p[6] / 2 for p in world_pads if p[2] in DOM_HOST_NETS]
        + [vy + 0.30 for n, _, vy in vias if n in DOM_HOST_NETS]
        + [max(y1, y2) + w / 2 for n, _, w, _, y1, _, y2 in segments if n in DOM_HOST_NETS]
    )
    can_y_min = min(
        [p[4] - p[6] / 2 for p in world_pads if p[2] in DOM_CAN_NETS]
        + [vy - 0.30 for n, _, vy in vias if n in DOM_CAN_NETS]
        + [min(y1, y2) - w / 2 for n, _, w, _, y1, _, y2 in segments if n in DOM_CAN_NETS]
    )
    nc_synced = sync_nc_nets_from_sch(out_dir)
    print(f"[OK] Generated {out_dir}/MOD01_BLK1_CAN_FD.kicad_{{sch,pcb,pro,dru}} + BOM.csv")
    print(f"     Synced NC nets to PCB/PRO: {nc_synced}")
    print(f"     Parts: {len(PARTS)} | Nets: {len(all_nets)} | Segments: {len(segments)} | Vias: {len(vias)}")
    print(f"     5 kVrms Moat Check: DOM_HOST max_y={host_y_max:.2f} mm <-> DOM_CAN min_y={can_y_min:.2f} mm => gap={can_y_min - host_y_max:.2f} mm")



def sync_nc_nets_from_sch(out_dir: Path) -> int:
    import shutil, subprocess, tempfile
    sch_path = out_dir / "MOD01_BLK1_CAN_FD.kicad_sch"
    pcb_path = out_dir / "MOD01_BLK1_CAN_FD.kicad_pcb"
    pro_path = out_dir / "MOD01_BLK1_CAN_FD.kicad_pro"
    cli = shutil.which("kicad-cli") or "/usr/bin/kicad-cli"
    with tempfile.TemporaryDirectory() as td:
        net_path = Path(td) / "mod01.net"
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
    assert ins != -1, "No footprint section found in PCB"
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

    # Assign all 9 DOM_HOST unconnected pins to DOM_HOST so U101.5 stays covered by the 7.45 mm rule
    pro = json.loads(pro_path.read_text(encoding="utf-8"))
    assigns = pro["net_settings"]["netclass_assignments"]
    for n in uniq_nc:
        assigns[n] = "DOM_HOST"
    pro_path.write_text(json.dumps(pro, indent=2) + "\n", encoding="utf-8")
    return len(uniq_nc)


if __name__ == "__main__":
    main()
