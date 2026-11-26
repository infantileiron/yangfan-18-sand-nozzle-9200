"""多条件分区隔离与并发切换串行化。"""
import threading

from src.business.algorithm import analyze
from src.models.registry import NozzleRegistry
from src.models.run import Run
from src.services.datasets import save_in
from src.services.registry import apply_cutover, list_registry
from sqlalchemy import select


def _synth(speed, mesh, prefix, n_per=16):
    rows = []
    centers = [(1.2, 1.0, 0.2, 2.0), (6.0, 5.0, 0.8, 10.0)]
    sid = 0
    for ci, center in enumerate(centers):
        for _ in range(n_per):
            sid += 1
            rows.append({
                "sample_id": f"{prefix}-S{sid:03d}", "nozzle": f"{prefix}-NZ{ci+1}",
                "table_speed": speed, "mesh": mesh,
                "line_mm": center[0], "skip_pct": center[1],
                "offset_mm": center[2], "mass_g": center[3],
            })
    return rows


def test_partitions_are_clustered_and_numbered_independently(db):
    rows = _synth(14, 100, "A") + _synth(20, 200, "B")
    result = analyze(rows, 0.08)
    assert result["condition_count"] == 2
    assert set(result["cluster_evidence"]) == {"speed=14|mesh=100", "speed=20|mesh=200"}

    dataset, _ = save_in(db, "multi", rows, "t", audit=False)
    run = Run(dataset_id=dataset.id, label="m", parameter=0.08, actor="t",
              status="succeeded", result=result)
    db.add(run)
    db.flush()
    run_id, checksum = run.id, dataset.checksum
    db.commit()

    c1 = apply_cutover(run_id=run_id, table_speed=14, mesh=100, dataset_checksum=checksum, actor="t")
    c2 = apply_cutover(run_id=run_id, table_speed=20, mesh=200, dataset_checksum=checksum, actor="t")
    assert c1["effective_version"] == c2["effective_version"] == 1
    assert sorted(d["code"] for d in c1["decisions"]) == ["LY-N01", "LY-N02"]
    assert sorted(d["code"] for d in c2["decisions"]) == ["LY-N01", "LY-N02"]

    assert all(r["condition_key"] == "speed=14|mesh=100" for r in list_registry(14, 100))
    assert all(r["condition_key"] == "speed=20|mesh=200" for r in list_registry(20, 200))


def test_concurrent_cutovers_serialize_with_contiguous_versions(db):
    from src.business.demo import demo_rows

    jobs = []
    for i in range(5):
        rows = [dict(row, mass_g=round(row["mass_g"] + i * 0.003, 3)) for row in demo_rows()]
        dataset, _ = save_in(db, f"conc-{i}", rows, "t", audit=False)
        run = Run(dataset_id=dataset.id, label=f"c{i}", parameter=0.08, actor="t",
                  status="succeeded", result=analyze(rows, 0.08))
        db.add(run)
        db.flush()
        jobs.append((run.id, dataset.checksum))
    db.commit()

    outcomes, barrier = [], threading.Barrier(len(jobs))

    def worker(run_id, checksum):
        barrier.wait()
        outcomes.append(apply_cutover(run_id=run_id, table_speed=14, mesh=100,
                                      dataset_checksum=checksum, actor="t"))

    threads = [threading.Thread(target=worker, args=job) for job in jobs]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    effective = [o for o in outcomes if o["status"] == "effective"]
    versions = sorted(o["effective_version"] for o in effective)
    assert versions == list(range(1, len(effective) + 1))

    from src.config.settings import Session
    with Session() as session:
        kept = set(session.scalars(select(NozzleRegistry.version).where(
            NozzleRegistry.condition_key == "speed=14|mesh=100")).all())
    assert kept == set(versions)
