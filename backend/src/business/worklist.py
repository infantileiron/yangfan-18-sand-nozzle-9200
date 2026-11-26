from collections import defaultdict
from statistics import median

from scipy.spatial.distance import cdist

from .density import medoid
from .registry import condition_key
from .tracks import FEATURES

RETRY = "异常复跑"
NORMAL = "同工况试带"
REFERENCE = "保留标样"
NOISE = "噪声"


def assign_tracks(runs, scaled, labels, clusters, condition=None):
    """把试带分配到工况簇，并产出每簇的跨批对应证据。

    返回 (output, evidence)：
    - output：逐试带结果，字段与既有导出口径一致（另附 condition_key 便于分区）；
    - evidence：工况编号 -> 试带编号集合、标样、原始特征与物理喷嘴，供注册表裁决。
    """
    ckey = condition_key(condition["table_speed"], condition["mesh"]) if condition else None
    ordered = sorted(clusters, key=lambda label: (
        median(runs[index]["line_mm"] for index in clusters[label]),
        runs[clusters[label][0]]["sample_id"],
    ))
    codes = {label: f"工况-{number:02}" for number, label in enumerate(ordered, 1)}
    representatives = {label: medoid(scaled, clusters[label]) for label in ordered}
    distances = cdist(scaled, scaled[list(representatives.values())])
    column_by_label = {label: index for index, label in enumerate(ordered)}
    output = []
    for index, row in enumerate(runs):
        label = int(labels[index])
        if label < 0:
            column = int(distances[index].argmin())
            group, treatment = NOISE, RETRY
        else:
            column = column_by_label[label]
            group = codes[label]
            treatment = REFERENCE if index == representatives[label] else NORMAL
        representative = representatives[ordered[column]]
        item = {
            "sample_id": row["sample_id"],
            "nozzle": row["nozzle"],
            "cluster": group,
            "line_mm": row["line_mm"],
            "skip_pct": row["skip_pct"],
            "representative": runs[representative]["sample_id"],
            "representative_distance": round(float(distances[index, column]), 4),
            "decision": treatment,
        }
        if ckey:
            item["condition_key"] = ckey
        output.append(item)

    evidence = {}
    for label in ordered:
        members = [int(i) for i in clusters[label]]
        anchor_index = representatives[label]
        evidence[codes[label]] = {
            "sample_ids": sorted(runs[i]["sample_id"] for i in members),
            "anchor_sample": runs[anchor_index]["sample_id"],
            "anchor_features": {key: runs[anchor_index][key] for key in FEATURES},
            "nozzles": sorted({runs[i]["nozzle"] for i in members}),
        }
    output = sorted(output, key=lambda row: (row["cluster"] == NOISE, row["cluster"], row["sample_id"]))
    return output, evidence


def consolidation(rows, condition_key_value=None):
    nozzle_tracks = defaultdict(list)
    representatives = []
    for row in rows:
        nozzle_tracks[row["nozzle"]].append(row)
        if row["decision"] == REFERENCE:
            representatives.append(row)

    recommendations = []
    for nozzle, tracks in sorted(nozzle_tracks.items()):
        clusters = sorted({track["cluster"] for track in tracks if track["cluster"] != NOISE})
        noise = [track["sample_id"] for track in tracks if track["cluster"] == NOISE]
        eligible = len(tracks) >= 3 and not noise and len(clusters) == 1
        item = {
            "nozzle": nozzle, "trials": len(tracks), "clusters": clusters, "noise_samples": noise,
            "action": "可按工况归并" if eligible else "单独复跑",
        }
        if condition_key_value:
            item["condition_key"] = condition_key_value
        recommendations.append(item)
    handoff = {"representatives": representatives, "recommendations": recommendations}
    if condition_key_value:
        handoff["condition_key"] = condition_key_value
    return handoff
