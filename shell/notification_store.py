# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded in-memory freedesktop notification state, independent of Qt/Gio."""
from collections import OrderedDict, deque
import time

LIMIT = 50
BANNER_MS = 6000
MAX_SENDERS = 128
MAX_ACTION_FIELDS = 10
CAPABILITIES = ("body", "actions")
SERVER_INFO = ("SKLO Pad OS", "SKLO", "1.0", "1.2")


class RateLimited(ValueError):
    pass


def clip(value, limit, multiline=False):
    if not isinstance(value, str):
        raise ValueError("text")
    return "".join(ch if ord(ch) >= 32 and ord(ch) != 127 else
                   (ch if multiline and ch in "\n\t" else " ")
                   for ch in value[:limit])


def action_rows(actions):
    rows = []
    seen = set()
    for i in range(0, min(len(actions) - 1, MAX_ACTION_FIELDS), 2):
        key, label = actions[i:i+2]
        if (not isinstance(key, str) or not key or len(key) > 128
                or any(ord(ch) < 32 or ord(ch) == 127 for ch in key) or key in seen):
            continue
        seen.add(key)
        if key != "default" and len(rows) < 4:
            rows.append({"key": key, "label": clip(label, 48) or key[:48]})
    return rows


class RateLimit:
    """Token buckets: 8 burst/2 per second per sender, global 20/8."""
    def __init__(self):
        self.global_bucket = (20.0, 0.0)
        self.senders = OrderedDict()

    @staticmethod
    def refill(bucket, now, cap, rate):
        tokens, last = bucket
        return min(cap, tokens + max(0, now - last) * rate)

    def take(self, sender, now):
        while self.senders and now - next(iter(self.senders.values()))[1] >= 60:
            self.senders.popitem(last=False)
        previous = self.senders.get(sender)
        if previous is None and len(self.senders) >= MAX_SENDERS:
            raise RateLimited("sender limit")
        tokens = self.refill(previous or (8.0, now), now, 8, 2)
        global_tokens = self.refill(self.global_bucket, now, 20, 8)
        if tokens < 1 or global_tokens < 1:
            raise RateLimited("rate limit")
        self.senders[sender] = (tokens - 1, now)
        self.senders.move_to_end(sender)
        self.global_bucket = (global_tokens - 1, now)


class Store:
    """One owner thread. Expiration starts when a queued banner is presented.

    A persistent or long-lived entry never blocks the next banner.
    UI actions carry a revision token so an old tap cannot affect a replacement.
    """
    def __init__(self, emit=lambda *_: None, *, clock=time.monotonic,
                 wall=lambda: time.strftime("%H:%M")):
        self.emit, self.clock, self.wall = emit, clock, wall
        self.entries = OrderedDict()
        self.pending = deque()
        self.current = None
        self.banner_until = None
        self.next_id = 1
        self.serial = 0
        self.version = 0
        self.rate = RateLimit()

    def changed(self):
        self.version += 1

    def allocate(self):
        # A nonzero subset of uint32; exactly representable by QML/PySide int.
        while self.next_id in self.entries:
            self.next_id = self.next_id % 0x7fffffff + 1
        ident = self.next_id
        self.next_id = ident % 0x7fffffff + 1
        return ident

    def present(self, ident, now):
        entry = self.entries[ident]
        timeout = entry["timeout"]
        entry["expires"] = now + timeout / 1000 if timeout > 0 else None
        self.current = ident
        limit=8000 if entry.get("local_open") is not None else BANNER_MS
        banner_ms = min(timeout, limit) if timeout > 0 else limit
        self.banner_until = now + banner_ms / 1000
        self.changed()

    def advance(self, now):
        if self.current is None and self.pending:
            self.present(self.pending.popleft(), now)

    def next_deadline(self):
        deadline = self.banner_until
        for entry in self.entries.values():
            expires = entry["expires"]
            if expires is not None and (deadline is None or expires < deadline):
                deadline = expires
        return deadline

    def tick(self):
        now = self.clock()
        for ident, entry in tuple(self.entries.items()):
            if entry["expires"] is not None and now >= entry["expires"]:
                self.remove(ident, 1)
        if self.current is not None and now >= self.banner_until:
            self.current = self.banner_until = None
            self.changed()
        self.advance(now)

    def notify(self, sender, replaces, app, summary, body, actions, timeout, *, local_action=None, local_open=None):
        if (not isinstance(sender, str) or not sender.startswith(":") or len(sender) > 255
                or type(replaces) is not int or not 0 <= replaces <= 0xffffffff
                or type(timeout) is not int or not -1 <= timeout <= 0x7fffffff):
            raise ValueError("arguments")
        self.rate.take(sender, self.clock())
        data = {"app": clip(app, 80) or "Сповіщення",
                "summary": clip(summary, 160), "body": clip(body, 2048, True),
                "actions": action_rows(actions), "time": self.wall()}
        self.tick()
        if (replaces in self.entries and self.entries[replaces].get("local_action") is None
                and self.entries[replaces].get("local_open") is None):
            ident = replaces
            self.entries.pop(ident)
        else:
            ident = self.allocate()
            if len(self.entries) >= LIMIT:
                self.remove(next(iter(self.entries)), 4)
        self.serial += 1
        data.update(id=ident, revision=str(self.serial))
        if local_action is not None:data["localActions"]=True
        if local_open is not None:data["calendarNotice"]=True
        self.entries[ident] = {"data": data, "sender": sender,
                               "timeout": timeout, "expires": None, "local_action":local_action, "local_open":local_open}
        if self.current == ident:
            self.present(ident, self.clock())
        elif ident not in self.pending:
            self.pending.append(ident)
        self.changed()
        self.advance(self.clock())
        return ident

    def remove(self, ident, reason):
        entry = self.entries.pop(ident, None)
        if entry is None:
            return False
        if ident in self.pending:
            self.pending.remove(ident)
        if self.current == ident:
            self.current = self.banner_until = None
        self.changed()
        self.emit(entry["sender"], "NotificationClosed", ident, reason)
        return True

    def close(self, ident, sender=None):
        self.tick()
        if sender is not None and any(self.entries.get(ident,{}).get(k) is not None for k in ("local_action","local_open")):
            return False
        result = self.remove(ident, 3)
        self.advance(self.clock())
        return result

    def ui(self, command, ident, revision, key=""):
        self.tick()
        entry = self.entries.get(ident)
        if entry is None or entry["data"]["revision"] != revision:
            return False
        if command=="hide-banner" and entry.get("local_open") is not None:
            if self.current!=ident:return False
            self.current=self.banner_until=None
            self.changed()
            self.advance(self.clock())
            return True
        if command == "activate":
            if key != "default" and key not in {row["key"] for row in entry["data"]["actions"]}:
                return False
            callback=entry.get("local_action")
            if entry.get("local_open") is not None:
                if key!="default":return False
                try:entry["local_open"]()
                except Exception:return False
            elif callback is not None:
                # Only this in-process entry can invoke the local handler.
                # Arbitrary D-Bus action keys never dispatch reminder operations.
                if key=="default":return False
                try:callback(key)
                except Exception:return False
            else:self.emit(entry["sender"], "ActionInvoked", ident, key)
        elif command != "dismiss":
            return False
        self.remove(ident, 2)
        self.advance(self.clock())
        return True

    def snapshot(self):
        # Records and action rows are never mutated after publication.
        rows = [entry["data"] for entry in reversed(self.entries.values())]
        banner = self.entries[self.current]["data"] if self.current is not None else {}
        return rows, banner
