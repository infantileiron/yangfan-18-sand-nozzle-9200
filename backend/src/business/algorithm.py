from .density import extract
from .tracks import prepare
from .worklist import RETRY, assign_tracks, consolidation


def analyze(rows, parameter):
    runs, scaled, conditions, features = prepare(rows)
    labels, clusters = extract(scaled, parameter)
    output = assign_tracks(runs, scaled, labels, clusters)
    retries = sum(track["decision"] == RETRY for track in output)
    handoff = consolidation(output)
    return {
        "summary": f"{len(output)} 条试带提取为 {len(clusters)} 个工况，{retries} 条异常复跑。",
        "rows": output,
        "conditions": conditions,
        "features": features,
        "handoff": handoff,
        "metrics": [
            {"label": "有效工况", "value": len(clusters)},
            {"label": "噪声复跑条数", "value": retries},
            {"label": "可归并喷嘴", "value": sum(item["action"] == "可按工况归并" for item in handoff["recommendations"])},
        ],
        "notes": ["工况编号对应本次试带，跨批请按标样及测试条件对照。", "噪声样本的标样距离仅用于复跑诊断。"],
    }
