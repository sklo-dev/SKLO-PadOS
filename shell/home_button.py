# SPDX-License-Identifier: GPL-2.0-or-later
"""Home-button state machine driven by ordered sway binding events."""
HOME_DOWN = "nop sklo-home-down"
HOME_UP = "nop sklo-home-up"
HOME_TICK = "sklo-home"
SWITCHER_TICK = "sklo-switcher"
HOLD_SECONDS = 0.5


class HomeButton:
    def __init__(self):
        self.pressed_at = None
        self.fired = False

    def reset(self):
        self.pressed_at = None
        self.fired = False

    def due(self, now):
        if (self.pressed_at is not None and not self.fired
                and now >= self.pressed_at + HOLD_SECONDS):
            self.fired = True
            return SWITCHER_TICK
        return None

    def event(self, command, now):
        if command == HOME_DOWN:
            # Sway --no-repeat suppresses repeat events. A fresh down also
            # recovers from a lost release instead of inheriting stale time.
            self.pressed_at = now
            self.fired = False
        elif command == HOME_UP and self.pressed_at is not None:
            action = self.due(now)
            if not self.fired:
                action = HOME_TICK
            self.reset()
            return action
        return None

    def wait_time(self, now):
        if self.pressed_at is None or self.fired:
            return .5
        return max(0, min(.5, self.pressed_at + HOLD_SECONDS - now))
