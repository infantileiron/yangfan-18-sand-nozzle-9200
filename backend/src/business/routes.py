from fastapi import APIRouter, HTTPException

from src.config.settings import Session
from src.services.runs import require

router = APIRouter()


@router.get("/domain/nozzle-consolidation/{run_id}")
def consolidation_plan(run_id: str):
    """Return representative tracks and repeat-consistency decisions per nozzle."""
    with Session() as db:
        run = require(db, run_id)
        if run.status != "succeeded" or not run.result:
            raise HTTPException(409, "工况提取完成后才能生成归并单。")
        return {"run_id": run_id, "conditions": run.result["conditions"], **run.result["handoff"]}
