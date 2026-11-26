"""HTTP 端到端：鉴权、切换、注册表查询与请求校验。"""
import pytest

from src.business.algorithm import analyze
from src.business.demo import demo_rows
from src.constants.workflow import Role, Stage
from src.main import app
from src.models.account import Account
from src.models.run import Run
from src.services.datasets import save_in
from src.utils.passwords import hash_password
from fastapi.testclient import TestClient


@pytest.fixture()
def client():
    with TestClient(app) as test_client:
        yield test_client


def _token(client, role):
    email = f"{role.value}@demo.local"
    from src.config.settings import Session
    with Session.begin() as db:
        if db.get(Account, email) is None:
            db.add(Account(email=email, role=role.value, password_hash=hash_password("pw-2026")))
    resp = client.post("/api/auth/login", json={"email": email, "password": "pw-2026"})
    return resp.json()["token"]


def _succeeded_run(client):
    from src.config.settings import Session
    rows = demo_rows()
    with Session.begin() as db:
        dataset, _ = save_in(db, "api-ds", rows, "analyst@demo.local", audit=False)
        run = Run(dataset_id=dataset.id, label="api", parameter=0.08, actor="analyst@demo.local",
                  status=Stage.SUCCEEDED.value, result=analyze(rows, 0.08))
        db.add(run)
        db.flush()
        return run.id


def test_full_cutover_flow_and_rbac(client):
    analyst = {"Authorization": f"Bearer {_token(client, Role.ANALYST)}"}
    reviewer = {"Authorization": f"Bearer {_token(client, Role.REVIEWER)}"}
    viewer = {"Authorization": f"Bearer {_token(client, Role.VIEWER)}"}

    assert client.get("/healthz").status_code == 200
    assert client.get("/api/domain/nozzle-registry").status_code == 401

    run_id = _succeeded_run(client)
    assert client.get(f"/api/domain/nozzle-consolidation/{run_id}", headers=viewer).status_code == 200

    # 仅 analyst 可切换
    assert client.post(f"/api/domain/runs/{run_id}/cutover",
                       json={"table_speed": 14, "mesh": 100}, headers=viewer).status_code == 403
    assert client.post(f"/api/domain/runs/{run_id}/cutover",
                       json={"table_speed": 14, "mesh": 100}, headers=reviewer).status_code == 403

    resp = client.post(f"/api/domain/runs/{run_id}/cutover",
                       json={"table_speed": 14, "mesh": 100}, headers=analyst)
    assert resp.status_code == 201
    body = resp.json()
    assert body["status"] == "effective" and body["effective_version"] == 1

    # 幂等重试
    again = client.post(f"/api/domain/runs/{run_id}/cutover",
                        json={"table_speed": 14, "mesh": 100}, headers=analyst).json()
    assert again["replayed"] is True and again["id"] == body["id"]

    # 注册表与切换历史
    reg = client.get("/api/domain/nozzle-registry", headers=viewer)
    assert reg.status_code == 200 and len(reg.json()) == 3
    history = client.get("/api/domain/cutovers", headers=reviewer)
    assert history.status_code == 200 and history.json()


def test_request_validation(client):
    analyst = {"Authorization": f"Bearer {_token(client, Role.ANALYST)}"}
    run_id = _succeeded_run(client)
    # 非法目数
    assert client.post(f"/api/domain/runs/{run_id}/cutover",
                       json={"table_speed": 14, "mesh": 999}, headers=analyst).status_code == 422
    # 计算单不含该条件
    assert client.post(f"/api/domain/runs/{run_id}/cutover",
                       json={"table_speed": 99, "mesh": 100}, headers=analyst).status_code == 422
    # 多余字段被拒（extra=forbid）
    assert client.post(f"/api/domain/runs/{run_id}/cutover",
                       json={"table_speed": 14, "mesh": 100, "x": 1}, headers=analyst).status_code == 422
