# Realtime named-motor control for klippy.
#
# Copyright (C) 2026  Zbynek Moravec
#
# This file may be distributed under the terms of the GNU GPLv3 license.
"""Named motor control that stays outside G-code lookahead.

Motors are created from an API payload before the MCU is identified. Pin
objects are built in memory; this module does not write a temporary config
file. Speed commands call the MCU PWM queue directly and keep only the latest
requested value.
"""
import logging
import re

MOTOR_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
TMC_DRIVERS = ("tmc2209", "tmc2208", "tmc2130", "tmc5160", "tmc2240", "tmc2660")
MAX_MOTORS = 64
PWM_MIN_SPACING = 0.100
PIN_KEYS = ("pin", "step_pin", "dir_pin", "enable_pin", "endstop_pin")
DEFAULT_RESERVED_PINS = ("PA11", "PA12")


def config_value(value):
    """Render a JSON value as a Klipper config scalar."""
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, int):
        return str(value)
    if value is None:
        raise ValueError("config value is missing")
    text = str(value).strip()
    if not text:
        raise ValueError("config value is empty")
    return text


def speed_to_pwm(speed, bidirectional, scale):
    if bidirectional:
        unit = (max(-1.0, min(1.0, float(speed))) + 1.0) * 0.5
    else:
        unit = max(0.0, min(1.0, float(speed)))
    return max(0.0, min(1.0, unit * float(scale)))


def pwm_to_speed(pwm, bidirectional, scale):
    scale = float(scale) if float(scale) else 1.0
    unit = max(0.0, min(1.0, float(pwm) / scale))
    if bidirectional:
        return unit * 2.0 - 1.0
    return unit


def require_motor_name(name):
    if not isinstance(name, str) or not MOTOR_NAME_RE.match(name):
        raise ValueError("invalid motor name %r" % (name,))
    return name


def normalize_pin(pin):
    text = str(pin).strip()
    while text and text[0] in "!^~":
        text = text[1:]
    if not text:
        raise ValueError("pin is empty")
    return text.upper()


def _pin_binding_to_dict(name, binding):
    if isinstance(binding, str):
        return {"pin": binding}
    if type(binding) == dict:
        return dict(binding)
    raise ValueError("pin definition for '%s' must be a string or object" % (name,))


def merge_pin_definitions(motors, pins):
    """Fill missing motor pin fields from an explicit pins map or list."""
    if pins is None:
        return [dict(item) for item in motors]
    by_name = {}
    if type(pins) == dict:
        for name, binding in pins.items():
            by_name[require_motor_name(str(name))] = _pin_binding_to_dict(name, binding)
    elif type(pins) == list:
        for entry in pins:
            if type(entry) != dict:
                raise ValueError("each pins entry must be an object")
            name = require_motor_name(entry.get("name"))
            by_name[name] = _pin_binding_to_dict(name, entry)
    else:
        raise ValueError("pins must be an object or list")
    merged = []
    motor_names = set()
    for item in motors:
        item = dict(item)
        name = item.get("name")
        motor_names.add(name)
        binding = by_name.get(name)
        if binding:
            for key in PIN_KEYS:
                if key in binding and binding[key] is not None and not item.get(key):
                    item[key] = binding[key]
        merged.append(item)
    unknown = sorted(name for name in by_name if name not in motor_names)
    if unknown:
        raise ValueError(
            "pins entries have no matching motor: %s" % (", ".join(unknown),))
    return merged


def require_motor_pins(specs):
    """Every motor must have pin fields after the pins map is merged."""
    for spec in specs:
        name = spec.get("name")
        kind = str(spec.get("type", "")).strip()
        if kind in ("pwm", "servo"):
            if not spec.get("pin"):
                raise ValueError("motor '%s' has no pin definition" % (name,))
        elif kind == "stepper":
            if not spec.get("step_pin") or not spec.get("dir_pin"):
                raise ValueError(
                    "motor '%s' is missing step_pin or dir_pin" % (name,))


def assigned_pins(spec):
    pins = []
    for key in PIN_KEYS:
        value = spec.get(key)
        if value is None:
            continue
        text = str(value).strip()
        if text:
            pins.append(text)
    return pins


def reserved_pin_set(reserved_pins):
    if reserved_pins is None:
        values = DEFAULT_RESERVED_PINS
    elif type(reserved_pins) not in (list, tuple):
        raise ValueError("reserved_pins must be a list")
    else:
        values = reserved_pins
    return set(normalize_pin(pin) for pin in values)


def reject_reserved_pins(specs, reserved_pins):
    reserved = reserved_pin_set(reserved_pins)
    for spec in specs:
        name = spec.get("name")
        for pin in assigned_pins(spec):
            normalized = normalize_pin(pin)
            if normalized in reserved:
                raise ValueError(
                    "motor '%s' assigns reserved pin %s" % (name, normalized))


def applied_pin_map(motors):
    result = {}
    for name, motor in motors.items():
        pins = {}
        if getattr(motor, "pin", None):
            pins["pin"] = motor.pin
        spec = getattr(motor, "pin_spec", None)
        if spec:
            pins.update(spec)
        if pins:
            result[name] = pins
    return result


def _as_float(spec, key, default=None, required=False):
    if key not in spec or spec[key] is None:
        if required:
            raise ValueError("missing %s" % (key,))
        return default
    return float(spec[key])


def _as_bool(spec, key, default=False):
    if key not in spec or spec[key] is None:
        return default
    value = spec[key]
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str) and value.lower() in ("true", "false", "1", "0"):
        return value.lower() in ("true", "1")
    raise ValueError("invalid boolean %s" % (key,))


def _as_str(spec, key, default=None, required=False):
    if key not in spec or spec[key] is None:
        if required:
            raise ValueError("missing %s" % (key,))
        return default
    text = str(spec[key]).strip()
    if not text:
        if required:
            raise ValueError("missing %s" % (key,))
        return default
    return text


class MotorControl:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.reactor = self.printer.get_reactor()
        self.defer_config = config.getboolean("defer_config", True)
        self.apply_timeout = config.getfloat("apply_timeout", 0.0, minval=0.0)
        self.watchdog = config.getfloat("watchdog", 0.5, minval=0.0)
        self.configured = not self.defer_config
        self.ready = False
        self.motors = {}
        self._config_completion = None
        self._watchdog_timer = None
        webhooks = self.printer.lookup_object("webhooks")
        webhooks.register_endpoint("motor/status", self._handle_status)
        webhooks.register_endpoint("motor/apply_config", self._handle_apply)
        webhooks.register_endpoint("config/apply", self._handle_apply)
        webhooks.register_endpoint("motor/set_speed", self._handle_set_speed)
        webhooks.register_endpoint("motor/move_to", self._handle_move_to)
        webhooks.register_endpoint("motor/home", self._handle_home)
        webhooks.register_endpoint("motor/stop", self._handle_stop)
        webhooks.register_endpoint("motor/set_servo", self._handle_set_servo)
        self.printer.register_event_handler("klippy:ready", self._handle_ready)
        self.printer.register_event_handler("klippy:shutdown", self._handle_shutdown)
        if not self.defer_config:
            logging.info("motor_control: defer_config is false; API apply is disabled")

    def get_status(self, eventtime):
        return self._status()

    def wait_until_configured(self):
        if self.configured:
            return
        self._config_completion = self.reactor.completion()
        waketime = self.reactor.NEVER
        if self.apply_timeout > 0.0:
            waketime = self.reactor.monotonic() + self.apply_timeout
        logging.info(
            "motor_control: waiting for motor/apply_config or config/apply")
        self._config_completion.wait(waketime)
        if not self.configured:
            raise self.printer.config_error(
                "motor_control timed out waiting for motor/apply_config")

    def _handle_ready(self):
        self.ready = True
        if self.watchdog > 0.0:
            self._watchdog_timer = self.reactor.register_timer(
                self._watchdog_event, self.reactor.NOW)

    def _handle_shutdown(self):
        self.ready = False
        if self._watchdog_timer is not None:
            self.reactor.unregister_timer(self._watchdog_timer)
            self._watchdog_timer = None
        for motor in self.motors.values():
            motor.shutdown()

    def _watchdog_event(self, eventtime):
        if not self.ready:
            return self.reactor.NEVER
        limit = self.watchdog
        for motor in self.motors.values():
            motor.check_watchdog(eventtime, limit)
        return eventtime + min(0.1, max(0.05, limit * 0.25))

    def _status(self):
        state_message, state = self.printer.get_state_message()
        return {
            "configured": self.configured,
            "ready": self.ready,
            "state": state,
            "state_message": state_message,
            "watchdog": self.watchdog,
            "motors": {name: motor.status() for name, motor in self.motors.items()},
            "pins": applied_pin_map(self.motors),
        }

    def _require_ready(self, web_request):
        if self.printer.is_shutdown():
            raise web_request.error("motor_control is shut down")
        if not self.ready:
            raise web_request.error("motor_control is not ready")

    def _motor(self, web_request, kinds):
        name = require_name_or_error(web_request, web_request.get_str("name"))
        motor = self.motors.get(name)
        if motor is None:
            raise web_request.error("unknown motor '%s'" % (name,))
        if motor.kind not in kinds:
            raise web_request.error(
                "motor '%s' is %s, expected %s" % (name, motor.kind, "/".join(kinds)))
        return motor

    def _handle_status(self, web_request):
        web_request.send(self._status())

    def _handle_apply(self, web_request):
        if not self.defer_config:
            raise web_request.error("motor/apply_config requires defer_config")
        if self.configured or self.ready:
            raise web_request.error(
                "pin and motor config can be applied only before MCU identify")
        try:
            self._apply_payload(web_request)
        except web_request.error:
            raise
        except Exception as e:
            logging.exception("motor_control: apply_config failed")
            raise web_request.error(str(e))
        self.configured = True
        if self._config_completion is not None:
            self._config_completion.complete(True)
        web_request.send(self._status())

    def _apply_payload(self, web_request):
        motors = web_request.get("motors")
        if type(motors) != list or not motors:
            raise web_request.error("motors must be a non-empty list")
        if len(motors) > MAX_MOTORS:
            raise web_request.error("at most %d motors" % (MAX_MOTORS,))
        watchdog_ms = web_request.get("watchdog_ms", None)
        if watchdog_ms is not None:
            self.watchdog = max(0.0, float(watchdog_ms) / 1000.0)
        mcu_cfg = web_request.get_dict("mcu", None)
        if mcu_cfg:
            self._override_mcu(mcu_cfg)
        try:
            motors = merge_pin_definitions(motors, web_request.get("pins", None))
            require_motor_pins(motors)
            reject_reserved_pins(motors, web_request.get("reserved_pins", None))
        except ValueError as e:
            raise web_request.error(str(e))
        specs = []
        names = set()
        for item in motors:
            if type(item) != dict:
                raise web_request.error("each motor must be an object")
            name = require_motor_name(item.get("name"))
            if name in names:
                raise web_request.error("duplicate motor '%s'" % (name,))
            names.add(name)
            kind = str(item.get("type", "")).strip()
            if kind not in ("pwm", "stepper", "servo"):
                raise web_request.error("motor '%s' has unknown type" % (name,))
            specs.append((name, kind, item))
        fileconfig, access = self._build_fileconfig(specs)
        for name, kind, item in specs:
            if kind == "pwm":
                motor = PwmMotor(self, name, item)
            elif kind == "servo":
                motor = ServoMotor(self, name, item)
            else:
                motor = StepperMotor(self, name, item, fileconfig, access)
            self.motors[name] = motor
        logging.info("motor_control: applied %d motors", len(self.motors))

    def _override_mcu(self, mcu_cfg):
        mcu = self.printer.lookup_object("mcu")
        helper = mcu._conn_helper
        serial = mcu_cfg.get("serial")
        if serial is not None:
            serial = str(serial).strip()
            if not serial:
                raise ValueError("mcu serial is empty")
            helper._serialport = serial
        if "baud" in mcu_cfg and mcu_cfg["baud"] is not None:
            baud = int(mcu_cfg["baud"])
            if baud < 2400:
                raise ValueError("mcu baud must be at least 2400")
            helper._baud = baud

    def _build_fileconfig(self, specs):
        import configfile
        reader = configfile.ConfigFileReader()
        parser = reader._create_fileconfig()
        for name, kind, item in specs:
            if kind != "stepper":
                continue
            parser.add_section(name)
            for key in (
                "step_pin", "dir_pin", "enable_pin", "microsteps",
                "rotation_distance", "full_steps_per_rotation", "gear_ratio",
                "step_pulse_duration", "endstop_pin", "position_endstop",
                "position_min", "position_max", "homing_speed",
                "homing_retract_dist", "homing_positive_dir",
            ):
                if key in item and item[key] is not None:
                    parser.set(name, key, config_value(item[key]))
            tmc = item.get("tmc")
            if tmc is None:
                continue
            if type(tmc) != dict:
                raise ValueError("motor '%s' tmc must be an object" % (name,))
            driver = str(tmc.get("driver", "")).strip()
            if driver not in TMC_DRIVERS:
                raise ValueError("motor '%s' has unsupported tmc driver" % (name,))
            section = "%s %s" % (driver, name)
            parser.add_section(section)
            for key, value in tmc.items():
                if key == "driver" or value is None:
                    continue
                if type(value) == dict:
                    raise ValueError("tmc option '%s' must be a scalar" % (key,))
                parser.set(section, key, config_value(value))
        return parser, {}

    def _section(self, fileconfig, access, name):
        import configfile
        return configfile.ConfigWrapper(self.printer, fileconfig, access, name)

    def _handle_set_speed(self, web_request):
        self._require_ready(web_request)
        motor = self._motor(web_request, ("pwm",))
        motor.set_speed(web_request.get_float("speed"))
        web_request.send(motor.status())

    def _handle_move_to(self, web_request):
        self._require_ready(web_request)
        motor = self._motor(web_request, ("stepper",))
        speed = web_request.get_float("speed", None)
        accel = web_request.get_float("accel", None)
        motor.move_to(web_request.get_float("position"), speed, accel)
        web_request.send(motor.status())

    def _handle_home(self, web_request):
        self._require_ready(web_request)
        motor = self._motor(web_request, ("stepper",))
        motor.home()
        web_request.send(motor.status())

    def _handle_stop(self, web_request):
        self._require_ready(web_request)
        name = web_request.get_str("name", None)
        if name is None:
            for motor in self.motors.values():
                motor.stop()
        else:
            motor = self.motors.get(require_name_or_error(web_request, name))
            if motor is None:
                raise web_request.error("unknown motor '%s'" % (name,))
            motor.stop()
        web_request.send(self._status())

    def _handle_set_servo(self, web_request):
        self._require_ready(web_request)
        motor = self._motor(web_request, ("servo",))
        motor.set_angle(web_request.get_float("angle"))
        web_request.send(motor.status())


def require_name_or_error(web_request, name):
    try:
        return require_motor_name(name)
    except ValueError as e:
        raise web_request.error(str(e))


class PwmMotor:
    kind = "pwm"

    def __init__(self, host, name, spec):
        self.host = host
        self.name = name
        self.pin = _as_str(spec, "pin", required=True)
        self.pin_spec = {"pin": self.pin}
        self.bidirectional = _as_bool(spec, "bidirectional", True)
        self.scale = _as_float(spec, "scale", 1.0)
        if self.scale <= 0.0:
            raise ValueError("motor '%s' scale must be positive" % (name,))
        self.neutral_speed = _as_float(spec, "neutral", 0.0)
        self.cycle_time = _as_float(spec, "cycle_time", 0.00005)
        self.hardware_pwm = _as_bool(spec, "hardware_pwm", True)
        neutral_pwm = speed_to_pwm(self.neutral_speed, self.bidirectional, self.scale)
        ppins = host.printer.lookup_object("pins")
        self.mcu_pwm = ppins.setup_pin("pwm", self.pin)
        self.mcu_pwm.setup_max_duration(0.0)
        self.mcu_pwm.setup_cycle_time(self.cycle_time, self.hardware_pwm)
        self.mcu_pwm.setup_start_value(neutral_pwm, neutral_pwm)
        self.speed = self.neutral_speed
        self.pending_pwm = None
        self.last_pwm = neutral_pwm
        self.next_print_time = 0.0
        self.flush_scheduled = False
        self.last_command_time = 0.0

    def status(self):
        return {
            "type": self.kind,
            "pin": self.pin,
            "speed": self.speed,
            "pwm": self.last_pwm,
            "bidirectional": self.bidirectional,
        }

    def set_speed(self, speed):
        if self.bidirectional:
            speed = max(-1.0, min(1.0, float(speed)))
        else:
            speed = max(0.0, min(1.0, float(speed)))
        self.speed = speed
        self.pending_pwm = speed_to_pwm(speed, self.bidirectional, self.scale)
        self.last_command_time = self.host.reactor.monotonic()
        self._schedule_flush()

    def stop(self):
        self.set_speed(self.neutral_speed)

    def shutdown(self):
        self.pending_pwm = None
        self.speed = self.neutral_speed

    def check_watchdog(self, eventtime, limit):
        if self.speed == self.neutral_speed:
            return
        if self.last_command_time and eventtime - self.last_command_time > limit:
            logging.info("motor_control: watchdog neutral '%s'", self.name)
            self.set_speed(self.neutral_speed)

    def _schedule_flush(self):
        if self.flush_scheduled:
            return
        self.flush_scheduled = True
        self.host.reactor.register_callback(self._flush)

    def _flush(self, eventtime):
        self.flush_scheduled = False
        if not self.host.ready or self.pending_pwm is None:
            return
        value = self.pending_pwm
        self.pending_pwm = None
        if value == self.last_pwm and self.next_print_time > 0.0:
            return
        mcu = self.mcu_pwm.get_mcu()
        spacing = max(PWM_MIN_SPACING, mcu.min_schedule_time())
        print_time = mcu.estimated_print_time(eventtime + spacing)
        if print_time < self.next_print_time:
            print_time = self.next_print_time
        self.mcu_pwm.set_pwm(print_time, value)
        self.last_pwm = value
        self.next_print_time = print_time + spacing
        if self.pending_pwm is not None:
            self._schedule_flush()


class ServoMotor:
    kind = "servo"
    signal_period = 0.020

    def __init__(self, host, name, spec):
        self.host = host
        self.name = name
        self.pin = _as_str(spec, "pin", required=True)
        self.pin_spec = {"pin": self.pin}
        self.min_width = _as_float(spec, "minimum_pulse_width", 0.001)
        self.max_width = _as_float(spec, "maximum_pulse_width", 0.002)
        self.max_angle = _as_float(spec, "maximum_servo_angle", 180.0)
        self.angle = _as_float(spec, "initial_angle", 0.0)
        if self.max_width <= self.min_width:
            raise ValueError("motor '%s' servo pulse range is invalid" % (name,))
        initial = self._pwm_for_angle(self.angle)
        ppins = host.printer.lookup_object("pins")
        self.mcu_pwm = ppins.setup_pin("pwm", self.pin)
        self.mcu_pwm.setup_max_duration(0.0)
        self.mcu_pwm.setup_cycle_time(self.signal_period)
        self.mcu_pwm.setup_start_value(initial, 0.0)
        self.pending_pwm = None
        self.last_pwm = initial
        self.next_print_time = 0.0
        self.flush_scheduled = False

    def status(self):
        return {"type": self.kind, "pin": self.pin, "angle": self.angle}

    def set_angle(self, angle):
        self.angle = max(0.0, min(self.max_angle, float(angle)))
        self.pending_pwm = self._pwm_for_angle(self.angle)
        self._schedule_flush()

    def stop(self):
        return

    def shutdown(self):
        self.pending_pwm = None

    def check_watchdog(self, eventtime, limit):
        return

    def _pwm_for_angle(self, angle):
        angle = max(0.0, min(self.max_angle, float(angle)))
        width = self.min_width + (self.max_width - self.min_width) * (
            angle / self.max_angle)
        return width / self.signal_period

    def _schedule_flush(self):
        if self.flush_scheduled:
            return
        self.flush_scheduled = True
        self.host.reactor.register_callback(self._flush)

    def _flush(self, eventtime):
        self.flush_scheduled = False
        if not self.host.ready or self.pending_pwm is None:
            return
        value = self.pending_pwm
        self.pending_pwm = None
        mcu = self.mcu_pwm.get_mcu()
        spacing = max(PWM_MIN_SPACING, mcu.min_schedule_time())
        print_time = mcu.estimated_print_time(eventtime + spacing)
        if print_time < self.next_print_time:
            print_time = self.next_print_time
        self.mcu_pwm.set_pwm(print_time, value)
        self.last_pwm = value
        self.next_print_time = print_time + spacing
        if self.pending_pwm is not None:
            self._schedule_flush()


class StepperMotor:
    kind = "stepper"

    def __init__(self, host, name, spec, fileconfig, access):
        import stepper
        from extras import force_move

        self.host = host
        self.printer = host.printer
        self.name = name
        self.force_move = force_move
        config = host._section(fileconfig, access, name)
        self.pin_spec = {}
        for key in ("step_pin", "dir_pin", "enable_pin", "endstop_pin"):
            value = _as_str(spec, key, None)
            if value is not None:
                self.pin_spec[key] = value
        self.velocity = _as_float(spec, "velocity", 5.0)
        self.accel = _as_float(spec, "accel", 0.0)
        if self.velocity <= 0.0:
            raise ValueError("motor '%s' velocity must be positive" % (name,))
        self.pos_min = _as_float(spec, "position_min", None)
        self.pos_max = _as_float(spec, "position_max", None)
        endstop = _as_str(spec, "endstop_pin", None)
        self.can_home = endstop is not None
        if self.can_home:
            self.rail = stepper.LookupRail(
                config, need_position_minmax=False, default_position_endstop=0.0)
            self.steppers = self.rail.get_steppers()
        else:
            self.rail = stepper.PrinterStepper(config)
            self.steppers = [self.rail]
        self.motion_queuing = self.printer.load_object(config, "motion_queuing")
        self.trapq = self.motion_queuing.allocate_trapq()
        self.trapq_append = self.motion_queuing.lookup_trapq_append()
        self.rail.setup_itersolve("cartesian_stepper_alloc", b"x")
        self.rail.set_trapq(self.trapq)
        self.next_cmd_time = 0.0
        self.commanded_pos = 0.0
        self.homing_accel = self.accel
        self.moving = False
        self.homed = not self.can_home
        self.stop_requested = False
        tmc = spec.get("tmc")
        self.tmc_name = None
        if tmc is not None:
            driver = str(tmc.get("driver", "")).strip()
            self.tmc_name = "%s %s" % (driver, name)
            self.printer.load_object(config, self.tmc_name)
        if self.can_home:
            self.printer.load_object(config, "homing")
        self.homing = False

    def status(self):
        position = self.commanded_pos
        if self.steppers:
            try:
                position = self.steppers[0].get_commanded_position()
            except Exception:
                position = self.commanded_pos
        return {
            "type": self.kind,
            "position": position,
            "commanded": self.commanded_pos,
            "moving": self.moving,
            "homed": self.homed,
            "can_home": self.can_home,
        }

    def _check_range(self, position):
        if self.pos_min is not None and position < self.pos_min:
            raise self.printer.command_error("move out of range")
        if self.pos_max is not None and position > self.pos_max:
            raise self.printer.command_error("move out of range")

    def sync_print_time(self):
        toolhead = self.printer.lookup_object("toolhead")
        print_time = toolhead.get_last_move_time()
        if self.next_cmd_time > print_time:
            toolhead.dwell(self.next_cmd_time - print_time)
        else:
            self.next_cmd_time = print_time

    def do_set_position(self, setpos):
        toolhead = self.printer.lookup_object("toolhead")
        toolhead.flush_step_generation()
        self.commanded_pos = setpos
        self.rail.set_position([self.commanded_pos, 0.0, 0.0])

    def _submit_move(self, movetime, movepos, speed, accel):
        cp = self.commanded_pos
        dist = movepos - cp
        axis_r, accel_t, cruise_t, cruise_v = self.force_move.calc_move_time(
            dist, speed, accel)
        self.trapq_append(
            self.trapq, movetime, accel_t, cruise_t, accel_t,
            cp, 0.0, 0.0, axis_r, 0.0, 0.0, 0.0, cruise_v, accel)
        self.commanded_pos = movepos
        return movetime + accel_t + cruise_t + accel_t

    def move_to(self, position, speed, accel):
        position = float(position)
        self._check_range(position)
        if speed is None:
            speed = self.velocity
        if accel is None:
            accel = self.accel
        speed = float(speed)
        accel = float(accel)
        if speed <= 0.0:
            raise self.printer.command_error("speed must be positive")
        if accel < 0.0:
            raise self.printer.command_error("accel must be zero or positive")
        self.stop_requested = False
        self.sync_print_time()
        self.next_cmd_time = self._submit_move(
            self.next_cmd_time, position, speed, accel)
        self.motion_queuing.note_mcu_movequeue_activity(self.next_cmd_time)
        self.moving = True
        self.printer.get_reactor().register_callback(self._finish_move)

    def _finish_move(self, eventtime):
        # Return immediately from the webhook; this callback waits out the move.
        self.sync_print_time()
        self.moving = False
        return self.printer.get_reactor().NEVER

    def home(self):
        if not self.can_home:
            raise self.printer.command_error("motor '%s' has no endstop" % (self.name,))
        info = self.rail.get_homing_info()
        # Position is unknown before the first home. Assume the far end of
        # travel, then seek the endstop. The homing move stops on the trigger.
        if info.positive_dir:
            far = self.pos_min if self.pos_min is not None else info.position_endstop - 1.0
        else:
            far = self.pos_max if self.pos_max is not None else info.position_endstop + 1.0
        self.do_set_position(far)
        self.homing_accel = self.accel
        self.moving = True
        self.homing = True
        self.stop_requested = False
        try:
            endstops = self.rail.get_endstops()
            homing = self.printer.lookup_object("homing")
            homing.manual_home(
                self, endstops, [info.position_endstop, 0.0, 0.0, 0.0],
                info.speed, False, True, True)
            self.sync_print_time()
            self.commanded_pos = info.position_endstop
            self.homed = True
        finally:
            self.homing = False
            self.moving = False

    def stop(self):
        # Drop trapq segments that have not been turned into MCU steps yet.
        # Steps already queued on the MCU still run out.
        self.stop_requested = True
        if self.homing or not self.moving:
            return
        self.motion_queuing.wipe_trapq(self.trapq)
        try:
            self.commanded_pos = self.steppers[0].get_commanded_position()
        except Exception:
            pass
        self.moving = False

    def shutdown(self):
        self.moving = False

    def check_watchdog(self, eventtime, limit):
        return

    # Toolhead interface used by homing.manual_home
    def flush_step_generation(self):
        self.printer.lookup_object("toolhead").flush_step_generation()

    def get_position(self):
        return [self.commanded_pos, 0.0, 0.0, 0.0]

    def set_position(self, newpos, homing_axes=""):
        self.do_set_position(newpos[0])

    def get_last_move_time(self):
        self.sync_print_time()
        return self.next_cmd_time

    def dwell(self, delay):
        self.next_cmd_time += max(0.0, delay)

    def drip_move(self, newpos, speed, drip_completion):
        self.sync_print_time()
        start_time = self.next_cmd_time
        end_time = self._submit_move(
            start_time, newpos[0], speed, self.homing_accel)
        self.motion_queuing.drip_update_time(
            start_time, end_time, drip_completion)
        self.motion_queuing.wipe_trapq(self.trapq)

    def get_kinematics(self):
        return self

    def get_steppers(self):
        return self.steppers

    def calc_position(self, stepper_positions):
        return [stepper_positions[self.steppers[0].get_name()], 0.0, 0.0]


def load_config(config):
    return MotorControl(config)
