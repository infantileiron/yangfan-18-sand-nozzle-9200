import numpy as np

FEATURES = ("line_mm", "skip_pct", "offset_mm", "mass_g")
MAX_RECORDS = 1600
MIN_PER_CONDITION = 30


def group_by_condition(rows):
    """按 (台速, 目数) 把试带分区，聚类与归并都只在同条件内进行。"""
    grouped = {}
    for row in rows:
        key = (row["table_speed"], int(row["mesh"]))
        grouped.setdefault(key, []).append(row)
    return [
        (key[0], key[1], grouped[key])
        for key in sorted(grouped, key=lambda item: (item[0], item[1]))
    ]


def prepare_group(rows):
    """对单一条件的试带做稳健缩放，返回原始行、缩放矩阵与条件信息。"""
    if not MIN_PER_CONDITION <= len(rows) <= MAX_RECORDS:
        raise ValueError(f"每个台速/目数条件请提供 {MIN_PER_CONDITION} 至 {MAX_RECORDS} 条试带。")
    runs = sorted(rows, key=lambda row: row["sample_id"])
    speed, mesh = runs[0]["table_speed"], int(runs[0]["mesh"])
    if any((row["table_speed"], int(row["mesh"])) != (speed, mesh) for row in runs):
        raise ValueError("分组内试带必须属于同一台速和落砂目数。")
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
    conditions = {"table_speed": speed, "mesh": mesh}
    return runs, scaled, conditions, [key for key, use in zip(FEATURES, active) if use]


def prepare(rows):
    """单条件入口（演示与既有口径）；多条件请用 group_by_condition + prepare_group。"""
    groups = group_by_condition(rows)
    if len(groups) != 1:
        raise ValueError("单条件计算只能比较同一台速和落砂目数下的试带。")
    speed, mesh, group_rows = groups[0]
    runs, scaled, conditions, features = prepare_group(group_rows)
    return runs, scaled, conditions, features
