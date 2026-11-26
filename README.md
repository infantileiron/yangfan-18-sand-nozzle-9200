# 流屿沙绘·落砂喷嘴工况归并

按稳定落砂轨迹建立可共用的工况，挑选每个系列的保留标样。

## 业务背景

流屿沙绘道具组，5 人，为桌面沙绘台设计可更换落砂嘴。

制作者按编号把试验线逐张摆开。宽度相近的喷嘴常被归为同等工况，再逐支验证换嘴后的轨迹。

- 粗细、断点、偏移和落料量须综合评估。
- 窄线试样密集，粗线变化较大，单一近邻半径容易拆错组。
- 同一喷嘴偶发堵塞时，单条极端轨迹不能代表整支喷嘴。

- 上游输入为每次在固定台速和同一粒径条件下测出的平均线宽、断线率、侧偏及 10 秒落砂重量。
- 下游交付为道具组按代表试带归并同工况喷嘴，轨迹失稳的喷嘴单独清嘴复跑。

## 算法与数据口径

**稳健缩放的 OPTICS 密度聚类与代表试带**

将线宽、断线率、侧偏和重量按各自四分位距缩放，排除四分位距为零的指标。在同一台速和粒径的试带上拟合 OPTICS，以 xi 从可达距离的斜率提取工况。设最大邻域距离 1.2、最少 6 近邻和 12 条每簇。每簇选择簇内欧式总距离最小的实测标样。噪声行展示最近标样距离。喷嘴至少 3 次试跑且全部落同一非噪声簇，才进入归并候选。

种子文件名为 `流屿_粗细试带_2026-11-25.csv`。CSV 按下表顺序提供字段，最多 5,000 行。样本编号在同一数据版本内唯一。服务用规范化行内容的 SHA-256 对导入去重并保留实际计算所用的输入版本。

| 列 | 用途 | 类型 | 范围或选项 |
|---|---|---|---|
| `sample_id` | 试带编号 | text | 见业务口径 |
| `nozzle` | 喷嘴编号 | text | 见业务口径 |
| `table_speed` | 移动台速度（mm/s） | number | 1 至 100 |
| `mesh` | 落砂目数 | number | 20 至 400 |
| `line_mm` | 平均线宽（mm） | number | 0.1 至 25 |
| `skip_pct` | 断线率（%） | number | 0 至 100 |
| `offset_mm` | 最大侧偏（mm） | number | 0 至 30 |
| `mass_g` | 10 秒落砂（g） | number | 0 至 200 |

计算参数为 **可达距离最小斜率 xi**，取值 0.03 至 0.3，默认 0.08。在 `POST /api/runs` 的 JSON 中使用 `parameter` 字段传入。

## 一次当班交接

1. 08:40 工位交来流屿_粗细试带_2026-11-25.csv。
2. 08:50 确认 6 支喷嘴在同一 14 mm/s 台速和 100 目材料下的 63 条试带。
3. 09:05 用 xi 0.08 提取轨迹工况。
4. 09:10 对比 LY-N01 和 LY-N02 的同簇代表试带。
5. 09:20 单独打开 LY-N06-R03，核对粗线高断线率及噪声标记。
6. 09:35 输出喷嘴归并建议，LY-N06 先清嘴复跑。
7. 10:10 根据已签发清单保留标样与实测工况。

## 快速启动

在本项目根目录执行。复制示例环境前先检查是否已有 `.env`。示例中的连接口令供本机演示，部署时为每个项目设置独立的 JWT 密钥和数据库口令。

```sh
test -e .env || cp .env.example .env
docker compose config --quiet
docker compose up -d --build --wait
docker compose exec -T backend python -m scripts.seed_demo
curl -fsS http://127.0.0.1:19457/healthz
```

API 使用 `http://127.0.0.1:19457`，接口定义为 `/openapi.json`。数据库端口为 `127.0.0.1:17957`。Nginx 网关、FastAPI、Python worker、MySQL 8.0 和 Redis 组成完整服务。数据库、队列缓存和 CSV 文件使用各自的命名卷。

| 演示账号 | 权限 |
|---|---|
| `analyst@demo.local` | 读取，导入 CSV，提交计算 |
| `reviewer@demo.local` | 读取，签发或暂缓交接 |
| `viewer@demo.local` | 只读，下载结果和已签发的交接单 |

演示账号共用密码 `Yangfan-demo-2026`。关闭自动初始化可设 `SEED_DEMO=false`，也可以执行上述 seed 命令手动初始化。已有数据和账号保留原有内容。

## API 流程

| 操作 | 接口 | 要点 |
|---|---|---|
| 获取 JWT | `POST /api/auth/login` | JSON 包含 `email` 和 `password`。后续请求传 `Authorization: Bearer <token>` |
| 查看数据 | `GET /api/datasets` | 返回数据版本与校验和。附加 `/{dataset_id}/csv` 下载有效 CSV 样板 |
| 导入数据 | `POST /api/datasets` | JSON 包含 `name` 与完整 CSV 字符串 `csv` |
| 创建计算 | `POST /api/runs` | JSON 包含 `dataset_id`、`label`、`parameter`，返回计算 ID |
| 取结果 | `GET /api/runs/{run_id}` | 等待 `succeeded` 或 `failed`，完成后附加 `/csv` 下载结果 |
| 查业务交接建议 | `GET /api/domain/nozzle-consolidation/{run_id}` | 返回项目专用的工位、样本或处置摘要 |
| 签审 | `POST /api/runs/{run_id}/review` | JSON 包含 `decision`、`samples`、`note` |
| 下载交接单 | `GET /api/runs/{run_id}/handoff.csv` | 签发后可下载，包含选中样本与交接记录 |
| 查审计 | `GET /api/audit` | 最近 100 条业务变更 |

可用 Python 标准库解析登录返回的 JWT：

```sh
API=http://127.0.0.1:19457
TOKEN=$(curl -fsS "$API/api/auth/login" -H 'Content-Type: application/json' \
  -d '{"email":"analyst@demo.local","password":"Yangfan-demo-2026"}' \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["token"])')
curl -fsS "$API/api/datasets" -H "Authorization: Bearer $TOKEN"
```

## 开发与运行

- `backend/src/business` 实现本项目的输入、算法和业务交接，主要模块为 `algorithm.py`, `demo.py`, `density.py`, `profile.py`, `routes.py`, `tracks.py`, `worklist.py`。
- `backend/src/routes`、`controllers`、`services` 处理 HTTP、数据版本、异步执行、签审、导出和审计。
- `backend/src/models`、`schemas` 定义持久化和接口数据。角色 `analyst/reviewer/viewer`、任务状态 `queued/running/succeeded/failed`、决定 `approve/hold` 定义在 `backend/src/constants/workflow.py`，被路由、worker、请求模型和数据模型使用。
- `backend/migrations/bootstrap.py` 初始化数据库表。修改代码后可执行 `docker compose up -d --build --wait` 重新装载。
- 本地开发可以先用 Compose 单独启动 `db` 和 `redis`，再在 `backend` 中按 `requirements.txt` 安装 Python 3.11 依赖。通过 `DATABASE_URL`、`REDIS_URL`、`JWT_SECRET`、`JWT_ISSUER` 和可写的 `ARTIFACTS_DIR` 配置进程，运行 `uvicorn src.main:app --port 8000` 与 `python -m src.worker`。开发机的 Redis 可使用本地实例或为容器配置临时回环端口。
- `docker compose down` 停止本项目服务并保留数据卷。需要清空模拟数据时手动执行 `docker compose down -v --remove-orphans`。
- 业务示例均为模拟数据。模型输出供交接与现场复核。项目授权沿用工作区及交付方约定。

[验收记录](../../test-artifacts/yangfan-18-sand-nozzle/TESTING.md)
