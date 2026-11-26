from datetime import datetime

from sqlalchemy import JSON, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base, new_id, utcnow


class NozzleRegistry(Base):
    """喷嘴编号登记的版本历史（只追加）。

    每个 (台速, 目数) 条件独立维护一套编号，condition_key 隔离。每次成功切换
    追加 version+1 的一组登记，旧版本原样保留，因此已签发交接单总能按当时版本
    的标样回溯。当前生效版本即该条件下最大 version 对应的登记。切换失败时不追加
    任何版本，现场沿用旧版编号换嘴。
    """

    __tablename__ = "nozzle_registry"
    __table_args__ = (
        Index("ix_registry_condition_version", "condition_key", "version"),
        Index("ix_registry_condition_code", "condition_key", "code"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    condition_key: Mapped[str] = mapped_column(String(60))
    table_speed: Mapped[float]
    mesh: Mapped[int]
    # 该版本生效的喷嘴编号（续号时与原编号相同，拆/并/认不准时为新号）。
    code: Mapped[str] = mapped_column(String(120))
    # 本批识别到的物理喷嘴来源（可能多支并入同一编号）。
    source_nozzles: Mapped[list] = mapped_column(JSON)
    # 该编号覆盖的全部试带，是跨批一一对应的可靠证据。
    sample_ids: Mapped[list] = mapped_column(JSON)
    # 该编号的代表试带（标样）与原始特征，已签发交接单按当时标样留存。
    anchor_sample: Mapped[str] = mapped_column(String(120))
    anchor_features: Mapped[dict] = mapped_column(JSON)
    # reuse / split / merge / unclear，决定续号还是另发新号。
    match_kind: Mapped[str] = mapped_column(String(20))
    version: Mapped[int]
    cutover_id: Mapped[str] = mapped_column(String(36), index=True)
    run_id: Mapped[str] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class ConditionLock(Base):
    """条件级串行锁，保证同一条件的切换与补测重试逐个提交。"""

    __tablename__ = "nozzle_condition_locks"
    condition_key: Mapped[str] = mapped_column(String(60), primary_key=True)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow)


class NozzleCutover(Base):
    """一次编号切换事务的不可变记录。

    同一 (数据指纹, 条件) 的补测重试命中 effective 记录即原样返回，不重复领号。
    status=effective 表示已生效；rolled_back 表示切换失败、现场照旧版换嘴。
    """

    __tablename__ = "nozzle_cutovers"
    __table_args__ = (
        Index("ix_cutover_idempotency", "idempotency_key"),
        Index("ix_cutover_condition", "condition_key"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    idempotency_key: Mapped[str] = mapped_column(String(160))
    condition_key: Mapped[str] = mapped_column(String(60))
    table_speed: Mapped[float]
    mesh: Mapped[int]
    dataset_checksum: Mapped[str] = mapped_column(String(64))
    # 提交时所基于的注册表版本；客户端显式传入时做 CAS，过期则回滚不覆盖。
    base_version: Mapped[int]
    # 成功后写入的新版本；回滚时为空。
    effective_version: Mapped[int | None]
    status: Mapped[str] = mapped_column(String(20), index=True)
    decisions: Mapped[list] = mapped_column(JSON)
    reason: Mapped[str | None] = mapped_column(String(400))
    actor: Mapped[str] = mapped_column(String(160))
    run_id: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
