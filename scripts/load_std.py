"""標準化レイヤを Neo4j に重ねてロードする（法令レイヤは先に load_neo4j.py で読み込んでおく）.

  GRAPH_DATA=graph_data_std.json python scripts/load_neo4j.py   # 80 法令
  python scripts/load_std.py                                     # このスクリプト

スキーマ（法令レイヤに追加するもの）
  (:Spec {spec_id,name,ministry,common,latest})-[:HAS_VERSION]->(:SpecVersion {key,spec_id,version,ord})
  (:Spec)-[:COVERS]->(:Affair {no,text})-[:BASED_ON]->(:Law)        標準化対象事務（政令の号）と根拠法令
  (:Spec)-[:PRIMARY_LAW]->(:Law)
  (:Requirement {uid,spec_id,req_id,func_name,text,rationale,impl,first_version,last_version,deleted})
      -[:IN_SPEC]->(:Spec)
  (:Requirement)-[:IN_VERSION {impl,change}]->(:SpecVersion)        版ごとの実装区分と改定種別
  (:Requirement)-[:CITES_ARTICLE {raw}]->(:Article)                  要件文中の明示的な条文引用
  (:Business {biz_id,name,external,data_req_version})<-[:IMPLEMENTS_BIZ]-(:Spec)
  (:Business)-[:FLOWS {links,n,api,file}]->(:Business)               業務間のデータ連携（提供元→提供先）
  (:Link {key,link_id,branch,src,dst,func,description,api,file,impl_type,spec_ref,declared_by})-[:REALIZES]->(:Requirement)
  (:DataItem {key,biz_id,item_no,name,type,length,code_id})-[:OF_BIZ]->(:Business)
  (:Link {items})-[:CARRIES]->(:DataItem)                           連携で受け渡すデータ項目
  (:Faq {key,fid,spec_id,faq_version,no,category,question,answer})-[:OF_SPEC]->(:Spec)
      (:Faq)-[:NEXT]->(:Faq)  同じ質問の次の版
"""

from __future__ import annotations

import json
import os
import re
import time
from collections import defaultdict
from pathlib import Path

from neo4j import GraphDatabase

ROOT = Path(__file__).resolve().parent.parent
URI = os.environ.get("NEO4J_URI", "bolt://127.0.0.1:7687")
AUTH = ("neo4j", os.environ.get("NEO4J_PASSWORD", "lawgraph-pass"))

SPEC_BIZ = {
    "jumin": ["001"], "inkan": ["002"], "koseki": ["003"], "fuhyo": ["004"],
    "senkyo": ["005", "006", "007", "008", "009"], "zeimu": ["010", "011", "012", "013", "014", "015", "016"],
    "kenko": ["019"], "jifu": ["020"], "seiho": ["021", "035"], "shogai": ["022"], "kaigo": ["023"],
    "kokuho": ["024"], "kouki": ["025"], "nenkin": ["026"], "jidouteate": ["027"], "kosodate": ["028"],
    "jinkou": ["038"], "kasou": ["039"], "kenshin": ["040"],
    "common_func": ["029", "030", "031", "032", "034", "036", "037"],
}


def vord(v: str) -> int:
    a, b = (v.split(".") + ["0"])[:2]
    return int(a) * 100 + int(b)


def batched(rows, n=2000):
    for i in range(0, len(rows), n):
        yield rows[i: i + n]


def run(d, cypher, rows=None, **p):
    if rows is None:
        d.execute_query(cypher, **p)
        return
    for b in batched(rows):
        d.execute_query(cypher, rows=b, **p)


def main() -> None:
    std = json.loads((ROOT / "graph_std_layer.json").read_text())
    dr = json.loads((ROOT / "graph_datareq.json").read_text())
    t0 = time.time()
    with GraphDatabase.driver(URI, auth=AUTH) as d:
        with d.session() as s:  # 標準化レイヤだけ消して入れ直す（法令レイヤは残す）
            s.run("""MATCH (n) WHERE n:Spec OR n:SpecVersion OR n:Affair OR n:Requirement OR n:Business
                     OR n:Link OR n:DataItem OR n:Faq
                     CALL (n) { DETACH DELETE n } IN TRANSACTIONS OF 5000 ROWS""").consume()
        for stmt in [
            "CREATE CONSTRAINT spec_id IF NOT EXISTS FOR (x:Spec) REQUIRE x.spec_id IS UNIQUE",
            "CREATE CONSTRAINT specver IF NOT EXISTS FOR (x:SpecVersion) REQUIRE x.key IS UNIQUE",
            "CREATE CONSTRAINT affair IF NOT EXISTS FOR (x:Affair) REQUIRE x.no IS UNIQUE",
            "CREATE CONSTRAINT req_uid IF NOT EXISTS FOR (x:Requirement) REQUIRE x.uid IS UNIQUE",
            "CREATE CONSTRAINT biz IF NOT EXISTS FOR (x:Business) REQUIRE x.biz_id IS UNIQUE",
            "CREATE CONSTRAINT link IF NOT EXISTS FOR (x:Link) REQUIRE x.key IS UNIQUE",
            "CREATE CONSTRAINT ditem IF NOT EXISTS FOR (x:DataItem) REQUIRE x.key IS UNIQUE",
            "CREATE CONSTRAINT faq IF NOT EXISTS FOR (x:Faq) REQUIRE x.key IS UNIQUE",
            "CREATE INDEX req_id IF NOT EXISTS FOR (x:Requirement) ON (x.req_id)",
            "CREATE INDEX ditem_name IF NOT EXISTS FOR (x:DataItem) ON (x.name)",
        ]:
            d.execute_query(stmt)

        # --- 仕様書・版・事務
        specs = [s | {"latest": (s["versions"][-1] if s["versions"] else None)} for s in std["specs"]]
        run(d, """UNWIND $rows AS r CREATE (s:Spec {spec_id: r.spec_id, name: r.name, ministry: r.ministry,
                    common: r.common, latest: r.latest})
                  WITH s, r UNWIND r.versions AS v
                  CREATE (s)-[:HAS_VERSION]->(:SpecVersion {key: r.spec_id + '@' + v, spec_id: r.spec_id,
                          version: v})""", specs)
        vers = [{"key": f"{s['spec_id']}@{v}", "ord": vord(v)} for s in specs for v in s["versions"]]
        run(d, "UNWIND $rows AS r MATCH (v:SpecVersion {key: r.key}) SET v.ord = r.ord", vers)
        run(d, """UNWIND $rows AS r CREATE (a:Affair {no: r.no, text: r.text})
                  WITH a, r UNWIND r.laws AS lid MATCH (l:Law {law_id: lid}) MERGE (a)-[:BASED_ON]->(l)""",
            std["affairs"])
        run(d, """UNWIND $rows AS r MATCH (s:Spec {spec_id: r.spec_id})
                  OPTIONAL MATCH (a:Affair {no: r.affair_no}) FOREACH (_ IN CASE WHEN a IS NULL THEN [] ELSE [1] END |
                      MERGE (s)-[:COVERS]->(a))
                  WITH s, r OPTIONAL MATCH (l:Law {law_id: r.primary_law}) FOREACH (_ IN CASE WHEN l IS NULL THEN [] ELSE [1] END |
                      MERGE (s)-[:PRIMARY_LAW]->(l))""", std["specs"])

        # --- 要件
        latest = {s["spec_id"]: s["latest"] for s in specs}
        reqs = [r | {"deleted": r["last_version"] != latest.get(r["spec_id"])} for r in std["requirements"]]
        run(d, """UNWIND $rows AS r MATCH (s:Spec {spec_id: r.spec_id})
                  CREATE (q:Requirement {uid: r.uid, spec_id: r.spec_id, req_id: r.req_id, func_name: r.func_name,
                          text: r.text, rationale: r.rationale, note: r.note, impl: r.impl, sheet: r.sheet,
                          first_version: r.first_version, last_version: r.last_version, deleted: r.deleted})
                  CREATE (q)-[:IN_SPEC]->(s)""", reqs)
        rv = [v | {"key": f"{v['spec_id']}@{v['version']}"} for v in std["req_versions"]]
        run(d, """UNWIND $rows AS r MATCH (q:Requirement {uid: r.uid}), (v:SpecVersion {key: r.key})
                  CREATE (q)-[:IN_VERSION {impl: r.impl, change: r.change, text_hash: r.text_hash}]->(v)""", rv)
        run(d, """UNWIND $rows AS r MATCH (q:Requirement {uid: r.req}), (a:Article {uid: r.article})
                  MERGE (q)-[c:CITES_ARTICLE]->(a) ON CREATE SET c.raw = r.raw""", std["cites"])

        # --- 業務・連携・データ項目
        run(d, """UNWIND $rows AS r CREATE (:Business {biz_id: r.biz_id, name: r.name,
                    external: coalesce(r.external, false), data_req_version: r.data_req_version})""", dr["businesses"])
        sb = [{"spec_id": s, "biz_id": b} for s, bs in SPEC_BIZ.items() for b in bs]
        run(d, """UNWIND $rows AS r MATCH (s:Spec {spec_id: r.spec_id}), (b:Business {biz_id: r.biz_id})
                  MERGE (s)-[:IMPLEMENTS_BIZ]->(b)""", sb)
        biz2spec = {b: s for s, bs in SPEC_BIZ.items() for b in bs}
        links, flows = {}, defaultdict(lambda: {"links": set(), "api": False, "file": False})
        for x in dr["links"]:
            src, dst = (x["owner_biz"], x["counterpart_biz"]) if x["direction"] == "O" else (x["counterpart_biz"], x["owner_biz"])
            key = f"{x['link_id']}|{x['branch']}|{src}|{dst}"
            ref = (x.get("spec_ref") or "").strip()
            # 「0250109/0250368」のように複数の機能IDが入ることがある
            req_uids = [f"{biz2spec[r[:3]]}:{r}" for r in re.findall(r"\d{7}", ref) if r[:3] in biz2spec]
            ln = links.setdefault(key, {"key": key, "link_id": x["link_id"], "branch": x["branch"], "src": src,
                                        "dst": dst, "func": x.get("func_lv1") or "", "description": x.get("description") or "",
                                        "api": bool(x.get("api")), "file": bool(x.get("file")), "reqs": req_uids,
                                        "impl_type": x.get("impl_type") or "", "spec_ref": ref,
                                        "declared_by": []})
            ln["declared_by"].append(f"{x['owner_biz']}:{x['direction']}")
            f = flows[(src, dst)]
            f["links"].add(x["link_id"])
            f["api"] |= bool(x.get("api"))
            f["file"] |= bool(x.get("file"))
        run(d, """UNWIND $rows AS r CREATE (l:Link {key: r.key, link_id: r.link_id, branch: r.branch, src: r.src,
                    dst: r.dst, func: r.func, description: r.description, api: r.api, file: r.file,
                    impl_type: r.impl_type, spec_ref: r.spec_ref, declared_by: r.declared_by})
                  WITH l, r MATCH (a:Business {biz_id: r.src}), (b:Business {biz_id: r.dst})
                  CREATE (a)-[:SENDS]->(l)-[:TO]->(b)
                  WITH l, r UNWIND (CASE WHEN size(r.reqs) = 0 THEN [null] ELSE r.reqs END) AS ru
                  OPTIONAL MATCH (q:Requirement {uid: ru})
                  FOREACH (_ IN CASE WHEN q IS NULL THEN [] ELSE [1] END | MERGE (l)-[:REALIZES]->(q))""",
            list(links.values()))
        fr = [{"src": a, "dst": b, "links": sorted(v["links"]), "n": len(v["links"]), "api": v["api"], "file": v["file"]}
              for (a, b), v in flows.items()]
        run(d, """UNWIND $rows AS r MATCH (a:Business {biz_id: r.src}), (b:Business {biz_id: r.dst})
                  CREATE (a)-[:FLOWS {links: r.links, n: r.n, api: r.api, file: r.file}]->(b)""", fr)
        items = {}
        for x in dr["data_items"]:
            items.setdefault(f"{x['biz_id']}|{x['item_no']}", x | {"key": f"{x['biz_id']}|{x['item_no']}"})
        run(d, """UNWIND $rows AS r MATCH (b:Business {biz_id: r.biz_id})
                  CREATE (i:DataItem {key: r.key, biz_id: r.biz_id, item_no: r.item_no, name: r.name, grp: r.group,
                          type: r.type, length: r.length, code_id: r.code_id, definition: r.definition})
                  CREATE (i)-[:OF_BIZ]->(b)""", list(items.values()))

        # --- 連携が運ぶデータ項目（Output 側の明細）。項目名は Link にも持たせる（項目が基本データリストに無い場合がある）
        li = defaultdict(lambda: {"names": set(), "keys": set()})
        for x in dr["link_items"]:
            k = (x["link_id"], x["branch"], x["counterpart_biz"])
            li[k]["names"].add(x["item_name"])
            li[k]["keys"].add(f"{x['item_biz']}|{x['item_no']}")
        lrows = [{"link_id": a, "branch": b, "dst": c, "names": sorted(v["names"]), "keys": sorted(v["keys"])}
                 for (a, b, c), v in li.items()]
        run(d, """UNWIND $rows AS r MATCH (l:Link {link_id: r.link_id, branch: r.branch, dst: r.dst})
                  SET l.items = r.names
                  WITH l, r UNWIND r.keys AS k MATCH (i:DataItem {key: k}) MERGE (l)-[:CARRIES]->(i)""", lrows)

        # --- FAQ（同じ質問を版でつなぐ）
        faqs = [f | {"key": f"{f['fid']}@{f['faq_version']}"} for f in std["faqs"]]
        run(d, """UNWIND $rows AS r MATCH (s:Spec {spec_id: r.spec_id})
                  MERGE (f:Faq {key: r.key}) ON CREATE SET f.fid = r.fid, f.spec_id = r.spec_id,
                      f.faq_version = r.faq_version, f.no = r.no, f.category = r.category,
                      f.question = r.question, f.answer = r.answer
                  MERGE (f)-[:OF_SPEC]->(s)""", faqs)
        d.execute_query("""MATCH (f:Faq) WHERE f.faq_version IS NOT NULL
            WITH f.fid AS fid, f ORDER BY f.faq_version
            WITH fid, collect(f) AS fs
            UNWIND range(0, size(fs) - 2) AS i
            WITH fs[i] AS a, fs[i + 1] AS b MERGE (a)-[:NEXT]->(b)""")

        d.execute_query("""CREATE FULLTEXT INDEX req_text IF NOT EXISTS
            FOR (q:Requirement) ON EACH [q.text, q.func_name, q.rationale]
            OPTIONS {indexConfig: {`fulltext.analyzer`: 'cjk'}}""")
        d.execute_query("CALL db.awaitIndexes(300)")
        recs, _, _ = d.execute_query("""
            CALL () { MATCH (n) WHERE n:Spec OR n:SpecVersion OR n:Affair OR n:Requirement OR n:Business
                      OR n:Link OR n:DataItem OR n:Faq RETURN labels(n)[0] AS k, count(*) AS c
                      UNION ALL MATCH ()-[r:HAS_VERSION|COVERS|BASED_ON|PRIMARY_LAW|IN_SPEC|IN_VERSION|CITES_ARTICLE|
                      IMPLEMENTS_BIZ|SENDS|TO|REALIZES|FLOWS|OF_BIZ|OF_SPEC|NEXT|CARRIES]->() RETURN type(r) AS k, count(*) AS c }
            RETURN k, c ORDER BY c DESC""")
        for r in recs:
            print(f"{r['k']:15s} {r['c']}")
    print(f"done in {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
