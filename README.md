# submarine-mcu — project Klipper fork

This directory is the **Submarine ROV Klipper fork**: MCU firmware plus the matching host `klippy/`. It is derived from [Klipper](https://github.com/klipper3d/klipper). The long-term goal is to replace Klipper's printer command layer with ROV-specific commands while keeping the proven MCU scheduler, GPIO, PWM, and serial/USB transport.

**Open the host here:** [`klippy/klippy.py`](klippy/klippy.py)  
**Fork record:** [`VENDOR.md`](VENDOR.md)  
**Repo index:** [`../../KLIPPER.md`](../../KLIPPER.md)

This fork is published at [`https://github.com/ybznek/klipper`](https://github.com/ybznek/klipper) and checked out in the Submarine repo as the git submodule `firmware/submarine-mcu/`. Keep the host path `firmware/submarine-mcu/klippy`.

**Phase 1:** pin upstream Klipper, keep the MCU build tree, prove Kconfig.  
**Phase 2:** reproducible board defconfig, cross-build proof, ROV command stubs.

## Selected board (SKR Mini E3 V2.0)

| Setting | Value |
|---------|-------|
| Board | **BIGTREETECH SKR Mini E3 V2.0** |
| MCU | **STM32F103** (`stm32f103xe`) |
| Bootloader | **28 KiB** (`CONFIG_STM32_FLASH_START_7000`) |
| Host link | **Mini-USB**, PA11/PA12 reserved |
| MCU serial | `/dev/serial/by-id/usb-Klipper_stm32f103xe_33FFD2055356343511642043-if00` |
| Saved Kconfig | [`config/boards/skr-mini-e3-v2.defconfig`](config/boards/skr-mini-e3-v2.defconfig) |
| Runtime pin map | [`../../config/klipper/pin-map.json`](../../config/klipper/pin-map.json) |
| Runtime apply API | `motor/apply_config` / `config/apply` before MCU identify |

Selected wiring:

| Function | Connector | Pins |
|----------|-----------|------|
| Left ESC | X-STOP | PC0 |
| Right ESC | Y-STOP | PC1 |
| Front air-tank stepper | XM | STEP PB13, DIR PB12, ENABLE PB14 |
| Rear air-tank stepper | YM | STEP PB10, DIR PB2, ENABLE PB11 |

Do not assign PWM or other functions to PA11/PA12 on this board. Diagram: [`../../docs/skr-mini-e3-v2-wiring.png`](../../docs/skr-mini-e3-v2-wiring.png).

## Host startup

`:app-submarine` starts this fork by default:

```text
firmware/submarine-mcu/klippy/klippy.py
```

Create the local virtualenv once (not committed):

```bash
python3 -m venv firmware/submarine-mcu/venv
firmware/submarine-mcu/venv/bin/pip install -r firmware/submarine-mcu/scripts/klippy-requirements.txt
```

Then run `./gradlew :app-submarine:run`. Override with `--klippy` / `KLIPPY_SCRIPT` or `--klipper-home` / `KLIPPER_HOME`. External checkouts (`~/klipper`, `/home/pi/klipper`, `/opt/klipper`) are fallbacks only. Moonraker stays a separate install.

## Prerequisites

Build on **Linux or WSL** (not native Windows PowerShell):

| Package (Debian/Ubuntu) | Purpose |
|-------------------------|---------|
| `make` | Klipper build |
| `python3` | Kconfig + `scripts/buildcommands.py` |
| `gcc-arm-none-eabi` | ARM cross compiler |
| `binutils-arm-none-eabi` | `objcopy`, `readelf` (flash + `check-gcc.sh`) |
| `libnewlib-arm-none-eabi` | Newlib for `-lc_nano` |

WSL install example:

```bash
sudo apt-get install -y make python3 gcc-arm-none-eabi binutils-arm-none-eabi libnewlib-arm-none-eabi
```

If `scripts/check-gcc.sh` fails with “No such file or directory” on WSL, convert CRLF → LF:  
`sed -i 's/\r$//' scripts/check-gcc.sh`

## Build (SKR Mini E3 V2.0)

From repo root or this directory:

```bash
cd firmware/submarine-mcu

cp config/boards/skr-mini-e3-v2.defconfig .config
make olddefconfig
make clean
make -j"$(nproc)"
```

Success produces:

- `out/klipper.elf` — linked firmware (with debug symbols)
- `out/klipper.bin` — raw image for SD-card / DFU flash

Interactive reconfiguration (optional):

```bash
make menuconfig   # Micro-controller Architecture → STM32 → STM32F103
make olddefconfig
make
```

## Earlier F405 proof defconfig

Phase 2 also kept [`config/boards/submarine-rover.defconfig`](config/boards/submarine-rover.defconfig) for an STM32F405 toolchain proof. That board is not the selected SKR Mini build. USB on STM32F405 also uses PA11/PA12.

## Flash

Procedure depends on the control board:

1. **SKR Mini E3 V2.0:** use the board SD-card / DFU procedure from BIGTREETECH; the built image is `out/klipper.bin`.
2. **DFU / `stm32flash`:** use board vendor docs; Klipper upstream `scripts/flash_usb.py` is not in this fork yet (Phase 3).
3. On the Pi, find the device: `ls /dev/serial/by-id/usb-Klipper_stm32f103xe_33FFD2055356343511642043-if00`.

Do not flash from this documentation task.

## What is kept vs trimmed

**Kept:** `src/`, `lib/`, `Makefile`, build scripts, full host `klippy/` (default `:app-submarine` klippy), `scripts/klippy-requirements.txt`, `COPYING`.

**All `src/<arch>/` trees remain** until the selected board is exercised on real hardware. Conservative trim plan (Phase 3+ after hardware proof):

| Remove when STM32-only | Keep |
|------------------------|------|
| `src/avr/`, `src/rp2040/`, `src/pru/`, `src/ar100/`, `src/linux/`, `src/simulator/` | `src/stm32/`, `src/generic/`, shared `src/*.c` |
| Matching unused `lib/` arch trees | STM32 libs, `lib/cmsis-core/`, `lib/kconfiglib/` |

Do not delete arch trees until the chosen board is flashed and klippy connects on the ROV.

## ROV command layer

Phase 2 adds [`src/rov/`](src/rov/) with `rov_identify` (harmless stub). Stock Klipper commands (`identify`, `config_stepper`, `set_digital_out`, …) are unchanged so klippy can still connect.

## Relation to the Kotlin stack

| Component | Location | Role |
|-----------|----------|------|
| Host Klipper (`klippy/`) + Moonraker | This tree + RPi (`:app-submarine`) | Default klippy is `firmware/submarine-mcu/klippy/klippy.py`; Moonraker stays a separate install |
| ROV pin map | `config/klipper/pin-map.json` | MCU serial and GPIO assignments |
| This firmware | `firmware/submarine-mcu/` | Binary on the SKR Mini MCU |
| Optional Arduino ESC path | `arduino/submarine-control/` | USB serial ESC bridge (horizontal thrusters) |

## Next steps (Phase 3+)

1. Flash on ROV control hardware; confirm klippy `identify` and the SKR Mini pin map.
2. Trim unused arch trees per table above.
3. Expand ROV commands (ballast/LED/claw helpers) per `src/rov/README.md`.
4. Add flash scripts for the chosen board.
5. Optional direct MCU protocol from JVM/Android (Moonraker path remains default).

## License

GNU General Public License v3. See `COPYING`. This project fork remains GPLv3-compatible with upstream Klipper.
