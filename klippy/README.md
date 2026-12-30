# Project klippy host

This directory is the host half of the **Submarine ROV Klipper fork**.

| Item | Path |
|------|------|
| Entry point | [`klippy.py`](klippy.py) |
| Fork root | [`../`](../) |
| Fork record | [`../VENDOR.md`](../VENDOR.md) |
| Repo index | [`../../../KLIPPER.md`](../../../KLIPPER.md) |

`:app-submarine` starts `firmware/submarine-mcu/klippy/klippy.py` by default. Keep this path unchanged.

Runtime pin and motor config is applied through `motor/apply_config` (alias `config/apply`) before MCU identify. See [`../../../klippy-extra/README.md`](../../../klippy-extra/README.md).

Local bytecode (`__pycache__/`), the chelper `.so`, and `../venv/` are build/runtime artifacts. They are ignored; the Python sources in this directory stay in the tree.
