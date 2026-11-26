"""喷嘴编号注册表服务：跨批续号、切换事务、回滚与幂等。"""

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from src.business.registry import (
    ConditionInput,
    ExistingCondition,
    condition_key,
    idempotency_key,
    resolve_condition,
)
from src.config.settings import Session
from src.constants.workflow import CutoverStatus
from src.models.base import utcnow
from src.models.registry import ConditionLock, NozzleCutover, NozzleRegistry
from src.models.run import Run
from src.services.audit import record


def _acquire_condition_lock(db, ckey):
    """串行化同条件切换。

    先确保锁行存在（首次并发插入用 savepoint 吞掉唯一冲突），再对该行执行 UPDATE：
    MySQL 下取得行级排他写锁，阻塞其它同条件事务到本事务提交；SQLite 写事务本身
    全库串行，同样安全。这样临界区内读到的注册表版本必然是最新已提交版本。
    """
    if db.get(ConditionLock, ckey) is None:
        try:
            with db.begin_nested():
                db.add(ConditionLock(condition_key=ckey))
                db.flush()
        except IntegrityError:
            pass
    db.execute(update(ConditionLock).where(ConditionLock.condition_key == ckey).values(updated_at=utcnow()))


def _current_entries(db, ckey):
    rows = db.scalars(
        select(NozzleRegistry).where(NozzleRegistry.condition_key == ckey).order_by(NozzleRegistry.version)
    ).all()
    if not rows:
        return 0, {}, set()
    current_version = max(row.version for row in rows)
    entries = {
        row.code: {
            "sample_ids": row.sample_ids,
            "anchor_sample": row.anchor_sample,
            "anchor_features": row.anchor_features,
            "source_nozzles": row.source_nozzles,
        }
        for row in rows
        if row.version == current_version
    }
    return current_version, entries, {row.code for row in rows}


def _condition_evidence(run, ckey):
    result = run.result
    evidence = result.get("cluster_evidence", {})
    if result.get("condition_count", 1) > 1:
        # 多条件结果按条件键索引。
        return evidence.get(ckey)
    # 单条件结果须确认请求条件与计算单条件一致，否则该条件没有证据。
    condition = result.get("conditions")
    if isinstance(condition, dict) and condition_key(condition["table_speed"], condition["mesh"]) != ckey:
        return None
    return evidence


def apply_cutover(*, run_id, table_speed, mesh, dataset_checksum, actor, base_version=None):
    """提交一次编号切换。整事务内完成锁、幂等、CAS、追加版本，任一步失败则回滚。"""
    ckey = condition_key(table_speed, mesh)
    idem = idempotency_key(dataset_checksum, table_speed, mesh)

    with Session.begin() as db:
        run = db.get(Run, run_id)
        if run is None:
            raise HTTPException(404, "计算单不存在。")
        if run.status != "succeeded" or not run.result:
            raise HTTPException(409, "工况提取成功后才能切换编号。")

        evidence = _condition_evidence(run, ckey)
        if not evidence:
            raise HTTPException(422, "该计算单不包含此台速/目数条件的工况证据。")

        # 条件级串行：取得写锁后，临界区内读到的注册表版本必为最新已提交版本。
        _acquire_condition_lock(db, ckey)

        # 幂等：同 (数据指纹, 条件) 已生效则原样返回，不重复领号。
        prior = db.scalar(select(NozzleCutover).where(NozzleCutover.idempotency_key == idem))
        if prior is not None and prior.status == CutoverStatus.EFFECTIVE.value:
            record(db, actor, "cutover_replayed", prior.id)
            return _cutover_view(prior, replayed=True)

        current_version, entries, reserved = _current_entries(db, ckey)

        # CAS：调用方基于旧版本提交时，若期间已有新生效版本，拒绝覆盖（晚算不盖早）。
        if base_version is not None and int(base_version) != current_version:
            cutover = NozzleCutover(
                idempotency_key=idem, condition_key=ckey, table_speed=table_speed, mesh=int(mesh),
                dataset_checksum=dataset_checksum, base_version=current_version, effective_version=None,
                status=CutoverStatus.ROLLED_BACK.value, decisions=[],
                reason=f"注册表已更新到版本 {current_version}，晚到结果不得覆盖已生效编号，现场沿用旧版。",
                actor=actor, run_id=run_id,
            )
            db.add(cutover)
            db.flush()
            record(db, actor, "cutover_rolled_back", cutover.id)
            return _cutover_view(cutover, replayed=False)

        condition = ConditionInput(
            table_speed=table_speed, mesh=int(mesh), checksum=dataset_checksum, clusters=evidence
        )
        decisions = resolve_condition(condition, ExistingCondition(current_version, entries), reserved_codes=reserved)

        new_version = current_version + 1
        cutover = NozzleCutover(
            idempotency_key=idem, condition_key=ckey, table_speed=table_speed, mesh=int(mesh),
            dataset_checksum=dataset_checksum, base_version=current_version, effective_version=new_version,
            status=CutoverStatus.EFFECTIVE.value, decisions=decisions, reason=None, actor=actor, run_id=run_id,
        )
        db.add(cutover)
        db.flush()
        for decision in decisions:
            db.add(NozzleRegistry(
                condition_key=ckey, table_speed=table_speed, mesh=int(mesh),
                code=decision["code"], source_nozzles=decision["source_nozzles"],
                sample_ids=decision["sample_ids"], anchor_sample=decision["anchor_sample"],
                anchor_features=decision["anchor_features"], match_kind=decision["match_kind"],
                version=new_version, cutover_id=cutover.id, run_id=run_id,
            ))
        record(db, actor, "cutover_effective", cutover.id)
        return _cutover_view(cutover, replayed=False)


def list_registry(table_speed=None, mesh=None, version=None):
    """查看生效编号；默认只返回每个条件的最新版本，可指定历史版本回溯标样。"""
    with Session() as db:
        statement = select(NozzleRegistry)
        if table_speed is not None:
            statement = statement.where(NozzleRegistry.table_speed == table_speed)
        if mesh is not None:
            statement = statement.where(NozzleRegistry.mesh == int(mesh))
        rows = db.scalars(statement.order_by(NozzleRegistry.condition_key, NozzleRegistry.version, NozzleRegistry.code)).all()
        latest = {}
        for row in rows:
            latest[row.condition_key] = max(latest.get(row.condition_key, 0), row.version)
        result = []
        for row in rows:
            want_version = version if version is not None else latest[row.condition_key]
            if row.version != want_version:
                continue
            result.append(_registry_view(row))
        return result


def list_cutovers():
    with Session() as db:
        rows = db.scalars(select(NozzleCutover).order_by(NozzleCutover.created_at.desc(), NozzleCutover.id.desc())).all()
        return [_cutover_view(row) for row in rows]


def _registry_view(row):
    return {
        "condition_key": row.condition_key, "table_speed": row.table_speed, "mesh": row.mesh,
        "code": row.code, "source_nozzles": row.source_nozzles, "sample_ids": row.sample_ids,
        "anchor_sample": row.anchor_sample, "match_kind": row.match_kind, "version": row.version,
        "cutover_id": row.cutover_id, "run_id": row.run_id, "created_at": row.created_at.isoformat(),
    }


def _cutover_view(row, replayed=False):
    return {
        "id": row.id, "idempotency_key": row.idempotency_key, "condition_key": row.condition_key,
        "table_speed": row.table_speed, "mesh": row.mesh, "base_version": row.base_version,
        "effective_version": row.effective_version, "status": row.status, "decisions": row.decisions,
        "reason": row.reason, "actor": row.actor, "run_id": row.run_id,
        "created_at": row.created_at.isoformat(), "replayed": replayed,
    }
