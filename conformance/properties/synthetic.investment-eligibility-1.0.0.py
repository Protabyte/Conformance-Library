"""Written from the statements of synthetic.investment-eligibility 1.0.0."""

SPECIFICATION = "3c07ac23d2d9d1c2ba13c86d4ebbf4b20f438f2f7f37a4a0666c6acd7cdd29b7"
INPUT_CHECKS = "INV-001"


def recovered(data, months):
    return months * data["monthly_return_cents"] >= data["cost_cents"]


def payback(data, out):
    """INV-002: the smallest number of months whose total covers the cost, or null if there is no positive return."""
    if out is None:
        return False
    months = out["payback_months"]
    if data["monthly_return_cents"] <= 0:
        return months is None
    return months is not None and recovered(data, months) and not recovered(data, months - 1)


def eligible(data, out):
    """INV-003: all three limits, each acceptable when met exactly."""
    if out is None:
        return False
    # Paid back within the longest acceptable period means that this many months cover the cost.
    in_time = data["monthly_return_cents"] > 0 and recovered(data, data["max_payback_months"])
    return out["eligible"] == (data["cost_cents"] <= data["budget_cents"] and in_time)


def reason(data, out):
    """INV-004: the first constraint that failed."""
    if out is None:
        return False
    if data["cost_cents"] > data["budget_cents"]:
        return out["reason"] == "over_budget"
    if data["monthly_return_cents"] <= 0:
        return out["reason"] == "no_positive_return"
    return out["reason"] == ("eligible" if recovered(data, data["max_payback_months"]) else "payback_too_long")


def over_budget_never_eligible(data, out):
    """INV-005: only an input over the budget exercises this."""
    if data["cost_cents"] <= data["budget_cents"]:
        return None
    return out is not None and out["eligible"] is False


def reason_matches(data, out):
    """INV-006."""
    return out is not None and out["eligible"] == (out["reason"] == "eligible")


CHECKS = {
    "INV-002": lambda data, out, code: payback(data, out),
    "INV-003": lambda data, out, code: eligible(data, out),
    "INV-004": lambda data, out, code: reason(data, out),
    "INV-005": lambda data, out, code: over_budget_never_eligible(data, out),
    "INV-006": lambda data, out, code: reason_matches(data, out),
}


def near_limits(random, pick):
    """Inputs close to the points where the statements change their answer."""
    gain, months = pick("monthly_return_cents"), random.randint(1, 600)
    if random.random() < 0.6:
        gain = random.randint(1, 10 ** random.randint(1, 8))
    cost = max(1, abs(gain) * months + random.choice((-1, 0, 1)))
    return {
        "cost_cents": cost,
        "monthly_return_cents": gain,
        "budget_cents": max(0, cost + random.choice((-(2**32), -1, 0, 0, 1, 2**32))),
        "max_payback_months": min(600, max(1, months + random.choice((-1, 0, 0, 1)))),
    }
