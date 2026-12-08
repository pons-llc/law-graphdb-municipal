"""検索方式の比較実験: BM25 / ベクトルRAG / ハイブリッド / MDエージェント / グラフ.

- lookup (36問): 単一の根拠条文を探す。Recall@1, Recall@5, MRR@10
- tasks (6問): 列挙・多段・比較・手続連鎖。正解集合に対する Recall / Precision
  正解集合は T4 以外、グラフとは独立に kb/ の Markdown を正規表現で全走査して作成する。

usage: python scripts/eval_compare.py   -> results/compare.json, results/compare_report.md
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

import numpy as np
import yaml

os.environ.setdefault("HF_HUB_OFFLINE", "1")
from neo4j import GraphDatabase  # noqa: E402
from sentence_transformers import SentenceTransformer  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
QA = json.loads((ROOT / "eval" / "qa.json").read_text())
driver = GraphDatabase.driver("bolt://127.0.0.1:7687", auth=("neo4j", "lawgraph-pass"))
LUCENE = re.compile(r'[+\-&|!(){}\[\]^"~*?:\\/？、。「」（）・→]')
K = 10


def q(cypher, **p):
    recs, _, _ = driver.execute_query(cypher, **p)
    return [r.data() for r in recs]


# ------------------------------------------------------------------ retrievers
def bm25(text: str, k: int = K) -> list[str]:
    t = LUCENE.sub(" ", text)
    return [r["uid"] for r in q("""CALL db.index.fulltext.queryNodes('article_text', $t) YIELD node, score
                                   RETURN node.uid AS uid LIMIT $k""", t=t, k=k)]


chunks = json.loads((ROOT / "eval" / "vec" / "chunks.json").read_text())
emb = np.load(ROOT / "eval" / "vec" / "emb.npy")
chunk_uid = np.array([c["uid"] for c in chunks])
model = SentenceTransformer(str(ROOT / "tools" / "models" / "ruri-v3-130m"), device="cpu")


def vector(text: str, k: int = K) -> list[str]:
    qv = model.encode(["検索クエリ: " + text], normalize_embeddings=True)[0]
    sims = emb @ qv
    out, seen = [], set()
    for i in np.argsort(-sims):  # 条文単位に集約（最良チャンク）
        u = chunk_uid[i]
        if u not in seen:
            seen.add(u)
            out.append(u)
            if len(out) == k:
                break
    return out


def hybrid(text: str, k: int = K, pool: int = 50) -> list[str]:
    """Reciprocal Rank Fusion (k=60)."""
    s: dict[str, float] = {}
    for lst in (bm25(text, pool), vector(text, pool)):
        for r, u in enumerate(lst):
            s[u] = s.get(u, 0) + 1 / (60 + r + 1)
    return sorted(s, key=lambda u: -s[u])[:k]


def hybrid_graph(text: str, k: int = K) -> list[str]:
    """ハイブリッド上位3件 + その1-hop近傍（参照先・被参照元）で残り枠を埋める（コンテキスト拡張型）."""
    base = hybrid(text, 3)
    nb = q("""UNWIND $u AS uid MATCH (a:Article {uid: uid})-[:REFERS_TO|CITES]-(b:Article)
              WITH b, count(*) AS c RETURN b.uid AS uid ORDER BY c DESC""", u=base)
    out = list(base)
    for r in nb:
        if r["uid"] not in out:
            out.append(r["uid"])
        if len(out) >= k:
            break
    rest = [u for u in hybrid(text, k * 2) if u not in out]
    return (out + rest)[:k]


# ------------------------------------------------------------------ agent answers
def path2uid(p: str) -> str | None:
    f = ROOT / p
    if not f.exists():
        return None
    m = re.match(r"^---\n(.*?)\n---\n", f.read_text(), re.S)
    meta = yaml.safe_load(m.group(1)) if m else {}
    if not meta.get("article_num"):
        return None
    return f"{meta['law_id']}#{meta['article_num']}"


agent_path = ROOT / "eval" / "agent_answers.json"
agent = json.loads(agent_path.read_text()) if agent_path.exists() else None


# ------------------------------------------------------------------ ground truth (graph 非依存)
def article_texts():
    for f in (ROOT / "kb").glob("*/articles/art_*.md"):
        t = f.read_text()
        m = re.match(r"^---\n(.*?)\n---\n(.*)$", t, re.S)
        meta = yaml.safe_load(m.group(1))
        if not meta.get("article_num"):
            continue
        body = m.group(2).split("\n---\n## 参照・関連規定")[0]
        body = re.sub(r"<[^>]+>", "", body)
        yield f"{meta['law_id']}#{meta['article_num']}", str(meta["law_id"]), body


TEXTS = list(article_texts())
JICHI, JICHI_REI, KAIGO = "322AC0000000067", "322CO0000000016", "409AC0000000123"
T252 = f"{JICHI}#252_19"


def truth() -> dict[str, set[str]]:
    t1, t2, t3 = set(), set(), set()
    for uid, law, body in TEXTS:
        flat = body.replace("\n", "")
        if uid != T252 and (
            re.search(r"地方自治法(?:（[^）]*）)?第二百五十二条の十九(?!の)", flat)
            or (law == JICHI and re.search(r"(?<![法])第二百五十二条の十九(?!の)", flat))
            or (law == JICHI_REI and re.search(r"(?<![一-龥])法第二百五十二条の十九(?!の)", flat))
        ):
            t1.add(uid)
        if law == KAIGO and re.search(r"条例で定める|条例の定めるところ|条例で、", flat):
            t2.add(uid)
        for sent in re.split(r"。", flat):
            if "十四日以内" in sent and re.search(r"届(?:け)?出", sent):
                t3.add(uid)
    # T4: 2段階の被参照（グラフ定義。独立な正解なし）
    t4 = {r["uid"] for r in q("""MATCH (s:Article)-[:REFERS_TO|CITES*1..2]->(:Article {uid: $u})
                                  WHERE s.uid <> $u RETURN DISTINCT s.uid AS uid""", u=T252)}
    # 人手判定（adjudication）: 正規表現の正解に漏れていた真の該当を追加。
    # T1: 施行令・合併特例法の「読み替え規定」内で法令名なしに第二百五十二条の十九を参照（MDエージェントが発見）
    # T3: 番号法17条8項。括弧内の「。」で文分割が切れ、届出語を取り損ねていた（グラフ・エージェント双方が発見）
    t1 |= {f"{JICHI_REI}#174_49_{n}" for n in (2, 4, 5, 9, 10, 12, 16)} | {"416AC0000000059#5"}
    t3 |= {"425AC0000000027#17"}
    return {
        "T1": t1, "T2": t2, "T3": t3, "T4": t4,
        "T5": {"415AC0000000057#2", "425AC0000000027#2"},
        "T6": {"336AC0000000223#60", "336AC0000000223#49_7", "322AC0000000118#4",
               "336AC0000000223#90_2", "410AC0100000066#3"},
    }


GRAPH_TASKS = {
    "T1": ("MATCH (s:Article)-[:REFERS_TO|CITES]->(:Article {uid: $u}) RETURN DISTINCT s.uid AS uid", {"u": T252}),
    "T2": ("""MATCH (:Law {law_id: $l})-[:HAS_ARTICLE]->(a)-[:DELEGATES]->(:DelegationType {name:'条例'})
              RETURN DISTINCT a.uid AS uid""", {"l": KAIGO}),
    "T3": ("""MATCH (a:Article)-[h:HAS_PERIOD]->(:Period {text:'十四日以内'})
              WHERE h.sentence =~ '.*届(け)?出.*' RETURN DISTINCT a.uid AS uid""", {}),
    "T4": ("""MATCH (s:Article)-[:REFERS_TO|CITES*1..2]->(:Article {uid: $u}) WHERE s.uid <> $u
              RETURN DISTINCT s.uid AS uid""", {"u": T252}),
    "T5": ("""MATCH (:Term {name:'本人'})<-[:DEFINES]-(a:Article) WHERE a.caption = '定義'
              RETURN a.uid AS uid""", {}),
    # T6: 条文間に明示的な引用連鎖が無い（UC7で確認）ため、手続名ごとの全文検索 + DEFINES/CITES では辿れない。
    #     グラフ単体の方式は「該当なし」とし、ハイブリッド検索に委ねる設計が妥当。
}


def pr(found: list[str] | set[str], gold: set[str]) -> dict:
    f = set(found)
    tp = len(f & gold)
    return {"recall": round(tp / len(gold), 3) if gold else None,
            "precision": round(tp / len(f), 3) if f else 0.0,
            "found": len(f), "gold": len(gold), "tp": tp}


def main() -> None:
    methods = {"BM25": bm25, "Vector(ruri-v3)": vector, "Hybrid(RRF)": hybrid,
               "Hybrid+Graph展開": hybrid_graph}
    res = {"lookup": {}, "lookup_detail": [], "tasks": {}, "latency_ms": {}}

    # ---- lookup
    for name, fn in methods.items():
        r1 = r5 = mrr = 0.0
        t0 = time.time()
        for item in QA["lookup"]:
            ranked = fn(item["q"], K)
            rank = ranked.index(item["gold"]) + 1 if item["gold"] in ranked else None
            r1 += rank == 1
            r5 += bool(rank and rank <= 5)
            mrr += 1 / rank if rank else 0
            res["lookup_detail"].append({"method": name, "id": item["id"], "rank": rank})
        n = len(QA["lookup"])
        res["latency_ms"][name] = round((time.time() - t0) / n * 1000, 1)
        res["lookup"][name] = {"R@1": round(r1 / n, 3), "R@5": round(r5 / n, 3), "MRR@10": round(mrr / n, 3)}
    if agent:
        r1 = r5 = mrr = 0.0
        calls = []
        for item in QA["lookup"]:
            a = agent["lookup"].get(item["id"], {})
            ranked = [path2uid(p) for p in a.get("top5", [])]
            rank = ranked.index(item["gold"]) + 1 if item["gold"] in ranked else None
            r1 += rank == 1
            r5 += bool(rank and rank <= 5)
            mrr += 1 / rank if rank else 0
            calls.append(a.get("tool_calls", 0))
            res["lookup_detail"].append({"method": "MDエージェント", "id": item["id"], "rank": rank})
        n = len(QA["lookup"])
        res["lookup"]["MDエージェント"] = {"R@1": round(r1 / n, 3), "R@5": round(r5 / n, 3),
                                         "MRR@10": round(mrr / n, 3),
                                         "avg_tool_calls": round(sum(calls) / n, 1)}

    # ---- tasks
    gold = truth()
    task_q = {t["id"]: t["q"] for t in QA["tasks"]}
    for tid, g in gold.items():
        row = {"gold_size": len(g)}
        for name, fn in methods.items():
            row[name] = pr(fn(task_q[tid], K), g)
            row[name + "@|正解|"] = pr(fn(task_q[tid], max(len(g), 1)), g)  # k=正解数（R-precision）
        if tid in GRAPH_TASKS:
            cy, params = GRAPH_TASKS[tid]
            row["Graph(Cypher)"] = pr({r["uid"] for r in q(cy, **params)}, g)
        else:
            row["Graph(Cypher)"] = None
        if agent and tid in agent.get("tasks", {}):
            a = agent["tasks"][tid]
            row["MDエージェント"] = pr({u for u in map(path2uid, a.get("articles", [])) if u}, g) | {
                "tool_calls": a.get("tool_calls")}
        res["tasks"][tid] = row
    res["gold_sets"] = {k: sorted(v) for k, v in gold.items()}

    (ROOT / "results" / "compare.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    print(json.dumps({k: res[k] for k in ("lookup", "latency_ms")}, ensure_ascii=False, indent=1))
    for tid, row in res["tasks"].items():
        print(tid, "gold", row["gold_size"], {m: (v and (v["recall"], v["precision"])) for m, v in row.items() if m != "gold_size"})


if __name__ == "__main__":
    main()
    driver.close()
