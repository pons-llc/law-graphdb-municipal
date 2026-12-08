"""標準化課題の方式比較: グラフ（Cypher）/ RAG（BM25）/ MD エージェント.

課題（eval_std/qa.json に書き出す）は列挙・多段の 8 問。正解は Neo4j を使わず、元の抽出 JSON
（graph_std_layer.json, graph_datareq.json）と政令 XML から直接計算する。
- graph: 課題ごとの Cypher
- rag:   kb_spec/ の表の 1 行を 1 文書とし、文字 bigram の BM25 で上位 10 行を取り、行が示す答え（業務ID・機能ID など）を
         すべて正しく読み取れたと仮定して答えにする（RAG に有利な仮定）
- agent: eval_std/agent_answers.json（Sonnet のサブエージェントが kb_spec/ ほかを grep して答えたもの）があれば採点

usage: python scripts/eval_compare_std.py   -> eval_std/qa.json, results/std_compare.json
"""

from __future__ import annotations

import json
import math
import re
import time
from collections import Counter, defaultdict
from pathlib import Path

import sys

from neo4j import GraphDatabase

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
driver = GraphDatabase.driver("bolt://127.0.0.1:7687", auth=("neo4j", "lawgraph-pass"))
K = 10


def q(cy, **p):
    recs, _, _ = driver.execute_query(cy, **p)
    return [r.data() for r in recs]


std = json.loads((ROOT / "graph_std_layer.json").read_text())
dr = json.loads((ROOT / "graph_datareq.json").read_text())
INTERNAL = {b["biz_id"] for b in dr["businesses"] if not b.get("external")}
REQ = {r["uid"]: r for r in std["requirements"]}
JUKI = "342AC0000000081"


# ------------------------------------------------------------------ 正解（元データから直接）
def gold() -> dict[str, set[str]]:
    g = {}
    g["T1"] = {x["counterpart_biz"] for x in dr["links"] if x["owner_biz"] == "001" and x["direction"] == "O"} | \
              {x["owner_biz"] for x in dr["links"] if x["counterpart_biz"] == "001" and x["direction"] == "I"}
    g["T1"] = {b for b in g["T1"] if b in INTERNAL and b != "001"}
    g["T2"] = {str(a["no"]) for a in std["affairs"] if JUKI in a["laws"]}
    g["T3"] = {REQ[v["uid"]]["req_id"] for v in std["req_versions"]
               if v["spec_id"] == "jumin" and v["version"] == "6.0" and v["change"] == "修正"}
    fz = defaultdict(set)
    for f in std["faqs"]:
        if f["spec_id"] == "zeimu":
            fz[f["faq_version"]].add(f["fid"])
    g["T4"] = {f["no"] for f in std["faqs"] if f["spec_id"] == "zeimu" and f["faq_version"] == "5.0"
               and f["fid"] not in fz["4.1"]}
    g["T5"] = {x["biz_id"] for x in dr["data_items"] if "旧氏" in x["name"]}
    g["T6"] = {x["counterpart_biz"] for x in dr["link_items"]
               if x["link_id"].startswith("003") and re.search("振り仮名|フリガナ", x["item_name"])
               and x["counterpart_biz"] in INTERNAL and x["counterpart_biz"] != "003"}
    g["T7"] = {r["spec_id"] for r in std["requirements"]
               if re.search(r"戸籍法(施行規則)?第[0-9０-９〇一二三四五六七八九十百千]+条", r["text"] + r["rationale"] + r["note"])}
    latest = {s["spec_id"]: s["versions"][-1] for s in std["specs"] if s["versions"]}
    live = {r["req_id"] for r in std["requirements"] if r["last_version"] == latest.get(r["spec_id"])}
    from load_std import SPEC_BIZ
    has_spec = {b for bs in SPEC_BIZ.values() for b in bs}
    g["T8"] = {ref for x in dr["links"] for ref in re.findall(r"\d{7}", x.get("spec_ref") or "")
               if ref[:3] in has_spec and ref not in live}
    return g


TASKS = [
    {"id": "T1", "unit": "業務ID", "q": "住民基本台帳（業務ID 001）からデータを受け取る業務（外部システムを除く）をすべて挙げてください。"},
    {"id": "T2", "unit": "政令の号", "q": "住民基本台帳法を根拠法令に含む標準化対象事務（標準化対象事務を定める政令の号）をすべて挙げてください。"},
    {"id": "T3", "unit": "機能ID", "q": "住民記録システム標準仕様書 第6.0版で、改定種別が「修正」の機能IDをすべて挙げてください。"},
    {"id": "T4", "unit": "FAQ No.", "q": "税務システム標準仕様書の FAQ で、第5.0版に新たに加わった質問（第4.1版の FAQ に無い質問）の No. をすべて挙げてください。"},
    {"id": "T5", "unit": "業務ID", "q": "基本データリストに、項目名に「旧氏」を含むデータ項目を持つ業務をすべて挙げてください。"},
    {"id": "T6", "unit": "業務ID", "q": "戸籍（業務ID 003）が提供する連携のうち、振り仮名（フリガナ）を含む項目を受け渡すものの受取業務（外部システムを除く）をすべて挙げてください。"},
    {"id": "T7", "unit": "仕様書", "q": "要件の本文・考え方・備考で、戸籍法または戸籍法施行規則の条文を明示的に引用している標準仕様書をすべて挙げてください（spec_id で）。"},
    {"id": "T8", "unit": "機能ID", "q": "データ要件・連携要件の連携の「標準仕様書関連箇所」に書かれた機能IDのうち、参照先の業務の標準仕様書（最新版）に存在しないものをすべて挙げてください（就学 017・018 は仕様書が無いので除く）。"},
]

GRAPH = {
    "T1": """MATCH (:Business {biz_id: '001'})-[:FLOWS]->(b:Business) WHERE NOT b.external AND b.biz_id <> '001'
             RETURN collect(DISTINCT b.biz_id) AS a""",
    "T2": """MATCH (:Law {law_id: '342AC0000000081'})<-[:BASED_ON]-(x:Affair) RETURN collect(toString(x.no)) AS a""",
    "T3": """MATCH (r:Requirement)-[v:IN_VERSION {change: '修正'}]->(:SpecVersion {key: 'jumin@6.0'})
             RETURN collect(DISTINCT r.req_id) AS a""",
    "T4": """MATCH (f:Faq {spec_id: 'zeimu', faq_version: '5.0'})
             WHERE NOT EXISTS { MATCH (:Faq {spec_id: 'zeimu', faq_version: '4.1', fid: f.fid}) }
             RETURN collect(f.no) AS a""",
    "T5": """MATCH (i:DataItem)-[:OF_BIZ]->(b:Business) WHERE i.name CONTAINS '旧氏' RETURN collect(DISTINCT b.biz_id) AS a""",
    "T6": """MATCH (:Business {biz_id: '003'})-[:SENDS]->(k:Link)-[:TO]->(b:Business)
             WHERE k.link_id STARTS WITH '003' AND NOT b.external AND b.biz_id <> '003'
               AND any(x IN coalesce(k.items, []) WHERE x =~ '.*(振り仮名|フリガナ).*')
             RETURN collect(DISTINCT b.biz_id) AS a""",
    "T7": """MATCH (l:Law) WHERE l.title IN ['戸籍法', '戸籍法施行規則']
             MATCH (l)-[:HAS_ARTICLE]->(:Article)<-[:CITES_ARTICLE]-(:Requirement)-[:IN_SPEC]->(s:Spec)
             RETURN collect(DISTINCT s.spec_id) AS a""",
    "T8": """MATCH (k:Link) WHERE k.spec_ref =~ '.*\\d{7}.*'
             UNWIND [x IN split(replace(k.spec_ref, ' ', ''), '/') WHERE x =~ '\\d{7}'] AS ref
             MATCH (:Business {biz_id: substring(ref, 0, 3)})<-[:IMPLEMENTS_BIZ]-(:Spec)
             WHERE NOT EXISTS { MATCH (r:Requirement {req_id: ref}) WHERE NOT r.deleted }
             RETURN collect(DISTINCT ref) AS a""",
}


# ------------------------------------------------------------------ RAG（bigram BM25 over kb_spec rows）
def rows_corpus() -> list[dict]:
    docs = []
    for p in sorted((ROOT / "kb_spec").rglob("*.md")):
        rel = p.relative_to(ROOT / "kb_spec").as_posix()
        title = p.read_text().split("\n", 1)[0]
        for line in p.read_text().split("\n"):
            if line.startswith("| ") and not line.startswith("|---") and not re.match(r"\| (機能ID|連携ID|項目番号|No\.|号) \|", line):
                docs.append({"file": rel, "title": title, "text": line})
    return docs


def bigrams(s: str) -> list[str]:
    s = re.sub(r"[\s|｜]", "", s)
    return [s[i:i + 2] for i in range(len(s) - 1)]


class BM25:
    def __init__(self, docs):
        self.docs = docs
        self.tf = [Counter(bigrams(d["title"] + d["text"])) for d in docs]
        self.len = [sum(t.values()) for t in self.tf]
        self.avg = sum(self.len) / len(self.len)
        df = Counter()
        for t in self.tf:
            df.update(t.keys())
        n = len(docs)
        self.idf = {w: math.log(1 + (n - c + 0.5) / (c + 0.5)) for w, c in df.items()}
        self.inv = defaultdict(list)
        for i, t in enumerate(self.tf):
            for w in t:
                self.inv[w].append(i)

    def search(self, query: str, k: int) -> list[dict]:
        sc = defaultdict(float)
        for w in set(bigrams(query)):
            idf = self.idf.get(w)
            if not idf:
                continue
            for i in self.inv[w]:
                f = self.tf[i][w]
                sc[i] += idf * f * 2.2 / (f + 1.2 * (0.25 + 0.75 * self.len[i] / self.avg))
        return [self.docs[i] for i in sorted(sc, key=lambda i: -sc[i])[:k]]


def read_units(tid: str, d: dict) -> set[str]:
    """取り出した行から、課題の答えの単位を読み取る（読み取りは完全にできたと仮定）."""
    cells = [c.strip() for c in d["text"].strip("|").split("|")]
    f, t = d["file"], d["text"]
    if tid in ("T1", "T6") and f.startswith("datareq/"):
        owner = f.split("/")[1][:3]
        m = re.match(r"(\d{3})", cells[3]) if len(cells) > 3 else None
        if not m:
            return set()
        cp, direction = m.group(1), cells[2]
        if tid == "T1" and ((owner == "001" and direction == "O") or (cp == "001" and direction == "I")):
            return {cp if owner == "001" else owner} - {"001"}
        if tid == "T6" and owner == "003" and direction == "O" and re.search("振り仮名|フリガナ", t):
            return {cp} - {"003"}
    if tid == "T2" and f == "affairs.md" and "住民基本台帳法" in cells[2] if len(cells) > 2 else False:
        return {cells[0]}
    if tid == "T3" and f == "specs/jumin/6.0.md" and cells[1] == "修正":
        return {cells[0]}
    if tid == "T4" and f == "faq/zeimu_5.0.md":
        return {cells[0]}  # 4.1 との比較はできない（1 行だけでは新旧がわからない）ので、5.0 の行は全部答えにする
    if tid == "T5" and f.startswith("datareq/") and "旧氏" in (cells[1] if len(cells) > 1 else ""):
        return {f.split("/")[1][:3]}
    if tid == "T7" and f.startswith("specs/") and re.search(r"戸籍法(施行規則)?第", t):
        return {f.split("/")[1]}
    if tid == "T8" and f.startswith("datareq/"):
        return set(re.findall(r"\d{7}", cells[6])) if len(cells) > 6 else set()  # 関連箇所の機能ID（存在確認はできない）
    return set()


def pr(found: set[str], g: set[str]) -> dict:
    tp = len(found & g)
    return {"recall": round(tp / len(g), 3) if g else None, "precision": round(tp / len(found), 3) if found else None,
            "n_found": len(found), "n_gold": len(g)}


def main() -> None:
    G = gold()
    (ROOT / "eval_std").mkdir(exist_ok=True)
    (ROOT / "eval_std" / "qa.json").write_text(json.dumps(
        {"tasks": [t | {"gold": sorted(G[t["id"]])} for t in TASKS]}, ensure_ascii=False, indent=1))
    res = {}
    t0 = time.time()
    for t in TASKS:
        s = time.time()
        a = set(map(str, q(GRAPH[t["id"]])[0]["a"]))
        res.setdefault(t["id"], {})["graph"] = pr(a, G[t["id"]]) | {"ms": round(1000 * (time.time() - s), 1)}
    print(f"graph done {time.time() - t0:.1f}s")
    docs = rows_corpus()
    bm = BM25(docs)
    print(f"rag corpus rows={len(docs)} built {time.time() - t0:.0f}s")
    for t in TASKS:
        for k in (K, len(G[t["id"]]) or K):
            s = time.time()
            hits = bm.search(t["q"], k)
            found = set().union(*(read_units(t["id"], d) for d in hits)) if hits else set()
            key = "rag_top10" if k == K else "rag_topN"
            res[t["id"]][key] = pr(found, G[t["id"]]) | {"k": k, "ms": round(1000 * (time.time() - s), 1)}
    ap = ROOT / "eval_std" / "agent_answers.json"
    if ap.exists():
        ans = json.loads(ap.read_text())
        for t in TASKS:
            a = ans.get("answers", {}).get(t["id"])
            if a is not None:
                res[t["id"]]["agent"] = pr({str(x) for x in a}, G[t["id"]])
        res["_agent_meta"] = ans.get("meta", {})
    out = {"tasks": {t["id"]: t["q"] for t in TASKS}, "gold_sizes": {k: len(v) for k, v in G.items()}, "results": res}
    (ROOT / "results" / "std_compare.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    for tid in G:
        print(tid, len(G[tid]), {m: (v.get("recall"), v.get("precision")) for m, v in res[tid].items()})


if __name__ == "__main__":
    main()
