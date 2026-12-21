"""Unit tests for the schedule logic. No Databricks connection needed.

Run:  python -m pytest tests/ -q      (or)   python tests/test_schedule.py
"""

import os
import sys
from datetime import datetime, time
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from reconcile import AppSchedule, is_pattern, load_config, resolve_targets  # noqa: E402

ET = ZoneInfo("America/New_York")


def _sched(on, off, days, tz=ET):
    hh1, mm1 = on.split(":")
    hh2, mm2 = off.split(":")
    return AppSchedule(
        name="t",
        on_time=time(int(hh1), int(mm1)),
        off_time=time(int(hh2), int(mm2)),
        tz=tz,
        days=days,
    )


def at(y, mo, d, h, mi, tz=ET):
    """A UTC instant corresponding to the given local wall-clock time."""
    return datetime(y, mo, d, h, mi, tzinfo=tz).astimezone(ZoneInfo("UTC"))


def check(cond, msg):
    print(("PASS" if cond else "FAIL"), msg)
    assert cond, msg


def run():
    # Weekday 08:00–19:00 window. 2026-07-30 is a Thursday.
    s = _sched("08:00", "19:00", [0, 1, 2, 3, 4])
    check(not s.should_be_on(at(2026, 7, 30, 7, 59)), "before on -> off")
    check(s.should_be_on(at(2026, 7, 30, 8, 0)), "at on -> on")
    check(s.should_be_on(at(2026, 7, 30, 12, 0)), "midday -> on")
    check(not s.should_be_on(at(2026, 7, 30, 19, 0)), "at off -> off")
    check(not s.should_be_on(at(2026, 7, 30, 20, 0)), "after off -> off")

    # Weekend excluded (2026-08-01 is Saturday).
    check(not s.should_be_on(at(2026, 8, 1, 12, 0)), "saturday -> off")

    # Overnight window 22:00–06:00, weekdays (start day gated).
    o = _sched("22:00", "06:00", [0, 1, 2, 3, 4])
    check(o.should_be_on(at(2026, 7, 30, 23, 0)), "thu 23:00 evening -> on")
    check(o.should_be_on(at(2026, 7, 31, 5, 0)), "fri 05:00 (thu's window) -> on")
    check(not o.should_be_on(at(2026, 7, 31, 7, 0)), "fri 07:00 -> off")
    # Sunday morning belongs to Saturday's window -> Saturday not in weekdays.
    check(not o.should_be_on(at(2026, 8, 2, 5, 0)), "sun 05:00 (sat window) -> off")
    # Saturday night start not in weekdays -> off.
    check(not o.should_be_on(at(2026, 8, 1, 23, 0)), "sat 23:00 -> off")

    # Timezone independence: 12:00 ET == 09:00 PT.
    pt = _sched("08:00", "19:00", [0, 1, 2, 3, 4], tz=ZoneInfo("America/Los_Angeles"))
    check(pt.should_be_on(at(2026, 7, 30, 9, 0, tz=ZoneInfo("America/Los_Angeles"))),
          "PT 09:00 -> on")

    # manual_start parsing: defaults to False, accepts true, rejects non-bool.
    import tempfile

    def _load(body):
        with tempfile.NamedTemporaryFile("w", suffix=".yml", delete=False) as fh:
            fh.write(body)
        try:
            return load_config(fh.name)
        finally:
            os.unlink(fh.name)

    base = "apps:\n  - name: a\n    start: '09:00'\n    stop: '17:00'\n"
    check(_load(base)[0].manual_start is False, "manual_start defaults to false")
    check(_load(base + "    manual_start: true\n")[0].manual_start is True,
          "manual_start: true parses")
    try:
        _load(base + "    manual_start: 'yes please'\n")
        check(False, "manual_start non-bool rejected")
    except ValueError:
        check(True, "manual_start non-bool rejected")

    # Wildcard resolution.
    def named(name, **kw):
        s = _sched("09:00", "17:00", [0, 1, 2, 3, 4])
        s.name = name
        for k, v in kw.items():
            setattr(s, k, v)
        return s

    apps = ["dev-lab", "dev-switchback", "prod-api", "event-tracker"]
    exact = named("dev-lab", enabled=False)
    dev = named("dev*")
    star = named("*")
    ghost = named("ghost-app")
    nomatch = named("qa-*")
    targets, unmatched = resolve_targets([star, dev, exact, ghost, nomatch], apps)
    owner = {a: s for a, s in targets}
    check(owner["dev-lab"] is exact, "exact name beats patterns")
    check(owner["dev-switchback"] is star, "first matching pattern wins")
    check(owner["prod-api"] is star, "'*' matches everything else")
    check(len(targets) == 4, "each app governed by exactly one entry")
    check(unmatched == [ghost, nomatch], "missing exact name and empty pattern reported")

    targets, _ = resolve_targets([dev, star], apps)
    owner = {a: s for a, s in targets}
    check(owner["dev-lab"] is dev and owner["dev-switchback"] is dev,
          "'dev*' matches names starting with dev")
    check(owner["prod-api"] is star, "'*' picks up the rest")

    targets, _ = resolve_targets([named("dev-lab"), named("dev-lab")], apps)
    check(len(targets) == 1, "duplicate exact entries reconcile once")
    check(not is_pattern("dev-lab") and is_pattern("dev*") and is_pattern("*"),
          "is_pattern detects globs")

    # Config parsing round-trip.
    cfg = load_config(os.path.join(os.path.dirname(__file__), "..", "config", "apps.yml"))
    check(len(cfg) == 5, "example config parses 5 entries")
    check(any(not c.enabled for c in cfg), "one example app is disabled")
    check(any(c.manual_start for c in cfg), "one example uses manual_start")
    check(any(is_pattern(c.name) for c in cfg), "one example uses a wildcard")

    print("\nAll schedule tests passed.")


if __name__ == "__main__":
    run()
