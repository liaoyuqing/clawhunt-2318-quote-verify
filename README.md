# 金句逐字校验、去重与原文时间戳定位（工单 2318 · S5-IP-017）

会员空间平台「个人 IP 内容助手」的一个后端模块：把模型返回的金句候选做**逐字校验**，
在转写稿里**定位原文**并算出 `start_ms` / `end_ms`，对**同项目已有金句去重**，通过的候选
写入 `ip_output_versions`（`output_type=quote_card`）。

纯函数与写库严格分离：

| 模块 | 职责 | 是否依赖数据库 |
| --- | --- | --- |
| `src/quote_verify/normalize.py` | 归一化 + 到原文字符的位置映射 | 否 |
| `src/quote_verify/verify.py` | 窗口检索、定位、时间戳、去重、批量统计 | 否 |
| `src/quote_verify/dedupe.py` | 字符级 Jaccard（多重集口径） | 否 |
| `src/quote_verify/db.py` | SQLAlchemy 2 写库 `persist_quotes()` | 是（PG16） |

## 五步算法

1. **归一化**：逐字符 NFKC（全角→半角、全角字母数字统一），丢掉空白、标点与控制字符，
   按口语填充词表（`FILLER_WORDS`，含「这个 / 嗯 / 对吧 / 就是 / you know / like」等）做
   **最长匹配**删除。删除对原文与候选是对称的，所以逐字金句不受影响，改写候选也不会
   因为删词而变成命中。归一化同时产出 `origin_index`，把每个归一化字符映射回原文下标。
2. **窗口检索**：只取声明 `seq` 及其前后各 2 段（`WINDOW_RADIUS = 2`），把窗口内**连续**的段
   拼成检索流（断号处不连读，避免把不相邻段落拼成假命中），做子串匹配。命中后记录
   `start_seq`、`end_seq`、段内字符偏移 `start_offset` / `end_offset`；同一句在窗口里出现
   多次时取离声明 `seq` 最近的一次。
3. **时间戳**：段上有逐字时间戳就直接取对应字符的 `(start, end)`；没有就按字数比例估算
   （第 i 个字占 `[start + span*i/n, start + span*(i+1)/n)`）。返回 `time_source`：
   `char` / `segment_ratio` / `mixed`，便于下游知道这条时间戳是实测还是估算。
4. **丢弃**：匹配失败的候选丢弃并记 `discard_reason=not_verbatim`。
5. **去重**：与同项目已有金句（`existing`）以及本批已保留的金句做**字符级 Jaccard**
   （多重集口径，交集按每字出现次数取小）；`>= 0.8` 视为重复，只保留排名 `rank` 靠前的
   一条，`discard_reason=duplicate`，并回填 `duplicate_of` 与相似度。
6. **写库**：通过的候选写 `ip_output_versions`，`output_type=quote_card`，含
   `id/org_id/site_id/created_at/created_by/updated_at/deleted_at` 等统一业务字段。

`verify_candidates()` 返回 `(kept, stats)`，`stats` 是可直接给评测脚本用的统计字典：

```json
{
  "total": 30,
  "kept": 13,
  "discarded_total": 17,
  "discarded": {"not_verbatim": 14, "duplicate": 3},
  "verdicts": [{"candidate_id": "...", "kept": false, "discard_reason": "not_verbatim",
                "similarity": null, "duplicate_of": null}]
}
```

## 依赖与运行环境

- Python 3.11+（实测 3.11.9）
- 纯函数部分无第三方依赖；测试用 `pytest`（实测 8.4.2）
- 写库部分：SQLAlchemy 2（实测 2.0.36）、psycopg 3（实测 3.2.3）、Alembic（实测 1.14.0）、PostgreSQL 16
- 证据图用 matplotlib（实测 3.10.0），只在生成证据时需要

安装：

```powershell
python -m pip install -r requirements.txt
```

## 测试

不连数据库（归一化、相似度、逐字校验、定位、去重、统计，共 33 条）：

```powershell
python -m pytest tests --ignore=tests/test_persist_pg.py    # 33 passed
```

连真实 PostgreSQL 16 跑写库用例（共 4 条）。连接串**只从环境变量** `QV_PG_DSN` 读取，
仓库里没有任何口令；未设置时这 4 条自动 skip，不会伪装成通过：

```powershell
$env:QV_PG_DSN = "postgresql+psycopg://<user>:<password>@<host>:<port>/<database>"
python scripts/pg_setup.py            # 建独立 schema qv2318 并把迁移真正落进去
python -m pytest tests                # 全部 37 条，末行打印 "37 passed in ..."
```

`scripts/pg_setup.py` 的实际输出会自证表落在哪个 schema：`columns: 22`、
`tables: ['qv2318.alembic_version', 'qv2318.ip_output_versions']`、
`alembic_version tables: ['qv2318.alembic_version']`、`alembic current: 0001_ip_output_versions (head)`。
脚本在结尾做三项硬校验：目标 schema 里列数不能是 0、`public` 里不能留任何残留表、
版本表必须在 `qv2318` 里；任一项不满足直接退出码 1，不会出现「head 了却 0 列」的自相矛盾输出。

**为什么需要显式切 search_path**：Alembic 默认连接后 `search_path` 是 `"$user", public`，
只 `create schema qv2318` 而不改 `search_path`、不设 `version_table_schema` 时，
`op.create_table` 和版本表都会悄悄建到 `public`；而 `tests/test_persist_pg.py` 的 fixture
会 `set search_path to qv2318`，于是 4 条写库用例全部报 `UndefinedTable`。修复在
`migrations/env.py`：连接后 `create schema if not exists` → `set search_path to qv2318`，
并在 `context.configure()` 里带 `include_schemas=True` 与 `version_table_schema=qv2318`。

## 验收对照（对应 acceptance_criteria）

| AC | 要求 | 实现与证据 |
| --- | --- | --- |
| AC1 | 20 条构造候选（逐字、改写、拼接、跨段）中，改写与拼接的全部被丢弃（pytest） | `tests/fixtures/transcript_interview.json` 共 30 条候选；`tests/test_verify.py::test_ac1_rewrites_and_splices_all_discarded` 断言 6 条改写 + 3 条拼接全部 `not_verbatim` |
| AC2 | 保留候选的 start_ms / end_ms 与虚构样例标注误差 <= 1 秒 | `tests/test_verify.py::test_ac2_timestamps_within_one_second`；实测最大误差 start 73 ms、end 131 ms（`evidence/ac2318-checks.log`、`evidence/ac2318-timeline.png`） |
| AC3 | 相似度 >= 0.8 的重复候选只保留 1 条（有测试） | `tests/test_verify.py::test_ac3_duplicate_keeps_only_highest_rank`；重复组 3 条只留 1 条（`evidence/ac2318-verdicts.json`） |

完整机器可读状态：`evidence/ac2318-checks.log`（固定字段 AC / 状态项 / 期望值 / 实测值 / 证据文件）。

连库相关的两份原始输出：`evidence/pg-setup.log`（迁移落点自证：`columns: 22`、
`tables: ['qv2318.alembic_version', 'qv2318.ip_output_versions']`）、
`evidence/pytest-pg.log`（4 条写库用例逐条 PASSED，末行 `4 passed`）、
`evidence/pytest-full.log:2`（全量 `37 passed in 11.35s`）。

> 提示：`pyproject.toml` 里已设 `addopts = "-q"`，所以 `python -m pytest tests` 就会打印
> `37 passed`；再叠加一个 `-q` 变成 `-qq` 反而会把汇总行吞掉，复现时不要重复加 `-q`。

## 夹具怎么来的（为什么 AC2 不是循环论证）

`scripts/make_fixture.py` 先造一条**真值时间轴**（带 ±60 ms 抖动），再据此生成 9 段虚构
访谈稿。只有奇数段（1/3/5/7）被写进夹具的逐字时间戳，其余段与末段只有段级时间戳——
也就是说被测实现拿不到真值时间轴，只能靠逐字时间戳或比例估算，AC2 的 1 秒误差是真实
测出来的。标注里的 `start_ms` / `end_ms` 来自真值时间轴，不是实现算出来的。

重新生成夹具与证据：

```powershell
python scripts/make_fixture.py
python scripts/run_evidence.py    # 重算证据日志、判定明细、时间轴 PNG
```

## 写库对接点（依赖是 mock 先行）

- 本单依赖为「无」，`ip_output_versions` 表结构按需求里统一业务字段自建（`migrations/versions/0001_ip_output_versions.py`）。
- 真实数据中台 / 转写稿服务尚未接入：`Transcript` / `Segment` 是纯数据结构，上游只要把引擎返回的
  分段、段级时间戳、逐字时间戳（可选）拼进来即可；`persist_quotes()` 只负责写 `quote_card` 行，
  不负责调用大模型、不负责拉转写稿。
- 若正式表由其他工单的 Alembic 迁移创建，只需保证同名同列；本单迁移可只用于本地与测试库。

## 已知缺口

1. **比例估算有误差**：引擎不给逐字时间戳时按字数比例切分，中文按「字数均匀」假设，
   遇到语速突变（一段里快慢差很多）会有约百毫秒级偏差；实测最坏 131 ms，仍在 1 秒内。
2. **相似度只用 Jaccard，没做语义去重**：字符多重集口径对「同义改写」不敏感——两条意思相同
   但用词不同的金句不会被判重；反过来同字异序（如「会员空间」与「空间会员」）会被判为 1.0，
   属已知口径取舍（需求明确要求字符级 Jaccard）。
3. **写库未接真实数据中台**：目前直接写自建 `ip_output_versions`，未与客户实际表、权限、
   软删除策略做联调；唯一键按 `(project_id, output_type, candidate_id)` 约束，正式表若已有
   不同唯一键需要对齐。
4. **未做并发与批量性能优化**：`persist_quotes()` 逐条 flush，单批几百条没问题，万级批量需要
   改成 `bulk_insert_mappings` 与分批提交。
5. **填充词表是静态的**：`FILLER_WORDS` 为内置常量，未做成可配置；不同主播的口头禅需要
   按项目配置扩展。
6. **迁移只在 PostgreSQL 16 上验证过**：`migrations/env.py` 用 `set search_path` + `version_table_schema`
   把对象落进 `qv2318`，这套写法在 PG16 实测通过；换到 MySQL/SQLite 或多 schema 多租户布局时需要
   改写（`include_schemas=True` 在多 schema 库里会让 autogenerate 扫全部 schema，本单未用 autogenerate，
   但后续若引入需重新评估）。
