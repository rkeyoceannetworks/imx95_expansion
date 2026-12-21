#!/usr/bin/env python3
"""
bringup_test.py — Hardware Bring-Up, Safe Power-Sequencing & Diagnostic CLI
Target: NXP FRDM-IMX93 / FRDM-IMX95 + Board 1 (Industrial Carrier) + Board 2 (Sensor Mezzanine)

Zero mandatory external dependencies:
  - Uses `smbus2` automatically if installed, OR falls back to pure Python stdlib
    Linux `/dev/i2c-<N>` ioctl (`I2C_SLAVE`) so it runs out-of-the-box on minimal Yocto images.
  - Includes `--dry-run` virtual hardware simulation so every sequence can be tested on Debian PC.

Examples:
  1. Test full bring-up sequence in virtual dry-run mode on Debian PC:
     python3 bringup_test.py --dry-run status
     python3 bringup_test.py --dry-run init
     python3 bringup_test.py --dry-run efuse --rail 5v_sens --state on
     python3 bringup_test.py --dry-run fans --duty 50

  2. Live bench bring-up on NXP FRDM-IMX93 / FRDM-IMX95 (adjust --bus to match LPI2C adapter):
     python3 bringup_test.py --bus 6 init
     python3 bringup_test.py --bus 6 status
     python3 bringup_test.py --bus 6 efuse --rail all --state on
     python3 bringup_test.py --bus 6 fans --duty 40
     python3 bringup_test.py --bus 6 block-power --block rs485 --state off
"""

import argparse
import fcntl
import os
import sys
import time
from typing import Dict, Optional, Tuple

# ==============================================================================
# 1. HARDWARE I2C ADDRESSES & REGISTER DEFINITIONS (VERIFIED AGAINST SCHEMATICS)
# ==============================================================================
ADDR_DS2482_1WIRE = 0x18  # Board 2 BLK5: DS2482S-100+ (on GND_SENS via ISO1640)
ADDR_BLK11_PCAL   = 0x20  # Board 2 BLK11: PCAL6416APW Master Power-Enable & Telemetry (GND_SOC)
ADDR_BLK7_PCAL    = 0x21  # Board 2 BLK7:  PCAL6416APW Isolated 4-Ch eFuse Controller (GND_SENS)
ADDR_EMC2101_FAN  = 0x4C  # Board 1 BLK10: 4x EMC2101-R behind PCA9546A (0x71) channels 0..3
ADDR_BLK4_MUX8    = 0x70  # Board 2 BLK4:  TCA9548APWR 8-Ch Isolated Sensor I2C Mux (GND_SENS)
ADDR_BLK10_MUX4   = 0x71  # Board 1 BLK10: PCA9546APW  4-Ch Host Fan I2C Switch (GND_SOC)

# PCAL6416APW Registers
PCAL_IN_P0   = 0x00
PCAL_IN_P1   = 0x01
PCAL_OUT_P0  = 0x02
PCAL_OUT_P1  = 0x03
PCAL_CFG_P0  = 0x06  # 1 = Input (High-Z), 0 = Output
PCAL_CFG_P1  = 0x07

# BLK11 U1101 (0x20) Port 0 Enable Bits
BLK11_P0_BLOCKS: Dict[str, Tuple[int, bool]] = {
    # name: (bit_index, requires_tx_low_before_disable)
    "can":   (0, False),
    "rs485": (1, True),   # Anti-backfeed: drive EXPI_RS485_TX & DE LOW before RS485_EN=0!
    "rs232": (2, False),
    "i2c":   (3, False),
    "spi":   (4, True),   # Anti-backfeed: drive SPI MOSI/SCK/CS LOW before SPI_EN=0!
    "plc":   (5, False),
    "ttl":   (6, True),   # Anti-backfeed: drive TTL_OUT_0/1 LOW before TTL_EN=0!
    "fan":   (7, False),
}

# BLK7 U705 (0x21) Port 0 eFuse Bits (P0_0..P0_3 = EN active-HIGH; P0_4..P0_7 = nFLT active-LOW)
BLK7_EFUSE_RAILS: Dict[str, Tuple[int, int, str]] = {
    "5v_sens":   (0, 4, "Ch1 5V_SENS (~324 mA TPS2553)"),
    "3v3_sens":  (1, 5, "Ch2 3V3_SENS (~324 mA TPS2553)"),
    "5v_1wire":  (2, 6, "Ch3 5V_1WIRE (~167 mA TPS2553)"),
    "ttl_vcc":   (3, 7, "Ch4 TTL_VCC_OUT (~324 mA TPS2553)"),
}

# EMC2101-R Registers & BLK10 Optocoupler Settings
EMC_REG_INT_TEMP    = 0x00
EMC_REG_EXT_MSB     = 0x01
EMC_REG_CONFIG      = 0x03  # Bit 2 (0x04) = ALT_TCH (enable TACH input on pin 6); Bit 4 = DAC (0=PWM)
EMC_REG_EXT_LSB     = 0x10
EMC_REG_TACH_LSB    = 0x46
EMC_REG_TACH_MSB    = 0x47
EMC_REG_FAN_CONFIG  = 0x4A  # Bit 5 (0x20)=PROG, Bit 4 (0x10)=POLARITY_INV (VO618A-4!), Bit 2 (0x04)=CLK_OVR
EMC_REG_FAN_SETTING = 0x4C  # 0..63 duty steps (when PWM_FREQ = 0x1F)
EMC_REG_PWM_FREQ    = 0x4D  # 0x1F (31) -> 62 steps full resolution
EMC_REG_PWM_DIV     = 0x4E  # 0x02 -> 360 kHz / (2 * 31 * 2) = 2.90 kHz (ideal for VO618A-4 2-5 kHz barrier)
EMC_REG_WHOAMI      = 0xFD  # 0x16 (EMC2101) or 0x28 (EMC2101-R)


# ==============================================================================
# 2. PORTABLE I2C TRANSPORT (`smbus2`, STDLIB `/dev/i2c-N`, OR `--dry-run` SIM)
# ==============================================================================
I2C_SLAVE_IOCTL = 0x0703


class I2CBusAdapter:
    """Unified SMBus/I2C byte adapter with optional dry-run hardware simulation."""

    def __init__(self, bus_num: int, dry_run: bool = False):
        self.bus_num = bus_num
        self.dry_run = dry_run
        self._smbus = None
        self._fd: Optional[int] = None

        # Simulated register state for --dry-run testing on desktop Linux
        self._sim_mux71 = 0x00
        self._sim_mux70 = 0x00
        self._sim_regs: Dict[Tuple[int, int], Dict[int, int]] = {
            # (mux_channel_tag, addr): {reg: val}
            (-1, ADDR_BLK11_PCAL): {
                # P0 all HIGH; P1: P1_0(SENS_ISO_EN)=1, P1_1(AUX_PWR_EN)=0,
                # P1_2(PG_5V_MAIN)=1, P1_3(PG_SENS_ISO active-LOW)=0, P1_4(IGN_SENSE)=1, P1_5(FAULT)=1, P1_6(LED)=1
                PCAL_IN_P0: 0xFF, PCAL_IN_P1: 0x75,
                PCAL_OUT_P0: 0xFF, PCAL_OUT_P1: 0x41,
                PCAL_CFG_P0: 0xFF, PCAL_CFG_P1: 0xFF,
            },
            (-1, ADDR_BLK7_PCAL): {
                # P0_0..3 EN=0, P0_4..7 nFLT=1 (no faults -> 0xF0); P1_0 MUX_nRST=1 -> 0x01
                PCAL_IN_P0: 0xF0, PCAL_IN_P1: 0xFE,
                PCAL_OUT_P0: 0x00, PCAL_OUT_P1: 0x01,
                PCAL_CFG_P0: 0xFF, PCAL_CFG_P1: 0xFF,
            },
            (-1, ADDR_DS2482_1WIRE): {0xF0: 0x18},
        }
        for ch in range(4):
            self._sim_regs[(ch, ADDR_EMC2101_FAN)] = {
                EMC_REG_WHOAMI: 0x28,
                EMC_REG_INT_TEMP: 29 + ch,
                EMC_REG_EXT_MSB: 31 + ch,
                EMC_REG_EXT_LSB: 0x40,
                EMC_REG_CONFIG: 0x04,
                EMC_REG_FAN_CONFIG: 0x35,
                EMC_REG_PWM_FREQ: 0x1F,
                EMC_REG_PWM_DIV: 0x02,
                EMC_REG_FAN_SETTING: 31,
                EMC_REG_TACH_LSB: 0x84,  # ~1800 RPM simulated (5_400_000 / 0x0BB8 = 1800)
                EMC_REG_TACH_MSB: 0x0B,
            }

        if not self.dry_run:
            try:
                import smbus2  # type: ignore
                self._smbus = smbus2.SMBus(bus_num)
            except ImportError:
                dev_path = f"/dev/i2c-{bus_num}"
                self._fd = os.open(dev_path, os.O_RDWR)

    def close(self) -> None:
        if self._smbus is not None:
            self._smbus.close()
        if self._fd is not None:
            os.close(self._fd)

    def _active_fan_ch(self) -> int:
        for ch in range(4):
            if self._sim_mux71 == (1 << ch):
                return ch
        return -1

    def write_raw_byte(self, addr: int, val: int) -> None:
        """Used for PCA9546A (0x71) and TCA9548A (0x70) single-byte control registers."""
        if self.dry_run:
            if addr == ADDR_BLK10_MUX4:
                self._sim_mux71 = val & 0x0F
            elif addr == ADDR_BLK4_MUX8:
                self._sim_mux70 = val & 0xFF
            return
        if self._smbus is not None:
            self._smbus.write_byte(addr, val & 0xFF)
        else:
            assert self._fd is not None
            fcntl.ioctl(self._fd, I2C_SLAVE_IOCTL, addr)
            os.write(self._fd, bytes([val & 0xFF]))

    def read_raw_byte(self, addr: int) -> int:
        if self.dry_run:
            if addr == ADDR_BLK10_MUX4:
                return self._sim_mux71
            if addr == ADDR_BLK4_MUX8:
                return self._sim_mux70
            return 0x00
        if self._smbus is not None:
            return int(self._smbus.read_byte(addr))
        assert self._fd is not None
        fcntl.ioctl(self._fd, I2C_SLAVE_IOCTL, addr)
        return os.read(self._fd, 1)[0]

    def read_reg(self, addr: int, reg: int) -> int:
        if self.dry_run:
            key = (self._active_fan_ch(), addr) if addr == ADDR_EMC2101_FAN else (-1, addr)
            rmap = self._sim_regs.get(key)
            if rmap is None:
                raise OSError(f"[SIM] No device responded at 0x{addr:02X}")
            return rmap.get(reg, 0x00)
        if self._smbus is not None:
            return int(self._smbus.read_byte_data(addr, reg))
        assert self._fd is not None
        fcntl.ioctl(self._fd, I2C_SLAVE_IOCTL, addr)
        os.write(self._fd, bytes([reg & 0xFF]))
        return os.read(self._fd, 1)[0]

    def write_reg(self, addr: int, reg: int, val: int) -> None:
        val &= 0xFF
        if self.dry_run:
            key = (self._active_fan_ch(), addr) if addr == ADDR_EMC2101_FAN else (-1, addr)
            rmap = self._sim_regs.setdefault(key, {})
            rmap[reg] = val
            # Mirror output bits onto input port in dry-run simulation for PCAL6416A
            if addr in (ADDR_BLK11_PCAL, ADDR_BLK7_PCAL):
                if reg in (PCAL_OUT_P0, PCAL_CFG_P0):
                    cfg = rmap.get(PCAL_CFG_P0, 0xFF)
                    out = rmap.get(PCAL_OUT_P0, 0xFF)
                    rmap[PCAL_IN_P0] = (rmap.get(PCAL_IN_P0, 0xFF) & cfg) | (out & ~cfg)
                elif reg in (PCAL_OUT_P1, PCAL_CFG_P1):
                    cfg = rmap.get(PCAL_CFG_P1, 0xFF)
                    out = rmap.get(PCAL_OUT_P1, 0xFF)
                    rmap[PCAL_IN_P1] = (rmap.get(PCAL_IN_P1, 0xFF) & cfg) | (out & ~cfg)
            return
        if self._smbus is not None:
            self._smbus.write_byte_data(addr, reg, val)
        else:
            assert self._fd is not None
            fcntl.ioctl(self._fd, I2C_SLAVE_IOCTL, addr)
            os.write(self._fd, bytes([reg & 0xFF, val]))

    def probe_device(self, addr: int) -> bool:
        try:
            if addr in (ADDR_BLK4_MUX8, ADDR_BLK10_MUX4):
                self.read_raw_byte(addr)
            else:
                self.read_reg(addr, 0x00)
            return True
        except OSError:
            return False


# ==============================================================================
# 3. BOARD 1 + BOARD 2 BRING-UP & DIAGNOSTIC ROUTINES
# ==============================================================================
def cmd_init(bus: I2CBusAdapter, enable_host_5v: bool) -> None:
    mode = "DRY-RUN SIM" if bus.dry_run else f"/dev/i2c-{bus.bus_num}"
    print(f"=== INITIALIZING DUAL-BOARD STACK [{mode}] ===")

    # 1. Glitch-free setup of BLK11 U1101 (0x20): write Output latches BEFORE Direction regs!
    # Port 0: 0xFF -> all 8 sub-blocks enabled (matching hardware 10k pull-ups)
    # Port 1: P1_0(SENS_ISO_EN)=1, P1_1(AUX_PWR_EN)=enable_host_5v, P1_6(LED)=1; P1_2..5,7 = inputs
    p1_out = 0x41 | (0x02 if enable_host_5v else 0x00)
    p1_cfg = 0xBC  # 1011_1100b -> P1_0, P1_1, P1_6 outputs (0); P1_2..5, P1_7 inputs (1)
    bus.write_reg(ADDR_BLK11_PCAL, PCAL_OUT_P0, 0xFF)
    bus.write_reg(ADDR_BLK11_PCAL, PCAL_OUT_P1, p1_out)
    bus.write_reg(ADDR_BLK11_PCAL, PCAL_CFG_P0, 0x00)
    bus.write_reg(ADDR_BLK11_PCAL, PCAL_CFG_P1, p1_cfg)
    print(
        f"  [1/4] BLK11 U1101 (0x20) configured: all 8 block enables ON, "
        f"SENS_ISO_EN=1, AUX_PWR_EN={1 if enable_host_5v else 0} (U001 backfeed gate)"
    )

    if not bus.dry_run:
        time.sleep(0.025)  # Allow SN6505B 5 kVrms DC-DC & LDOs to settle

    # 2. Check Board 1 & Board 2 Power-Good Telemetry on BLK11 Port 1
    p1_in = bus.read_reg(ADDR_BLK11_PCAL, PCAL_IN_P1)
    pg_5v_main = bool(p1_in & (1 << 2))
    pg_sens_iso_ok = not bool(p1_in & (1 << 3))  # Active-LOW via U053 VO618A-4!
    ign_sense = bool(p1_in & (1 << 4))
    print(
        f"  [2/4] Power Telemetry: PG_5V_MAIN={'OK' if pg_5v_main else 'LOW'} | "
        f"PG_SENS_ISO(active-LOW)={'OK' if pg_sens_iso_ok else 'NOT_READY'} | "
        f"IGN_SENSE={'HIGH' if ign_sense else 'LOW'}"
    )

    # 3. Configure BLK7 U705 (0x21 on GND_SENS): keep 4 eFuses OFF until requested, release MUX_nRST (P1_0=1)
    bus.write_reg(ADDR_BLK7_PCAL, PCAL_OUT_P0, 0x00)  # P0_0..P0_3 eFuses OFF
    bus.write_reg(ADDR_BLK7_PCAL, PCAL_OUT_P1, 0x01)  # P1_0 MUX_nRST = 1 (de-assert reset on 0x70)
    bus.write_reg(ADDR_BLK7_PCAL, PCAL_CFG_P0, 0xF0)  # P0_0..3 outputs, P0_4..7 fault inputs
    bus.write_reg(ADDR_BLK7_PCAL, PCAL_CFG_P1, 0xFE)  # P1_0 output, P1_1..7 inputs
    bus.write_raw_byte(ADDR_BLK4_MUX8, 0x00)           # Deselect all 8 sensor mux channels
    print("  [3/4] BLK7  U705  (0x21) configured: 4x TPS2553 eFuses SAFE-OFF, BLK4 TCA9548A (0x70) MUX_nRST released")

    # 4. Configure all 4 isolated EMC2101-R fan controllers behind BLK10 PCA9546A (0x71)
    #    Per BLK10 schematic Note 4: ALT_TCH=1 (0x03=0x04), POLARITY=1 + PROG=1 + CLK_OVR=1 (0x4A=0x35),
    #    PWM_FREQ=0x1F, PWM_DIV=0x02 -> 2.90 kHz PWM across VO618A-4 5 kVrms optocouplers, initial duty 30%.
    init_steps = round(0.30 * 63)
    for ch in range(4):
        bus.write_raw_byte(ADDR_BLK10_MUX4, 1 << ch)
        whoami = bus.read_reg(ADDR_EMC2101_FAN, EMC_REG_WHOAMI)
        bus.write_reg(ADDR_EMC2101_FAN, EMC_REG_CONFIG, 0x04)      # PWM output + TACH input on pin 6
        bus.write_reg(ADDR_EMC2101_FAN, EMC_REG_PWM_FREQ, 0x1F)    # 62-step resolution
        bus.write_reg(ADDR_EMC2101_FAN, EMC_REG_PWM_DIV, 0x02)     # 2.90 kHz optocoupler-safe PWM
        bus.write_reg(ADDR_EMC2101_FAN, EMC_REG_FAN_CONFIG, 0x35)  # Manual PROG + POLARITY=1 (optocoupler invert)
        bus.write_reg(ADDR_EMC2101_FAN, EMC_REG_FAN_SETTING, init_steps)
        print(f"  [4/4] BLK10 Fan Ch{ch + 1} EMC2101-R (WHOAMI=0x{whoami:02X}): 2.90 kHz inverted PWM @ 30% duty")
    bus.write_raw_byte(ADDR_BLK10_MUX4, 0x00)  # Always disconnect mux channels on exit


def cmd_status(bus: I2CBusAdapter) -> None:
    mode = "DRY-RUN SIM" if bus.dry_run else f"/dev/i2c-{bus.bus_num}"
    print(f"=== DUAL-BOARD HARDWARE TELEMETRY & BUS SCAN [{mode}] ===")

    for addr, label in [
        (ADDR_BLK11_PCAL,   "0x20 BLK11 PCAL6416A (Master Power/Enable)"),
        (ADDR_BLK10_MUX4,   "0x71 BLK10 PCA9546A  (4-Ch Fan I2C Switch)"),
        (ADDR_BLK7_PCAL,    "0x21 BLK7  PCAL6416A (Isolated eFuse Mgr) "),
        (ADDR_BLK4_MUX8,    "0x70 BLK4  TCA9548A  (8-Ch Iso Sensor Mux)"),
        (ADDR_DS2482_1WIRE, "0x18 BLK5  DS2482-100(Iso 1-Wire Master)  "),
    ]:
        ok = bus.probe_device(addr)
        print(f"  [BUS] {label} : {'ONLINE' if ok else 'OFFLINE/GATED'}")

    p0 = bus.read_reg(ADDR_BLK11_PCAL, PCAL_IN_P0)
    p1 = bus.read_reg(ADDR_BLK11_PCAL, PCAL_IN_P1)
    en_summary = ", ".join(
        f"{name.upper()}={'ON' if (p0 & (1 << bit)) else 'OFF'}"
        for name, (bit, _) in BLK11_P0_BLOCKS.items()
    )
    print(f"  [BLK11 P0] {en_summary}")
    print(
        f"  [BLK11 P1] SENS_ISO_EN={int(bool(p1 & 1))} | AUX_PWR_EN={int(bool(p1 & 2))} | "
        f"PG_5V_MAIN={int(bool(p1 & 4))} | PG_SENS_ISO_OK={int(not bool(p1 & 8))} | "
        f"IGN_SENSE={int(bool(p1 & 16))} | FAULT_AUX_n={int(bool(p1 & 32))}"
    )

    if bus.probe_device(ADDR_BLK7_PCAL):
        ef_p0 = bus.read_reg(ADDR_BLK7_PCAL, PCAL_IN_P0)
        for rname, (en_bit, flt_bit, desc) in BLK7_EFUSE_RAILS.items():
            is_on = bool(ef_p0 & (1 << en_bit))
            fault_active = not bool(ef_p0 & (1 << flt_bit))
            print(f"  [eFUSE] {rname:10s} : {'ON ' if is_on else 'OFF'} | FAULT={'TRIPPED!' if fault_active else 'OK'} ({desc})")

    if bus.probe_device(ADDR_BLK10_MUX4) and (p0 & (1 << 7)):
        for ch in range(4):
            bus.write_raw_byte(ADDR_BLK10_MUX4, 1 << ch)
            t_int = bus.read_reg(ADDR_EMC2101_FAN, EMC_REG_INT_TEMP)
            if t_int > 127:
                t_int -= 256
            duty_raw = bus.read_reg(ADDR_EMC2101_FAN, EMC_REG_FAN_SETTING) & 0x3F
            lsb = bus.read_reg(ADDR_EMC2101_FAN, EMC_REG_TACH_LSB)
            msb = bus.read_reg(ADDR_EMC2101_FAN, EMC_REG_TACH_MSB)
            cnt = (msb << 8) | lsb
            rpm = 0 if cnt in (0, 0xFFFF) else int(5_400_000 / cnt)
            print(f"  [FAN {ch + 1}] Temp={t_int:3d} C | Duty={duty_raw * 100.0 / 63.0:5.1f}% ({duty_raw:2d}/63) | Speed={rpm:4d} RPM")
        bus.write_raw_byte(ADDR_BLK10_MUX4, 0x00)


def cmd_efuse(bus: I2CBusAdapter, rail: str, state: str) -> None:
    turn_on = state == "on"
    cur_out = bus.read_reg(ADDR_BLK7_PCAL, PCAL_OUT_P0) & 0x0F
    cur_cfg = bus.read_reg(ADDR_BLK7_PCAL, PCAL_CFG_P0)
    targets = list(BLK7_EFUSE_RAILS.keys()) if rail == "all" else [rail]
    for r in targets:
        en_bit, _, _ = BLK7_EFUSE_RAILS[r]
        if turn_on:
            cur_out |= (1 << en_bit)
        else:
            cur_out &= ~(1 << en_bit)
    bus.write_reg(ADDR_BLK7_PCAL, PCAL_OUT_P0, cur_out)
    bus.write_reg(ADDR_BLK7_PCAL, PCAL_CFG_P0, cur_cfg & 0xF0)  # Ensure P0_0..3 are outputs
    print(f"[eFUSE] Updated {rail} -> {state.upper()} (BLK7 OUT_P0 = 0x{cur_out:02X})")


def cmd_fans(bus: I2CBusAdapter, channel: str, duty_pct: float) -> None:
    duty_pct = max(0.0, min(100.0, duty_pct))
    steps = round((duty_pct / 100.0) * 63)
    chs = [0, 1, 2, 3] if channel == "all" else [int(channel) - 1]
    for ch in chs:
        bus.write_raw_byte(ADDR_BLK10_MUX4, 1 << ch)
        bus.write_reg(ADDR_EMC2101_FAN, EMC_REG_FAN_CONFIG, 0x35)  # Ensure PROG=1 & POLARITY=1
        bus.write_reg(ADDR_EMC2101_FAN, EMC_REG_FAN_SETTING, steps)
        print(f"[FANS] Fan {ch + 1} set to {duty_pct:.1f}% ({steps}/63 steps @ 2.90 kHz opto-inverted)")
    bus.write_raw_byte(ADDR_BLK10_MUX4, 0x00)


def cmd_block_power(bus: I2CBusAdapter, block: str, state: str, confirm_tx_low: bool) -> None:
    bit, needs_guard = BLK11_P0_BLOCKS[block]
    turn_on = state == "on"
    if not turn_on and needs_guard and not confirm_tx_low:
        raise RuntimeError(
            f"[ANTI-BACKFEED GUARD] Refusing to drive `{block.upper()}_EN = 0` without `--confirm-tx-low`!\n"
            f"  First set host TX/MOSI/SCK/CS/TTL_OUT pins LOW or High-Z so the isolator's unpowered VCC1 rail "
            f"is not backfed via ESD diodes, then re-run with `--confirm-tx-low`."
        )
    cur_out = bus.read_reg(ADDR_BLK11_PCAL, PCAL_OUT_P0)
    cur_cfg = bus.read_reg(ADDR_BLK11_PCAL, PCAL_CFG_P0)
    if turn_on:
        cur_out |= (1 << bit)
    else:
        cur_out &= ~(1 << bit)
    bus.write_reg(ADDR_BLK11_PCAL, PCAL_OUT_P0, cur_out)
    bus.write_reg(ADDR_BLK11_PCAL, PCAL_CFG_P0, cur_cfg & ~(1 << bit))
    print(f"[BLOCK-POWER] `{block.upper()}_EN` -> {state.upper()} (BLK11 OUT_P0 = 0x{cur_out:02X})")


# ==============================================================================
# 4. CLI ENTRYPOINT
# ==============================================================================
def main() -> int:
    parser = argparse.ArgumentParser(description="FRDM-IMX9x Dual-Board Bring-Up & Diagnostic CLI")
    parser.add_argument("--bus", type=int, default=6, help="Linux /dev/i2c-<N> bus index (default: 6)")
    parser.add_argument("--dry-run", action="store_true", help="Run against built-in virtual hardware simulator")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init", help="Glitch-free initialization of BLK11 (0x20), BLK7 (0x21) & 4x EMC2101 fans")
    p_init.add_argument("--enable-host-5v", action="store_true", help="Assert AUX_PWR_EN=1 (supplies 5V_MAIN -> FRDM host)")

    sub.add_parser("status", help="Scan I2C bus, read Power-Good telemetry, eFuse faults & 4-fan RPMs")

    p_ef = sub.add_parser("efuse", help="Toggle isolated TPS2553 sensor eFuse rails on BLK7 (0x21)")
    p_ef.add_argument("--rail", choices=[*BLK7_EFUSE_RAILS.keys(), "all"], required=True)
    p_ef.add_argument("--state", choices=["on", "off"], required=True)

    p_fan = sub.add_parser("fans", help="Set PWM duty cycle (0..100%%) on isolated 4-channel EMC2101-R array")
    p_fan.add_argument("--channel", choices=["1", "2", "3", "4", "all"], default="all")
    p_fan.add_argument("--duty", type=float, required=True, help="Target PWM duty cycle (0..100)")

    p_blk = sub.add_parser("block-power", help="Power-gate individual sub-blocks via BLK11 (0x20) with anti-backfeed guard")
    p_blk.add_argument("--block", choices=list(BLK11_P0_BLOCKS.keys()), required=True)
    p_blk.add_argument("--state", choices=["on", "off"], required=True)
    p_blk.add_argument("--confirm-tx-low", action="store_true", help="Confirm host TX/SPI/TTL outputs are LOW/High-Z")

    args = parser.parse_args()
    bus = I2CBusAdapter(args.bus, dry_run=args.dry_run)
    try:
        if args.cmd == "init":
            cmd_init(bus, enable_host_5v=args.enable_host_5v)
        elif args.cmd == "status":
            cmd_status(bus)
        elif args.cmd == "efuse":
            cmd_efuse(bus, args.rail, args.state)
        elif args.cmd == "fans":
            cmd_fans(bus, args.channel, args.duty)
        elif args.cmd == "block-power":
            cmd_block_power(bus, args.block, args.state, args.confirm_tx_low)
    finally:
        bus.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
