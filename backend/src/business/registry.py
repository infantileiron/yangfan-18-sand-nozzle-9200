"""跨批次喷嘴编号解析（纯领域逻辑，不依赖数据库）。

规则口径（现场补测换嘴流程）：

- 试带按 (台速, 目数) 条件分开，聚类与喷嘴归并都只在同条件内进行。
- 新批工况与上一生效版本的工况，必须有可靠的试带证据能一一对应才沿用旧
  编号。试带编号 (sample_id) 在批次间稳定，是跨批对应的可靠凭据；每批按各
  自四分位距缩放，特征尺度不一致，特征距离只作诊断、不参与裁决。
- 对应关系分四种：
    reuse   新簇与唯一旧编号靠共享试带一一对应，沿用旧号；
    split   一支旧编号的试带分散到多个新簇，拆开后各发新号；
    merge   多支旧编号的试带汇入同一新簇，合并后发新号；
    unclear 没有共享试带或对应不上，认不准，另发新号。
- 决议是确定的纯函数，配合 (数据指纹, 条件) 幂等键，同批补测重试不重复领号。
"""

from collections import defaultdict
from dataclasses import dataclass, field

REUSE = "reuse"
SPLIT = "split"
MERGE = "merge"
UNCLEAR = "unclear"

NEW_NUMBER_KINDS = (SPLIT, MERGE, UNCLEAR)
CODE_PREFIX = "LY-N"


@dataclass
class ConditionInput:
    table_speed: float
    mesh: int
    checksum: str
    # cluster_id -> {"sample_ids", "anchor_sample", "anchor_features", "nozzles"}
    clusters: dict


@dataclass
class ExistingCondition:
    """注册表中某条件的当前生效版本快照。"""

    version: int
    # code -> {"anchor_sample", "anchor_features", "source_nozzles", "sample_ids"}
    entries: dict = field(default_factory=dict)


def condition_key(table_speed, mesh):
    speed = int(table_speed) if float(table_speed).is_integer() else table_speed
    return f"speed={speed}|mesh={int(mesh)}"


def idempotency_key(checksum, table_speed, mesh):
    return f"{checksum}:{condition_key(table_speed, mesh)}"


def _scaled_distance(left, right):
    keys = set(left) | set(right)
    return sum((float(left.get(k, 0.0)) - float(right.get(k, 0.0))) ** 2 for k in keys) ** 0.5


def _nearest_feature_distance(anchor, entries):
    if not entries:
        return None
    return round(min(_scaled_distance(anchor, e["anchor_features"]) for e in entries.values()), 4)


def resolve_condition(condition, existing, reserved_codes=None):
    """对单个条件产出编号决议列表（不写库），结果按 cluster_id 确定排序。

    reserved_codes：所有历史版本已占用的编号，发新号时一并避开，避免复用旧号。
    """
    clusters = condition.clusters
    used_codes = set(existing.entries) | set(reserved_codes or ())

    # 新簇 -> 与之共享试带的旧编号集合（可靠证据）。
    candidates = {}
    claimants = defaultdict(set)  # 旧编号 -> 指向它的新簇集合
    for cluster_id, cluster in clusters.items():
        shared = {
            code
            for code, entry in existing.entries.items()
            if set(cluster["sample_ids"]) & set(entry["sample_ids"])
        }
        candidates[cluster_id] = shared
        for code in shared:
            claimants[code].add(cluster_id)
    decisions = []
    for cluster_id in sorted(clusters):
        cluster = clusters[cluster_id]
        shared = candidates[cluster_id]
        contested = {code for code in shared if len(claimants[code]) >= 2}
        if not shared:
            kind, matched = UNCLEAR, None
        elif len(shared) >= 2:
            # 多支旧编号汇入同一新簇即合并；若其中还伴随争夺，则同时存在拆分。
            kind = MERGE if not contested else SPLIT
            matched = sorted(shared)
        elif contested:
            kind, matched = SPLIT, sorted(shared)
        else:
            code = next(iter(shared))
            kind, matched = REUSE, code

        if kind == REUSE:
            assigned = matched
        else:
            assigned = _mint_code(used_codes)
            used_codes.add(assigned)

        decisions.append({
            "condition_key": condition_key(condition.table_speed, condition.mesh),
            "table_speed": condition.table_speed,
            "mesh": int(condition.mesh),
            "cluster": cluster_id,
            "code": assigned,
            "source_nozzles": sorted(cluster["nozzles"]),
            "sample_ids": sorted(cluster["sample_ids"]),
            "anchor_sample": cluster["anchor_sample"],
            "anchor_features": cluster["anchor_features"],
            "match_kind": kind,
            "matched_code": matched,
            "feature_distance": _nearest_feature_distance(cluster["anchor_features"], existing.entries),
            "base_version": existing.version,
        })
    return decisions


def _mint_code(used_codes):
    """取未被占用的最小 LY-N## 编号。"""
    serial = 1
    while f"{CODE_PREFIX}{serial:02d}" in used_codes:
        serial += 1
    code = f"{CODE_PREFIX}{serial:02d}"
    return code
