"""Read-only projection of decoded SkyUse 4.0 (SkydiveLocal) settings."""

_UNIT = ("min_confidence", "min_margin", "min_visual_confidence")


def preview_settings(data: dict) -> dict[str, int | float]:
    """Return explicit tuning values only. Never load a profile or apply changes."""
    if type(data) is not dict:
        raise ValueError("Expected a settings mapping")
    result = {}
    for key in (*_UNIT, "delta_threshold", "settle_timeout_s", "max_steps"):
        if key not in data:
            continue
        value = data[key]
        if key == "max_steps":
            valid = type(value) is int and 1 <= value <= 32
        elif type(value) not in (int, float):
            valid = False
        elif key in _UNIT:
            valid = 0 <= value <= 1
        else:
            valid = 0 < value <= (30 if key == "settle_timeout_s" else 1)
        if not valid:
            raise ValueError(f"Invalid setting: {key}")
        result[key] = value
    return result
