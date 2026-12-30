// ROV-specific MCU commands (Phase 2 stubs).
//
// Copyright (C) 2026 Submarine ROV project contributors
//
// This file may be distributed under the terms of the GNU GPLv3 license.

#include "command.h" // DECL_COMMAND

// Harmless probe: confirms the ROV command namespace is linked.
// Stock Klipper host commands (identify, config_*, etc.) are unchanged.
void
command_rov_identify(uint32_t *args)
{
    static const char name[] = "submarine-mcu";
    sendf("rov_identify_response name=%.*s", sizeof(name) - 1, name);
}
DECL_COMMAND_FLAGS(command_rov_identify, HF_IN_SHUTDOWN, "rov_identify");
