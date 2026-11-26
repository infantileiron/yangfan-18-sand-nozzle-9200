"""已签发交接单不可变：签发后再改编号，交接单仍按当时标样与样本。"""
import pytest
from fastapi import HTTPException

from src.business.algorithm import analyze
from src.business.demo import demo_rows
from src.constants.workflow import Decision
from src.models.run import Run
from src.schemas.requests import ReviewRequest
from src.services.datasets import save_in
from src.services.exports import signed_download
from src.services.registry import apply_cutover, list_registry
from src.services.reviews import sign

SPEED, MESH = 14, 100


def test_signed_handoff_is_immutable_across_later_cutovers(db):
    rows = demo_rows()
    dataset, _ = save_in(db, "handoff-1", rows, "analyst", audit=False)
    run = Run(dataset_id=dataset.id, label="h", parameter=0.08, actor="analyst",
              status="succeeded", result=analyze(rows, 0.08))
    db.add(run)
    db.flush()
    run_id, checksum = run.id, dataset.checksum
    sample_ids = [r["sample_id"] for r in run.result["rows"][:5]]
    db.commit()

    apply_cutover(run_id=run_id, table_speed=SPEED, mesh=MESH,
                  dataset_checksum=checksum, actor="analyst")
    sign(run_id, ReviewRequest(decision=Decision.APPROVE, samples=sample_ids,
                               note="按版本1标样签发交接"), "reviewer")
    csv_before = signed_download(run_id).body.decode("utf-8-sig")

    # 签发后再来一批并切换到版本 2
    rows2 = [dict(row, mass_g=round(row["mass_g"] + 0.01, 3)) for row in demo_rows()]
    dataset2, _ = save_in(db, "handoff-2", rows2, "analyst", audit=False)
    run2 = Run(dataset_id=dataset2.id, label="h2", parameter=0.08, actor="analyst",
               status="succeeded", result=analyze(rows2, 0.08))
    db.add(run2)
    db.flush()
    run2_id, checksum2 = run2.id, dataset2.checksum
    db.commit()
    second = apply_cutover(run_id=run2_id, table_speed=SPEED, mesh=MESH,
                           dataset_checksum=checksum2, actor="analyst")
    assert second["effective_version"] == 2
    assert all(r["version"] == 2 for r in list_registry(table_speed=SPEED, mesh=MESH))

    csv_after = signed_download(run_id).body.decode("utf-8-sig")
    assert csv_before == csv_after
    for sample_id in sample_ids:
        assert sample_id in csv_after

    # 同一计算单不可重复签发
    with pytest.raises(HTTPException) as exc:
        sign(run_id, ReviewRequest(decision=Decision.HOLD, samples=[], note="重复签发应拒"), "reviewer")
    assert exc.value.status_code == 409
