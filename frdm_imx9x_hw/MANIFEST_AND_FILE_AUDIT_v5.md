# NXP FRDM-IMX93 / FRDM-IMX95 / FRDM-IMX95-PRO Modular Expansion — Complete Master Backup (v5, Both Boards + All 13 Sub-Blocks with Full Schematics)

Generated: 2026-12-20

Both production `122.0 x 126.0 mm` 4-layer boards (`Board1_Industrial_Carrier` and `Board2_Sensor_Mezzanine`) AND all standalone sub-block archives (`BLK 0A`, `BLK 0B`, and `BLK 1` through `BLK 11`, including `BLK 8` Rev B `48 x 57 mm`) include complete, S-expression-verified KiCad 7/8 schematics (`.kicad_sch`), routed PCBs (`.kicad_pcb`), project settings (`.kicad_pro`), custom DRC rules (`.kicad_dru`), and production BOMs (`_BOM.csv`).

## 1. Board 1 Hierarchical Production Project (`00_Board1_Final_Carrier/Board1_Industrial_Carrier_122x126mm_KiCad.zip`)
- `Board1_Industrial_Carrier.kicad_sch` (Page 1 Root sheet: `J001` 40-pin EXPI stack header incl. 10 Board 2 pass-through pads, `J002` 12-pin B2B power/enable header, `U001` `TPS22918DBVR` backfeed-protected host 5V switch + `C000-C002`/`R001`/`J003`, `H001-H004` M3 mounting holes, global rail ties, and 6 hierarchical sheet blocks)
- Child sheets included in project folder (Pages 2–7): `BLK0A_Main_Buck.kicad_sch`, `BLK1_Isolated_CAN_FD.kicad_sch`, `BLK2_Isolated_RS485.kicad_sch`, `BLK3_Isolated_RS232.kicad_sch`, `BLK8_PLC_IO.kicad_sch` (Rev B `48 x 57 mm`), `BLK10_Isolated_Fan_Controller.kicad_sch`
- `Board1_Industrial_Carrier.kicad_pcb` (`214 / 214` footprints cross-probed 1:1 by hierarchical `/sheet_uuid/symbol_uuid` paths, `38 / 38` hierarchical sheet pins matched, `1,241` copper segments, `355` vias, `14` copper zones across `9` galvanic domains, `0` DRC errors, `0` unrouted nets)

## 2. Board 2 Hierarchical Production Project (`01_Board2_Final_Mezzanine/Board2_Sensor_Mezzanine_122x126mm_KiCad.zip`)
- `Board2_Sensor_Mezzanine.kicad_sch` (Page 1 Root sheet: `J001`, `J002`, `R001-R010` SPI/GPIO mux array, `U053/R052` optocoupler, `H001-H004` M3 + 7 hierarchical sub-sheet blocks)
- Child sheets included in project folder (Pages 2–8): `BLK11_Power_Control_Driver.kicad_sch`, `BLK0B_Sensor_Iso_DCDC.kicad_sch`, `BLK4_Isolated_I2C_Mux.kicad_sch`, `BLK5_1Wire_Master.kicad_sch`, `BLK6_Isolated_SPI.kicad_sch`, `BLK7_eFuse_Power_Manager.kicad_sch`, `BLK9_TTL_IO.kicad_sch`
- `Board2_Sensor_Mezzanine.kicad_pcb` (`222 / 222` footprints cross-probed 1:1 by hierarchical `/sheet_uuid/symbol_uuid` paths, `1,512` copper segments, `390` vias, `0` DRC errors, `0` unrouted nets)

## 3. All Standalone Sub-Block Archives (Every Archive Contains `.kicad_pcb` + `.kicad_sch` + `.kicad_pro` + `.kicad_dru` + `_BOM.csv`)

| Block | Board | Archive Path | Tile Size | Parts | Schematic (`.kicad_sch`) Status |
|---|---|---|---|---|---|
| `BLK 0A` | Board 1 | `02_Board1_All_6_SubBlocks/BLK0A_Main_Buck_Compact_PCB.zip` | `44 x 14.5 mm` | 20 | `BLK0A_Main_Buck.kicad_sch` (20/20 UUID-matched) |
| `BLK 0B` | Board 2 | `03_Board2_All_7_SubBlocks/BLK0B_Sensor_Iso_DCDC_Compact_PCB.zip` | `44 x 17.0 mm` | 16 | `BLK0B_Sensor_Iso_DCDC.kicad_sch` (16/16 UUID-matched) |
| `BLK 1` | Board 1 | `02_Board1_All_6_SubBlocks/BLK1_Isolated_CAN_FD_Compact_PCB.zip` | `44 x 23.0 mm` | 20 | `BLK1_Isolated_CAN_FD.kicad_sch` (20/20 UUID-matched) |
| `BLK 2` | Board 1 | `02_Board1_All_6_SubBlocks/BLK2_Isolated_RS485_Compact_PCB.zip` | `48 x 23.0 mm` | 28 | `BLK2_Isolated_RS485.kicad_sch` (28/28 UUID-matched) |
| `BLK 3` | Board 1 | `02_Board1_All_6_SubBlocks/BLK3_Isolated_RS232_Compact_PCB.zip` | `44 x 23.0 mm` | 20 | `BLK3_Isolated_RS232.kicad_sch` (20/20 UUID-matched) |
| `BLK 4` | Board 2 | `03_Board2_All_7_SubBlocks/BLK4_Isolated_I2C_Mux_Compact_PCB.zip` | `44 x 64.0 mm` | 52 | `BLK4_Isolated_I2C_Mux.kicad_sch` (52/52 UUID-matched) |
| `BLK 5` | Board 2 | `03_Board2_All_7_SubBlocks/BLK5_1Wire_Master_Compact_PCB.zip` | `26 x 20.0 mm` | 8 | `BLK5_1Wire_Master.kicad_sch` (8/8 UUID-matched) |
| `BLK 6` | Board 2 | `03_Board2_All_7_SubBlocks/BLK6_Isolated_SPI_Compact_PCB.zip` | `46 x 23.0 mm` | 29 | `BLK6_Isolated_SPI.kicad_sch` (29/29 UUID-matched) |
| `BLK 7` | Board 2 | `03_Board2_All_7_SubBlocks/BLK7_eFuse_Power_Manager_Compact_PCB.zip` | `44 x 48.0 mm` | 49 | `BLK7_eFuse_Power_Manager.kicad_sch` (49/49 UUID-matched) |
| `BLK 8` | Board 1 | `02_Board1_All_6_SubBlocks/BLK8_PLC_IO_RevB_Compact_48x57mm_PCB.zip` | `48 x 57.0 mm` | 43 | `BLK8_PLC_IO.kicad_sch` (Rev B on Board 1, 43/43 UUID-matched; Rev A `48 x 64 mm` also archived) |
| `BLK 9` | Board 2 | `03_Board2_All_7_SubBlocks/BLK9_TTL_IO_Compact_PCB.zip` | `44 x 34.0 mm` | 35 | `BLK9_TTL_IO.kicad_sch` (35/35 UUID-matched) |
| `BLK 10` | Board 1 | `02_Board1_All_6_SubBlocks/BLK10_Isolated_Fan_Controller_Compact_PCB.zip` | `54 x 52.0 mm` | 71 | `BLK10_Isolated_Fan_Controller.kicad_sch` (71/71 UUID-matched) |
| `BLK 11` | Board 2 | `03_Board2_All_7_SubBlocks/BLK11_Power_Control_Driver_Compact_PCB.zip` | `34 x 28.0 mm` | 30 | `BLK11_Power_Control_Driver.kicad_sch` (30/30 UUID-matched) |

## 4. Complete File & SHA-256 Checksum Manifest

| Archive Path | Size (Bytes) | SHA-256 (first 16 hex) |
|---|---|---|
| `00_Board1_Final_Carrier/Board1_Industrial_Carrier_122x126mm_KiCad.zip` | `308,203` | `a3102eac2c36e45a` |
| `00_Board1_Final_Carrier/Board1_Industrial_Carrier_Final_Preview.png` | `274,376` | `fca4f670c1207c6c` |
| `00_Board1_Final_Carrier/board1_final_verified_state.json` | `397,832` | `d30a7b0ea3debc2f` |
| `00_Board1_Final_Carrier/unpacked/Board1_Industrial_Carrier.kicad_pcb` | `680,811` | `a190f95266393015` |
| `00_Board1_Final_Carrier/unpacked/Board1_Industrial_Carrier.kicad_sch` | `81,692` | `80e7573063d0f68a` |
| `00_Board1_Final_Carrier/unpacked/BLK0A_Main_Buck.kicad_sch` | `46,773` | `e3bb4127d6514df4` |
| `00_Board1_Final_Carrier/unpacked/BLK1_Isolated_CAN_FD.kicad_sch` | `80,470` | `4949794c82fe347f` |
| `00_Board1_Final_Carrier/unpacked/BLK2_Isolated_RS485.kicad_sch` | `96,770` | `b3d865f5931418b1` |
| `00_Board1_Final_Carrier/unpacked/BLK3_Isolated_RS232.kicad_sch` | `85,239` | `47703cc77b2ae11c` |
| `00_Board1_Final_Carrier/unpacked/BLK8_PLC_IO.kicad_sch` | `157,212` | `d51cc69398bb1ee9` |
| `00_Board1_Final_Carrier/unpacked/BLK10_Isolated_Fan_Controller.kicad_sch` | `201,274` | `a48de2f3082a035a` |
| `00_Board1_Final_Carrier/unpacked/Board1_Industrial_Carrier.kicad_pro` | `20,214` | `334d95500a72f6bb` |
| `00_Board1_Final_Carrier/unpacked/Board1_Industrial_Carrier.kicad_dru` | `5,353` | `31df6cacb78e8469` |
| `00_Board1_Final_Carrier/unpacked/Board1_Industrial_Carrier_BOM.csv` | `24,991` | `c79e532bb762a417` |
| `01_Board2_Final_Mezzanine/Board2_Sensor_Mezzanine_122x126mm_KiCad.zip` | `345,306` | `a352e91aac8efddc` |
| `01_Board2_Final_Mezzanine/Board2_Sensor_Mezzanine_Final_Preview.png` | `348,930` | `a5ce30f8e856f805` |
| `01_Board2_Final_Mezzanine/board2_final_verified_state.json` | `436,383` | `94c0dd99847094d4` |
| `01_Board2_Final_Mezzanine/unpacked/BLK0B_Sensor_Iso_DCDC.kicad_sch` | `39,603` | `ffe6ace8364a2a39` |
| `01_Board2_Final_Mezzanine/unpacked/BLK11_Power_Control_Driver.kicad_sch` | `101,968` | `c691c55d87c29b8e` |
| `01_Board2_Final_Mezzanine/unpacked/BLK4_Isolated_I2C_Mux.kicad_sch` | `141,977` | `0c817b0497c27af1` |
| `01_Board2_Final_Mezzanine/unpacked/BLK5_1Wire_Master.kicad_sch` | `40,778` | `7dc66bbca76c360a` |
| `01_Board2_Final_Mezzanine/unpacked/BLK6_Isolated_SPI.kicad_sch` | `105,783` | `0c75b30a51e7e435` |
| `01_Board2_Final_Mezzanine/unpacked/BLK7_eFuse_Power_Manager.kicad_sch` | `196,378` | `7d94cd5d0c85e8b7` |
| `01_Board2_Final_Mezzanine/unpacked/BLK9_TTL_IO.kicad_sch` | `124,232` | `743880d5e8b52a45` |
| `01_Board2_Final_Mezzanine/unpacked/Board2_Sensor_Mezzanine.kicad_dru` | `5,353` | `31df6cacb78e8469` |
| `01_Board2_Final_Mezzanine/unpacked/Board2_Sensor_Mezzanine.kicad_pcb` | `751,865` | `4c3257860ab32ba0` |
| `01_Board2_Final_Mezzanine/unpacked/Board2_Sensor_Mezzanine.kicad_pro` | `23,087` | `21ab7903321a9021` |
| `01_Board2_Final_Mezzanine/unpacked/Board2_Sensor_Mezzanine.kicad_sch` | `95,839` | `bd75e153671da140` |
| `01_Board2_Final_Mezzanine/unpacked/Board2_Sensor_Mezzanine_BOM.csv` | `27,301` | `8546945b59212b01` |
| `02_Board1_All_6_SubBlocks/BLK0A_Checkplot.png` | `134,196` | `c10e93d24f729645` |
| `02_Board1_All_6_SubBlocks/BLK0A_Main_Buck_Compact_PCB.zip` | `25,234` | `2c462d25d3b7e876` |
| `02_Board1_All_6_SubBlocks/BLK10_Checkplot.png` | `233,777` | `f12aeb95835f92d4` |
| `02_Board1_All_6_SubBlocks/BLK10_Isolated_Fan_Controller_Compact_PCB.zip` | `86,051` | `2c0c64344b808875` |
| `02_Board1_All_6_SubBlocks/BLK1_Checkplot.png` | `49,143` | `a21f18e2b03135ff` |
| `02_Board1_All_6_SubBlocks/BLK1_Isolated_CAN_FD_Compact_PCB.zip` | `33,059` | `a7418d69d1dafd05` |
| `02_Board1_All_6_SubBlocks/BLK2_Checkplot.png` | `57,760` | `952b1e063b25392f` |
| `02_Board1_All_6_SubBlocks/BLK2_Isolated_RS485_Compact_PCB.zip` | `39,218` | `ad854502bc5bc199` |
| `02_Board1_All_6_SubBlocks/BLK3_Checkplot.png` | `48,920` | `0c14b2542a8c14cc` |
| `02_Board1_All_6_SubBlocks/BLK3_Isolated_RS232_Compact_PCB.zip` | `34,605` | `9a184141f4fc6988` |
| `02_Board1_All_6_SubBlocks/BLK8_Checkplot.png` | `95,441` | `1aa82924a1c5e459` |
| `02_Board1_All_6_SubBlocks/BLK8_PLC_IO_Compact_PCB.zip` | `62,347` | `68025cd63026a373` |
| `02_Board1_All_6_SubBlocks/BLK8_PLC_IO_RevB_Compact_48x57mm_PCB.zip` | `61,994` | `c0a065ef57b3d773` |
| `02_Board1_All_6_SubBlocks/blk10_part1_state.json` | `16,506` | `7ce2b174aa103e38` |
| `02_Board1_All_6_SubBlocks/board1_all_6_blocks_raw_bundle.json` | `1,300,743` | `036eaf6c061ca0a3` |
| `03_Board2_All_7_SubBlocks/BLK0B_Sensor_Iso_DCDC_Compact_PCB.zip` | `23,114` | `1eaa6f62f8b347ec` |
| `03_Board2_All_7_SubBlocks/BLK0B_Checkplot.png` | `151,218` | `e079c07f98f6b022` |
| `03_Board2_All_7_SubBlocks/BLK4_Isolated_I2C_Mux_Compact_PCB.zip` | `71,731` | `ba78f39f59d230bb` |
| `03_Board2_All_7_SubBlocks/blk4_verified_state.json` | `30,377` | `c56755ecedb69554` |
| `03_Board2_All_7_SubBlocks/BLK4_Checkplot.png` | `262,164` | `9172096297da7218` |
| `03_Board2_All_7_SubBlocks/BLK5_1Wire_Master_Compact_PCB.zip` | `18,584` | `a7aaacd1dd964263` |
| `03_Board2_All_7_SubBlocks/BLK5_Checkplot.png` | `36,660` | `ff7bd834249007c7` |
| `03_Board2_All_7_SubBlocks/BLK6_Isolated_SPI_Compact_PCB.zip` | `40,150` | `a139b162e3049e02` |
| `03_Board2_All_7_SubBlocks/BLK6_Checkplot.png` | `59,396` | `da76323e27c0432f` |
| `03_Board2_All_7_SubBlocks/BLK7_eFuse_Power_Manager_Compact_PCB.zip` | `67,750` | `2f0d1a18dac3e72b` |
| `03_Board2_All_7_SubBlocks/BLK7_Checkplot.png` | `84,061` | `c68da179bda2f67a` |
| `03_Board2_All_7_SubBlocks/BLK9_TTL_IO_Compact_PCB.zip` | `46,670` | `87a1a16de234ae36` |
| `03_Board2_All_7_SubBlocks/BLK9_Checkplot.png` | `64,832` | `070b1cf1462a64a6` |
| `03_Board2_All_7_SubBlocks/BLK11_Power_Control_Driver_Compact_PCB.zip` | `42,315` | `f530e744e10c35db` |
| `03_Board2_All_7_SubBlocks/BLK11_Checkplot.png` | `216,733` | `91d0d40801c1bf86` |
