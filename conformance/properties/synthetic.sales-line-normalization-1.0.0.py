"""Written from the statements of synthetic.sales-line-normalization 1.0.0."""

SPECIFICATION = "10401a022c315a79a218d0a77872d2f1f8e3bae4fd11eb44b24ba8803977c69f"
INPUT_CHECKS = "LINE-001"
LARGEST = 9007199254740991


def gross(data):
    """The exact gross amount, or None if the quantity is absent or null."""
    return None if data.get("units") is None else data["units"] * data["unit_price_cents"]


def rejected(data):
    """The error that LINE-004 or LINE-006 calls for. Both at once is impossible: a discount is at most LARGEST."""
    if gross(data) is None:
        return None
    if data.get("discount_cents", 0) > gross(data):
        return "discount_exceeds_gross"
    return "numeric_overflow" if gross(data) > LARGEST else None


def answer(check):
    """For the output requirements: they apply whenever no error is called for."""
    return lambda data, out, code: None if rejected(data) else out is not None and check(data, out)


def status(data, out):
    """LINE-002."""
    if "units" not in data:
        return out["units_status"] == "not_supplied"
    if data["units"] is None:
        return out["units_status"] == "withheld"
    return out["units_status"] == ("zero" if data["units"] == 0 else "counted")


def net(data, out):
    """LINE-005."""
    if out["gross_cents"] is None:
        return out["net_cents"] is None
    return out["net_cents"] is not None and out["net_cents"] + data.get("discount_cents", 0) == out["gross_cents"]


def discount(data, out, code):
    """LINE-004: exercised by a discount. With an unknown quantity it must not be compared."""
    if "discount_cents" not in data:
        return False if code == "discount_exceeds_gross" else None
    return (code == "discount_exceeds_gross") == (rejected(data) == "discount_exceeds_gross")


def overflow(data, out, code):
    """LINE-006: exercised by an amount above the largest one."""
    if rejected(data) == "numeric_overflow":
        return code == "numeric_overflow"
    if code == "numeric_overflow":
        return False
    # The largest amount itself is the other side of the limit.
    return True if gross(data) == LARGEST else None


CHECKS = {
    "LINE-002": answer(status),
    "LINE-003": answer(lambda data, out: out["gross_cents"] == gross(data)),
    "LINE-004": discount,
    "LINE-005": answer(net),
    "LINE-006": overflow,
    "LINE-007": answer(lambda data, out: (out["units_status"] in ("zero", "counted")) == (out["gross_cents"] is not None)),
}


def near_limits(random, pick):
    """Products and discounts close to the points where the statements change their answer."""
    target = random.choice((LARGEST, LARGEST, 2**31, 2**32, 2**33, 2**53, 2**63, 2**64)) if random.random() < 0.5 else 10 ** random.randint(2, 15)
    price = random.randint(1, 10 ** random.randint(1, 9))
    units = min(LARGEST, max(0, target // price + random.choice((-1, 0, 0, 1))))
    data = {"units": units, "unit_price_cents": price}
    if random.random() < 0.6:
        data["discount_cents"] = min(LARGEST, max(0, units * price + random.choice((-(2**32), -1, 0, 0, 1, 2**32))))
    if random.random() < 0.08:
        data["units"] = None
    elif random.random() < 0.08:
        del data["units"]
    return data
