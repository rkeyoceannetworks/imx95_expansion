# FRDM-IMX9x Dual-Board Industrial Expansion Stack
## Project Architecture, Archive Guide & Automation Toolchain Handoff

**Archive Reference:** `FRDM_IMX9x_Master_Backup_Bundle-v5.zip` (`4,235,789` bytes compressed, `8,751,566` bytes uncompressed, `60` entries, SHA-256 prefix: `838c76eb330a3751`)  
**Target EDA Version:** KiCad 7.0 / KiCad 8.0+  
**Target Host Platforms:** NXP `FRDM-IMX93` / `FRDM-IMX95` (40-Pin EXPI Host Interface + 12-Pin B2B Power/Enable Header)  
**Mechanical Form Factor:** Dual `122.0 mm x 126.0 mm` 4-layer PCBs with M3 corner standoffs at `(4.5, 4.5)`, `(117.5, 4.5)`, `(4.5, 121.5)`, and `(117.5, 121.5)` mm.

---

## 1. Recommended Local Environment Migration

Chat-based web sandboxes enforce per-turn execution timeouts, file-count limits, and attachment size ceilings that create bottlenecks for multi-sheet PCB projects. Moving to a local Git repository unlocks native EDA verification and zero-truncation file editing:

1. **Unpack & Initialize Git:**
   ```bash
   mkdir frdm-imx9x-expansion-stack && cd frdm-imx9x-expansion-stack
   unzip ~/Downloads/FRDM_IMX9x_Master_Backup_Bundle-v5.zip
   git init && git add . && git commit -m "Import Master Backup Bundle v5 (Verified Board 1 + Board 2 + 13 Sub-Blocks)"
   ```
2. **Recommended Local Stack for Human + AI Collaboration:**
   * **IDE / Agent Interface:** VS Code (with Cursor, Claude Code, Gemini CLI, or Cline) operating directly on the unpacked filesystem.
   * **Native KiCad CLI (`kicad-cli`):** Installed with KiCad 8+, allowing automated command-line ERC, DRC, Gerber/Drill export, PDF schematic plotting, and 3D STEP generation without GUI clicks:
     ```bash
     kicad-cli sch erc 00_Board1_Final_Carrier/unpacked/Board1_Industrial_Carrier.kicad_sch
     kicad-cli pcb drc --custom-dru 00_Board1_Final_Carrier/unpacked/Board1_Industrial_Carrier.kicad_pcb
     ```
   * **Python 3.10+ Virtual Environment:** Used to run deterministic S-expression auditors, JSON-to-KiCad regenerators, and BOM/netlist cross-checkers (`kiutils` or custom balanced-paren parsers, `Pillow` / `matplotlib` for checkplots).

---

## 2. Python Automation Toolchain Built for This Project

Because KiCad `.kicad_pcb`, `.kicad_sch`, and `.kicad_dru` files are plain-text S-expressions, a suite of specialized Python generators, coordinate transformers, and verification tools was built during this project to synthesize, tile, route, and audit the boards. 

> **Note for AI Agents / Engineers:** The intermediate JSON state snapshots (`board1_final_verified_state.json`, `board2_final_verified_state.json`, `board1_all_6_blocks_raw_bundle.json`, etc.) inside the bundle are the direct serialized outputs/inputs of these tools. Rebuilding any tool below in a local `tools/` folder allows deterministic regeneration or modification of either board.

### 2.1 Schematic & Hierarchy Synthesis Tools
1. **`sexpr_ast_transformer.py` (Balanced-Parenthesis S-Expression Parser & Mutator)**
   * **Purpose:** Safely parses and mutates nested KiCad S-expressions (`(instances ...)`, `(sheet_instances ...)`, `(symbol ...)`, `(footprint ...)`) using character-level parenthesis depth and quoted-string state tracking.
   * **Why Critical:** Regex replacements on nested S-expressions truncate closing parentheses (causing `Negative paren depth` errors in KiCad). Always use a balanced-paren scanner when rewriting `(instances ...)` or hierarchical UUID paths.
2. **`hierarchical_sch_builder.py` (Multi-Sheet Schematic Assembler & Net Harmonizer)**
   * **Purpose:** Generates the Page 1 root schematic (`Board1_Industrial_Carrier.kicad_sch` / `Board2_Sensor_Mezzanine.kicad_sch`) with `1.27 mm` (`50 mil`) grid-aligned symbols, hierarchical `(sheet ...)` blocks, and `(pin ...)` ports, while rewriting sub-sheet `(instances (project "..." (path "/<root_uuid>/<sheet_uuid>" ...)))` blocks so every symbol cross-probes 1:1 with the PCB.
   * **Net Harmonization:** Maps standalone sub-block power/signal aliases (e.g., `VCC_5V` -> `5V_MAIN`, `CAN_TX` -> `EXPI_CAN_TX`, `PLC_IN_0..3` -> `EXPI_PLC_IN_0..3`) cleanly across sheet pins.
3. **`sch_grid_and_erc_auditor.py` (1.27 mm Grid & Pin-Parity Verifier)**
   * **Purpose:** Computes the world-space coordinate of every schematic symbol pin (applying symbol `(at x y rot)` and `(mirror x|y)` transforms), verifies exact `1.27 mm` grid alignment, checks wire-endpoint-to-pin incidence, and confirms 100% parity between root `(sheet ... (pin ...))` definitions and child `(hierarchical_label ...)` items.

### 2.2 PCB Tiling, Routing & Galvanic Isolation Tools
4. **`subblock_tiler_and_placer.py` (Affine Sub-Block PCB Tiler)**
   * **Purpose:** Takes standalone validated sub-block layouts (`BLK0A`–`BLK11`) from their local `(0,0)` tile coordinates, applies rigid-body translations and $0^\circ / 180^\circ$ rotations (`tile_boxes` in the state JSON), transforms all footprint pads, courtyard/silkscreen primitives, copper tracks, vias, and isolated inner-layer copper zones, and prefixes footprint `(path "/<sheet_uuid>/<symbol_uuid>")` attributes.
5. **`top_level_router.py` (Host Spine & Pass-Through Interconnect Router)**
   * **Purpose:** Routes the non-isolated central host spine (`GND_SOC` on `In1.Cu`, `VCC_3V3` on `In2.Cu`) between the `J001` (40-pin EXPI) and `J002` (12-pin B2B) stacking headers and the `edge_stubs` of each sub-block tile (`5V_MAIN`, `VEXP_5V_SENSE`, block `*_EN` lines, `I2C`, `SPI`, `UART`, `CAN`, and `PLC` signals).
6. **`galvanic_creepage_drc_auditor.py` ( Polygon-to-Polygon Isolation & Geometry DRC Engine)**
   * **Purpose:** Performs Euclidean segment-to-segment, pad-to-track, via-to-zone, and cross-domain clearance checks across all 4 copper layers (`F.Cu`, `In1.Cu`, `In2.Cu`, `B.Cu`).
   * **Enforced Rules:** Verifies zero copper/via violations inside M3 standoff keepouts and enforces galvanic moat clearances:
     * `>= 8.0 mm` across $5\text{ kV}_{\text{rms}}$ barriers (`CAN-FD`, `RS-232`, `4-Ch Fan`, `Host-to-Fan1`).
     * `>= 7.5 mm` across $2.5\text{ kV}_{\text{rms}}$ wide-body barriers (`RS-485`, `Isolated SPI`, `Isolated I2C`, `Sensor Iso DC-DC`).
     * `>= 5.0 mm` across the bent `PLC_IO` barrier (`ISO1212` + `ISO808TR`).
     * `>= 3.0–4.0 mm` channel-to-channel separation between independent isolated field domains (`GND_FAN1..4`, `PLC-to-CAN`, `CAN-to-RS485`).

### 2.3 Rendering, BOM & Packaging Tools
7. **`cross_probe_uuid_auditor.py` (Schematic-to-PCB Netlist & UUID Parity Checker)**
   * **Purpose:** Extracts every `(symbol ...)` reference, value, footprint string, and `/<sheet_uuid>/<sym_uuid>` path across all hierarchical `.kicad_sch` sheets and verifies a strict 1:1 bijection against all footprints and pad nets in `.kicad_pcb` (`214 / 214` on Board 1; `222 / 222` on Board 2).
8. **`bom_consolidator.py` (Hierarchical BOM & MPN Merger)**
   * **Purpose:** Merges sub-block and root-level component tables into unified production CSVs (`Board1_Industrial_Carrier_BOM.csv`, `Board2_Sensor_Mezzanine_BOM.csv`), excluding mechanical NPTH mounting holes (`H001–H004`) marked `exclude_from_bom` while preserving DNP/optional flags.
9. **`pcb_checkplot_renderer.py` (240-DPI Multi-Layer PNG Visualizer & Palette Optimizer)**
   * **Purpose:** Renders high-resolution composite top-down checkplots showing board outline, isolation moats, copper zones, routed tracks, vias, component courtyards, and reference designators, then quantizes flat vector colors into lossless 256-color indexed PNGs (`Pillow` `quantize`) to shrink archive size by >50% without losing pixel sharpness.
10. **`bundle_packager_and_manifest.py` (Archive Builder, Recursive S-Expr Verifier & SHA-256 Ledger)**
    * **Purpose:** Recursively inspects every `.zip` and unpacked KiCad file for CRC integrity and S-expression parenthesis balance before emitting `MANIFEST_AND_FILE_AUDIT_v5.md` with exact byte sizes and 16-character SHA-256 checksum prefixes.

---

## 3. Master Archive Directory Map (`FRDM_IMX9x_Master_Backup_Bundle-v5.zip`)

```text
FRDM_IMX9x_Master_Backup_Bundle-v5.zip
├── MANIFEST_AND_FILE_AUDIT_v5.md                  # Full 60-file ledger with byte counts & SHA-256 prefixes
│
├── 00_Board1_Final_Carrier/                       # BOARD 1: Industrial Communications, Power & PLC/Fan Carrier
│   ├── Board1_Industrial_Carrier_122x126mm_KiCad.zip   # Self-contained 11-file KiCad 7/8 production archive
│   ├── Board1_Industrial_Carrier_Final_Preview.png     # 240-DPI composite layout & isolation moat checkplot
│   ├── board1_final_verified_state.json                # Complete serialized geometry, netlist, zones, tracks & BOM
│   └── unpacked/                                       # Direct-open KiCad 7/8 project directory (11 files)
│       ├── Board1_Industrial_Carrier.kicad_pro
│       ├── Board1_Industrial_Carrier.kicad_dru
│       ├── Board1_Industrial_Carrier.kicad_pcb         # 122x126mm 4L PCB (214 footprints, 1241 segs, 355 vias)
│       ├── Board1_Industrial_Carrier.kicad_sch         # Page 1: Root sheet (headers, 5V backfeed switch, 6 sheet blocks)
│       ├── BLK0A_Main_Buck.kicad_sch                   # Page 2: 9-36V -> 5V_MAIN 3A synchronous buck + IGN_SENSE
│       ├── BLK1_Isolated_CAN_FD.kicad_sch              # Page 3: 5 kVrms Isolated CAN FD (UCC12050 + ISO1042)
│       ├── BLK2_Isolated_RS485.kicad_sch               # Page 4: 2.5 kVrms Isolated RS-485 (TPS22918 + ADM2587E)
│       ├── BLK3_Isolated_RS232.kicad_sch               # Page 5: 5 kVrms Isolated RS-232 (UCC12050 + ISO7721 + MAX3232E)
│       ├── BLK8_PLC_IO.kicad_sch                       # Page 6: 24V Isolated PLC 4x DI / 4x 1.4A DO (ISO1212 + ISO808TR)
│       ├── BLK10_Isolated_Fan_Controller.kicad_sch     # Page 7: 4-Ch 5 kVrms Isolated PWM/Tach Fan Controller
│       └── Board1_Industrial_Carrier_BOM.csv           # 210 electrical parts (+ 4 NPTH M3 holes on PCB)
│
├── 01_Board2_Final_Mezzanine/                     # BOARD 2: Isolated Sensor, Power eFuse & Driver Mezzanine
│   ├── Board2_Sensor_Mezzanine_122x126mm_KiCad.zip     # Self-contained 12-file KiCad 7/8 production archive
│   ├── Board2_Sensor_Mezzanine_Final_Preview.png       # 240-DPI composite layout & isolation moat checkplot
│   ├── board2_final_verified_state.json                # Complete serialized geometry, netlist, zones, tracks & BOM
│   └── unpacked/                                       # Direct-open KiCad 7/8 project directory (12 files)
│       ├── Board2_Sensor_Mezzanine.kicad_pro
│       ├── Board2_Sensor_Mezzanine.kicad_dru
│       ├── Board2_Sensor_Mezzanine.kicad_pcb           # 122x126mm 4L PCB (222 footprints)
│       ├── Board2_Sensor_Mezzanine.kicad_sch           # Page 1: Root sheet (pass-through J001/J002 + 7 sheet blocks)
│       ├── BLK0B_Sensor_Iso_DCDC.kicad_sch             # Page 2: Isolated Sensor Bus DC-DC Supply
│       ├── BLK4_Isolated_I2C_Mux.kicad_sch             # Page 3: Isolated 4-Channel I2C Sensor Multiplexer
│       ├── BLK5_1Wire_Master.kicad_sch                 # Page 4: I2C-to-1-Wire Bridge & ESD-Protected Field Port
│       ├── BLK6_Isolated_SPI.kicad_sch                 # Page 5: High-Speed Galvanically Isolated SPI Interface
│       ├── BLK7_eFuse_Power_Manager.kicad_sch          # Page 6: Multi-Channel Protected eFuse Sensor/Load Power Manager
│       ├── BLK9_TTL_IO.kicad_sch                       # Page 7: Protected Buffered 5V/3.3V TTL Digital I/O
│       ├── BLK11_Power_Control_Driver.kicad_sch        # Page 8: High-Current Industrial Solenoid/Relay Power Driver
│       └── Board2_Sensor_Mezzanine_BOM.csv             # Consolidated Board 2 production BOM
│
├── 02_Board1_All_6_SubBlocks/                     # Standalone modular KiCad projects & checkplots for Board 1 tiles
│   ├── BLK0A_Main_Buck_Compact_PCB.zip (+ BLK0A_Checkplot.png)
│   ├── BLK1_Isolated_CAN_FD_Compact_PCB.zip (+ BLK1_Checkplot.png)
│   ├── BLK2_Isolated_RS485_Compact_PCB.zip (+ BLK2_Checkplot.png)
│   ├── BLK3_Isolated_RS232_Compact_PCB.zip (+ BLK3_Checkplot.png)
│   ├── BLK8_PLC_IO_RevB_Compact_48x57mm_PCB.zip        # Active Rev B tile used on Board 1 (clears NW/SW M3 standoffs)
│   ├── BLK8_PLC_IO_Compact_PCB.zip (+ BLK8_Checkplot.png) # Earlier Rev A 48x64mm standalone reference
│   ├── BLK10_Isolated_Fan_Controller_Compact_PCB.zip (+ BLK10_Checkplot.png + blk10_part1_state.json)
│   └── board1_all_6_blocks_raw_bundle.json             # Raw pre-tiling sub-block data dictionary
│
└── 03_Board2_All_7_SubBlocks/                     # Standalone modular KiCad projects & checkplots for Board 2 tiles
    ├── BLK0B_Sensor_Iso_DCDC_Compact_PCB.zip (+ BLK0B_Checkplot.png)
    ├── BLK4_Isolated_I2C_Mux_Compact_PCB.zip (+ BLK4_Checkplot.png + blk4_verified_state.json)
    ├── BLK5_1Wire_Master_Compact_PCB.zip (+ BLK5_Checkplot.png)
    ├── BLK6_Isolated_SPI_Compact_PCB.zip (+ BLK6_Checkplot.png)
    ├── BLK7_eFuse_Power_Manager_Compact_PCB.zip (+ BLK7_Checkplot.png)
    ├── BLK9_TTL_IO_Compact_PCB.zip (+ BLK9_Checkplot.png)
    └── BLK11_Power_Control_Driver_Compact_PCB.zip (+ BLK11_Checkplot.png)
```

---

## 4. Hardware Architecture & Inter-Board Stacking Specification

### 4.1 4-Layer PCB Stackup (Both Boards)
* **`F.Cu` (Layer 1 — Top Signal & Power):** SMD components, high-current buck/PLC copper pours/tracks, short local routing, and differential bus pairs (`CAN_H/L`, `RS485_A/B`).
* **`In1.Cu` (Layer 2 — Reference Ground Planes):** Central `GND_SOC` host ground polygon in the non-isolated spine, strictly separated across galvanic moats from isolated field ground polygons (`GND_PLC`, `GND_CAN`, `GND_485`, `GND_FAN1..4`, `GND_232` on Board 1; isolated sensor/SPI/I2C grounds on Board 2).
* **`In2.Cu` (Layer 3 — Power Distribution & Secondary Ground):** Central `VCC_3V3` polygon (`26.4..77.4 mm` spine) plus secondary isolated ground/power copper zones (`GND_PLC`, `GND_CAN`, `GND_485`, `GND_232`, `VCC_FAN_SW`, `VCC_485_SW`, `3V3_232`).
* **`B.Cu` (Layer 4 — Bottom Signal):** Orthogonal inter-block spine routing (`*_EN`, `EXPI_*` signals, `I2C_SDA/SCL`) with zero components placed on the bottom side to simplify single-sided reflow + wave/selective soldering of through-hole connectors.

### 4.2 Inter-Board Mechanical & Electrical Stacking (`J001` & `J002`)
Both `122.0 x 126.0 mm` boards share identical XY coordinates for their stacking connectors and M3 mounting holes so they stack 1:1 vertically using Samtec `SSQ` pass-through headers:

1. **`J001` — 40-Pin EXPI Host/Mezzanine Pass-Through Header (`(51.5, 5.0) mm`, `90°`):**
   * **`VCC_3V3`:** Pins `1`, `17`
   * **`VEXP_5V_SENSE`:** Pins `2`, `4` (gated to `5V_MAIN` via `U001` `TPS22918DBVR` backfeed-protected switch or `J003` bench bypass jumper)
   * **`GND_SOC`:** Pins `6`, `9`, `14`, `20`, `25`, `30`, `34`, `39`
   * **Shared I2C Bus:** Pin `3` (`I2C_SDA`), Pin `5` (`I2C_SCL`), Pin `15` (`EXP_nINT` shared active-low interrupt)
   * **Board 1 Dedicated Signals:**
     * `EXPI_RS485_TX` (Pin `8`), `EXPI_RS485_RX` (Pin `10`), `EXPI_RS485_DE` (Pin `11`)
     * `EXPI_CAN_RX` (Pin `13`), `EXPI_CAN_TX` (Pin `22`)
     * `EXPI_RS232_TX` (Pin `27`), `EXPI_RS232_RX` (Pin `28`)
     * `EXPI_PLC_IN_0..3` (Pins `16`, `18`, `36`, `37`)
     * `EXPI_PLC_OUT_0..3` (Pins `12`, `33`, `35`, `38`)
   * **Board 2 Pass-Through Signals (Stubbed on Board 1 `J001`, Consumed on Board 2 `J001`):**
     * `TTL_OUT_0` (Pin `7`), `TTL_IN_0` (Pin `29`), `TTL_IN_1` (Pin `31`), `TTL_OUT_1` (Pin `32`)
     * `EXPI_SPI3_MOSI` (Pin `19`), `EXPI_SPI3_MISO` (Pin `21`), `EXPI_SPI3_SCK` (Pin `23`), `EXPI_SPI3_CS0` (Pin `24`), `EXPI_SPI3_CS1` (Pin `26`)
     * `HOST_SPARE_IO` (Pin `40`)

2. **`J002` — 12-Pin (`2x06`) Host B2B Power & Subsystem Enable Header (`(89.0, 5.0) mm`, `90°`):**
   * Pins `1`, `2`: `5V_MAIN` (`3 A` regulated rail from Board 1 `BLK0A` `LMR33630ADDAR` buck converter)
   * Pins `3`, `4`: `GND_SOC`
   * Pin `5`: `PG_5V_MAIN` (Open-drain Power-Good from `U10`)
   * Pin `6`: `IGN_SENSE` (`9–36 V` input presence divider clamped to `3.3 V` via `D12` `BZT52C3V3`)
   * Pin `7`: `CAN_EN` | Pin `8`: `RS485_EN` | Pin `9`: `RS232_EN` | Pin `10`: `PLC_EN` | Pin `11`: `FAN_EN` | Pin `12`: `AUX_PWR_EN`

---

## 5. Board 1 Hierarchical UUID & Tile Coordinate Reference

For any AI or script modifying `Board1_Industrial_Carrier`, preserve these exact UUIDs and tile bounding boxes so schematic-to-PCB cross-probing remains intact:

* **Root Project Sheet UUID:** `a1b10000-5000-4b10-9b10-b10000000001` (`Board1_Industrial_Carrier.kicad_sch`)
  * Root-level components (`12` footprints): `J001`, `J002`, `J003`, `U001`, `C000`, `C001`, `C002`, `R001`, `H001`, `H002`, `H003`, `H004`.

| Page | Sub-Block ID | Schematic File | Sheet Instance UUID | PCB Tile Origin `(X, Y)` | Size `(W x H)` | Rot | Footprints | Galvanic Barrier / Moat |
| :---: | :--- | :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| **2** | `BLK0A` | `BLK0A_Main_Buck.kicad_sch` | `b100000a-0000-4000-8000-00000000000a` | `(78.0, 10.2)` | `44.0 x 14.5 mm` | `0°` | `20` | Non-isolated (`GND_SOC`); `8.5 mm` gap to Fan 1 |
| **3** | `BLK1` | `BLK1_Isolated_CAN_FD.kicad_sch` | `b1000001-0000-4000-8000-000000000001` | `(0.0, 70.0)` | `44.0 x 23.0 mm` | `180°` | `20` | `8.0 mm` moat (`X = 26.0..34.0`), $5\text{ kV}_{\text{rms}}$ (`GND_CAN`) |
| **4** | `BLK2` | `BLK2_Isolated_RS485.kicad_sch` | `b1000002-0000-4000-8000-000000000002` | `(0.0, 95.1)` | `48.0 x 23.0 mm` | `180°` | `28` | `7.5 mm` moat (`X = 26.25..33.75`), $2.5\text{ kV}_{\text{rms}}$ (`GND_485`) |
| **5** | `BLK3` | `BLK3_Isolated_RS232.kicad_sch` | `b1000003-0000-4000-8000-000000000003` | `(78.0, 85.2)` | `44.0 x 23.0 mm` | `0°` | `20` | `8.0 mm` moat (`X = 88.0..96.0`), $5\text{ kV}_{\text{rms}}$ (`GND_232`) |
| **6** | `BLK8` | `BLK8_PLC_IO.kicad_sch` | `b1000008-0000-4000-8000-000000000008` | `(0.0, 10.2)` | `48.0 x 57.0 mm` | `180°` | `43` | `5.0 mm` bent moatJog (`X = 27.5..42.5`), $2.5\text{ kV}_{\text{rms}}$ (`GND_PLC`) |
| **7** | `BLK10` | `BLK10_Isolated_Fan_Controller.kicad_sch` | `b1000010-0000-4000-8000-000000000010` | `(68.0, 31.2)` | `54.0 x 52.0 mm` | `0°` | `71` | `8.0 mm` moat (`X = 88.0..96.0`), $5\text{ kV}_{\text{rms}}$ (`GND_FAN1..4`) |

---

## 6. Critical Rules & Guardrails for Future AI / Human Edits

If you hand `FRDM_IMX9x_Master_Backup_Bundle-v5.zip` to a local coding agent (Claude Code, Cursor, Gemini CLI, etc.), include this file in its context window and instruct it to follow these five invariants:

1. **Use `board1_final_verified_state.json` and `board2_final_verified_state.json` as Ground Truth:**
   * Both JSON files contain the exact parsed pad coordinates, footprint UUID paths (`all_fps`), copper track segments (`all_segs`), vias (`all_vias`), zone polygons (`gnd_soc_poly`, `vcc_3v3_poly`, `iso_zones`), isolation moat rectangles (`isolation_moats`), and merged BOM rows (`merged_bom_rows`). Inspecting the JSON is 10x faster and less error-prone than regex-scraping `.kicad_pcb`.
2. **Never Use Regex on Nested KiCad S-Expressions:**
   * Always parse `.kicad_sch` and `.kicad_pcb` with a character-level parenthesis-depth scanner (respecting `"..."` quoted strings and `\"` escapes) so closing parentheses are never dropped.
3. **Maintain `/<sheet_uuid>/<symbol_uuid>` Bijection:**
   * In KiCad 7/8, every footprint in `.kicad_pcb` has `(path "/<sheet_uuid>/<symbol_uuid>")` (or `"/<symbol_uuid>"` for root-sheet parts). Every `.kicad_sch` symbol must have a matching `(instances (project "<ProjectName>" (path "/<root_uuid>/<sheet_uuid>" (reference "...") (unit 1))))` entry. Breaking this breaks **"Update PCB from Schematic (F8)"**.
4. **Run Zone Fills (`B`) & Native DRC/ERC in KiCad 8 Before Gerbers:**
   * The `.kicad_pcb` files store the exact zone outline `(polygon ...)` definitions for all 14+ copper zones. When opened in KiCad PCB Editor (or via `kicad-cli`), press **`B`** to fill all zones, then run **Inspect -> Design Rules Checker** (which automatically loads the custom `.kicad_dru` creepage rules).
5. **Preserve `BLK8` Rev B (`48.0 x 57.0 mm`) on Board 1:**
   * `02_Board1_All_6_SubBlocks/` contains both `BLK8_PLC_IO_Compact_PCB.zip` (Rev A, `48 x 64 mm`) for historical reference and `BLK8_PLC_IO_RevB_Compact_48x57mm_PCB.zip` (Rev B, `48 x 57 mm`). Board 1 uses **Rev B** exclusively so the tile clears the NW M3 standoff keepout (`Y = 0..9.6 mm`) and maintains a `4.0 mm` field-to-field gap above `BLK1` (`CAN-FD`).

---

## 7. Next Immediate Engineering Milestones (Local Workflow)

Once unpacked into your local repository, the natural next steps are:
1. **KiCad GUI / CLI Sign-Off:** Open `00_Board1_Final_Carrier/unpacked/Board1_Industrial_Carrier.kicad_pro` and `01_Board2_Final_Mezzanine/unpacked/Board2_Sensor_Mezzanine.kicad_pro` in KiCad 8, press **`B`** to fill copper zones, run native ERC + DRC, and assign 3D `.step` models if mechanical enclosure checks are needed.
2. **Fabrication Output Generation:** Export Gerbers, Excellon drill files, IPC-2581 / ODB++, and centroid Pick-and-Place (`.pos`) files via `kicad-cli pcb export gerbers` and `kicad-cli pcb export pos`.
3. **Firmware & Linux Bring-Up:** Write the NXP `FRDM-IMX93` / `FRDM-IMX95` Linux Device Tree Overlay (`.dtso`) binding the I2C muxes (`PCA9546A` @ `0x71`, `EMC2101` x4 @ `0x4C`, 1-Wire master, eFuse telemetry), `SocketCAN` (`flexcan`), `RS-485` (`linux,rs485-enabled-at-boot-time`), and GPIO line names for `PLC_IN_0..3`, `PLC_OUT_0..3`, and `*_EN` rails.