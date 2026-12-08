"""課題 1（機能要件 → 根拠条文）の推定と方式比較、FAQ → 要件の対応づけ.

正解: 要件文中の明示的な条文引用（CITES_ARTICLE）。クエリからは条文番号を除いてある（build_vectors_std.py）。
方式:
  bm25        全 80 法令の条文に全文検索（Neo4j の article_text 索引）
  vector      全 80 法令の条文にベクトル検索
  hybrid      bm25 と vector の RRF
  graph_vec   グラフで候補法令を絞ったベクトル検索
              （仕様書 -COVERS-> 事務 -BASED_ON-> 法令、仕様書 -PRIMARY_LAW-> 法令、およびその施行令・施行規則）
  graph_hyb   グラフで絞った bm25 と vector の RRF
指標: Hit@1 / Hit@5 / Hit@10（正解のどれかが入るか）、MRR@10、候補法令が正解を含む割合（絞り込みの上限）

出力:
  results/std_grounding_eval.json        方式比較
  Neo4j: (:Requirement)-[:GROUNDED_IN {score, rank, method}]->(:Article)   最新版の全要件、上位 3 件
         (:Faq)-[:ABOUT {score, rank}]->(:Requirement)                    FAQ の版に存在した要件から上位 3 件
"""

from __future__ import annotations

import json
import os
import re
import time
from collections import defaultdict
from pathlib import Path

import numpy as np
from neo4j import GraphDatabase

ROOT = Path(__file__).resolve().parent.parent
VEC = ROOT / "eval_std" / "vec"
driver = GraphDatabase.driver(os.environ.get("NEO4J_URI", "bolt://127.0.0.1:7687"),
                              auth=("neo4j", os.environ.get("NEO4J_PASSWORD", "lawgraph-pass")))
LUCENE = re.compile(r'[+\-&|!(){}\[\]^"~*?:\\/？、。「」（）・→【】『』〔〕]')
K = 10


def q(cy, **p):
    recs, _, _ = driver.execute_query(cy, **p)
    return [r.data() for r in recs]


chunks = json.loads((VEC / "art_chunks.json").read_text())
art_emb = np.load(VEC / "art_emb.npy")
chunk_uid = np.array([c["uid"] for c in chunks])
chunk_law = np.array([c["uid"].split("#")[0] for c in chunks])
req_ids = json.loads((VEC / "req_ids.json").read_text())
req_emb = np.load(VEC / "req_emb.npy")
req_idx = {u: i for i, u in enumerate(req_ids)}


def top_articles(sims: np.ndarray, mask: np.ndarray | None, k: int) -> list[tuple[str, float]]:
    if mask is not None:
        sims = np.where(mask, sims, -1.0)
    out, seen = [], set()
    for i in np.argsort(-sims):
        if sims[i] <= -1.0:
            break
        u = chunk_uid[i]
        if u not in seen:
            seen.add(u)
            out.append((u, float(sims[i])))
            if len(out) == k:
                break
    return out


def bm25(text: str, laws: list[str] | None, k: int) -> list[str]:
    t = LUCENE.sub(" ", text)[:300].strip()
    if not t:
        return []
    rows = q("""CALL db.index.fulltext.queryNodes('article_text', $t) YIELD node, score
                WITH node WHERE $laws IS NULL OR node.law_id IN $laws
                RETURN node.uid AS uid LIMIT $k""", t=t, laws=laws, k=k)
    return [r["uid"] for r in rows]


def rrf(*lists: list[str], k: int = K) -> list[str]:
    s: dict[str, float] = {}
    for lst in lists:
        for r, u in enumerate(lst):
            s[u] = s.get(u, 0) + 1 / (60 + r + 1)
    return sorted(s, key=lambda u: -s[u])[:k]


def spec_laws() -> dict[str, list[str]]:
    """グラフで、仕様書ごとの候補法令を引く."""
    rows = q("""MATCH (s:Spec)
        OPTIONAL MATCH (s)-[:COVERS]->(:Affair)-[:BASED_ON]->(l1:Law)
        OPTIONAL MATCH (s)-[:PRIMARY_LAW]->(l2:Law)
        WITH s, collect(DISTINCT l1) + collect(DISTINCT l2) AS base
        UNWIND (CASE WHEN size(base) = 0 THEN [null] ELSE base END) AS l
        OPTIONAL MATCH (sub:Law)-[:IMPLEMENTS]->(l)
        WITH s, collect(DISTINCT l.law_id) + collect(DISTINCT sub.law_id) AS ids
        RETURN s.spec_id AS spec, [x IN ids WHERE x IS NOT NULL] AS laws""")
    return {r["spec"]: sorted(set(r["laws"])) for r in rows}


def metrics(ranked: list[str], gold: set[str]) -> dict:
    rr = next((1 / (i + 1) for i, u in enumerate(ranked[:K]) if u in gold), 0.0)
    return {"hit1": float(any(u in gold for u in ranked[:1])), "hit5": float(any(u in gold for u in ranked[:5])),
            "hit10": float(any(u in gold for u in ranked[:10])), "mrr": rr}


def main() -> None:
    t0 = time.time()
    cand = spec_laws()
    gold = defaultdict(set)
    for r in q("""MATCH (r:Requirement)-[:CITES_ARTICLE]->(a:Article)
                  RETURN r.uid AS uid, r.spec_id AS spec, r.text AS text, r.func_name AS fn, a.uid AS art"""):
        gold[(r["uid"], r["spec"], r["fn"] or "", r["text"])].add(r["art"])
    from build_vectors_std import req_text  # 条文番号を除いたクエリ
    methods = ["bm25", "vector", "hybrid", "graph_vec", "graph_hyb"]
    res = {m: [] for m in methods}
    per_q = []
    cover = []
    for (uid, spec, fn, text), g in gold.items():
        qtext = req_text({"func_name": fn, "text": text})
        qv = req_emb[req_idx[uid]]
        sims = art_emb @ qv
        laws = cand.get(spec, [])
        mask = np.isin(chunk_law, laws) if laws else None
        ranked = {
            "bm25": bm25(qtext, None, K),
            "vector": [u for u, _ in top_articles(sims, None, K)],
        }
        ranked["hybrid"] = rrf(bm25(qtext, None, 50), [u for u, _ in top_articles(sims, None, 50)])
        ranked["graph_vec"] = [u for u, _ in top_articles(sims, mask, K)]
        ranked["graph_hyb"] = rrf(bm25(qtext, laws or None, 50), [u for u, _ in top_articles(sims, mask, 50)])
        for m in methods:
            res[m].append(metrics(ranked[m], g))
        cover.append(float(any(a.split("#")[0] in laws for a in g)))
        per_q.append({"uid": uid, "spec": spec, "gold": sorted(g), **{m: ranked[m][:5] for m in methods}})
    summary = {m: {k: round(float(np.mean([x[k] for x in v])), 3) for k in ("hit1", "hit5", "hit10", "mrr")}
               for m, v in res.items()}
    by_spec = defaultdict(lambda: defaultdict(list))
    for pq, i in zip(per_q, range(len(per_q))):
        for m in ("hybrid", "graph_hyb"):
            by_spec[pq["spec"]][m].append(res[m][i]["hit5"])
    out = {"n_queries": len(per_q), "n_gold_edges": sum(len(g) for g in gold.values()),
           "candidate_law_coverage": round(float(np.mean(cover)), 3),
           "candidate_laws_per_spec": {k: len(v) for k, v in cand.items()},
           "summary": summary,
           "hit5_by_spec": {s: {m: [round(float(np.mean(v)), 2), len(v)] for m, v in d.items()} for s, d in by_spec.items()},
           "examples": per_q[:40]}
    (ROOT / "results").mkdir(exist_ok=True)
    (ROOT / "results/std_grounding_eval.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(json.dumps({k: out[k] for k in ("n_queries", "n_gold_edges", "candidate_law_coverage", "summary")},
                     ensure_ascii=False, indent=1))
    print(f"eval {time.time() - t0:.0f}s")

    # --- 最新版の全要件に推定根拠を付ける（グラフで絞ったベクトル検索、上位 3 件）
    reqs = q("MATCH (r:Requirement) WHERE NOT r.deleted RETURN r.uid AS uid, r.spec_id AS spec")
    rows = []
    for r in reqs:
        laws = cand.get(r["spec"], [])
        if not laws or r["uid"] not in req_idx:
            continue
        sims = art_emb @ req_emb[req_idx[r["uid"]]]
        for rank, (u, s) in enumerate(top_articles(sims, np.isin(chunk_law, laws), 3), 1):
            rows.append({"req": r["uid"], "art": u, "score": round(s, 4), "rank": rank})
    q("MATCH ()-[g:GROUNDED_IN]->() DELETE g")
    for i in range(0, len(rows), 5000):
        q("""UNWIND $rows AS r MATCH (q:Requirement {uid: r.req}), (a:Article {uid: r.art})
             CREATE (q)-[:GROUNDED_IN {score: r.score, rank: r.rank, method: 'graph_vec'}]->(a)""", rows=rows[i:i + 5000])
    print("GROUNDED_IN", len(rows), f"{time.time() - t0:.0f}s")

    # --- FAQ → 要件（FAQ の版に存在した、同じ仕様書の要件から）
    faq_ids = json.loads((VEC / "faq_ids.json").read_text())
    faq_emb = np.load(VEC / "faq_emb.npy")
    present = defaultdict(list)  # (spec, version) -> [req uid]
    for r in q("""MATCH (r:Requirement)-[:IN_VERSION]->(v:SpecVersion) RETURN v.spec_id AS s, v.version AS v, r.uid AS u"""):
        present[(r["s"], r["v"])].append(r["u"])
    latest = {r["s"]: r["v"] for r in q("MATCH (s:Spec) RETURN s.spec_id AS s, s.latest AS v")}
    about = []
    for key, fv in zip(faq_ids, faq_emb):
        fid, ver = key.rsplit("@", 1)
        spec = fid.split(":")[0]
        pool = present.get((spec, ver)) or present.get((spec, latest.get(spec)), [])
        pool = [u for u in pool if u in req_idx]
        if not pool:
            continue
        idx = np.array([req_idx[u] for u in pool])
        sims = req_emb[idx] @ fv
        for rank, j in enumerate(np.argsort(-sims)[:3], 1):
            about.append({"faq": key, "req": pool[j], "score": round(float(sims[j]), 4), "rank": rank})
    q("MATCH ()-[a:ABOUT]->() DELETE a")
    for i in range(0, len(about), 5000):
        q("""UNWIND $rows AS r MATCH (f:Faq {key: r.faq}), (q:Requirement {uid: r.req})
             CREATE (f)-[:ABOUT {score: r.score, rank: r.rank}]->(q)""", rows=about[i:i + 5000])
    print("ABOUT", len(about), f"{time.time() - t0:.0f}s")
    (ROOT / "results/std_faq_links.json").write_text(json.dumps(about, ensure_ascii=False))


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(ROOT / "scripts"))
    main()
