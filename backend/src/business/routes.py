from fastapi import APIRouter, Depends, HTTPException

from src.config.settings import Session
from src.models.dataset import Dataset
from src.routes.dependencies import analyst, current_account
from src.schemas.requests import CutoverRequest
from src.services import registry, runs

router = APIRouter()


@router.get("/domain/nozzle-consolidation/{run_id}")
def consolidation_plan(run_id: str):
    """返回代表试带和按喷嘴的复跑一致性处置（按台速/目数条件分区）。"""
    with Session() as db:
        run = runs.require(db, run_id)
        if run.status != "succeeded" or not run.result:
            raise HTTPException(409, "工况提取完成后才能生成归并单。")
        return {"run_id": run_id, "conditions": run.result["conditions"], **run.result["handoff"]}


@router.post("/domain/runs/{run_id}/cutover", status_code=201)
def cutover(run_id: str, body: CutoverRequest, account=Depends(analyst)):
    """按试带证据把本批工况并入编号注册表；失败整体回滚，现场照旧版换嘴。"""
    with Session() as db:
        run = runs.require(db, run_id)
        dataset = db.get(Dataset, run.dataset_id)
        checksum = dataset.checksum
    return registry.apply_cutover(
        run_id=run_id, table_speed=body.table_speed, mesh=body.mesh,
        dataset_checksum=checksum, actor=account.email, base_version=body.base_version,
    )


@router.get("/domain/nozzle-registry")
def registry_view(table_speed: float | None = None, mesh: int | None = None,
                  version: int | None = None, account=Depends(current_account)):
    """查看生效喷嘴编号；指定 version 可回溯历史版本的当时标样。"""
    return registry.list_registry(table_speed=table_speed, mesh=mesh, version=version)


@router.get("/domain/cutovers")
def cutovers(account=Depends(current_account)):
    """查看编号切换事务（生效与回滚均留痕）。"""
    return registry.list_cutovers()
