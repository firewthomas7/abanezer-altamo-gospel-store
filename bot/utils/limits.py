"""Bounded in-process per-user cooldown; suitable for a single polling process."""
import time
from collections import OrderedDict

_last_action = OrderedDict()
MAX_TRACKED_USERS = 2048


def allow_action(telegram_id: int, cooldown: float = 0.5) -> bool:
    now = time.monotonic()
    previous = _last_action.get(telegram_id)
    if previous is not None and now - previous < cooldown:
        return False
    _last_action[telegram_id] = now
    _last_action.move_to_end(telegram_id)
    while len(_last_action) > MAX_TRACKED_USERS:
        _last_action.popitem(last=False)
    return True
