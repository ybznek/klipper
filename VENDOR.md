# Project Klipper fork record

This tree is the **Submarine ROV Klipper fork**. It is published at [`https://github.com/ybznek/klipper`](https://github.com/ybznek/klipper) and checked out in the Submarine repo as the git submodule `firmware/submarine-mcu/`. It is derived from [Klipper](https://github.com/klipper3d/klipper), licensed under **GNU GPLv3** (see `COPYING`).

Keep the submodule path `firmware/submarine-mcu/klippy`. Official upstream remote: `https://github.com/Klipper3d/klipper`.

Repo index: [`../../KLIPPER.md`](../../KLIPPER.md).

## Pinned upstream commit

| Field | Value |
|-------|-------|
| Repository | https://github.com/klipper3d/klipper |
| Commit | `57330fa0a5b9e7d8ea73984a616f0a9f91470476` |
| Date | 2026-12-27 |
| Subject | ads1x1x: simplify code and fix decoding of negative samples (#7459) |

Refreshed on 2026-12-27 for ROV MCU firmware foundation. Host klippy in this tree is the default `:app-submarine` host and must stay on the same protocol version as the MCU snapshot.

## Project hardware

| Field | Value |
|-------|-------|
| Board | BIGTREETECH SKR Mini E3 V2.0 |
| MCU | STM32F103 (`stm32f103xe`) |
| Defconfig | `config/boards/skr-mini-e3-v2.defconfig` |
| Host link | Mini-USB; PA11/PA12 reserved for USB |
| MCU serial | `/dev/serial/by-id/usb-Klipper_stm32f103xe_33FFD2055356343511642043-if00` |
| Pin map | `config/klipper/pin-map.json` |
| Runtime apply API | `motor/apply_config` (alias `config/apply`) before MCU identify |
| Wiring diagram | `docs/skr-mini-e3-v2-wiring.png` |

Selected connectors:

| Function | Board connector | Signal / driver pins |
|----------|-----------------|----------------------|
| Left ESC | X-STOP | PC0 signal + GND |
| Right ESC | Y-STOP | PC1 signal + GND |
| Front air-tank stepper | XM | STEP PB13, DIR PB12, ENABLE PB14 |
| Rear air-tank stepper | YM | STEP PB10, DIR PB2, ENABLE PB11 |

## Project host startup

| Field | Value |
|-------|-------|
| Default klippy | `firmware/submarine-mcu/klippy/klippy.py` |
| Local virtualenv | `firmware/submarine-mcu/venv` (created on the host; not committed) |
| Requirements | `scripts/klippy-requirements.txt` |
| Onboard starter | `:app-submarine` (`KlipperServiceManager`) |
| Optional motor launcher | `scripts/run-klippy-motor.py` |

External Klipper checkouts are fallbacks only.

## Files kept

| Path | Purpose |
|------|---------|
| `src/` | MCU firmware sources, `Kconfig`, all board trees (stock Klipper) |
| `lib/` | Build helpers (`kconfiglib`, CMSIS, etc.) |
| `Makefile` | Top-level MCU build |
| `scripts/buildcommands.py` | Compile-time command generation |
| `scripts/check-gcc.sh` | Post-link validation |
| `scripts/make_version.py` | Version string helper |
| `scripts/klippy-requirements.txt` | Python dependencies for the project klippy host |
| `klippy/` | Full host-side Klipper (`klippy.py`, extras, kinematics, chelper) at the pinned commit |
| `COPYING` | GPLv3 license text |

## Files intentionally omitted

| Path | Reason |
|------|--------|
| Upstream `config/` examples | ROV pin map lives in `config/klipper/pin-map.json` |
| `docs/`, `test/`, `.github/` | Upstream docs/CI; not needed for MCU build or default host start |
| Most of `scripts/` | Host/install/flash helpers; only build scripts and `klippy-requirements.txt` kept |
| Moonraker | Separate host process; not part of this Klipper fork |

Unused board trees under `src/` are retained for stock toolchain proof. Remove after a target board build is verified (steal-order step 5).

## Attribution

Klipper is Copyright (C) Kevin O'Connor and contributors. Modifications for the Submarine ROV project are also under GPLv3. Preserve this file and `COPYING` in all distributions.
