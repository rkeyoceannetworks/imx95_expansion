# Phase 4 Native KiCad 9.0.2 DRC & ERC Cleanup Spec

Read `AGENT_CONTEXT.md` first for locked mechanical coordinates, pinouts, and S-expression rules.

## Current Verified Baseline
- Native `kicad 9.0.2` (`/usr/bin/kicad-cli` + Python `pcbnew`) is installed locally.
- All copper zones on Board 1 (14 copper + 13 keepout) and Board 2 (3 copper + 5 keepout) are filled and saved via `pcbnew.ZONE_FILLER`.
- `UNCONNECTED ITEMS = 0` on both Board 1 and Board 2.
- `python3 verify_workspace.py --dir ./frdm_imx9x_hw` passes (`214/214` and `237/237` cross-probed footprints).
- `python3 kicad_builder_toolkit.py audit-isolation` passes on both `board1` and `board2` (`>= 7.50 mm` across 5 kVrms barriers).

## Pass 1: Clear Remaining PCB DRC Errors (`fix_phase4_pcb_drc.py`)
1. **Board 1 (`95` DRC errors -> target `0`):**
   - `8x items_not_allowed`: In `Board1_Industrial_Carrier.kicad_pcb`, change `(pads not_allowed)` and `(footprints not_allowed)` to `allowed` on `NW_M3_KEEPOUT`, `NE_M3_KEEPOUT`, `SW_M3_KEEPOUT`, and `SE_M3_KEEPOUT` so `H001-H004` (`M3_NPTH`) are permitted inside corner keepouts while tracks, vias, and copper pours remain blocked.
   - `87x clearance`: In `Board1_Industrial_Carrier.kicad_pro`, change intra-domain `DOM_ISO_2K5_PLC` clearance from `0.50` to `0.20` mm (fixes false clearance hits between adjacent pins on 0.635 mm-pitch SSOP-16 `U801/U802` and 0.65 mm-pitch PowerSO-36 `U803`). In `Board1_Industrial_Carrier.kicad_dru`, widen the cross-domain isolator Pad-Bridge rules so track endpoints landing on isolator pads within the isolator courtyard do not fall through to the 5.0 mm / 8.0 mm moat rules.
2. **Board 2 (`227` DRC errors -> target `0`):**
   - `190x drill_out_of_range`: In `Board2_Sensor_Mezzanine.kicad_pro`, lower `"min_through_hole_diameter"` from `0.3` to `0.25` mm to allow the 190 `0.55/0.28 mm` signal vias.
   - `2x shorting_items` + `2x solder_mask_bridge`: Reroute `5V_SENS` (net 55) on `F.Cu` from `C419.1` `(99.25, 22.60)` North to `(99.25, 20.04)` then East to `J409.5` `(100.53, 20.04)` so it clears `C419.2` (`GND_SENS` at `101.15, 22.60`).
   - `20x clearance`:
     * On `In2.Cu`, turn `V_BANK_A` (net 117) North at `x = 104.8` instead of `108.6` to clear `VIA[I2C_SD0]` at `(107.225, 16.70)`.
     * On `B.Cu`, shift `SPI_EXT_MOSI` (net 56) horizontal segment from `y = 62.58` to `62.90` to clear `VIA[GND_SENS]` at `(9.60, 62.00)`.
     * In `Board2_Sensor_Mezzanine.kicad_pro`, refine `*5V_*` in `netclass_patterns` so `EF_nFLT_5V_*` and `PG_5V_MAIN` stay in `0.20 mm`-clearance logic classes, and set `PWR_5V_3V3` clearance to `0.20` mm.
   - `2x copper_edge_clearance`: Remove the two leftover `BLK0B` `F.Cu` edge-port stubs terminating at `x = 122.0` (`y = 78.325` net 101 and `y = 87.325` net 63).
   - `11x items_not_allowed`: Set `(pads allowed)` on `*_M3_KEEPOUT` (`4x`) and chamfer `U_MOAT_5KV_8MM_KEEPOUT` North of `J409` (`y = 14.96`) while preserving `>= 7.50 mm` galvanic creepage (`7x`).
3. **Verification:** Run `python3 kicad_phase4_signoff.py --workspace ./frdm_imx9x_hw --out-dir ./fab_out`, `python3 kicad_builder_toolkit.py audit-isolation` (both presets), and `python3 verify_workspace.py --dir ./frdm_imx9x_hw`.

## Pass 2: Clear Schematic ERC & Parity (`fix_phase4_sch_erc.py`)
1. Split all `332` interior T-intersection wires at shared pin/wire coordinates across child `.kicad_sch` sheets (`188` on Board 1, `144` on Board 2) so `kicad-cli sch erc` registers every branch connection.
2. Add `PWR_FLAG` symbols on undriven rail inputs, resolve single-board `J001` pass-through labels, change multi-pin isolator secondary ground pins from `power_out` to `passive`, and remove duplicate `*_INT` net aliases on the same wire.
3. Reconcile `--schematic-parity` net names and `H001-H004` `in_bom` attributes, then export final 4-layer Gerbers, drills, BOMs, and CPLs via `python3 kicad_fab_runner.py fab --workspace ./frdm_imx9x_hw --out-dir ./fab_out`.
