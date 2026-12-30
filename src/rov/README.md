# ROV command layer (planned)

Phase 2 adds only harmless stubs. Stock Klipper MCU commands remain the default path so **klippy** can still connect when this firmware is flashed with a matching host build.

## Hardware mapping (from `config/klipper/printer.cfg`)

| ROV function | Host API (`KlipperClient`) | MCU mechanism (today / planned) |
|--------------|----------------------------|----------------------------------|
| Ballast NEMA17 | `G1 X<0..100> F…` | Klipper stepper on X axis (`config_stepper`) |
| LED floodlight | `SET_PIN PIN=led VALUE=<0..1>` | Hardware PWM on PB8 |
| Claw servo | `SET_SERVO SERVO=claw ANGLE=0\|90` | Servo on PB9 |
| Horizontal thrusters | Arduino ESC USB (`arduino/submarine-control/`) | **Not on this MCU** — stays on Nano |
| Vertical thrusters | `SET_PIN PIN=motor_front_vert` / `motor_rear_vert` | Hardware PWM on PA10 / PA11 |

Future ROV-native commands may add direct ballast/LED/claw helpers here. Do not replace the Klipper binary protocol until the Kotlin host gains a direct MCU client and the migration is documented.

## Phase 2 stubs

| Command | Response | Notes |
|---------|----------|-------|
| `get_uptime` | (stock Klipper in `basecmd.c`) | Unchanged |
| `rov_identify` | `rov_identify_response name=submarine-mcu` | New; safe to ignore by stock klippy |

## Pin / comms note

Sample `printer.cfg` uses **PA11** for `motor_rear_vert` PWM. The default board defconfig uses **USB on PA11/PA12** (standard Klipper). For a single MCU that drives PA11 as PWM, prefer USART3 serial on PB10/PB11 (enable `LOW_LEVEL_OPTIONS` in menuconfig) or reassign the rear motor pin before production flash.
