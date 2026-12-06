# 31-corkfloat · 软木塞浮选分选台

**所属领域**：其它垂类  
**子方向**：软木·密度浮选封存与成品垛发出

## 主链路

冲坯批次登记 → 密度浮选封存 → 孔径/外观检选 → 蒸煮消毒结批 → 成品垛位 → 出库扣垛粒数

## 液位计口径（corkfloat-05）

**主链路**：液位计未通禁用目测顶替。

- 正式液位写路径唯一：目测值只进**影子液位袋**（`level_shadows`）；正式液位点（`level_formals`）在接通回执核验前**空白**，回执核验后由影子袋在「液位接通锁」+ 单事务内原子灌入。
- 目测不得直接抬正式点，也不得把仪表刷成「可记」。
- 仪表接通以**唯一回执**为准（票号须等于仪表编码）；重复接通 / 借票接通按假接通处理。
- 争用面「液位接通锁」按仪表键 `液位接通锁/<gauge_id>` 串行化接通与灌入；双接通、双灌只成一个。

复现脚本：`python scripts/race_cf_f05_gauge.py`（红一未通仍写正式 / 红二未通刷可记 / 红三双目测双成）。

## 技术栈

- FastAPI + Vue 3（CDN）+ SQLite
- 环境变量 `CORKFLOAT_DB`（默认 `data/corkfloat.db`，容器内 `/data/corkfloat.db`）
- 本机端口 **13540**

## 账号

| 账号 | 口令 | 角色 |
| --- | --- | --- |
| corker | float-demo | 可写 |
| viewer | float-demo | 只读 |

## 一键起栈（交付）

```bash
cd projects/31-corkfloat
docker compose up -d --build
```

浏览器访问：http://127.0.0.1:13515/

## 开发 / 冒烟

```bash
pip install -r requirements.txt
set CORKFLOAT_DB=data/corkfloat.db
pytest
uvicorn app:app --host 127.0.0.1 --port 13540
```

## 骨架一句话（出题用）

浮选密度封存与孔径检选升正、消毒结批与出库扣垛之间的不变量，可迫模型在「整批事务封存」与「分段影子封存」等写路径上择一。

## 空桩

- `backend/density_stub.py` — 外置密度计
- `backend/optic_stub.py` — 孔径光学仪
- `backend/level_stub.py` — 外接液位仪