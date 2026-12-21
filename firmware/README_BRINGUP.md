# Firmware & Hardware Bring-Up Package (`firmware/`)

## 1. Compile the Device Tree Overlay (`.dtso` -> `.dtbo`)
On Debian (`codardebian`) or your Yocto SDK host:
```bash
sudo apt-get install -y device-tree-compiler
dtc -@ -I dts -O dtb -o frdm_imx9x_dual_expansion.dtbo frdm_imx9x_dual_expansion.dtso
```

Before loading the `.dtbo` in U-Boot (`fdt apply`) on FRDM-IMX93, FRDM-IMX95, or FRDM-IMX95-PRO, verify the base DTB's exported expansion-header phandles on the target board:
```bash
ls /proc/device-tree/__symbols__ | grep -E 'vexp|lpi2c|lpspi|flexcan|lpuart'
```

## 2. Run Safe Bench Bring-Up (`bringup_test.py`)
`bringup_test.py` requires only Python 3 standard library on Linux (`/dev/i2c-<N>` `ioctl` fallback if `smbus2` is not installed) and includes a `--dry-run` simulator for desktop verification:
```bash
# Test offline on Debian PC
python3 bringup_test.py --dry-run init
python3 bringup_test.py --dry-run status

# Live bench bring-up on NXP FRDM target (adjust --bus to match LPI2C adapter)
python3 bringup_test.py --bus 6 init
python3 bringup_test.py --bus 6 status
python3 bringup_test.py --bus 6 efuse --rail 5v_sens --state on
python3 bringup_test.py --bus 6 fans --duty 45
```
