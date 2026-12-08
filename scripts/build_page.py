"""公開用レポートページ (results/report.html) を結果ファイルと Neo4j から生成する.

全ての数値は results/compare.json, results/summary.json, および Neo4j へのクエリ結果から埋め込む（手入力しない）。
usage: python scripts/build_page.py
"""

from __future__ import annotations

import json
import time
from html import escape as E
from pathlib import Path

from neo4j import GraphDatabase

ROOT = Path(__file__).resolve().parent.parent
C = json.loads((ROOT / "results" / "compare.json").read_text())
S = json.loads((ROOT / "results" / "summary.json").read_text())
QA = json.loads((ROOT / "eval" / "qa.json").read_text())
driver = GraphDatabase.driver("bolt://127.0.0.1:7687", auth=("neo4j", "lawgraph-pass"))

# サブエージェント実行の実測値（タスク完了通知の usage より）
AGENT_COST = {"tokens": 83879, "tool_calls": 16, "seconds": 152}
EMBED_SECONDS, CHUNKS = 332, 13236


def q(cy, **p):
    return [r.data() for r in driver.execute_query(cy, **p)[0]]


def pct(x):
    return "—" if x is None else f"{round(x * 100)}%"


# ------------------------------------------------------------ 計測: グラフ課題クエリの応答時間
T252 = "322AC0000000067#252_19"
graph_q = {
    "T1": ("MATCH (s:Article)-[:REFERS_TO|CITES]->(:Article {uid:$u}) RETURN count(DISTINCT s) AS n", {"u": T252}),
    "T2": ("MATCH (:Law {law_id:'409AC0000000123'})-[:HAS_ARTICLE]->(a)-[:DELEGATES]->(:DelegationType {name:'条例'}) RETURN count(DISTINCT a) AS n", {}),
    "T4": ("MATCH (s:Article)-[:REFERS_TO|CITES*1..2]->(:Article {uid:$u}) WHERE s.uid<>$u RETURN count(DISTINCT s) AS n", {"u": T252}),
}
lat = []
for cy, p in graph_q.values():
    q(cy, **p)
    t0 = time.perf_counter()
    for _ in range(5):
        q(cy, **p)
    lat.append((time.perf_counter() - t0) / 5 * 1000)
GRAPH_MS = round(sum(lat) / len(lat), 1)

# ------------------------------------------------------------ 比較マトリクス
METHODS = [
    ("BM25", "全文検索（BM25・CJK bigram）"),
    ("Vector(ruri-v3)", "ベクトルRAG（ruri-v3-130m）"),
    ("Hybrid(RRF)", "ハイブリッド（BM25+ベクトル, RRF）"),
    ("Hybrid+Graph展開", "ハイブリッド上位3件＋グラフ近傍"),
    ("Graph(Cypher)", "グラフDB（Cypherで構造照会）"),
    ("MDエージェント", "MDのままのエージェント検索（grep＋law2md query）"),
]
TASKS = QA["tasks"]
TASK_SHORT = {"T1": "252条の19の被参照を列挙", "T2": "介護保険法の条例委任を列挙", "T3": "14日以内の届出を列挙",
              "T4": "2段階の改正影響", "T5": "「本人」定義の比較", "T6": "災害手続の根拠連鎖"}


def cell(v, note=""):
    if v is None:
        return '<td class="hm na" data-v="">—</td>'
    a = round(v * 100)
    hi = " hi" if v >= 0.55 else ""
    return f'<td class="hm{hi}" style="--v:{v:.3f}">{a}%{E(note)}</td>'


rows = []
for key, label in METHODS:
    lk = C["lookup"].get(key)
    tds = [cell(lk["R@1"]) if lk else cell(None), cell(lk["R@5"]) if lk else cell(None)]
    for t in TASKS:
        r = C["tasks"][t["id"]].get(key)
        tds.append(cell(r["recall"]) if r else cell(None))
    rows.append(f'<tr><th scope="row">{E(label)}</th>{"".join(tds)}</tr>')
matrix = "\n".join(rows)

enum_ids = ["T1", "T2", "T3"]  # 純粋な列挙タスク


def avg_recall(key, suffix=""):
    v = [C["tasks"][t][key + suffix]["recall"] for t in enum_ids if C["tasks"][t].get(key + suffix)]
    return sum(v) / len(v)


best_rag10 = max(avg_recall(k) for k in ("BM25", "Vector(ruri-v3)", "Hybrid(RRF)"))
best_ragk = max(avg_recall(k, "@|正解|") for k in ("BM25", "Vector(ruri-v3)", "Hybrid(RRF)"))
g_enum, a_enum = avg_recall("Graph(Cypher)"), avg_recall("MDエージェント")
L = C["lookup"]

# 条文検索の棒グラフ
bars = []
for key, label in METHODS:
    if key not in L:
        continue
    r1, r5, mrr = L[key]["R@1"], L[key]["R@5"], L[key]["MRR@10"]
    bars.append(
        f'<div class="br"><span class="bl">{E(label)}</span>'
        f'<span class="bt"><i class="b5" style="width:{r5 * 100:.1f}%"></i><i class="b1" style="width:{r1 * 100:.1f}%"></i></span>'
        f'<span class="bv">{pct(r1)}<small> / {pct(r5)}</small></span></div>'
    )
bars_html = "\n".join(bars)

# 問題別順位
detail = {}
for d in C["lookup_detail"]:
    detail.setdefault(d["id"], {})[d["method"]] = d["rank"]
dq = []
for item in QA["lookup"]:
    r = detail[item["id"]]
    tds = "".join(
        f'<td class="num{" miss" if r.get(k) is None else (" top" if r.get(k) == 1 else "")}">{r.get(k) or "圏外"}</td>'
        for k, _ in METHODS if k in L
    )
    gold = q("MATCH (a:Article {uid:$u}) RETURN a.law_title + ' ' + a.label AS t", u=item["gold"])[0]["t"]
    dq.append(f"<tr><td>{E(item['id'])}</td><td>{E(item['q'])}</td><td>{E(gold)}</td>{tds}</tr>")
detail_html = "\n".join(dq)
detail_heads = "".join(f"<th>{E(label.split('（')[0])}</th>" for k, label in METHODS if k in L)

# 課題別の詳細
task_rows = []
for t in TASKS:
    r = C["tasks"][t["id"]]
    g = r.get("Graph(Cypher)")
    a = r.get("MDエージェント")
    hy, hyk = r["Hybrid(RRF)"], r["Hybrid(RRF)@|正解|"]
    gx = r["Hybrid+Graph展開@|正解|"]
    task_rows.append(
        f"<tr><td>{E(t['id'])}</td><td>{E(t['q'])}</td><td class='num'>{r['gold_size']}</td>"
        f"<td class='num'>{pct(hy['recall'])}</td><td class='num'>{pct(hyk['recall'])}</td><td class='num'>{pct(gx['recall'])}</td>"
        f"<td class='num'>{pct(g['recall']) if g else '—'}</td><td class='num'>{pct(a['recall']) if a else '—'}</td>"
        f"<td class='num'>{pct(a['precision']) if a else '—'}</td></tr>"
    )
task_html = "\n".join(task_rows)

# ------------------------------------------------------------ ユースケース（Neo4j から再取得）
uc1 = q("""MATCH (l:Law)-[:HAS_ARTICLE]->(a)-[:DELEGATES]->(:DelegationType {name:'条例'})
           RETURN l.title AS law, l.domain AS dom, count(DISTINCT a) AS n ORDER BY n DESC LIMIT 8""")
uc2 = q("""MATCH p=(s:Article)-[:REFERS_TO|CITES*1..2]->(:Article {uid:$u}) WITH s, min(length(p)) AS hop
           RETURN s.law_title AS law, sum(CASE hop WHEN 1 THEN 1 ELSE 0 END) AS h1,
                  sum(CASE hop WHEN 2 THEN 1 ELSE 0 END) AS h2, count(*) AS n ORDER BY n DESC LIMIT 8""", u=T252)
uc3 = q("""MATCH (l:Law)-[:HAS_ARTICLE]->(a)-[r:ASSIGNS]->(x:Actor)
           WHERE x.name IN ['市町村長','市町村','普通地方公共団体の長','市町村の選挙管理委員会','保護の実施機関']
           RETURN l.domain AS dom,
             sum(CASE r.modality WHEN '義務' THEN 1 ELSE 0 END) AS duty,
             sum(CASE r.modality WHEN '努力義務' THEN 1 ELSE 0 END) AS effort,
             sum(CASE r.modality WHEN '権限' THEN 1 ELSE 0 END) AS power, count(*) AS n ORDER BY n DESC""")
uc4 = q("""UNWIND [['342AC0000000081#22','十四日以内'],['322AC0000000224#49','十四日以内'],['322AC0000000224#86','七日以内'],
                   ['415AC0000000057#83','三十日以内'],['415AC0000000057#90','九十日以内'],['333AC0000000192#99','三月以内'],
                   ['325AC0000000144#24','十四日以内']] AS x
           MATCH (a:Article {uid:x[0]})-[h:HAS_PERIOD]->(p:Period {text:x[1]})
           RETURN a.law_title AS law, a.label AS art, p.text AS period, head(collect(h.sentence)) AS s""")
uc5 = q("""MATCH (t:Term {name:'本人'})<-[d:DEFINES]-(a) WHERE a.caption='定義'
           RETURN a.law_title AS law, a.label AS art, d.definition AS def""")
uc6 = q("""MATCH (s:Article)-[:CITES]->(t:Article) MATCH (ls:Law {law_id:s.law_id}),(lt:Law {law_id:t.law_id})
           WHERE ls.domain<>lt.domain RETURN ls.domain AS a, lt.domain AS b, count(*) AS n ORDER BY n DESC LIMIT 6""")
uc8 = q("""MATCH (a:Article)<-[r:REFERS_TO|CITES]-(s) WITH a, count(r) AS indeg, count(DISTINCT s.law_id) AS laws
           RETURN a.law_title AS law, a.label AS art, indeg, laws ORDER BY laws DESC, indeg DESC LIMIT 6""")
stats = {r["k"]: r["c"] for r in q("""CALL () { MATCH (n) RETURN 'nodes' AS k, count(n) AS c
                                       UNION ALL MATCH ()-[r]->() RETURN 'rels' AS k, count(r) AS c
                                       UNION ALL MATCH (a:Article) RETURN 'arts' AS k, count(a) AS c
                                       UNION ALL MATCH (l:Law) RETURN 'laws' AS k, count(l) AS c }
                                     RETURN k, c""")}


def trs(rows, cols, nums=()):
    return "\n".join(
        "<tr>" + "".join(f'<td class="{"num" if c in nums else ""}">{E(str(r[c]))}</td>' for c in cols) + "</tr>"
        for r in rows)


uc1_max = max(r["n"] for r in uc1)
uc1_bars = "\n".join(
    f'<div class="br"><span class="bl">{E(r["law"])}</span><span class="bt"><i class="b1" style="width:{r["n"] / uc1_max * 100:.1f}%"></i></span><span class="bv">{r["n"]}</span></div>'
    for r in uc1)

tpl = (ROOT / "scripts" / "report_template.html").read_text()
fill = {
    "MATRIX": matrix, "BARS": bars_html, "DETAIL": detail_html, "DETAIL_HEADS": detail_heads, "TASKS": task_html,
    "A_R1": pct(L["MDエージェント"]["R@1"]), "V_R1": pct(L["Vector(ruri-v3)"]["R@1"]), "B_R1": pct(L["BM25"]["R@1"]),
    "V_R5": pct(L["Vector(ruri-v3)"]["R@5"]), "H_R1": pct(L["Hybrid(RRF)"]["R@1"]),
    "G_ENUM": pct(g_enum), "A_ENUM": pct(a_enum), "RAG10": pct(best_rag10), "RAGK": pct(best_ragk),
    "GRAPH_MS": str(GRAPH_MS), "LAT_V": str(C["latency_ms"]["Vector(ruri-v3)"]), "LAT_B": str(C["latency_ms"]["BM25"]),
    "LAT_H": str(C["latency_ms"]["Hybrid(RRF)"]),
    "AG_TOK": f"{AGENT_COST['tokens']:,}", "AG_SEC": str(AGENT_COST["seconds"]), "AG_CALLS": str(AGENT_COST["tool_calls"]),
    "AG_TOK_Q": f"{round(AGENT_COST['tokens'] / 42):,}", "AG_SEC_Q": f"{AGENT_COST['seconds'] / 42:.1f}",
    "EMB_S": str(EMBED_SECONDS), "CHUNKS": f"{CHUNKS:,}", "NQ": str(len(QA["lookup"])),
    "T1G": pct(C["tasks"]["T1"]["Graph(Cypher)"]["recall"]), "T1GX": pct(C["tasks"]["T1"]["Hybrid+Graph展開@|正解|"]["recall"]),
    "T1HK": pct(C["tasks"]["T1"]["Hybrid(RRF)@|正解|"]["recall"]),
    "UC1": uc1_bars, "UC1_TOTAL": str(S["uc1_total"]),
    "UC2": trs(uc2, ["law", "h1", "h2", "n"], {"h1", "h2", "n"}), "UC2_LAWS": str(S["uc2_laws"]), "UC2_ARTS": str(S["uc2_articles"]),
    "UC3": trs(uc3, ["dom", "duty", "effort", "power", "n"], {"duty", "effort", "power", "n"}),
    "UC4": trs(uc4, ["law", "art", "period", "s"]), "UC5": trs(uc5, ["law", "art", "def"]),
    "UC6": trs(uc6, ["a", "b", "n"], {"n"}), "UC8": trs(uc8, ["law", "art", "laws", "indeg"], {"laws", "indeg"}),
    "UC5_N": str(S["uc5_shared_terms"]),
    "N_NODES": f"{stats['nodes']:,}", "N_RELS": f"{stats['rels']:,}", "N_ARTS": f"{stats['arts']:,}", "N_LAWS": str(stats["laws"]),
}
for k, v in fill.items():
    tpl = tpl.replace("{{" + k + "}}", v)
assert "{{" not in tpl, tpl[tpl.index("{{") : tpl.index("{{") + 40]
(ROOT / "results" / "report.html").write_text(tpl)
print("written", len(tpl), "bytes; graph task latency ms", GRAPH_MS)
driver.close()
