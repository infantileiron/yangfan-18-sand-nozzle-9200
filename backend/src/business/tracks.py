import numpy as np

FEATURES = ("line_mm", "skip_pct", "offset_mm", "mass_g")
MAX_RECORDS = 1600


def prepare(rows):
    if not 30 <= len(rows) <= MAX_RECORDS:
        raise ValueError(f"请提供 30 至 {MAX_RECORDS} 条同条件试带。")
    runs = sorted(rows, key=lambda row: row["sample_id"])
    conditions = {(row["table_speed"], row["mesh"]) for row in runs}
    if len(conditions) != 1:
        raise ValueError("本次聚类只能比较同一台速和落砂目数下的试带。")
    speed, mesh = conditions.pop()
    if not float(mesh).is_integer():
        raise ValueError("落砂目数应为整数。")
    matrix = np.asarray([[row[key] for key in FEATURES] for row in runs], dtype=float)
    median = np.median(matrix, axis=0)
    q1, q3 = np.percentile(matrix, [25, 75], axis=0)
    iqr = q3 - q1
    active = iqr > 1.0e-9
    if not active.any():
        raise ValueError("所有轨迹指标的四分位距均为零，无法稳定提取工况。")
    scaled = (matrix[:, active] - median[active]) / iqr[active]
    return runs, scaled, {"table_speed": speed, "mesh": int(mesh)}, [key for key, use in zip(FEATURES, active) if use]
