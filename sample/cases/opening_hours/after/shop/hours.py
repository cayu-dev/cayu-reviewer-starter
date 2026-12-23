"""When the shop answers the phone."""

HOURS = {
    "Monday to Friday": (9, 18),
    "Saturday": (10, 16),
    "Sunday": (11, 16),
}


def as_text() -> str:
    x = [f"{day}: {a}:00 to {b}:00" for day, (a, b) in HOURS.items()]
    return "\n".join(x)
