"""Written from the statements of synthetic.worker-progress 1.0.0."""

SPECIFICATION = "02afb6804348e1344bda1fd9a9d0bdbe9b483bdd67d85e460573bdd38b0f04a0"
INPUT_CHECKS = "WRK-001"


def out_of_order(data):
    last = data.get("last_progress_at_s")
    late_start = data["now_s"] < data["started_at_s"] or data["deadline_s"] < data["started_at_s"]
    return late_start or (last is not None and (last < data["started_at_s"] or last > data["now_s"]))


def rejected(data):
    """The error that WRK-002 or WRK-003 calls for. WRK-002 is checked first."""
    if data["completed_units"] > data["total_units"]:
        return "completed_exceeds_total"
    return "observation_out_of_order" if out_of_order(data) else None


def error(expected):
    """An error requirement is exercised when the error is called for, and broken when it appears without reason."""
    def check(data, out, code):
        if rejected(data) == expected:
            return code == expected
        return False if code == expected else None
    return check


def answer(check):
    """For the output requirements: they apply whenever no error is called for."""
    def applied(data, out, code):
        return None if rejected(data) else out is not None and check(data, out)
    return applied


def percent(data, out):
    """WRK-004: rounded down, in whole numbers. 100 only when every unit is finished."""
    share, done, total = out["percent_complete"], data["completed_units"], data["total_units"]
    return share * total <= 100 * done < (share + 1) * total and (share == 100) == (done == total)


def status(data, out):
    """WRK-006: the first that applies."""
    if data["completed_units"] == data["total_units"]:
        return out["status"] == "completed"
    if data["now_s"] > data["deadline_s"]:
        return out["status"] == "overdue"
    if data["reported_state"] == "paused":
        return out["status"] == "paused"
    if "last_progress_at_s" not in data:
        return out["status"] == "unknown"
    since = data["started_at_s"] if data["last_progress_at_s"] is None else data["last_progress_at_s"]
    return out["status"] == ("stalled" if data["now_s"] - since > data["stall_after_s"] else "on_track")


def no_claim_without_evidence(data, out, code):
    """WRK-007: only an input without evidence exercises this. Null is evidence, by the description of the field."""
    if "last_progress_at_s" in data or rejected(data):
        return None
    return out is not None and out["status"] not in ("on_track", "stalled")


CHECKS = {
    "WRK-002": error("completed_exceeds_total"),
    "WRK-003": error("observation_out_of_order"),
    "WRK-004": answer(percent),
    "WRK-005": answer(lambda data, out: out["seconds_to_deadline"] + data["now_s"] == data["deadline_s"]),
    "WRK-006": answer(status),
    "WRK-007": no_claim_without_evidence,
    "WRK-008": answer(lambda data, out: (out["percent_complete"] == 100) == (out["status"] == "completed")),
}


def near_limits(random, pick):
    """Exact percentages, moments next to each other, and gaps on both sides of the usual integer sizes."""
    total = random.choice((100, 100, 1000, 3, 7, random.randint(1, 10**9), 10**9))
    done = (random.randint(0, 100) * total + 99) // 100 + random.choice((-1, 0, 0, 0, 1))
    start, stall = random.choice((0, 1000, 5 * 10**10)), random.choice((1, 300, 2592000))
    gap = max(0, stall + random.choice((-1, 0, 1, 2**31, 2**32)))
    last = start + random.choice((0, 0, 7, 2**31))
    now = last + gap
    data = {
        "now_s": now, "started_at_s": start,
        "deadline_s": max(0, now + random.choice((-(2**32), -(2**31) - 1, -1, 0, 1, 1, 2**31, 2**32, 2**32 + 5))),
        "last_progress_at_s": last, "completed_units": max(0, done), "total_units": total, "stall_after_s": stall,
        "reported_state": "running" if random.random() < 0.8 else "paused",
    }
    if random.random() < 0.15:
        data["last_progress_at_s"] = None
    if random.random() < 0.2:
        del data["last_progress_at_s"]
    return data
