"""City & version-scoped hybrid vector + keyword Policy KB with PG16 pgvector support (#1808)."""

from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass
from typing import Any

EMBEDDING_DIM = 64


@dataclass(frozen=True)
class PolicyDocument:
    doc_id: str
    doc_name: str
    version: str
    city: str
    title: str
    keywords: tuple[str, ...]
    content: str
    embedding: tuple[float, ...]


@dataclass(frozen=True)
class PolicyHit:
    doc: PolicyDocument
    score: float
    vector_score: float
    keyword_score: float


def _tokenize_zh(text: str) -> list[str]:
    cleaned = re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]+", " ", (text or "").lower()).strip()
    tokens: list[str] = []
    for seg in cleaned.split():
        if re.fullmatch(r"[a-z0-9]+", seg):
            tokens.append(seg)
        else:
            tokens.append(seg)
            for n in (2, 3):
                for i in range(max(0, len(seg) - n + 1)):
                    tokens.append(seg[i : i + n])
    return tokens


def compute_deterministic_embedding(text: str, dim: int = EMBEDDING_DIM) -> tuple[float, ...]:
    """Deterministic unit-normalized semantic feature hash vector compatible with pgvector(64)."""
    vec = [0.0] * dim
    for tok in _tokenize_zh(text):
        h = hashlib.sha256(tok.encode("utf-8")).digest()
        bucket = int.from_bytes(h[:2], "big") % dim
        sign = 1.0 if (h[2] & 1) == 0 else -1.0
        vec[bucket] += sign
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return tuple(round(v / norm, 6) for v in vec)


def cosine_similarity(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    return max(0.0, min(1.0, dot))


DEFAULT_SYNTHETIC_POLICIES: list[dict[str, Any]] = [
    {
        "doc_id": "POL-SH-01",
        "doc_name": "上海站点入职与健康证政策手册",
        "version": "v2026.12",
        "city": "shanghai",
        "title": "健康证办理与报销",
        "keywords": ["健康证", "体检", "报销", "食品", "办理"],
        "content": (
            "上海地区食品配送岗位需持有效健康证上岗；新骑手可在入职后 7 日内补交，"
            "持合规医疗机构发票满 30 个出勤日按当地站点标准补贴办理费用。"
        ),
    },
    {
        "doc_id": "POL-SH-02",
        "doc_name": "上海配送装备与电动车租赁规范",
        "version": "v2026.12",
        "city": "shanghai",
        "title": "电动车自带与租车换电",
        "keywords": ["电动车", "电瓶车", "租车", "换电", "电池", "装备", "头盔", "餐箱"],
        "content": (
            "自有符合新国标电动车可直接上岗；无车骑手可通过合作服务商选择月租车或换电套餐，"
            "押金与租金规则以现场签约服务商公示为准，站点统一配发头盔与合规餐箱。"
        ),
    },
    {
        "doc_id": "POL-SH-03",
        "doc_name": "上海计件结算与发薪周期说明",
        "version": "v2026.12",
        "city": "shanghai",
        "title": "结算周期与补贴构成",
        "keywords": ["工资", "结算", "发薪", "几号发", "收入", "提现", "补贴", "单价"],
        "content": (
            "全职专送按月于次月 15 日前结算上月计件费用与出勤/天气补贴，众包兼职支持按周期提现；"
            "实际所得取决于有效完单量、时段系数与当地规则，不设固定保底金额。"
        ),
    },
    {
        "doc_id": "POL-SH-04",
        "doc_name": "上海商业保险与安全保障指引",
        "version": "v2026.12",
        "city": "shanghai",
        "title": "骑手商业意外险与新职伤",
        "keywords": ["保险", "意外险", "社保", "工伤", "新职伤", "安全"],
        "content": (
            "上海已纳入新就业形态人员职业伤害保障试点，每日首单自动生效职业伤害与第三方责任保障，"
            "具体保障额度与理赔流程详见站点公示条款。"
        ),
    },
    {
        "doc_id": "POL-SH-05",
        "doc_name": "上海新骑手培训与排班考勤制度",
        "version": "v2026.12",
        "city": "shanghai",
        "title": "岗前培训、排班与请假",
        "keywords": ["培训", "排班", "休息", "请假", "上班时间", "工作时间", "试跑"],
        "content": (
            "新骑手入职前需完成半日免费交通安全与系统操作培训；全职专送支持站点轮班与每月按规调休，"
            "兼职众包可自由上线接单。"
        ),
    },
    {
        "doc_id": "POL-SH-06",
        "doc_name": "上海骑手住宿与站点福利说明",
        "version": "v2026.12",
        "city": "shanghai",
        "title": "宿舍协助与高温雨雪关怀",
        "keywords": ["宿舍", "住宿", "包住", "高温", "雨雪", "福利", "餐补"],
        "content": (
            "部分核心站点提供合作公寓优惠入住渠道（费用自理），"
            "高温与雨雪恶劣天气按平台气象预警触发动态补贴与免责超时保护。"
        ),
    },
    {
        "doc_id": "POL-HZ-01",
        "doc_name": "杭州站点入职与健康证政策手册",
        "version": "v2026.11",
        "city": "hangzhou",
        "title": "杭州健康证与电动车上牌要求",
        "keywords": ["健康证", "上牌", "电动车", "杭州", "体检"],
        "content": (
            "杭州配送骑手须持有效食品健康证并使用已完成浙A非机动车登记备案的合规电动车上岗，"
            "新骑手可由站长协助预约体检与上牌。"
        ),
    },
]


class HybridPolicyKB:
    """City/version-scoped hybrid vector + keyword retriever with optional PG16 pgvector backend."""

    def __init__(self, *, database_url: str | None = None, alpha: float = 0.45, min_score: float = 0.24) -> None:
        self.database_url = database_url
        self.alpha = alpha
        self.min_score = min_score
        self._docs: list[PolicyDocument] = []
        for item in DEFAULT_SYNTHETIC_POLICIES:
            self.add_document(
                doc_id=str(item["doc_id"]),
                doc_name=str(item["doc_name"]),
                version=str(item["version"]),
                city=str(item["city"]),
                title=str(item["title"]),
                keywords=list(item["keywords"]),
                content=str(item["content"]),
            )
        if self.database_url:
            self._sync_to_pgvector()

    def add_document(
        self,
        *,
        doc_id: str,
        doc_name: str,
        version: str,
        city: str,
        title: str,
        keywords: list[str],
        content: str,
    ) -> PolicyDocument:
        full_text = f"{title} {' '.join(keywords)} {content}"
        doc = PolicyDocument(
            doc_id=doc_id,
            doc_name=doc_name,
            version=version,
            city=city.lower(),
            title=title,
            keywords=tuple(keywords),
            content=content,
            embedding=compute_deterministic_embedding(full_text),
        )
        self._docs = [d for d in self._docs if not (d.doc_id == doc_id and d.version == version)]
        self._docs.append(doc)
        return doc

    def import_markdown(self, *, doc_name: str, version: str, city: str, markdown_text: str) -> int:
        sections = re.split(r"^##\s+", markdown_text.strip(), flags=re.M)
        count = 0
        for idx, sec in enumerate(sections):
            sec = sec.strip()
            if not sec:
                continue
            lines = sec.splitlines()
            title = lines[0].strip("# ").strip()
            body = "\n".join(lines[1:]).strip() or title
            kws = [w for w in re.findall(r"[\u4e00-\u9fa5]{2,4}", title)][:6]
            self.add_document(
                doc_id=f"IMP-{city.upper()}-{idx + 1}",
                doc_name=doc_name,
                version=version,
                city=city,
                title=title,
                keywords=kws,
                content=body,
            )
            count += 1
        if self.database_url:
            self._sync_to_pgvector()
        return count

    def _sync_to_pgvector(self) -> None:
        """Persist policy documents & vector(64) embeddings into live PostgreSQL 16 pgvector."""
        if not self.database_url:
            return
        import psycopg

        with psycopg.connect(self.database_url, autocommit=True) as conn, conn.cursor() as cur:
            cur.execute("CREATE EXTENSION IF NOT EXISTS vector")
            cur.execute(
                f"""
                CREATE TABLE IF NOT EXISTS policy_kb_docs (
                    doc_id TEXT NOT NULL,
                    version TEXT NOT NULL,
                    city TEXT NOT NULL,
                    doc_name TEXT NOT NULL,
                    title TEXT NOT NULL,
                    keywords TEXT NOT NULL,
                    content TEXT NOT NULL,
                    embedding vector({EMBEDDING_DIM}) NOT NULL,
                    PRIMARY KEY (doc_id, version)
                )
                """
            )
            for d in self._docs:
                vec_lit = "[" + ",".join(f"{x:.6f}" for x in d.embedding) + "]"
                cur.execute(
                    """
                    INSERT INTO policy_kb_docs (doc_id, version, city, doc_name, title, keywords, content, embedding)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s::vector)
                    ON CONFLICT (doc_id, version) DO UPDATE SET
                        city = EXCLUDED.city,
                        doc_name = EXCLUDED.doc_name,
                        title = EXCLUDED.title,
                        keywords = EXCLUDED.keywords,
                        content = EXCLUDED.content,
                        embedding = EXCLUDED.embedding
                    """,
                    (d.doc_id, d.version, d.city, d.doc_name, d.title, ",".join(d.keywords), d.content, vec_lit),
                )

    def search(self, query: str, *, city: str = "shanghai", top_k: int = 3) -> list[PolicyHit]:
        c_low = (city or "shanghai").lower()
        q_vec = compute_deterministic_embedding(query)
        q_tokens = set(_tokenize_zh(query))

        candidates = [d for d in self._docs if d.city == c_low]
        if not candidates:
            candidates = list(self._docs)

        pg_scores: dict[tuple[str, str], float] = {}
        if self.database_url:
            try:
                import psycopg

                vec_lit = "[" + ",".join(f"{x:.6f}" for x in q_vec) + "]"
                with psycopg.connect(self.database_url) as conn, conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT doc_id, version, 1.0 - (embedding <=> %s::vector) AS cos_sim
                        FROM policy_kb_docs
                        WHERE city = %s
                        ORDER BY embedding <=> %s::vector ASC
                        LIMIT 10
                        """,
                        (vec_lit, c_low, vec_lit),
                    )
                    for did, ver, sim in cur.fetchall():
                        pg_scores[(str(did), str(ver))] = max(0.0, float(sim))
            except Exception:  # noqa: BLE001
                pg_scores = {}

        hits: list[PolicyHit] = []
        generic_only_words = {"报销", "结算", "补贴", "办理", "安全", "工资", "收入", "福利"}
        for d in candidates:
            v_score = pg_scores.get((d.doc_id, d.version), cosine_similarity(q_vec, d.embedding))
            matched_kws = [kw for kw in d.keywords if kw in query]
            specific_kws = [kw for kw in matched_kws if kw not in generic_only_words]
            doc_tokens = set(_tokenize_zh(f"{d.title} {' '.join(d.keywords)} {d.content}"))
            coverage = len(q_tokens & doc_tokens) / max(1, len(q_tokens))
            if specific_kws:
                kw_score = min(1.0, 0.50 * min(1.0, len(matched_kws) / 1.5) + 0.50 * min(1.0, coverage * 2.5))
            elif len(matched_kws) >= 2:
                kw_score = min(1.0, 0.45 * min(1.0, len(matched_kws) / 2.0) + 0.55 * min(1.0, coverage * 2.5))
            elif len(matched_kws) == 1 and coverage >= 0.25:
                kw_score = min(1.0, 0.25 + 0.65 * coverage)
            else:
                kw_score = 0.25 * coverage
            combined = self.alpha * v_score + (1.0 - self.alpha) * kw_score
            if not specific_kws and len(matched_kws) <= 1 and coverage < 0.25:
                combined *= 0.45
            if combined >= self.min_score:
                hits.append(
                    PolicyHit(
                        doc=d,
                        score=round(combined, 4),
                        vector_score=round(v_score, 4),
                        keyword_score=round(kw_score, 4),
                    )
                )

        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:top_k]
