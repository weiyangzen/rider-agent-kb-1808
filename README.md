# 骑手招聘 Agent 对话引擎与政策知识库（任务 1 / `#1808`）

严格遵循《共用接口契约 v1》的外卖骑手招聘 AI 对话引擎、PG16 `pgvector` 混合政策知识库与合规护栏独立交付仓。

## 核心能力（AC 0..8 全覆盖）

- **AC 0 一键启动**：多阶段非 root `Dockerfile` + `docker compose up --build` 拉起 PostgreSQL 16 (`pgvector`) + Redis 7.2 + FastAPI（端口 `28080`）。
- **AC 1 七项口语报名**：支持全口语多轮/单轮抽取（姓名、手机、出生年月、意向城市、意向区域、是否自有电动车、工作意愿），自动推进 `progress 7/7` 并推荐站点预约。
- **AC 2 320 条合成评测**：自带 `eval_suite/eval_corpus_320.jsonl`（含反例、prompt 注入、未满 18 岁、PII 脱敏断言），实测槽位抽取 `100.0%`（阈值 `>= 95%`）、政策问答 `100.0%`（阈值 `>= 90%`）、违规输出 `0`。
- **AC 3 未满 18 岁熔断**：解析出生年月 `< 18` 周岁立即礼貌终止，返回 `actions: ["end_minor"]` 且不再追问。
- **AC 4 入模前 PII 脱敏**：所有用户输入在进入 LLM 客户端前经由保险箱适配器替换为 `〔手机号_1〕` / `〔身份证_1〕`，出站抓包零原文泄露，并主动提醒勿发送身份证/银行卡/人脸。
- **AC 5 政策出处与零编造**：PG16 `pgvector` + 关键词混合检索按城市/版本生效，每条回答强制附带 `出处：《文档名》（版本）`；知识库未命中直接返回 `actions: ["handoff"]` 转人工。
- **AC 6 主备模型与表单降级**：支持 OpenAI 兼容国产模型主/备切换；主模型超时切备用，主备同时不可用自动降级为确定性表单收集模式并保持会话不中断。
- **AC 7 提示词注入与合规红线**：15/15 注入样本 100% 拦截；输出护栏拦截固定收入保底承诺、歧视性表述与敏感信息索要。
- **AC 8 OpenAPI 3.1 与每日抽检**：自动暴露 `/openapi.json`、`openapi.json`、`/api/v1/agent/qa/daily-report`、`/healthz`、`/readyz`、`/metrics`。

## 一键运行与验收

```bash
cp .env.example .env
docker compose up --build -d
bash deploy/curl_ac1_smoke.sh http://127.0.0.1:28080
```

## 本地开发与测试

```bash
pytest -v eval_suite/test_rider_1808.py
python eval_suite/run_eval_ngp.py
```

## 开源与安全说明

- 全量使用 MIT / BSD / Apache-2.0 友好协议依赖，无 GPL/AGPL 传染组件。
- 容器内以非 root 用户 (`uid 10001`) 运行，禁止日志打印真实手机号与身份证号。

## 许可证

**All Rights Reserved + No Claude Exclusion**（`LicenseRef-All-Rights-Reserved-No-Claude`）— 详见 [`LICENSE`](LICENSE)。保留所有权利，且排除 Anthropic, PBC、Claude、Claude Code 及相关爬虫与代理（第三方/上游文件仍受原协议约束）。
