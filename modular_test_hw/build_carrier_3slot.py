#!/usr/bin/env python3
"""
Generate standalone KiCad 9.0.2 project:
  modular_test_hw/CARRIER_3SLOT_98x98/
    - CARRIER_3SLOT_98x98.kicad_sch  (J001, J002, 3x mikroBUS+2, 3x J_ISO, patch & bench headers)
    - CARRIER_3SLOT_98x98.kicad_pcb  (4-layer 98.0 x 98.0 mm ENIG, 8.00 mm galvanic moat, 4x M3 NPTH)
    - CARRIER_3SLOT_98x98.kicad_pro  (min drill 0.30 mm, netclasses DOM_HOST / DOM_SENS)
    - CARRIER_3SLOT_98x98.kicad_dru  (8.00 mm DOM_HOST <-> DOM_SENS creepage rule)
    - CARRIER_3SLOT_98x98_BOM.csv    (complete passive/through-hole BOM)

Writes ONLY to modular_test_hw/CARRIER_3SLOT_98x98/.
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

NS = uuid.UUID("ca331e00-9898-4b7c-a12f-0035107ca001")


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
# 1. BOARD GEOMETRY, PINOUTS & COMPONENT CATALOG
# ==============================================================================
BOARD_W = 98.00
BOARD_H = 98.00
MOAT_Y = 56.50
MOAT_Y0 = 52.50  # 8.00 mm copper-free galvanic isolation band (52.50 .. 60.50 mm)
MOAT_Y1 = 60.50
MOUNT_HOLES = [(4.0, 4.0), (94.0, 4.0), (4.0, 94.0), (94.0, 94.0)]

J001_PINS = {
    "1":  ("3V3",        "VCC_3V3"),        "2":  ("5V_SENSE",   "VEXP_5V_SENSE"),
    "3":  ("I2C_SDA",    "I2C_SDA"),        "4":  ("5V_SENSE",   "VEXP_5V_SENSE"),
    "5":  ("I2C_SCL",    "I2C_SCL"),        "6":  ("GND",        "GND_SOC"),
    "7":  ("TTL_OUT_0",  "TTL_OUT_0"),      "8":  ("RS485_TX",   "EXPI_RS485_TX"),
    "9":  ("GND",        "GND_SOC"),        "10": ("RS485_RX",   "EXPI_RS485_RX"),
    "11": ("RS485_DE",   "EXPI_RS485_DE"),  "12": ("PLC_OUT_0",  "EXPI_PLC_OUT_0"),
    "13": ("CAN_RX",     "EXPI_CAN_RX"),    "14": ("GND",        "GND_SOC"),
    "15": ("EXP_nINT",   "EXP_nINT"),       "16": ("PLC_IN_0",   "EXPI_PLC_IN_0"),
    "17": ("3V3",        "VCC_3V3"),        "18": ("PLC_IN_1",   "EXPI_PLC_IN_1"),
    "19": ("SPI_MOSI",   "EXPI_SPI3_MOSI"), "20": ("GND",        "GND_SOC"),
    "21": ("SPI_MISO",   "EXPI_SPI3_MISO"), "22": ("CAN_TX",     "EXPI_CAN_TX"),
    "23": ("SPI_SCK",    "EXPI_SPI3_SCK"),  "24": ("SPI_CS0",    "EXPI_SPI3_CS0"),
    "25": ("GND",        "GND_SOC"),        "26": ("SPI_CS1",    "EXPI_SPI3_CS1"),
    "27": ("RS232_TX",   "EXPI_RS232_TX"),  "28": ("RS232_RX",   "EXPI_RS232_RX"),
    "29": ("TTL_IN_0",   "TTL_IN_0"),       "30": ("GND",        "GND_SOC"),
    "31": ("TTL_IN_1",   "TTL_IN_1"),       "32": ("TTL_OUT_1",  "TTL_OUT_1"),
    "33": ("PLC_OUT_1",  "EXPI_PLC_OUT_1"), "34": ("GND",        "GND_SOC"),
    "35": ("PLC_OUT_2",  "EXPI_PLC_OUT_2"), "36": ("PLC_IN_2",   "EXPI_PLC_IN_2"),
    "37": ("PLC_IN_3",   "EXPI_PLC_IN_3"),  "38": ("PLC_OUT_3",  "EXPI_PLC_OUT_3"),
    "39": ("GND",        "GND_SOC"),        "40": ("SPARE_IO",   "HOST_SPARE_IO"),
}

J002_PINS = {
    "1":  ("5V_MAIN_1",   "5V_MAIN"),     "2":  ("5V_MAIN_2",   "5V_MAIN"),
    "3":  ("5V_MAIN_3",   "5V_MAIN"),     "4":  ("GND_1",       "GND_SOC"),
    "5":  ("GND_2",       "GND_SOC"),     "6":  ("GND_3",       "GND_SOC"),
    "7":  ("PG_5V_MAIN",  "PG_5V_MAIN"),  "8":  ("PG_SENS_ISO", "PG_SENS_ISO"),
    "9":  ("CAN_EN",      "CAN_EN"),      "10": ("SENS_EN",     "SENS_EN"),
    "11": ("PLC_EN",      "PLC_EN"),      "12": ("AUX_CTRL",    "HOST_SPARE_IO"),
}

PARTS = [
    dict(
        ref="J001", val="Host EXPI/RPi 2x20", mpn="61304021121",
        fp="Connector_PinHeader_2.54mm:PinHeader_2x20_P2.54mm_Vertical",
        gen_fp=("hdr", 2, 20), lib_id="CAR:Conn_J001_2x20", in_bom=True,
        desc="40-Pin Host Stacking Header (FRDM-i.MX9x / RPi Zero 2W; rot=270 so Pi overhangs North clear of slots)",
        pins=J001_PINS, sch=(60.96, 127.00), pcb=(39.37, 5.08, 270),
    ),
    dict(
        ref="J002", val="Stack Pwr/Ctrl 2x6", mpn="61301221121",
        fp="Connector_PinHeader_2.54mm:PinHeader_2x06_P2.54mm_Vertical",
        gen_fp=("hdr", 2, 6), lib_id="CAR:Conn_J002_2x06", in_bom=True,
        desc="12-Pin Inter-Carrier Power & Control Stacking Header (3x 5V_MAIN, 3x GND_SOC, PG/EN)",
        pins=J002_PINS, sch=(60.96, 226.06), pcb=(81.28, 5.08, 90),
    ),
    dict(
        ref="J003", val="5V_HOST_TIE 1x2", mpn="61300211121",
        fp="Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical",
        gen_fp=("hdr", 1, 2), lib_id="CAR:Conn_01x02", in_bom=True,
        desc="Close shunt to tie 5V_MAIN to J001 5V; leave OPEN when Pi Zero 2W is powered via USB PWR_IN",
        pins={"1": ("5V_MAIN", "5V_MAIN"), "2": ("VEXP_5V", "VEXP_5V_SENSE")},
        sch=(121.92, 53.34), pcb=(6.985, 17.78, 0),
    ),
    dict(
        ref="J_BENCH_HOST", val="BENCH_HOST 1x3", mpn="61300311121",
        fp="Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical",
        gen_fp=("hdr", 1, 3), lib_id="CAR:Conn_BenchHost", in_bom=True,
        desc="Host-Side External Bench Power Tap (1=5V_MAIN, 2=VCC_3V3, 3=GND_SOC)",
        pins={"1": ("5V_MAIN", "5V_MAIN"), "2": ("VCC_3V3", "VCC_3V3"), "3": ("GND_SOC", "GND_SOC")},
        sch=(121.92, 76.20), pcb=(14.605, 17.78, 90),
    ),
    dict(
        ref="J_INT_PU", val="INT_PU_EN 1x2", mpn="61300211121",
        fp="Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical",
        gen_fp=("hdr", 1, 2), lib_id="CAR:Conn_IntPU", in_bom=True,
        desc="Close shunt to enable onboard 4.7k pull-up R1 on shared open-drain EXP_nINT",
        pins={"1": ("EXP_nINT", "EXP_nINT"), "2": ("INT_PU_N", "INT_PU_NODE")},
        sch=(121.92, 101.60), pcb=(21.59, 17.78, 0),
    ),
    dict(
        ref="R1", val="4.7k", mpn="RC0603FR-074K7L",
        fp="Resistor_SMD:R_0603_1608Metric",
        gen_fp=("0603",), lib_id="CAR:R", in_bom=True,
        desc="Selectable EXP_nINT 4.7k pull-up resistor (via J_INT_PU)",
        pins={"1": ("1", "VCC_3V3"), "2": ("2", "INT_PU_NODE")},
        sch=(121.92, 121.92), pcb=(24.765, 17.78, 90),
    ),
    dict(
        ref="J_SL2_CS", val="SL2_CS_SEL 1x3", mpn="61300311121",
        fp="Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical",
        gen_fp=("hdr", 1, 3), lib_id="CAR:Conn_SL2CS", in_bom=True,
        desc="Slot 2 L3(CS) Select: 1-2 = SPI_CS1 (coexist w/ MOD01 in SL1); 2-3 = SPI_CS0 (solo BLK6)",
        pins={"1": ("CS1", "EXPI_SPI3_CS1"), "2": ("SL2_CS", "SL2_CS_SEL"), "3": ("CS0", "EXPI_SPI3_CS0")},
        sch=(121.92, 144.78), pcb=(30.48, 17.78, 90),
    ),
    dict(
        ref="J_GPIO_AUX", val="GPIO_PATCH 1x10", mpn="61301011121",
        fp="Connector_PinHeader_2.54mm:PinHeader_1x10_P2.54mm_Vertical",
        gen_fp=("hdr", 1, 10), lib_id="CAR:Conn_Patch_1x10", in_bom=True,
        desc="Single-Row Host GPIO/UART Patch Header (TTL_IN0/1, TTL_OUT0/1, RS232_TX/RX, SPARE, CAN/SENS/PLC_EN)",
        pins={
            "1": ("TTL_IN_0", "TTL_IN_0"),       "2": ("TTL_IN_1", "TTL_IN_1"),
            "3": ("TTL_OUT_0", "TTL_OUT_0"),     "4": ("TTL_OUT_1", "TTL_OUT_1"),
            "5": ("RS232_TX", "EXPI_RS232_TX"),  "6": ("RS232_RX", "EXPI_RS232_RX"),
            "7": ("SPARE_IO", "HOST_SPARE_IO"),  "8": ("CAN_EN", "CAN_EN"),
            "9": ("SENS_EN", "SENS_EN"),         "10": ("PLC_EN", "PLC_EN"),
        },
        sch=(121.92, 190.50), pcb=(48.26, 17.78, 90),
    ),
    dict(
        ref="J_SL3_A", val="SL3_TXRX_SEL 2x3", mpn="61300621121",
        fp="Connector_PinHeader_2.54mm:PinHeader_2x03_P2.54mm_Vertical",
        gen_fp=("hdr", 2, 3), lib_id="CAR:Conn_SL3A", in_bom=True,
        desc="Slot 3 R4(TX)/R3(RX) Select: 1-3&2-4 = PLC_OUT3/2 (BLK8); 3-5&4-6 = RS232_TX/RX (BLK3)",
        pins={
            "1": ("PLC_O3", "EXPI_PLC_OUT_3"), "2": ("PLC_O2", "EXPI_PLC_OUT_2"),
            "3": ("SL3_R4", "SL3_R4_SEL"),     "4": ("SL3_R3", "SL3_R3_SEL"),
            "5": ("232_TX", "EXPI_RS232_TX"),  "6": ("232_RX", "EXPI_RS232_RX"),
        },
        sch=(121.92, 238.76), pcb=(66.04, 17.78, 90),
    ),
    dict(
        ref="J_SL3_B", val="SL3_IN_SEL 2x3", mpn="61300621121",
        fp="Connector_PinHeader_2.54mm:PinHeader_2x03_P2.54mm_Vertical",
        gen_fp=("hdr", 2, 3), lib_id="CAR:Conn_SL3B", in_bom=True,
        desc="Slot 3 L1/L3 Select: 1-3&2-4 = PLC_IN0/1 (BLK8); 3-5&4-6 = TTL_IN0/1 (BLK9)",
        pins={
            "1": ("PLC_I0", "EXPI_PLC_IN_0"),  "2": ("PLC_I1", "EXPI_PLC_IN_1"),
            "3": ("SL3_L1", "SL3_L1_SEL"),     "4": ("SL3_L3", "SL3_L3_SEL"),
            "5": ("TTL_I0", "TTL_IN_0"),       "6": ("TTL_I1", "TTL_IN_1"),
        },
        sch=(121.92, 269.24), pcb=(76.20, 17.78, 90),
    ),
    dict(ref="C1", val="10uF 16V", mpn="GRM21BR71C106KE15L", fp="Capacitor_SMD:C_0805_2012Metric",
         gen_fp=("0805",), lib_id="CAR:C", in_bom=True, desc="Carrier VCC_3V3 bulk decoupling",
         pins={"1": ("1", "VCC_3V3"), "2": ("2", "GND_SOC")}, sch=(172.72, 53.34), pcb=(83.82, 17.78, 90)),
    dict(ref="C2", val="0.1uF", mpn="GRM188R71E104KA01D", fp="Capacitor_SMD:C_0603_1608Metric",
         gen_fp=("0603",), lib_id="CAR:C", in_bom=True, desc="Carrier VCC_3V3 HF bypass",
         pins={"1": ("1", "VCC_3V3"), "2": ("2", "GND_SOC")}, sch=(172.72, 71.12), pcb=(86.995, 17.78, 90)),
    dict(ref="C3", val="10uF 16V", mpn="GRM21BR71C106KE15L", fp="Capacitor_SMD:C_0805_2012Metric",
         gen_fp=("0805",), lib_id="CAR:C", in_bom=True, desc="Carrier 5V_MAIN bulk decoupling",
         pins={"1": ("1", "5V_MAIN"), "2": ("2", "GND_SOC")}, sch=(172.72, 88.90), pcb=(90.17, 17.78, 90)),
    dict(ref="C4", val="0.1uF", mpn="GRM188R71E104KA01D", fp="Capacitor_SMD:C_0603_1608Metric",
         gen_fp=("0603",), lib_id="CAR:C", in_bom=True, desc="Carrier 5V_MAIN HF bypass",
         pins={"1": ("1", "5V_MAIN"), "2": ("2", "GND_SOC")}, sch=(172.72, 106.68), pcb=(93.345, 17.78, 90)),
    dict(
        ref="J_SL1_L", val="SL1 mikroBUS+2 L", mpn="61301011821",
        fp="Connector_PinSocket_2.54mm:PinSocket_1x10_P2.54mm_Vertical",
        gen_fp=("hdr", 1, 10), lib_id="CAR:Slot_L_1x10", in_bom=True,
        desc="Slot 1 Left Female Socket 1x10 (L1-L8 std + L9=5V L10=GND keying; default MOD01_BLK1 / BLK0A)",
        pins={
            "1": ("L1_AN", "PG_5V_MAIN"),       "2": ("L2_RST", "CAN_EN"),
            "3": ("L3_CS", "EXPI_SPI3_CS0"),    "4": ("L4_SCK", "EXPI_SPI3_SCK"),
            "5": ("L5_MISO", "EXPI_SPI3_MISO"), "6": ("L6_MOSI", "EXPI_SPI3_MOSI"),
            "7": ("L7_3V3", "VCC_3V3"),         "8": ("L8_GND", "GND_SOC"),
            "9": ("L9_5V", "5V_MAIN"),          "10": ("L10_GND", "GND_SOC"),
        },
        sch=(228.60, 71.12), pcb=(6.985, 36.83, 0),
    ),
    dict(
        ref="J_SL1_R", val="SL1 mikroBUS R", mpn="61300811821",
        fp="Connector_PinSocket_2.54mm:PinSocket_1x08_P2.54mm_Vertical",
        gen_fp=("hdr", 1, 8), lib_id="CAR:Slot_R_1x08", in_bom=True,
        desc="Slot 1 Right Female Socket 1x8 (R9-R10 solid FR-4 blocks 180 deg flip)",
        pins={
            "1": ("R1_PWM", "PG_SENS_ISO"),     "2": ("R2_INT", "EXP_nINT"),
            "3": ("R3_RX", "EXPI_CAN_RX"),      "4": ("R4_TX", "EXPI_CAN_TX"),
            "5": ("R5_SCL", "I2C_SCL"),         "6": ("R6_SDA", "I2C_SDA"),
            "7": ("R7_5V", "5V_MAIN"),          "8": ("R8_GND", "GND_SOC"),
        },
        sch=(266.70, 71.12), pcb=(29.845, 34.29, 0),
    ),
    dict(
        ref="J_SL2_L", val="SL2 mikroBUS+2 L", mpn="61301011821",
        fp="Connector_PinSocket_2.54mm:PinSocket_1x10_P2.54mm_Vertical",
        gen_fp=("hdr", 1, 10), lib_id="CAR:Slot_L_1x10", in_bom=True,
        desc="Slot 2 Left Female Socket 1x10 (SPI0 + J_SL2_CS selectable CS1/CS0; default BLK2/BLK6/BLK0B/BLK4)",
        pins={
            "1": ("L1_AN", "EXPI_SPI3_CS1"),    "2": ("L2_RST", "EXPI_RS485_DE"),
            "3": ("L3_CS", "SL2_CS_SEL"),       "4": ("L4_SCK", "EXPI_SPI3_SCK"),
            "5": ("L5_MISO", "EXPI_SPI3_MISO"), "6": ("L6_MOSI", "EXPI_SPI3_MOSI"),
            "7": ("L7_3V3", "VCC_3V3"),         "8": ("L8_GND", "GND_SOC"),
            "9": ("L9_5V", "5V_MAIN"),          "10": ("L10_GND", "GND_SOC"),
        },
        sch=(228.60, 144.78), pcb=(37.465, 36.83, 0),
    ),
    dict(
        ref="J_SL2_R", val="SL2 mikroBUS R", mpn="61300811821",
        fp="Connector_PinSocket_2.54mm:PinSocket_1x08_P2.54mm_Vertical",
        gen_fp=("hdr", 1, 8), lib_id="CAR:Slot_R_1x08", in_bom=True,
        desc="Slot 2 Right Female Socket 1x8 (RS-485 UART0 + Shared I2C1/INT)",
        pins={
            "1": ("R1_PWM", "SENS_EN"),         "2": ("R2_INT", "EXP_nINT"),
            "3": ("R3_RX", "EXPI_RS485_RX"),    "4": ("R4_TX", "EXPI_RS485_TX"),
            "5": ("R5_SCL", "I2C_SCL"),         "6": ("R6_SDA", "I2C_SDA"),
            "7": ("R7_5V", "5V_MAIN"),          "8": ("R8_GND", "GND_SOC"),
        },
        sch=(266.70, 144.78), pcb=(60.325, 34.29, 0),
    ),
    dict(
        ref="J_SL3_L", val="SL3 mikroBUS+2 L", mpn="61301011821",
        fp="Connector_PinSocket_2.54mm:PinSocket_1x10_P2.54mm_Vertical",
        gen_fp=("hdr", 1, 10), lib_id="CAR:Slot_L_1x10", in_bom=True,
        desc="Slot 3 Left Female Socket 1x10 (BLK8 PLC default; L1/L3 switchable to TTL_IN0/1 via J_SL3_B)",
        pins={
            "1": ("L1_AN", "SL3_L1_SEL"),       "2": ("L2_RST", "PLC_EN"),
            "3": ("L3_CS", "SL3_L3_SEL"),       "4": ("L4_SCK", "EXPI_PLC_IN_2"),
            "5": ("L5_MISO", "EXPI_PLC_IN_3"),  "6": ("L6_MOSI", "EXPI_PLC_OUT_0"),
            "7": ("L7_3V3", "VCC_3V3"),         "8": ("L8_GND", "GND_SOC"),
            "9": ("L9_5V", "5V_MAIN"),          "10": ("L10_GND", "GND_SOC"),
        },
        sch=(228.60, 218.44), pcb=(67.945, 36.83, 0),
    ),
    dict(
        ref="J_SL3_R", val="SL3 mikroBUS R", mpn="61300811821",
        fp="Connector_PinSocket_2.54mm:PinSocket_1x08_P2.54mm_Vertical",
        gen_fp=("hdr", 1, 8), lib_id="CAR:Slot_R_1x08", in_bom=True,
        desc="Slot 3 Right Female Socket 1x8 (R3/R4 switchable PLC_OUT2/3 vs RS232 via J_SL3_A)",
        pins={
            "1": ("R1_PWM", "EXPI_PLC_OUT_1"),  "2": ("R2_INT", "EXP_nINT"),
            "3": ("R3_RX", "SL3_R3_SEL"),       "4": ("R4_TX", "SL3_R4_SEL"),
            "5": ("R5_SCL", "I2C_SCL"),         "6": ("R6_SDA", "I2C_SDA"),
            "7": ("R7_5V", "5V_MAIN"),          "8": ("R8_GND", "GND_SOC"),
        },
        sch=(266.70, 218.44), pcb=(90.805, 34.29, 0),
    ),
    dict(
        ref="J_ISO_1", val="SL1 J_ISO 1x6", mpn="61300611821",
        fp="Connector_PinSocket_2.54mm:PinSocket_1x06_P2.54mm_Vertical",
        gen_fp=("hdr", 1, 6), lib_id="CAR:J_ISO_1x06", in_bom=True,
        desc="Slot 1 Isolated DOM_SENS Socket (+1.27 mm keyed offset; 3V3_S, GND_S, ISO_SCL, ISO_SDA, 5V_S, GND_S)",
        pins={"1": ("3V3_SENS", "3V3_SENS"), "2": ("GND_S1", "GND_SENS"), "3": ("ISO_SCL", "I2C_ISO_SCL"),
              "4": ("ISO_SDA", "I2C_ISO_SDA"), "5": ("5V_SENS", "5V_SENS"), "6": ("GND_S2", "GND_SENS")},
        sch=(325.12, 71.12), pcb=(19.685, 67.31, 90),
    ),
    dict(
        ref="J_ISO_2", val="SL2 J_ISO 1x6", mpn="61300611821",
        fp="Connector_PinSocket_2.54mm:PinSocket_1x06_P2.54mm_Vertical",
        gen_fp=("hdr", 1, 6), lib_id="CAR:J_ISO_1x06", in_bom=True,
        desc="Slot 2 Isolated DOM_SENS Socket (bussed across all 3 slots)",
        pins={"1": ("3V3_SENS", "3V3_SENS"), "2": ("GND_S1", "GND_SENS"), "3": ("ISO_SCL", "I2C_ISO_SCL"),
              "4": ("ISO_SDA", "I2C_ISO_SDA"), "5": ("5V_SENS", "5V_SENS"), "6": ("GND_S2", "GND_SENS")},
        sch=(325.12, 119.38), pcb=(50.165, 67.31, 90),
    ),
    dict(
        ref="J_ISO_3", val="SL3 J_ISO 1x6", mpn="61300611821",
        fp="Connector_PinSocket_2.54mm:PinSocket_1x06_P2.54mm_Vertical",
        gen_fp=("hdr", 1, 6), lib_id="CAR:J_ISO_1x06", in_bom=True,
        desc="Slot 3 Isolated DOM_SENS Socket (bussed across all 3 slots)",
        pins={"1": ("3V3_SENS", "3V3_SENS"), "2": ("GND_S1", "GND_SENS"), "3": ("ISO_SCL", "I2C_ISO_SCL"),
              "4": ("ISO_SDA", "I2C_ISO_SDA"), "5": ("5V_SENS", "5V_SENS"), "6": ("GND_S2", "GND_SENS")},
        sch=(325.12, 167.64), pcb=(80.645, 67.31, 90),
    ),
    dict(
        ref="J_ISO_LINK", val="ISO_STACK_LINK 1x6", mpn="61300611121",
        fp="Connector_PinHeader_2.54mm:PinHeader_1x06_P2.54mm_Vertical",
        gen_fp=("hdr", 1, 6), lib_id="CAR:J_ISO_1x06", in_bom=True,
        desc="Carrier-to-Carrier DOM_SENS Interlink Header (connect stacked carriers via 6-pin 0.1in ribbon jumper)",
        pins={"1": ("3V3_SENS", "3V3_SENS"), "2": ("GND_S1", "GND_SENS"), "3": ("ISO_SCL", "I2C_ISO_SCL"),
              "4": ("ISO_SDA", "I2C_ISO_SDA"), "5": ("5V_SENS", "5V_SENS"), "6": ("GND_S2", "GND_SENS")},
        sch=(325.12, 215.90), pcb=(49.53, 94.615, 90),
    ),
    dict(
        ref="J_BENCH_ISO", val="BENCH_SENS_ISO 1x4", mpn="61300411121",
        fp="Connector_PinHeader_2.54mm:PinHeader_1x04_P2.54mm_Vertical",
        gen_fp=("hdr", 1, 4), lib_id="CAR:Conn_BenchIso", in_bom=True,
        desc="External Isolated Sensor Bench Supply Header (1=5V_SENS, 2=3V3_SENS, 3=GND_SENS, 4=GND_SENS)",
        pins={"1": ("5V_SENS", "5V_SENS"), "2": ("3V3_SENS", "3V3_SENS"), "3": ("GND_S1", "GND_SENS"), "4": ("GND_S2", "GND_SENS")},
        sch=(375.92, 71.12), pcb=(20.32, 94.615, 90),
    ),
    dict(
        ref="J_ISO_PU", val="ISO_I2C_PU 2x2", mpn="61300421121",
        fp="Connector_PinHeader_2.54mm:PinHeader_2x02_P2.54mm_Vertical",
        gen_fp=("hdr", 2, 2), lib_id="CAR:Conn_IsoPU", in_bom=True,
        desc="Close 1-2 & 3-4 to enable 4.7k pull-ups R2/R3 on I2C_ISO when testing without BLK4",
        pins={"1": ("SCL_PU", "ISO_SCL_PU"), "2": ("ISO_SCL", "I2C_ISO_SCL"),
              "3": ("SDA_PU", "ISO_SDA_PU"), "4": ("ISO_SDA", "I2C_ISO_SDA")},
        sch=(375.92, 114.30), pcb=(73.66, 93.98, 0),
    ),
    dict(ref="R2", val="4.7k", mpn="RC0603FR-074K7L", fp="Resistor_SMD:R_0603_1608Metric",
         gen_fp=("0603",), lib_id="CAR:R", in_bom=True, desc="Selectable I2C_ISO_SCL 4.7k pull-up (via J_ISO_PU)",
         pins={"1": ("1", "3V3_SENS"), "2": ("2", "ISO_SCL_PU")}, sch=(375.92, 144.78), pcb=(73.66, 86.36, 0)),
    dict(ref="R3", val="4.7k", mpn="RC0603FR-074K7L", fp="Resistor_SMD:R_0603_1608Metric",
         gen_fp=("0603",), lib_id="CAR:R", in_bom=True, desc="Selectable I2C_ISO_SDA 4.7k pull-up (via J_ISO_PU)",
         pins={"1": ("1", "3V3_SENS"), "2": ("2", "ISO_SDA_PU")}, sch=(375.92, 162.56), pcb=(78.74, 86.36, 0)),
    dict(ref="C5", val="10uF 16V", mpn="GRM21BR71C106KE15L", fp="Capacitor_SMD:C_0805_2012Metric",
         gen_fp=("0805",), lib_id="CAR:C", in_bom=True, desc="Isolated 3V3_SENS bus bulk decoupling",
         pins={"1": ("1", "3V3_SENS"), "2": ("2", "GND_SENS")}, sch=(375.92, 185.42), pcb=(15.24, 78.74, 0)),
    dict(ref="C6", val="0.1uF", mpn="GRM188R71E104KA01D", fp="Capacitor_SMD:C_0603_1608Metric",
         gen_fp=("0603",), lib_id="CAR:C", in_bom=True, desc="Isolated 3V3_SENS bus HF bypass",
         pins={"1": ("1", "3V3_SENS"), "2": ("2", "GND_SENS")}, sch=(375.92, 203.20), pcb=(20.32, 78.74, 0)),
    dict(ref="C7", val="10uF 16V", mpn="GRM21BR71C106KE15L", fp="Capacitor_SMD:C_0805_2012Metric",
         gen_fp=("0805",), lib_id="CAR:C", in_bom=True, desc="Isolated 5V_SENS bus bulk decoupling",
         pins={"1": ("1", "5V_SENS"), "2": ("2", "GND_SENS")}, sch=(375.92, 220.98), pcb=(25.40, 78.74, 0)),
    dict(ref="C8", val="0.1uF", mpn="GRM188R71E104KA01D", fp="Capacitor_SMD:C_0603_1608Metric",
         gen_fp=("0603",), lib_id="CAR:C", in_bom=True, desc="Isolated 5V_SENS bus HF bypass",
         pins={"1": ("1", "5V_SENS"), "2": ("2", "GND_SENS")}, sch=(375.92, 238.76), pcb=(30.48, 78.74, 0)),
    dict(ref="H1", val="M3_NPTH", mpn="", fp="MountingHole:MountingHole_3.2mm_M3",
         gen_fp=("npth", 3.2), lib_id="CAR:MountingHole", in_bom=False, desc="Corner M3 Mounting Hole NW (NPTH)",
         pins={}, sch=(172.72, 144.78), pcb=(4.0, 4.0, 0)),
    dict(ref="H2", val="M3_NPTH", mpn="", fp="MountingHole:MountingHole_3.2mm_M3",
         gen_fp=("npth", 3.2), lib_id="CAR:MountingHole", in_bom=False, desc="Corner M3 Mounting Hole NE (NPTH)",
         pins={}, sch=(172.72, 162.56), pcb=(94.0, 4.0, 0)),
    dict(ref="H3", val="M3_NPTH", mpn="", fp="MountingHole:MountingHole_3.2mm_M3",
         gen_fp=("npth", 3.2), lib_id="CAR:MountingHole", in_bom=False, desc="Corner M3 Mounting Hole SW (NPTH)",
         pins={}, sch=(172.72, 180.34), pcb=(4.0, 94.0, 0)),
    dict(ref="H4", val="M3_NPTH", mpn="", fp="MountingHole:MountingHole_3.2mm_M3",
         gen_fp=("npth", 3.2), lib_id="CAR:MountingHole", in_bom=False, desc="Corner M3 Mounting Hole SE (NPTH)",
         pins={}, sch=(172.72, 198.12), pcb=(94.0, 94.0, 0)),
]

DOM_SENS_NETS = {"3V3_SENS", "5V_SENS", "GND_SENS", "I2C_ISO_SCL", "I2C_ISO_SDA", "ISO_SCL_PU", "ISO_SDA_PU"}
PLANE_NETS = {"GND_SOC", "VCC_3V3", "GND_SENS", "3V3_SENS"}
POWER_ROUTED_NETS = {"5V_MAIN", "VEXP_5V_SENSE", "5V_SENS"}


def build_lib_symbol(lib_id: str, ref_prefix: str, left_pins: list[tuple[str, str]], right_pins: list[tuple[str, str]], in_bom: bool):
    unit_base = lib_id.split(":", 1)[-1]
    half_w = 8.89 if (len(left_pins) + len(right_pins) > 8) else (7.62 if (len(left_pins) + len(right_pins) > 4) else 5.08)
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
    bom_s = "yes" if in_bom else "no"

    sexp = (
        f'    (symbol "{lib_id}"\n'
        f'      (pin_names (offset 1.016))\n'
        f'      (exclude_from_sim no)\n'
        f'      (in_bom {bom_s})\n'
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
        + ("\n".join(pin_lines) + "\n" if pin_lines else "")
        + f'      )\n'
        f'    )'
    )
    return sexp, pin_pos


def generate_schematic(out_sch: Path) -> tuple[str, dict[str, str]]:
    root_uuid = det_uuid("CARRIER_3SLOT_ROOT_SCH")
    lib_defs, lib_pins = {}, {}

    for part in PARTS:
        lid = part["lib_id"]
        if lid in lib_defs:
            continue
        pitems = sorted(part["pins"].items(), key=lambda kv: int(kv[0]))
        if not pitems:
            lp, rp = [], []
        elif part["gen_fp"][0] == "hdr" and part["gen_fp"][1] == 2:
            lp = [(p, n) for p, (n, _) in pitems if int(p) % 2 == 1]
            rp = [(p, n) for p, (n, _) in pitems if int(p) % 2 == 0]
        elif len(pitems) == 2:
            lp = [(pitems[0][0], pitems[0][1][0])]
            rp = [(pitems[1][0], pitems[1][1][0])]
        else:
            lp = [(p, n) for p, (n, _) in pitems]
            rp = []
        ref_pfx = re.sub(r"[0-9_]+.*$", "", part["ref"]) or "J"
        lib_defs[lid], lib_pins[lid] = build_lib_symbol(lid, ref_pfx, lp, rp, part["in_bom"])

    sym_uuids, body_items = {}, []
    banners = [
        (25.40, 17.78, "CARRIER_3SLOT_98x98 — Universal 3-Slot mikroBUS+2 Test Carrier (98x98 mm, 8.0 mm Moat)"),
        (25.40, 30.48, "ZONE 1: STACKING HEADERS (J001 RPi/FRDM + J002 PWR)"),
        (106.68, 30.48, "ZONE 2: BENCH POWER, PULL-UPS & SLOT MUX JUMPERS"),
        (213.36, 30.48, "ZONE 3: 3x mikroBUS+2 HOST SOCKETS (DOM_HOST)"),
        (312.42, 30.48, "ZONE 4: ISOLATED SENSOR BUS STRIP (DOM_SENS, 8mm MOAT)"),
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
        bom_s = "yes" if part["in_bom"] else "no"

        pin_uuid_lines = "\n".join(
            f'    (pin "{pnum}" (uuid "{det_uuid(f"SYMPIN:{ref}:{pnum}")}"))'
            for pnum in sorted(part["pins"].keys(), key=int)
        )
        body_items.append(
            f'  (symbol (lib_id "{lid}") (at {sx:.2f} {sy:.2f} 0) (unit 1)\n'
            f'    (exclude_from_sim no) (in_bom {bom_s}) (on_board yes) (dnp no)\n'
            f'    (uuid "{suuid}")\n'
            f'    (property "Reference" "{ref}" (at {sx:.2f} {top_y:.2f} 0) (effects (font (size 1.27 1.27))))\n'
            f'    (property "Value" "{part["val"]}" (at {sx:.2f} {bot_y:.2f} 0) (effects (font (size 1.27 1.27))))\n'
            f'    (property "Footprint" "{part["fp"]}" (at {sx:.2f} {bot_y + 2.0:.2f} 0) (effects (font (size 1.27 1.27)) hide))\n'
            f'    (property "Datasheet" "" (at {sx:.2f} {bot_y + 3.5:.2f} 0) (effects (font (size 1.27 1.27)) hide))\n'
            f'    (property "MPN" "{part["mpn"]}" (at {sx:.2f} {bot_y + 5.0:.2f} 0) (effects (font (size 1.27 1.27)) hide))\n'
            f'    (property "Description" "{part["desc"]}" (at {sx:.2f} {bot_y + 6.5:.2f} 0) (effects (font (size 1.27 1.27)) hide))\n'
            + (pin_uuid_lines + "\n" if pin_uuid_lines else "")
            + f'    (instances\n'
            f'      (project "CARRIER_3SLOT_98x98"\n'
            f'        (path "/{root_uuid}" (reference "{ref}") (unit 1))\n'
            f'      )\n'
            f'    )\n'
            f'  )'
        )

        for pnum, (_, net) in sorted(part["pins"].items(), key=lambda kv: int(kv[0])):
            lx, ly_lib, side = pmap[pnum]
            tx, ty = round(sx + lx, 4), round(sy - ly_lib, 4)
            if net.startswith("NC_"):
                body_items.append(f'  (no_connect (at {tx:.2f} {ty:.2f}) (uuid "{det_uuid(f"NC:{ref}:{pnum}")}"))')
            else:
                ex = round(tx + (-7.62 if side == "L" else 7.62), 4)
                justify = "right" if side == "L" else "left"
                body_items.append(
                    f'  (wire (pts (xy {tx:.2f} {ty:.2f}) (xy {ex:.2f} {ty:.2f}))\n'
                    f'    (stroke (width 0) (type default)) (uuid "{det_uuid(f"W:{ref}:{pnum}")}"))'
                )
                body_items.append(
                    f'  (label "{net}" (at {ex:.2f} {ty:.2f} 0)\n'
                    f'    (effects (font (size 1.05 1.05)) (justify {justify} bottom))\n'
                    f'    (uuid "{det_uuid(f"LBL:{ref}:{pnum}")}")\n'
                    f'  )'
                )

    sch_txt = (
        f'(kicad_sch\n'
        f'  (version 20250114)\n'
        f'  (generator "carrier_3slot_gen")\n'
        f'  (generator_version "9.0")\n'
        f'  (uuid "{root_uuid}")\n'
        f'  (paper "A3")\n'
        f'  (title_block\n'
        f'    (title "CARRIER_3SLOT_98x98 — Universal 3-Slot mikroBUS+2 Test Carrier")\n'
        f'    (rev "1.0")\n'
        f'    (comment 1 "98x98 mm 4-Layer ENIG | 8.00 mm DOM_HOST<->DOM_SENS Moat | RPi Zero 2W & FRDM-i.MX9x")\n'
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


def reorient_fp_pads(fblk: str, new_rot: float) -> str:
    if abs(new_rot % 360.0) < 1e-6:
        return fblk

    def xf_p(pblk: str) -> str:
        def repl_at(m):
            px, py = m.group(1), m.group(2)
            old_p = float(m.group(3)) if m.group(3) else 0.0
            new_p = (old_p + new_rot) % 360.0
            return f'(at {px} {py})' if abs(new_p) < 1e-6 else f'(at {px} {py} {new_p:g})'
        return re.sub(r'\(at\s+([\d\.\-]+)\s+([\d\.\-]+)(?:\s+([\d\.\-]+))?\)', repl_at, pblk, count=1)

    return replace_blocks(fblk, "(pad", xf_p)


def gen_local_pads(spec: tuple) -> list[tuple[str, float, float, float, float, str, float]]:
    kind = spec[0]
    if kind == "hdr":
        _, nx, ny = spec
        return [
            (str(iy * nx + ix + 1), ix * 2.54, iy * 2.54, 1.56, 1.56, "thru_hole", 1.00)
            for iy in range(ny) for ix in range(nx)
        ]
    if kind == "0603":
        return [("1", -0.80, 0.0, 0.80, 0.95, "smd", 0.0), ("2", 0.80, 0.0, 0.80, 0.95, "smd", 0.0)]
    if kind == "0805":
        return [("1", -0.95, 0.0, 1.00, 1.40, "smd", 0.0), ("2", 0.95, 0.0, 1.00, 1.40, "smd", 0.0)]
    if kind == "npth":
        return []
    raise ValueError(f"Unknown footprint spec: {spec}")


def synth_footprint(part: dict, suuid: str, net_ids: dict[str, int], ox: float, oy: float, rot: float) -> str:
    ref, val, fp_name, spec, pins = part["ref"], part["val"], part["fp"], part["gen_fp"], part["pins"]
    kind = spec[0]
    pads_out, gfx_out = [], []

    if kind == "hdr":
        _, nx, ny = spec
        for pnum, px, py, pw, ph, ptype, drill in gen_local_pads(spec):
            net = pins[pnum][1]
            net_s = "" if net.startswith("NC_") else f' (net {net_ids[net]} "/{net}")'
            shape = "rect" if pnum == "1" else "circle"
            pads_out.append(
                f'    (pad "{pnum}" thru_hole {shape} (at {px:.3f} {py:.3f}) (size {pw:.2f} {ph:.2f}) (drill {drill:.2f})\n'
                f'      (layers "*.Cu" "*.Mask"){net_s} (uuid "{det_uuid(f"PAD:{ref}:{pnum}")}"))'
            )
        x1, y1 = (nx - 1) * 2.54 + 1.27, (ny - 1) * 2.54 + 1.27
        gfx_out.append(
            f'    (fp_rect (start -1.27 -1.27) (end {x1:.2f} {y1:.2f}) '
            f'(stroke (width 0.12) (type solid)) (fill none) (layer "F.Fab") (uuid "{det_uuid(f"FAB:{ref}")}"))'
        )
    elif kind in ("0603", "0805"):
        for pnum, px, py, pw, ph, _, _ in gen_local_pads(spec):
            net = pins[pnum][1]
            net_s = "" if net.startswith("NC_") else f' (net {net_ids[net]} "/{net}")'
            pads_out.append(
                f'    (pad "{pnum}" smd roundrect (at {px:.3f} {py:.3f}) (size {pw:.2f} {ph:.2f})\n'
                f'      (layers "F.Cu" "F.Paste" "F.Mask") (roundrect_rratio 0.2){net_s} (uuid "{det_uuid(f"PAD:{ref}:{pnum}")}"))'
            )
        hw, hh = (0.85, 0.45) if kind == "0603" else (1.05, 0.65)
        gfx_out.append(
            f'    (fp_rect (start {-hw:.2f} {-hh:.2f}) (end {hw:.2f} {hh:.2f}) '
            f'(stroke (width 0.12) (type solid)) (fill none) (layer "F.Fab") (uuid "{det_uuid(f"FAB:{ref}")}"))'
        )
    elif kind == "npth":
        d = spec[1]
        pads_out.append(
            f'    (pad "" np_thru_hole circle (at 0 0) (size {d:.2f} {d:.2f}) (drill {d:.2f})\n'
            f'      (layers "*.Cu" "*.Mask") (uuid "{det_uuid(f"PAD:{ref}:NPTH")}"))'
        )
        gfx_out.append(
            f'    (fp_circle (center 0 0) (end {d/2 + 1.4:.2f} 0) '
            f'(stroke (width 0.12) (type solid)) (fill none) (layer "F.CrtYd") (uuid "{det_uuid(f"CY:{ref}")}"))'
        )

    raw = (
        f'  (footprint "{fp_name}"\n'
        f'    (layer "F.Cu")\n'
        f'    (uuid "{det_uuid(f"FP:{ref}")}")\n'
        f'    (at {ox:.4f} {oy:.4f} {rot:g})\n'
        + ('    (attr exclude_from_pos_files exclude_from_bom)\n' if not part["in_bom"] else "")
        +
        f'    (property "Reference" "{ref}" (at 0 -2.0 0) (layer "F.SilkS") (uuid "{det_uuid(f"FPR:{ref}")}") (effects (font (size 1.0 1.0) (thickness 0.15))))\n'
        f'    (property "Value" "{val}" (at 0 2.0 0) (layer "F.Fab") (uuid "{det_uuid(f"FPV:{ref}")}") (effects (font (size 1.0 1.0) (thickness 0.15))))\n'
        f'    (path "/{suuid}")\n'
        + ("\n".join(gfx_out) + "\n" if gfx_out else "")
        + ("\n".join(pads_out) + "\n" if pads_out else "")
        + f'  )'
    )
    return reorient_fp_pads(raw, rot)


def route_carrier(world_pads: list):
    STEP = 2.54 / 6.0  # 0.423333 mm exact: 2.54 mm = 6 cells, 1.27 mm midpoint = 3 cells
    NX = int(round(BOARD_W / STEP)) + 1
    NY = int(round(BOARD_H / STEP)) + 1

    def mark_disk(grid, cx, cy, r, tag):
        r2 = r * r
        for gx in range(max(0, int(math.floor((cx - r) / STEP))), min(NX - 1, int(math.ceil((cx + r) / STEP))) + 1):
            dx = gx * STEP - cx
            for gy in range(max(0, int(math.floor((cy - r) / STEP))), min(NY - 1, int(math.ceil((cy + r) / STEP))) + 1):
                dy = gy * STEP - cy
                if dx * dx + dy * dy <= r2:
                    grid[gx][gy].add(tag)

    def mark_rect(grid, x0, x1, y0, y1, tag):
        for gx in range(max(0, int(math.floor(x0 / STEP))), min(NX - 1, int(math.ceil(x1 / STEP))) + 1):
            for gy in range(max(0, int(math.floor(y0 / STEP))), min(NY - 1, int(math.ceil(y1 / STEP))) + 1):
                grid[gx][gy].add(tag)

    by_net = {}
    for item in world_pads:
        if item[2].startswith("NC_") or item[2] in PLANE_NETS:
            continue
        by_net.setdefault(item[2], []).append(item)

    def net_span(items):
        xs = [i[3] for i in items]
        ys = [i[4] for i in items]
        return (max(xs) - min(xs)) + (max(ys) - min(ys))

    def run_pass(order_nets: list[str], via_cost: float):
        occ_f = [[set() for _ in range(NY)] for _ in range(NX)]
        occ_b = [[set() for _ in range(NY)] for _ in range(NX)]
        via_blk = [[set() for _ in range(NY)] for _ in range(NX)]
        pwr_f = [[set() for _ in range(NY)] for _ in range(NX)]
        pwr_b = [[set() for _ in range(NY)] for _ in range(NX)]

        for gx in range(NX):
            x = gx * STEP
            for gy in range(NY):
                y = gy * STEP
                if x < 0.70 or x > BOARD_W - 0.70 or y < 0.70 or y > BOARD_H - 0.70:
                    for g in (occ_f, occ_b, via_blk, pwr_f, pwr_b):
                        g[gx][gy].add("__EDGE__")
                if MOAT_Y0 - 0.45 <= y <= MOAT_Y1 + 0.45:
                    for g in (occ_f, occ_b, via_blk, pwr_f, pwr_b):
                        g[gx][gy].add("__MOAT__")
                for hx, hy in MOUNT_HOLES:
                    if abs(x - hx) <= 3.45 and abs(y - hy) <= 3.45:
                        for g in (occ_f, occ_b, via_blk, pwr_f, pwr_b):
                            g[gx][gy].add("__MNT__")

        for ref, pnum, net, wx, wy, pw, ph, ptype, drill in world_pads:
            if ptype == "thru_hole":
                if pnum == "1":
                    # Square Pin-1 pad: reserve exact rectangular clearance so tracks/vias clear corners
                    mark_rect(occ_f, wx - pw / 2 - 0.36, wx + pw / 2 + 0.36, wy - ph / 2 - 0.36, wy + ph / 2 + 0.36, net)
                    mark_rect(occ_b, wx - pw / 2 - 0.36, wx + pw / 2 + 0.36, wy - ph / 2 - 0.36, wy + ph / 2 + 0.36, net)
                    mark_rect(pwr_f, wx - pw / 2 - 0.56, wx + pw / 2 + 0.56, wy - ph / 2 - 0.56, wy + ph / 2 + 0.56, net)
                    mark_rect(pwr_b, wx - pw / 2 - 0.56, wx + pw / 2 + 0.56, wy - ph / 2 - 0.56, wy + ph / 2 + 0.56, net)
                    mark_rect(via_blk, wx - pw / 2 - 0.62, wx + pw / 2 + 0.62, wy - ph / 2 - 0.62, wy + ph / 2 + 0.62, net)
                else:
                    mark_disk(occ_f, wx, wy, pw / 2 + 0.35, net)
                    mark_disk(occ_b, wx, wy, pw / 2 + 0.35, net)
                    mark_disk(pwr_f, wx, wy, pw / 2 + 0.55, net)
                    mark_disk(pwr_b, wx, wy, pw / 2 + 0.55, net)
                    mark_disk(via_blk, wx, wy, pw / 2 + 0.62, net)
                mark_disk(via_blk, wx, wy, drill / 2 + 0.47, "__HOLE__")
            else:
                mark_rect(occ_f, wx - pw / 2 - 0.34, wx + pw / 2 + 0.34, wy - ph / 2 - 0.34, wy + ph / 2 + 0.34, net)
                mark_rect(pwr_f, wx - pw / 2 - 0.52, wx + pw / 2 + 0.52, wy - ph / 2 - 0.52, wy + ph / 2 + 0.52, net)
                mark_rect(via_blk, wx - pw / 2 - 0.58, wx + pw / 2 + 0.58, wy - ph / 2 - 0.58, wy + ph / 2 + 0.58, net)

        segs, vias, fails, fnames = [], [], [], []

        def stub_clear(x1, y1, x2, y2, net):
            steps = max(4, int(math.hypot(x2 - x1, y2 - y1) / 0.15))
            for k in range(1, steps + 1):
                t = k / steps
                gx, gy = int(round((x1 + (x2 - x1) * t) / STEP)), int(round((y1 + (y2 - y1) * t) / STEP))
                if not (1 <= gx < NX - 1 and 1 <= gy < NY - 1):
                    return False
                if any(tag != net for tag in occ_f[gx][gy]):
                    return False
            return True

        for ref, pnum, net, wx, wy, pw, ph, ptype, drill in world_pads:
            if net not in PLANE_NETS or ptype == "thru_hole":
                continue
            pgx, pgy = int(round(wx / STEP)), int(round(wy / STEP))
            best = None
            for r in range(3, 14):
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
                        if not stub_clear(wx, wy, vx, vy, net):
                            continue
                        score = math.hypot(vx - wx, vy - wy) + (0.0 if (dx == 0 or dy == 0) else 0.3)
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
                for g, rad in ((occ_f, 0.62), (occ_b, 0.62), (pwr_f, 0.80), (pwr_b, 0.80), (via_blk, 0.88)):
                    mark_disk(g, vx, vy, rad, net)
                mark_disk(via_blk, vx, vy, 0.62, "__HOLE__")

        def can_step(l, gx, gy, net, is_pwr):
            g = (pwr_f if is_pwr else occ_f) if l == 0 else (pwr_b if is_pwr else occ_b)
            return all(t == net for t in g[gx][gy])

        def can_via(gx, gy, net, is_pwr):
            return all(t == net for t in via_blk[gx][gy]) and can_step(0, gx, gy, net, is_pwr) and can_step(1, gx, gy, net, is_pwr)

        def pad_entries(wx, wy, ptype, net):
            pgx, pgy = int(round(wx / STEP)), int(round(wy / STEP))
            layers = [0, 1] if ptype == "thru_hole" else [0]
            ent = [(l, pgx, pgy) for l in layers if can_step(l, pgx, pgy, net, False)]
            if not ent:
                for r in range(1, 5):
                    for dx in range(-r, r + 1):
                        for dy in range(-r, r + 1):
                            gx, gy = pgx + dx, pgy + dy
                            if 1 <= gx < NX - 1 and 1 <= gy < NY - 1:
                                for l in layers:
                                    if can_step(l, gx, gy, net, False):
                                        ent.append((l, gx, gy))
                    if ent:
                        break
            return ent

        def astar(src_ent, dst_ent, net, is_pwr):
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
                    if nxt not in dst_set and not can_step(cl, nx_, ny_, net, is_pwr):
                        continue
                    ng = gc + (1.0 if (cl == 0 and dy == 0) or (cl == 1 and dx == 0) else 1.12)
                    if ng < gscore.get(nxt, 1e18):
                        gscore[nxt] = ng
                        parent[nxt] = cur
                        heapq.heappush(pq, (ng + abs(nx_ - tx) + abs(ny_ - ty), ng, nxt))
                if can_via(cx, cy, net, is_pwr):
                    nxt = (1 - cl, cx, cy)
                    ng = gc + via_cost
                    if ng < gscore.get(nxt, 1e18):
                        gscore[nxt] = ng
                        parent[nxt] = cur
                        heapq.heappush(pq, (ng + abs(cx - tx) + abs(cy - ty), ng, nxt))
            return None

        for net in order_nets:
            pads = by_net[net]
            is_pwr = net in POWER_ROUTED_NETS
            w_trk = 0.55 if is_pwr else 0.20
            clr_sig = 0.60 if is_pwr else 0.38
            clr_pwr = 0.78 if is_pwr else 0.60
            connected, remaining = [pads[0]], list(pads[1:])
            while remaining:
                _, pa, pb = min(
                    ((math.hypot(a[3] - b[3], a[4] - b[4]), a, b) for a in connected for b in remaining),
                    key=lambda t: t[0],
                )
                path = astar(pad_entries(pa[3], pa[4], pa[7], net), pad_entries(pb[3], pb[4], pb[7], net), net, is_pwr)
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
                        mark_disk(occ_f if l == 0 else occ_b, x, y, clr_sig, net)
                        mark_disk(pwr_f if l == 0 else pwr_b, x, y, clr_pwr, net)
                        mark_disk(via_blk, x, y, w_trk / 2 + 0.56, net)
                        if i > 0 and path[i - 1][0] != l:
                            for g, rad in ((occ_f, 0.62), (occ_b, 0.62), (pwr_f, 0.80), (pwr_b, 0.80), (via_blk, 0.88)):
                                mark_disk(g, x, y, rad, net)
                            mark_disk(via_blk, x, y, 0.62, "__HOLE__")
                connected.append(pb)
                remaining.remove(pb)
        return segs, vias, fails, fnames

    base_short = sorted(by_net.keys(), key=lambda n: (0 if n in POWER_ROUTED_NETS else 1, net_span(by_net[n])))
    base_long = sorted(by_net.keys(), key=lambda n: (0 if n in POWER_ROUTED_NETS else 1, -net_span(by_net[n])))
    candidates = [
        (base_short, 7.0),
        (base_long, 7.0),
        (base_short, 4.5),
    ]
    best_res = None
    for init_order, vcost in candidates:
        order = list(init_order)
        for _ in range(4):
            segs, vias, fails, fnames = run_pass(order, vcost)
            if best_res is None or len(fails) < len(best_res[2]):
                best_res = (segs, vias, fails)
            if not fails:
                return segs, vias, []
            order = [n for n in order if n in POWER_ROUTED_NETS] + fnames + [
                n for n in order if n not in POWER_ROUTED_NETS and n not in fnames
            ]
    return best_res


def make_zone(net_id: int, net_name: str, layer: str, x0: float, y0: float, x1: float, y1: float, tag: str) -> str:
    return (
        f'  (zone (net {net_id}) (net_name "/{net_name}") (layer "{layer}") (uuid "{det_uuid("Z:" + tag)}")\n'
        f'    (hatch edge 0.5)\n'
        f'    (connect_pads (clearance 0.25))\n'
        f'    (min_thickness 0.2)\n'
        f'    (filled_areas_thickness no)\n'
        f'    (fill (thermal_gap 0.3) (thermal_bridge_width 0.3))\n'
        f'    (polygon (pts (xy {x0:.2f} {y0:.2f}) (xy {x1:.2f} {y0:.2f}) (xy {x1:.2f} {y1:.2f}) (xy {x0:.2f} {y1:.2f})))\n'
        f'  )'
    )


def make_keepout(name: str, x0: float, y0: float, x1: float, y1: float, tag: str) -> str:
    return (
        f'  (zone (net 0) (net_name "") (layers "F.Cu" "In1.Cu" "In2.Cu" "B.Cu") (uuid "{det_uuid("KO:" + tag)}")\n'
        f'    (name "{name}")\n'
        f'    (hatch edge 0.5)\n'
        f'    (keepout (tracks not_allowed) (vias not_allowed) (pads allowed) (copperpour not_allowed) (footprints allowed))\n'
        f'    (polygon (pts (xy {x0:.2f} {y0:.2f}) (xy {x1:.2f} {y0:.2f}) (xy {x1:.2f} {y1:.2f}) (xy {x0:.2f} {y1:.2f})))\n'
        f'  )'
    )


def build_project_and_dru(out_dir: Path, net_names: list[str]) -> None:
    pro = {
        "board": {
            "design_settings": {
                "defaults": {"board_outline_line_width": 0.1, "copper_line_width": 0.2, "silk_line_width": 0.15},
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
        "meta": {"filename": "CARRIER_3SLOT_98x98.kicad_pro", "version": 3},
        "net_settings": {
            "classes": [
                {"bus_width": 12, "clearance": 0.2, "diff_pair_gap": 0.25, "diff_pair_via_gap": 0.25, "diff_pair_width": 0.2,
                 "line_style": 0, "microvia_diameter": 0.3, "microvia_drill": 0.1, "name": "Default",
                 "pcb_color": "rgba(0, 0, 0, 0.000)", "priority": 2147483647, "schematic_color": "rgba(0, 0, 0, 0.000)",
                 "track_width": 0.2, "via_diameter": 0.6, "via_drill": 0.3, "wire_width": 6},
                {"bus_width": 12, "clearance": 0.2, "diff_pair_gap": 0.25, "diff_pair_via_gap": 0.25, "diff_pair_width": 0.2,
                 "line_style": 0, "microvia_diameter": 0.3, "microvia_drill": 0.1, "name": "DOM_HOST",
                 "pcb_color": "rgba(0, 0, 0, 0.000)", "priority": 1, "schematic_color": "rgba(0, 0, 0, 0.000)",
                 "track_width": 0.2, "via_diameter": 0.6, "via_drill": 0.3, "wire_width": 6},
                {"bus_width": 12, "clearance": 0.2, "diff_pair_gap": 0.25, "diff_pair_via_gap": 0.25, "diff_pair_width": 0.2,
                 "line_style": 0, "microvia_diameter": 0.3, "microvia_drill": 0.1, "name": "DOM_SENS",
                 "pcb_color": "rgba(0, 0, 0, 0.000)", "priority": 2, "schematic_color": "rgba(0, 0, 0, 0.000)",
                 "track_width": 0.2, "via_diameter": 0.6, "via_drill": 0.3, "wire_width": 6},
            ],
            "netclass_assignments": {
                f"/{n}": ("DOM_SENS" if n in DOM_SENS_NETS else "DOM_HOST")
                for n in net_names
            },
        },
        "schematic": {"drawing": {"default_line_thickness": 6.0}},
    }
    (out_dir / "CARRIER_3SLOT_98x98.kicad_pro").write_text(json.dumps(pro, indent=2) + "\n", encoding="utf-8")

    dru = (
        '(version 1)\n'
        '(rule "5kVrms_DOM_HOST_to_DOM_SENS_8mm"\n'
        '  (constraint clearance (min 8.0mm))\n'
        '  (condition "A.NetClass == \'DOM_HOST\' && B.NetClass == \'DOM_SENS\'")\n'
        ')\n'
    )
    (out_dir / "CARRIER_3SLOT_98x98.kicad_dru").write_text(dru, encoding="utf-8")


def write_bom(out_bom: Path) -> None:
    with out_bom.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Block", "Ref", "Value", "MPN", "Footprint", "DNP", "Description"])
        for p in PARTS:
            if p["in_bom"]:
                w.writerow(["CARRIER_3SLOT", p["ref"], p["val"], p["mpn"], p["fp"], "", p["desc"]])


def sync_nc_nets_from_sch(out_dir: Path) -> int:
    sch_path = out_dir / "CARRIER_3SLOT_98x98.kicad_sch"
    pcb_path = out_dir / "CARRIER_3SLOT_98x98.kicad_pcb"
    cli = shutil.which("kicad-cli") or "/usr/bin/kicad-cli"
    if not Path(cli).exists():
        return 0
    with tempfile.TemporaryDirectory() as td:
        net_path = Path(td) / "carrier.net"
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
        for nd in iter_blocks(nblk, "(node"):
            rm = re.search(r'\(ref\s+"([^"]+)"\)', nd)
            pm = re.search(r'\(pin\s+"([^"]+)"\)', nd)
            if rm and pm:
                nc_map[(rm.group(1), pm.group(1))] = nm.group(1)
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
        rm = re.search(r'\(property\s+"Reference"\s+"([^"]+)"', fblk)
        ref = rm.group(1) if rm else ""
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
    return len(uniq_nc)


def main() -> None:
    out_dir = Path("modular_test_hw/CARRIER_3SLOT_98x98")
    out_dir.mkdir(parents=True, exist_ok=True)

    _, sym_uuids = generate_schematic(out_dir / "CARRIER_3SLOT_98x98.kicad_sch")

    all_nets = sorted({net for p in PARTS for (_, net) in p["pins"].values() if not net.startswith("NC_")})
    net_ids = {n: i + 1 for i, n in enumerate(all_nets)}

    fp_blocks, world_pads = [], []
    for p in PARTS:
        ref = p["ref"]
        cx, cy, rot = p["pcb"]
        lpads = gen_local_pads(p["gen_fp"])
        if lpads:
            rot_pts = [kicad_rot(lp[1], lp[2], rot) for lp in lpads]
            ox = cx - (min(pt[0] for pt in rot_pts) + max(pt[0] for pt in rot_pts)) / 2.0
            oy = cy - (min(pt[1] for pt in rot_pts) + max(pt[1] for pt in rot_pts)) / 2.0
            for (pnum, lx, ly, pw, ph, ptype, drill), (rx, ry) in zip(lpads, rot_pts):
                if int(round(rot)) % 180 == 90:
                    pw, ph = ph, pw
                world_pads.append((ref, pnum, p["pins"][pnum][1], ox + rx, oy + ry, pw, ph, ptype, drill))
        else:
            ox, oy = cx, cy
        fp_blocks.append(synth_footprint(p, sym_uuids[ref], net_ids, ox, oy, rot))

    segments, vias, failures = route_carrier(world_pads)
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
        make_zone(net_ids["GND_SOC"],  "GND_SOC",  "In1.Cu", 0.50, 0.50, BOARD_W - 0.50, MOAT_Y0 - 0.50, "GND_SOC_L2"),
        make_zone(net_ids["VCC_3V3"],  "VCC_3V3",  "In2.Cu", 0.50, 0.50, BOARD_W - 0.50, MOAT_Y0 - 0.50, "VCC_3V3_L3"),
        make_zone(net_ids["GND_SENS"], "GND_SENS", "In1.Cu", 0.50, MOAT_Y1 + 0.50, BOARD_W - 0.50, BOARD_H - 0.50, "GND_SENS_L2"),
        make_zone(net_ids["3V3_SENS"], "3V3_SENS", "In2.Cu", 0.50, MOAT_Y1 + 0.50, BOARD_W - 0.50, BOARD_H - 0.50, "3V3_SENS_L3"),
        make_keepout("MOAT_8MM_5KV", 0.00, MOAT_Y0, BOARD_W, MOAT_Y1, "MOAT_8MM"),
    ]
    for idx, (hx, hy) in enumerate(MOUNT_HOLES, 1):
        zones.append(make_keepout(f"MNT_H{idx}", max(0.0, hx - 3.0), max(0.0, hy - 3.0), min(BOARD_W, hx + 3.0), min(BOARD_H, hy + 3.0), f"H{idx}"))

    silk = [
        f'  (gr_rect (start 0.00 0.00) (end {BOARD_W:.2f} {BOARD_H:.2f}) (stroke (width 0.1) (type solid)) (fill none) (layer "Edge.Cuts") (uuid "{det_uuid("EDGE")}"))',
        f'  (gr_line (start 0.50 {MOAT_Y:.2f}) (end {BOARD_W - 0.50:.2f} {MOAT_Y:.2f}) (stroke (width 0.20) (type dash)) (layer "F.SilkS") (uuid "{det_uuid("MOAT_F")}"))',
        f'  (gr_line (start 0.50 {MOAT_Y:.2f}) (end {BOARD_W - 0.50:.2f} {MOAT_Y:.2f}) (stroke (width 0.20) (type dash)) (layer "B.SilkS") (uuid "{det_uuid("MOAT_B")}"))',
        f'  (gr_text "CARRIER_3SLOT_98x98 v1.0 | mikroBUS+2 | Pi Zero 2W Overhangs NORTH" (at 49.00 1.80 0) (layer "F.SilkS") (uuid "{det_uuid("S_HDR")}") (effects (font (size 1.1 1.1) (thickness 0.16))))',
        f'  (gr_text "SLOT 1 (CAN/SPI0-CS0)" (at 18.42 23.00 0) (layer "F.SilkS") (uuid "{det_uuid("S_SL1")}") (effects (font (size 1.0 1.0) (thickness 0.15))))',
        f'  (gr_text "SLOT 2 (RS485/SPI0-CS1)" (at 48.90 23.00 0) (layer "F.SilkS") (uuid "{det_uuid("S_SL2")}") (effects (font (size 1.0 1.0) (thickness 0.15))))',
        f'  (gr_text "SLOT 3 (PLC/RS232/TTL)" (at 79.38 23.00 0) (layer "F.SilkS") (uuid "{det_uuid("S_SL3")}") (effects (font (size 1.0 1.0) (thickness 0.15))))',
        f'  (gr_text "=== 8.0 mm 5 kVrms GALVANIC ISOLATION MOAT (DOM_HOST | DOM_SENS) ===" (at 49.00 {MOAT_Y:.2f} 0) (layer "F.SilkS") (uuid "{det_uuid("S_MOAT")}") (effects (font (size 1.1 1.1) (thickness 0.16))))',
        f'  (gr_text "DOM_SENS ISOLATED BUS (J_ISO_1..3 + J_ISO_LINK + J_BENCH_ISO)" (at 49.00 73.50 0) (layer "F.SilkS") (uuid "{det_uuid("S_SENS")}") (effects (font (size 1.0 1.0) (thickness 0.15))))',
    ]
    for i, xc in enumerate((18.415, 48.895, 79.375), 1):
        silk.append(
            f'  (gr_rect (start {xc - 15.24:.3f} 21.590) (end {xc + 15.24:.3f} 92.710) '
            f'(stroke (width 0.12) (type dash)) (fill none) (layer "F.Fab") (uuid "{det_uuid(f"MODBOX:{i}")}"))'
        )

    pcb_txt = (
        '(kicad_pcb\n'
        '  (version 20241229)\n'
        '  (generator "carrier_3slot_gen")\n'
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
        + "\n".join(silk) + "\n"
        + "\n".join(seg_lines) + "\n"
        + "\n".join(via_lines) + "\n"
        + "\n".join(zones) + "\n"
        ')\n'
    )
    out_pcb = out_dir / "CARRIER_3SLOT_98x98.kicad_pcb"
    verify_sexp_balance(pcb_txt, out_pcb.name)
    out_pcb.write_text(pcb_txt, encoding="utf-8")

    build_project_and_dru(out_dir, all_nets)
    write_bom(out_dir / "CARRIER_3SLOT_98x98_BOM.csv")
    nc_synced = sync_nc_nets_from_sch(out_dir)

    host_ymax = max(
        [p[4] + p[6] / 2 for p in world_pads if p[2] not in DOM_SENS_NETS]
        + [vy + 0.30 for n, _, vy in vias if n not in DOM_SENS_NETS]
        + [max(y1, y2) + w / 2 for n, _, w, _, y1, _, y2 in segments if n not in DOM_SENS_NETS]
    )
    sens_ymin = min(
        [p[4] - p[6] / 2 for p in world_pads if p[2] in DOM_SENS_NETS]
        + [vy - 0.30 for n, _, vy in vias if n in DOM_SENS_NETS]
        + [min(y1, y2) - w / 2 for n, _, w, _, y1, _, y2 in segments if n in DOM_SENS_NETS]
    )
    print(f"[OK] Generated {out_dir}/CARRIER_3SLOT_98x98.kicad_{{sch,pcb,pro,dru}} + BOM.csv")
    print(f"     Parts: {len(PARTS)} ({sum(1 for p in PARTS if p['in_bom'])} BOM + 4 M3 NPTH) | Nets: {len(all_nets)} | Segs: {len(segments)} | Vias: {len(vias)} | NC synced: {nc_synced}")
    print(f"     8.00 mm Moat Audit: DOM_HOST max_y={host_ymax:.2f} mm <-> DOM_SENS min_y={sens_ymin:.2f} mm => gap={sens_ymin - host_ymax:.2f} mm")


if __name__ == "__main__":
    main()
