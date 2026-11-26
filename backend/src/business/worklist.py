from collections import defaultdict
from statistics import median

from scipy.spatial.distance import cdist

from .density import medoid

RETRY = "异常复跑"
NORMAL = "同工况试带"
REFERENCE = "保留标样"
NOISE = "噪声"


def assign_tracks(runs, scaled, labels, clusters):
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
        output.append({
            "sample_id": row["sample_id"],
            "nozzle": row["nozzle"],
            "cluster": group,
            "line_mm": row["line_mm"],
            "skip_pct": row["skip_pct"],
            "representative": runs[representative]["sample_id"],
            "representative_distance": round(float(distances[index, column]), 4),
            "decision": treatment,
        })
    return sorted(output, key=lambda row: (row["cluster"] == NOISE, row["cluster"], row["sample_id"]))


def consolidation(rows):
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
        recommendations.append({
            "nozzle": nozzle, "trials": len(tracks), "clusters": clusters, "noise_samples": noise,
            "action": "可按工况归并" if eligible else "单独复跑",
        })
    return {"representatives": representatives, "recommendations": recommendations}
