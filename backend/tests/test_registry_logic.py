"""跨批编号裁决纯逻辑：reuse / split / merge / unclear 与新号分配。"""
from src.business.registry import (
    MERGE,
    REUSE,
    SPLIT,
    UNCLEAR,
    ConditionInput,
    ExistingCondition,
    condition_key,
    idempotency_key,
    resolve_condition,
)


def _feat(sample):
    return {"line_mm": float(len(sample)), "skip_pct": 1.0}


def _cluster(cid, samples, nozzles=None):
    return {
        "sample_ids": samples,
        "anchor_sample": samples[0],
        "anchor_features": _feat(samples[0]),
        "nozzles": nozzles or ["LY-N01"],
    }


def _existing():
    return ExistingCondition(version=3, entries={
        "LY-N01": {"sample_ids": ["a", "b", "c"], "anchor_sample": "a",
                   "anchor_features": _feat("a"), "source_nozzles": ["LY-N01"]},
        "LY-N02": {"sample_ids": ["d", "e", "f"], "anchor_sample": "d",
                   "anchor_features": _feat("d"), "source_nozzles": ["LY-N02"]},
    })


def _cond(clusters):
    return ConditionInput(table_speed=14, mesh=100, checksum="chk", clusters=clusters)


def test_reuse_keeps_code():
    out = resolve_condition(_cond({"C1": _cluster("C1", ["a", "b", "a2"])}), _existing())
    assert [(d["match_kind"], d["code"], d["matched_code"]) for d in out] == [(REUSE, "LY-N01", "LY-N01")]


def test_split_mints_two_new_codes():
    out = resolve_condition(_cond({
        "C1": _cluster("C1", ["a", "b"]),
        "C2": _cluster("C2", ["c", "x"]),
    }), _existing())
    assert [d["match_kind"] for d in out] == [SPLIT, SPLIT]
    assert sorted(d["code"] for d in out) == ["LY-N03", "LY-N04"]


def test_merge_mints_one_new_code():
    out = resolve_condition(_cond({"C1": _cluster("C1", ["a", "d", "g"])}), _existing())
    assert out[0]["match_kind"] == MERGE
    assert out[0]["matched_code"] == ["LY-N01", "LY-N02"]
    assert out[0]["code"] == "LY-N03"


def test_merge_with_contested_legacy_code_is_treated_as_split():
    # C1 同时含 N01/N02 试带（合并信号），C2 又来争夺 N01（拆分信号）-> 不允许贸然续号
    out = resolve_condition(_cond({
        "C1": _cluster("C1", ["a", "d"]),
        "C2": _cluster("C2", ["b", "x"]),
    }), _existing())
    by = {d["cluster"]: d for d in out}
    assert by["C1"]["match_kind"] == SPLIT
    assert by["C2"]["match_kind"] == SPLIT
    assert len({d["code"] for d in out}) == 2  # 两个簇各发独立新号


def test_unclear_mints_new_code():
    out = resolve_condition(_cond({"C1": _cluster("C1", ["x", "y", "z"])}), _existing())
    assert out[0]["match_kind"] == UNCLEAR and out[0]["matched_code"] is None
    assert out[0]["code"] == "LY-N03"


def test_deterministic_and_unique():
    cond = _cond({
        "C1": _cluster("C1", ["a", "b"]),
        "C4": _cluster("C4", ["c"]),
        "C2": _cluster("C2", ["d", "e", "f"]),
        "C3": _cluster("C3", ["p", "q"]),
    })
    first = resolve_condition(cond, _existing())
    second = resolve_condition(cond, _existing())
    assert first == second
    codes = [d["code"] for d in first]
    assert len(codes) == len(set(codes))
    by = {d["cluster"]: d for d in first}
    assert by["C1"]["match_kind"] == SPLIT and by["C4"]["match_kind"] == SPLIT
    assert by["C2"]["match_kind"] == REUSE and by["C2"]["code"] == "LY-N02"
    assert by["C3"]["match_kind"] == UNCLEAR


def test_first_batch_starts_numbering_from_one():
    out = resolve_condition(_cond({"C1": _cluster("C1", ["a"]), "C2": _cluster("C2", ["d"])}),
                            ExistingCondition(version=0, entries={}))
    assert [(d["match_kind"], d["code"]) for d in out] == [(UNCLEAR, "LY-N01"), (UNCLEAR, "LY-N02")]


def test_reserved_history_codes_are_skipped():
    existing = ExistingCondition(version=2, entries={
        "LY-N03": {"sample_ids": ["a"], "anchor_sample": "a",
                   "anchor_features": _feat("a"), "source_nozzles": ["LY-N03"]},
    })
    out = resolve_condition(_cond({"C1": _cluster("C1", ["z"])}), existing,
                            reserved_codes={"LY-N01", "LY-N02", "LY-N03"})
    assert out[0]["code"] == "LY-N04"


def test_idempotency_and_condition_keys_are_stable():
    assert idempotency_key("chk", 14, 100) == "chk:" + condition_key(14, 100)
    assert condition_key(14.0, 100) == "speed=14|mesh=100"
