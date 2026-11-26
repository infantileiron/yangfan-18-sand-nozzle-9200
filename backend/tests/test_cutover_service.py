"""编号切换服务：幂等、CAS 回滚、版本追加历史与条件隔离。"""
import pytest

from src.business.algorithm import analyze
from src.business.demo import demo_rows
from src.constants.workflow import CutoverStatus
from src.models.registry import NozzleCutover
from src.models.run import Run
from src.services.datasets import save_in
from src.services.registry import apply_cutover, list_registry
from sqlalchemy import select

SPEED, MESH = 14, 100


def _make_run(db, rows, label, parameter=0.08):
    dataset, _ = save_in(db, f"ds-{label}", rows, "tester", audit=False)
    run = Run(dataset_id=dataset.id, label=label, parameter=parameter, actor="tester",
              status="succeeded", result=analyze(rows, parameter))
    db.add(run)
    db.flush()
    return run.id, dataset.checksum


def test_first_cutover_mints_codes_and_replay_is_idempotent(db):
    run_id, checksum = _make_run(db, demo_rows(), "batch-1")
    db.commit()

    first = apply_cutover(run_id=run_id, table_speed=SPEED, mesh=MESH,
                          dataset_checksum=checksum, actor="tester")
    assert first["status"] == "effective" and first["effective_version"] == 1
    assert all(d["match_kind"] == "unclear" for d in first["decisions"])

    replay = apply_cutover(run_id=run_id, table_speed=SPEED, mesh=MESH,
                           dataset_checksum=checksum, actor="tester")
    assert replay["replayed"] is True and replay["id"] == first["id"]
    assert replay["effective_version"] == 1


def test_second_batch_reuses_codes_via_shared_samples(db):
    run1, cs1 = _make_run(db, demo_rows(), "b1")
    db.commit()
    apply_cutover(run_id=run1, table_speed=SPEED, mesh=MESH, dataset_checksum=cs1, actor="t")

    rows2 = [dict(row, mass_g=round(row["mass_g"] + 0.01, 3)) for row in demo_rows()]
    run2, cs2 = _make_run(db, rows2, "b2")
    db.commit()
    out = apply_cutover(run_id=run2, table_speed=SPEED, mesh=MESH, dataset_checksum=cs2, actor="t")
    assert out["effective_version"] == 2
    reuse = [d for d in out["decisions"] if d["match_kind"] == "reuse"]
    assert reuse and all(d["code"] == d["matched_code"] for d in reuse)


def test_stale_base_version_rolls_back_and_keeps_old_version(db):
    run1, cs1 = _make_run(db, demo_rows(), "base-1")
    db.commit()
    apply_cutover(run_id=run1, table_speed=SPEED, mesh=MESH, dataset_checksum=cs1, actor="t")

    rows2 = [dict(row, mass_g=round(row["mass_g"] + 0.01, 3)) for row in demo_rows()]
    run2, cs2 = _make_run(db, rows2, "base-2")
    db.commit()
    apply_cutover(run_id=run2, table_speed=SPEED, mesh=MESH, dataset_checksum=cs2, actor="t")  # -> v2

    # 另一条晚到的旧批（不同 checksum）带着过期 base_version=1
    rows3 = [dict(row, mass_g=round(row["mass_g"] + 0.02, 3)) for row in demo_rows()]
    run3, cs3 = _make_run(db, rows3, "late")
    db.commit()
    stale = apply_cutover(run_id=run3, table_speed=SPEED, mesh=MESH,
                          dataset_checksum=cs3, actor="t", base_version=1)
    assert stale["status"] == CutoverStatus.ROLLED_BACK.value
    assert stale["effective_version"] is None

    reg = list_registry(table_speed=SPEED, mesh=MESH)
    assert all(r["version"] == 2 for r in reg)


def test_history_versions_remain_queryable(db):
    run_id, checksum = _make_run(db, demo_rows(), "hist")
    db.commit()
    apply_cutover(run_id=run_id, table_speed=SPEED, mesh=MESH, dataset_checksum=checksum, actor="t")
    v1 = list_registry(table_speed=SPEED, mesh=MESH, version=1)
    assert v1 and all(r["version"] == 1 for r in v1)
    assert all(r["anchor_sample"] for r in v1)


def test_unknown_condition_is_rejected(db):
    run_id, _ = _make_run(db, demo_rows(), "wrong-cond")
    db.commit()
    with pytest.raises(Exception) as exc:
        apply_cutover(run_id=run_id, table_speed=99, mesh=100,
                      dataset_checksum="x", actor="t")
    assert exc.value.status_code == 422


def test_cutover_audit_trail_records_both_outcomes(db):
    run1, cs1 = _make_run(db, demo_rows(), "audit-1")
    db.commit()
    apply_cutover(run_id=run1, table_speed=SPEED, mesh=MESH, dataset_checksum=cs1, actor="t")

    # 第二批推进到版本 2
    rows2 = [dict(row, mass_g=round(row["mass_g"] + 0.01, 3)) for row in demo_rows()]
    run2, cs2 = _make_run(db, rows2, "audit-2")
    db.commit()
    apply_cutover(run_id=run2, table_speed=SPEED, mesh=MESH, dataset_checksum=cs2, actor="t")

    # 第三条晚到批次基于过期版本 1 -> 回滚
    rows3 = [dict(row, mass_g=round(row["mass_g"] + 0.03, 3)) for row in demo_rows()]
    run3, cs3 = _make_run(db, rows3, "audit-3")
    db.commit()
    rolled = apply_cutover(run_id=run3, table_speed=SPEED, mesh=MESH,
                           dataset_checksum=cs3, actor="t", base_version=1)
    assert rolled["status"] == CutoverStatus.ROLLED_BACK.value

    statuses = set(db.scalars(select(NozzleCutover.status)).all())
    assert CutoverStatus.EFFECTIVE.value in statuses
    assert CutoverStatus.ROLLED_BACK.value in statuses
