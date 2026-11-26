from .density import extract
from .tracks import FEATURES, group_by_condition, prepare_group
from .worklist import RETRY, assign_tracks, consolidation


def _analyze_group(speed, mesh, rows, parameter):
    runs, scaled, conditions, features = prepare_group(rows)
    labels, clusters = extract(scaled, parameter)
    output, evidence = assign_tracks(runs, scaled, labels, clusters, condition=conditions)
    handoff = consolidation(output, conditions and condition_label(speed, mesh))
    return {
        "table_speed": speed,
        "mesh": mesh,
        "runs": runs,
        "output": output,
        "evidence": evidence,
        "handoff": handoff,
        "features": features,
        "conditions": conditions,
    }


def condition_label(speed, mesh):
    return f"speed={speed}|mesh={int(mesh)}"


def analyze(rows, parameter):
    groups = group_by_condition(rows)
    results = [_analyze_group(speed, mesh, group_rows, parameter) for speed, mesh, group_rows in groups]
    multi = len(results) > 1

    all_rows = []
    all_evidence = {}
    all_conditions = []
    handoff = {"representatives": [], "recommendations": []}
    total_clusters = 0
    retries = 0
    for result in results:
        total_clusters += len(result["evidence"])
        retries += sum(track["decision"] == RETRY for track in result["output"])
        all_rows.extend(result["output"])
        all_conditions.append(result["conditions"])
        handoff["representatives"].extend(result["handoff"]["representatives"])
        handoff["recommendations"].extend(result["handoff"]["recommendations"])
        if multi:
            all_evidence[result["handoff"]["condition_key"]] = result["evidence"]
        else:
            all_evidence = result["evidence"]

    if not multi:
        only = results[0]
        all_conditions = only["conditions"]
        handoff = only["handoff"]

    summary = (
        f"{len(all_rows)} 条试带按 {len(results)} 个台速/目数条件聚类，"
        f"共 {total_clusters} 个工况，{retries} 条异常复跑。"
        if multi
        else f"{len(all_rows)} 条试带提取为 {total_clusters} 个工况，{retries} 条异常复跑。"
    )
    return {
        "summary": summary,
        "rows": all_rows,
        "conditions": all_conditions,
        "features": list(FEATURES),
        "handoff": handoff,
        "cluster_evidence": all_evidence,
        "condition_count": len(results),
        "metrics": [
            {"label": "有效工况", "value": total_clusters},
            {"label": "噪声复跑条数", "value": retries},
            {"label": "可归并喷嘴", "value": sum(item["action"] == "可按工况归并" for item in handoff["recommendations"])},
        ],
        "notes": [
            "工况编号在同台速同目数条件内有效，跨批按试带证据与标样对照续号或另发新号。",
            "噪声样本的标样距离仅用于复跑诊断。",
        ],
    }
