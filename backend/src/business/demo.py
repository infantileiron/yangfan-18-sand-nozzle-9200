from random import Random


def demo_rows():
    rng = Random(180225)
    rows = []
    groups = [
        ((1.1, 1.4, 0.16, 1.8), (0.08, 0.22, 0.04, 0.14)),
        ((2.8, 3.3, 0.42, 5.6), (0.14, 0.32, 0.055, 0.25)),
        ((6.4, 5.8, 0.83, 11.1), (0.25, 0.38, 0.105, 0.36)),
    ]
    for nozzle in range(1, 7):
        center, variation = groups[(nozzle - 1) // 2]
        trials = 10 if nozzle <= 5 else 13
        for repeat in range(1, trials + 1):
            width, skip, offset, mass = [round(origin + rng.uniform(-delta, delta), 3) for origin, delta in zip(center, variation)]
            if nozzle == 6 and repeat in (3, 7, 11):
                width, skip, offset, mass = 8 + repeat / 2, 31 + repeat, 1.5 + repeat / 2, 12 + repeat
            rows.append({
                "sample_id": f"LY-N{nozzle:02}-R{repeat:02}", "nozzle": f"LY-N{nozzle:02}",
                "table_speed": 14, "mesh": 100, "line_mm": width, "skip_pct": skip,
                "offset_mm": offset, "mass_g": mass,
            })
    return rows
