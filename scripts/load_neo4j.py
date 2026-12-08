"""graph_data.json を Neo4j にロードする.

スキーマ
  (:Domain {name})-[:INCLUDES]->(:Law {law_id,title,abbrev,category,...})
  (:Law)-[:HAS_DIVISION]->(:Division {title,depth})-[:HAS_DIVISION]->(:Division)
  (:Division|Law)-[:CONTAINS]->(:Article {uid,law_id,num,label,caption,text,chars})
  (:Law)-[:HAS_ARTICLE]->(:Article)                         ※ 直接参照用ショートカット
  (:Article)-[:REFERS_TO]->(:Article)                        同一法令内参照 (law2markdown)
  (:Article)-[:CITES {raw}]->(:Article)                      法令横断引用 (追加抽出)
  (:Article)-[:CITES_LAW]->(:ExternalLaw {title,law_num})    未収録法令への引用
  (:Law)-[:IMPLEMENTS]->(:Law)                               施行令→本法
  (:Article)-[:DEFINES {definition,scope}]->(:Term {name})
  (:Article)-[:DELEGATES {para,sentence}]->(:DelegationType {name: 条例|規則|政令|省令})
  (:Article)-[:ASSIGNS {modality,para,sentence}]->(:Actor {name,local_gov})
  (:Article)-[:HAS_PERIOD {text,days,kind,sentence}]->(:Period {text})

usage: python scripts/load_neo4j.py   (NEO4J_URI / NEO4J_PASSWORD で接続先変更可)
       GRAPH_DATA=graph_data_std.json python scripts/load_neo4j.py   標準化調査用の 80 法令
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from neo4j import GraphDatabase

ROOT = Path(__file__).resolve().parent.parent
URI = os.environ.get("NEO4J_URI", "bolt://127.0.0.1:7687")
AUTH = ("neo4j", os.environ.get("NEO4J_PASSWORD", "lawgraph-pass"))


def batched(rows, n=2000):
    for i in range(0, len(rows), n):
        yield rows[i : i + n]


def run(driver, cypher, rows=None, **params):
    if rows is None:
        driver.execute_query(cypher, **params)
        return
    for b in batched(rows):
        driver.execute_query(cypher, rows=b, **params)


def main() -> None:
    g = json.loads((ROOT / os.environ.get("GRAPH_DATA", "graph_data.json")).read_text())
    t0 = time.time()
    with GraphDatabase.driver(URI, auth=AUTH) as d:
        print("clearing...")
        with d.session() as s:  # CALL {} IN TRANSACTIONS は auto-commit トランザクションが必要
            s.run("MATCH (n) CALL (n) { DETACH DELETE n } IN TRANSACTIONS OF 5000 ROWS").consume()
            for idx in s.run("SHOW INDEXES YIELD name, type WHERE type = 'FULLTEXT' RETURN name"):
                s.run(f"DROP INDEX {idx['name']}").consume()
        for stmt in [
            "CREATE CONSTRAINT law_id IF NOT EXISTS FOR (l:Law) REQUIRE l.law_id IS UNIQUE",
            "CREATE CONSTRAINT art_uid IF NOT EXISTS FOR (a:Article) REQUIRE a.uid IS UNIQUE",
            "CREATE CONSTRAINT div_id IF NOT EXISTS FOR (v:Division) REQUIRE v.id IS UNIQUE",
            "CREATE CONSTRAINT term IF NOT EXISTS FOR (t:Term) REQUIRE t.name IS UNIQUE",
            "CREATE CONSTRAINT actor IF NOT EXISTS FOR (a:Actor) REQUIRE a.name IS UNIQUE",
            "CREATE CONSTRAINT ext IF NOT EXISTS FOR (e:ExternalLaw) REQUIRE e.title IS UNIQUE",
            "CREATE CONSTRAINT period IF NOT EXISTS FOR (p:Period) REQUIRE p.text IS UNIQUE",
            "CREATE CONSTRAINT dom IF NOT EXISTS FOR (x:Domain) REQUIRE x.name IS UNIQUE",
            "CREATE CONSTRAINT dtype IF NOT EXISTS FOR (x:DelegationType) REQUIRE x.name IS UNIQUE",
        ]:
            d.execute_query(stmt)

        run(d, """UNWIND $rows AS r
            MERGE (dm:Domain {name: r.domain})
            CREATE (l:Law {law_id: r.law_id, title: r.title, abbrev: r.abbrev, law_num: r.law_num,
                    law_type: r.law_type, category: r.category, domain: r.domain,
                    promulgation_date: date(r.promulgation_date),
                    last_amendment_enforced: CASE WHEN r.amendment_enforcement_date IS NULL
                        OR r.amendment_enforcement_date = '' THEN null
                        ELSE date(r.amendment_enforcement_date) END,
                    last_amendment_law: r.amendment_law_title})
            MERGE (dm)-[:INCLUDES]->(l)""", g["laws"])
        d.execute_query("""MATCH (l:Law) WHERE l.title ENDS WITH '施行令'
            MATCH (p:Law {title: substring(l.title, 0, size(l.title) - 3)})
            MERGE (l)-[:IMPLEMENTS]->(p)""")
        d.execute_query("""MATCH (l:Law) WHERE l.title ENDS WITH '施行規則'
            MATCH (p:Law {title: substring(l.title, 0, size(l.title) - 4)})
            MERGE (l)-[:IMPLEMENTS]->(p)""")

        divs = sorted(g["divisions"], key=lambda x: x["depth"])
        run(d, "UNWIND $rows AS r CREATE (:Division {id: r.id, law_id: r.law_id, title: r.title, depth: r.depth})", divs)
        run(d, """UNWIND $rows AS r MATCH (c:Division {id: r.id})
            CALL (r, c) {
              WITH r, c WHERE r.parent STARTS WITH 'LAW:'
              MATCH (l:Law {law_id: substring(r.parent, 4)}) MERGE (l)-[:HAS_DIVISION]->(c)
              UNION
              WITH r, c WHERE NOT r.parent STARTS WITH 'LAW:'
              MATCH (p:Division {id: r.parent}) MERGE (p)-[:HAS_DIVISION]->(c)
            }""", divs)

        run(d, """UNWIND $rows AS r
            MATCH (l:Law {law_id: r.law_id})
            CREATE (a:Article {uid: r.uid, law_id: r.law_id, num: r.num, label: r.label,
                    caption: r.caption, hierarchy_path: r.hierarchy_path, text: r.text,
                    chars: r.chars, file: r.file, law_title: l.title})
            CREATE (l)-[:HAS_ARTICLE]->(a)
            WITH r, a
            OPTIONAL MATCH (v:Division {id: r.division})
            FOREACH (_ IN CASE WHEN v IS NULL THEN [] ELSE [1] END | MERGE (v)-[:CONTAINS]->(a))""",
            g["articles"])

        run(d, """UNWIND $rows AS r MATCH (s:Article {uid: r.src}), (t:Article {uid: r.dst})
            MERGE (s)-[:REFERS_TO]->(t)""", g["intra"])
        run(d, """UNWIND $rows AS r MATCH (s:Article {uid: r.src}), (t:Article {uid: r.dst})
            MERGE (s)-[c:CITES]->(t) ON CREATE SET c.raw = r.raw, c.via = r.via""", g["cross"])
        run(d, "UNWIND $rows AS r MERGE (:ExternalLaw {title: r.title, law_num: r.law_num})", g["ext_laws"])
        run(d, """UNWIND $rows AS r MATCH (s:Article {uid: r.src}), (e:ExternalLaw {title: r.title})
            MERGE (s)-[:CITES_LAW]->(e)""", g["ext_cites"])
        run(d, """UNWIND $rows AS r MATCH (s:Article {uid: r.src})
            MERGE (t:Term {name: r.term})
            CREATE (s)-[:DEFINES {definition: r.definition, scope: r.scope}]->(t)""", g["defines"])
        run(d, """UNWIND $rows AS r MATCH (s:Article {uid: r.src})
            MERGE (t:DelegationType {name: r.type})
            CREATE (s)-[:DELEGATES {para: r.para, sentence: r.sentence}]->(t)""", g["delegations"])
        run(d, """UNWIND $rows AS r MATCH (s:Article {uid: r.src})
            MERGE (a:Actor {name: r.actor}) ON CREATE SET a.local_gov = r.local_gov
            CREATE (s)-[:ASSIGNS {modality: r.modality, para: r.para, sentence: r.sentence}]->(a)""",
            g["duties"])
        run(d, """UNWIND $rows AS r MATCH (s:Article {uid: r.src})
            MERGE (p:Period {text: r.text}) ON CREATE SET p.days = r.days, p.kind = r.kind
            CREATE (s)-[:HAS_PERIOD {para: r.para, sentence: r.sentence}]->(p)""", g["periods"])

        # 日本語全文検索 (CJK bigram アナライザ)
        d.execute_query("""CREATE FULLTEXT INDEX article_text IF NOT EXISTS
            FOR (a:Article) ON EACH [a.text, a.caption, a.law_title]
            OPTIONS {indexConfig: {`fulltext.analyzer`: 'cjk'}}""")
        d.execute_query("CALL db.awaitIndexes(300)")

        recs, _, _ = d.execute_query("""
            CALL () { MATCH (n) RETURN labels(n)[0] AS k, count(*) AS c
                      UNION ALL MATCH ()-[r]->() RETURN type(r) AS k, count(*) AS c }
            RETURN k, c ORDER BY c DESC""")
        for r in recs:
            print(f"{r['k']:15s} {r['c']}")
    print(f"done in {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
