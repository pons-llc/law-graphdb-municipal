"""ad-hoc Cypher runner: python scripts/q.py "MATCH ... RETURN ..." """
import sys
from neo4j import GraphDatabase
with GraphDatabase.driver("bolt://127.0.0.1:7687", auth=("neo4j", "lawgraph-pass")) as d:
    for q in sys.argv[1:]:
        recs, _, _ = d.execute_query(q)
        for r in recs[:40]:
            print(" | ".join(str(v)[:110] for v in r.values()))
        print("---", len(recs), "rows")
