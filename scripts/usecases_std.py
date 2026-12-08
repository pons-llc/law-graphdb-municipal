"""自治体システム標準化のユースケース検証. 結果を results/std_usecases_report.md と results/std_summary.json に出力する.

前提: load_neo4j.py（GRAPH_DATA=graph_data_std.json）→ load_std.py → link_std.py を実行済み
usage: python scripts/usecases_std.py
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from neo4j import GraphDatabase

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results"
driver = GraphDatabase.driver("bolt://127.0.0.1:7687", auth=("neo4j", "lawgraph-pass"))
md: list[str] = []
summary: dict = {}
CHANGED = ["新規追加", "追加", "修正", "分割・修正", "修正・補記", "補記", "分割", "削除", "訂正・補記"]


def q(cypher: str, **p) -> list[dict]:
    recs, _, _ = driver.execute_query(cypher, **p)
    return [r.data() for r in recs]


def table(rows: list[dict], cols: list[str] | None = None, maxw: int = 80) -> str:
    if not rows:
        return "_（該当なし）_\n"
    cols = cols or list(rows[0].keys())

    def cell(v):
        s = ", ".join(map(str, v)) if isinstance(v, list) else str(v if v is not None else "")
        s = s.replace("|", "／").replace("\n", " ")
        return s if len(s) <= maxw else s[: maxw - 1] + "…"

    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    lines += ["| " + " | ".join(cell(r.get(c)) for c in cols) + " |" for r in rows]
    return "\n".join(lines) + "\n"


def section(title: str, purpose: str, cypher: str = "") -> None:
    md.append(f"\n## {title}\n\n**業務上の狙い**: {purpose}\n")
    if cypher:
        md.append("<details><summary>Cypher</summary>\n\n```cypher\n" + cypher.strip() + "\n```\n</details>\n")


def run(title: str, cypher: str, maxw: int = 80, **p) -> list[dict]:
    rows = q(cypher, **p)
    md.append(f"\n**{title}**\n\n" + table(rows, maxw=maxw))
    md.append("<details><summary>Cypher</summary>\n\n```cypher\n" + cypher.strip() + "\n```\n</details>\n")
    return rows


# =====================================================================
md.append("# 自治体システム標準化 × グラフDB ユースケース検証レポート\n")
md.append("法令グラフ（80 法令）に、標準仕様書 21 本＋共通仕様（版・機能要件・FAQ）と、データ要件・連携要件（業務間連携・データ項目）を重ねたグラフで、"
          "4 つの課題を Cypher で解いた記録です。データは 2026-12-08 時点です。\n")
stats = q("""CALL () { MATCH (n) WHERE n:Spec OR n:SpecVersion OR n:Affair OR n:Requirement OR n:Business OR n:Link
              OR n:DataItem OR n:Faq OR n:Law OR n:Article RETURN labels(n)[0] AS k, count(*) AS c
              UNION ALL MATCH ()-[r:COVERS|BASED_ON|PRIMARY_LAW|IN_VERSION|CITES_ARTICLE|GROUNDED_IN|IMPLEMENTS_BIZ|
              SENDS|REALIZES|FLOWS|CARRIES|ABOUT|NEXT]->() RETURN type(r) AS k, count(*) AS c }
          RETURN k AS 要素, c AS 件数 ORDER BY c DESC""")
md.append("### グラフ規模（標準化レイヤと法令の主要部分）\n\n" + table(stats))
summary["stats"] = stats

# =====================================================================  S1
section("S1 機能要件と根拠法令の関係",
        "要件ごとに根拠条文を引けるようにし、法令改正時の確認範囲や、要件の妥当性確認（根拠のない独自要件の発見）に使う。")
s1a = run("S1-1 仕様書ごとの根拠条文の付き方（最新版）", """
MATCH (s:Spec)<-[:IN_SPEC]-(r:Requirement) WHERE NOT r.deleted AND NOT s.common
OPTIONAL MATCH (r)-[:CITES_ARTICLE]->(a:Article)
OPTIONAL MATCH (r)-[g:GROUNDED_IN {rank: 1}]->(b:Article)
OPTIONAL MATCH (s)-[:PRIMARY_LAW]->(pl:Law)
WITH s, pl, r, count(DISTINCT a) AS ex, collect(DISTINCT b.law_id)[0] AS top1law
RETURN s.name AS 仕様書, s.latest AS 版, count(r) AS 要件数,
       sum(CASE WHEN ex > 0 THEN 1 ELSE 0 END) AS 明示引用あり,
       round(100.0 * sum(CASE WHEN ex > 0 THEN 1 ELSE 0 END) / count(r), 1) AS 明示率,
       round(100.0 * sum(CASE WHEN top1law = pl.law_id THEN 1 ELSE 0 END) / count(r), 1) AS 推定1位が主たる法令
ORDER BY 明示率 DESC""")
summary["s1_coverage"] = s1a

run("S1-2 複数の仕様書から明示的に引用される条文", """
MATCH (s:Spec)<-[:IN_SPEC]-(r:Requirement)-[:CITES_ARTICLE]->(a:Article)
WITH a, collect(DISTINCT s.name) AS specs, count(DISTINCT r) AS n
WHERE size(specs) >= 2
RETURN a.law_title + ' ' + a.label AS 条文, a.caption AS 見出し, size(specs) AS 仕様書数, n AS 要件数, specs AS 仕様書
ORDER BY 仕様書数 DESC, 要件数 DESC LIMIT 15""", maxw=100)

s1c = run("S1-3 逆引きの例: 住民基本台帳法第22条（転入届）を根拠とする要件（明示＋推定）", """
MATCH (a:Article {uid: '342AC0000000081#22'})
CALL (a) {
  MATCH (r:Requirement)-[:CITES_ARTICLE]->(a) RETURN r, '明示' AS 方法, null AS score
  UNION
  MATCH (r:Requirement)-[g:GROUNDED_IN]->(a) WHERE g.rank = 1 RETURN r, '推定' AS 方法, g.score AS score
}
MATCH (r)-[:IN_SPEC]->(s:Spec)
RETURN s.name AS 仕様書, r.req_id AS 機能ID, 方法, round(score, 3) AS 類似度, left(r.text, 60) AS 要件
ORDER BY 方法, 類似度 DESC LIMIT 15""")
summary["s1_example_n"] = len(s1c)

ev = json.loads((OUT / "std_grounding_eval.json").read_text())
label = {"bm25": "全文検索（全法令）", "vector": "ベクトル（全法令）", "hybrid": "ハイブリッド（全法令）",
         "graph_vec": "グラフで法令を絞ったベクトル", "graph_hyb": "グラフで法令を絞ったハイブリッド"}
md.append(f"\n**S1-4 根拠条文の推定: 方式比較**（正解 = 要件中の明示的な条文引用。{ev['n_queries']} 要件・{ev['n_gold_edges']} 本。"
          f"クエリからは条文番号を除いた）\n\n| 方式 | Hit@1 | Hit@5 | Hit@10 | MRR@10 |\n|---|---|---|---|---|\n"
          + "\n".join(f"| {label[m]} | {v['hit1']:.2f} | {v['hit5']:.2f} | {v['hit10']:.2f} | {v['mrr']:.2f} |"
                      for m, v in ev["summary"].items()) + "\n")
md.append(f"\nグラフでの絞り込み（仕様書→事務→根拠法令、主たる法令、その施行令・施行規則）が正解の法令を含む割合: "
          f"{ev['candidate_law_coverage']:.2f}\n")
summary["s1_method_compare"] = ev["summary"] | {"coverage": ev["candidate_law_coverage"], "n": ev["n_queries"]}

# =====================================================================  S2
section("S2 制度改正が複数の標準化対象事務に及ぼす影響",
        "法令改正（条文・概念）を起点に、影響を受ける仕様書・事務を洗い出し、各府省の仕様書改定の漏れや時期のずれを確認する。"
        "実際に後の版で要件が追加・修正された仕様書を正解として、グラフの各経路の予測精度を測る。")
CASES = [
    {"name": "戸籍法改正（氏名の振り仮名）", "laws": ["戸籍法", "戸籍法施行規則"], "kw": "振り仮名|ふりがな|フリガナ"},
    {"name": "住民基本台帳法施行令改正（旧氏の記載）", "laws": ["住民基本台帳法施行令", "住民基本台帳法"], "kw": "旧氏"},
    {"name": "森林環境税の創設（地方税法ほか）", "laws": ["地方税法", "地方税法施行令"], "kw": "森林環境税"},
]
S2_TRUTH = """
MATCH (s:Spec)<-[:IN_SPEC]-(r:Requirement)-[v:IN_VERSION]->(:SpecVersion)
WHERE (r.text =~ ('.*(' + $kw + ').*') OR r.func_name =~ ('.*(' + $kw + ').*')) AND v.change IN $changed
RETURN collect(DISTINCT s.spec_id) AS specs"""
S2_CHANNELS = {
    "L1 事務の根拠法令": """
MATCH (l:Law) WHERE l.title IN $laws
MATCH (l)<-[:BASED_ON]-(:Affair)<-[:COVERS]-(s:Spec) RETURN collect(DISTINCT s.spec_id) AS specs""",
    "L2 条文の明示引用": """
MATCH (l:Law) WHERE l.title IN $laws
MATCH (l)-[:HAS_ARTICLE]->(:Article)<-[:CITES_ARTICLE]-(:Requirement)-[:IN_SPEC]->(s:Spec)
RETURN collect(DISTINCT s.spec_id) AS specs""",
    "L3 推定根拠（1位）": """
MATCH (l:Law) WHERE l.title IN $laws
MATCH (l)-[:HAS_ARTICLE]->(:Article)<-[:GROUNDED_IN {rank: 1}]-(r:Requirement)-[:IN_SPEC]->(s:Spec)
WITH s, count(r) AS n WHERE n >= 3
RETURN collect(DISTINCT s.spec_id) AS specs""",
    "D1 データ連携（該当項目を受け取る業務）": """
MATCH (l:Law) WHERE l.title IN $laws
MATCH (l)<-[:BASED_ON]-(:Affair)<-[:COVERS]-(s0:Spec)-[:IMPLEMENTS_BIZ]->(b0:Business)
WITH collect(DISTINCT b0) AS seeds
UNWIND seeds AS b0
MATCH (b0)-[:SENDS]->(k:Link)-[:TO]->(b1:Business)<-[:IMPLEMENTS_BIZ]-(s:Spec)
WHERE any(x IN coalesce(k.items, []) WHERE x =~ ('.*(' + $kw + ').*'))
RETURN collect(DISTINCT s.spec_id) AS specs""",
}
s2 = []
for c in CASES:
    truth = set(q(S2_TRUTH, kw=c["kw"], changed=CHANGED)[0]["specs"])
    pred_all: set[str] = set()
    rows = []
    for ch, cy in S2_CHANNELS.items():
        p = set(q(cy, laws=c["laws"], kw=c["kw"])[0]["specs"])
        pred_all |= p
        tp = len(p & truth)
        rows.append({"経路": ch, "予測": len(p), "正解と一致": tp,
                     "適合率": round(tp / len(p), 2) if p else None, "再現率": round(tp / len(truth), 2) if truth else None,
                     "予測した仕様書": sorted(p)})
    tp = len(pred_all & truth)
    rows.append({"経路": "グラフ全経路の和", "予測": len(pred_all), "正解と一致": tp,
                 "適合率": round(tp / len(pred_all), 2) if pred_all else None,
                 "再現率": round(tp / len(truth), 2) if truth else None, "予測した仕様書": sorted(pred_all)})
    # 比較: 全文検索（要件）で「法令名＋概念」を引き、上位 50 要件の仕様書
    qtext = re.sub(r"[|]", " ", " ".join(c["laws"][:1]) + " " + c["kw"].split("|")[0])
    ft = q("""CALL db.index.fulltext.queryNodes('req_text', $t) YIELD node, score
              WITH node LIMIT 50 MATCH (node)-[:IN_SPEC]->(s:Spec) RETURN collect(DISTINCT s.spec_id) AS specs""", t=qtext)[0]["specs"]
    p = set(ft)
    tp = len(p & truth)
    rows.append({"経路": "（比較）全文検索 上位50要件", "予測": len(p), "正解と一致": tp,
                 "適合率": round(tp / len(p), 2) if p else None, "再現率": round(tp / len(truth), 2) if truth else None,
                 "予測した仕様書": sorted(p)})
    md.append(f"\n**S2 事例: {c['name']}**（起点の法令: {'、'.join(c['laws'])}。概念語: `{c['kw']}`）\n\n"
              f"正解（後の版で、この概念を含む要件が追加・修正・削除された仕様書）: {', '.join(sorted(truth))}（{len(truth)} 本）\n\n"
              + table(rows, maxw=120))
    s2.append({"case": c["name"], "truth": sorted(truth), "channels": rows})
for ch, cy in S2_CHANNELS.items():
    md.append(f"<details><summary>Cypher: {ch}</summary>\n\n```cypher\n{cy.strip()}\n```\n</details>\n")
md.append("<details><summary>Cypher: 正解</summary>\n\n```cypher\n" + S2_TRUTH.strip() + "\n```\n</details>\n")
summary["s2"] = s2

run("S2-2 根拠法令を共有する標準化対象事務（法改正 1 本で複数事務に波及しうる組合せ）", """
MATCH (l:Law)<-[:BASED_ON]-(a:Affair)
WITH l, collect(a.no) AS affairs WHERE size(affairs) >= 2
OPTIONAL MATCH (s:Spec)-[:COVERS]->(x:Affair) WHERE x.no IN affairs
RETURN l.title AS 法令, size(affairs) AS 事務数, affairs AS 政令の号, collect(DISTINCT s.name) AS 仕様書
ORDER BY 事務数 DESC""", maxw=120)

# =====================================================================  S3
section("S3 標準仕様書の改定に伴う過去の FAQ の有効性",
        "FAQ の回答が、その後の仕様書改定で古くなっていないかを確認する。FAQ が対象とする要件が、FAQ 掲載後の版で変わったものを『要確認』とする。")
run("S3-1 税務 FAQ の版ごとの件数と、次の版への引き継ぎ", """
MATCH (f:Faq {spec_id: 'zeimu'})
OPTIONAL MATCH (f)-[:NEXT]->(n:Faq)
RETURN f.faq_version AS FAQの版, count(f) AS 件数, count(n) AS 次の版に残る,
       sum(CASE WHEN n IS NOT NULL AND n.answer <> f.answer THEN 1 ELSE 0 END) AS うち回答が変わった
ORDER BY FAQの版""")

S3_FLAG = """
MATCH (f:Faq {spec_id: 'zeimu'})-[a:ABOUT {rank: 1}]->(r:Requirement)
WHERE f.faq_version < $last
MATCH (sv:SpecVersion {spec_id: 'zeimu'}) WHERE sv.version = f.faq_version
OPTIONAL MATCH (r)-[v:IN_VERSION]->(w:SpecVersion) WHERE w.ord > sv.ord AND v.change IN $changed
WITH f, r, a, count(w) > 0 OR (r.deleted AND r.last_version >= f.faq_version) AS req_changed
OPTIONAL MATCH (f)-[:NEXT]->(n:Faq)
WITH f, r, a, req_changed, n IS NULL OR n.answer <> f.answer AS faq_changed
RETURN f.key AS key, f.faq_version AS ver, a.score AS score, req_changed, faq_changed"""
rows = q(S3_FLAG, last="6.0", changed=CHANGED)
tp = sum(1 for r in rows if r["req_changed"] and r["faq_changed"])
fp = sum(1 for r in rows if r["req_changed"] and not r["faq_changed"])
fn = sum(1 for r in rows if not r["req_changed"] and r["faq_changed"])
tn = len(rows) - tp - fp - fn
md.append(f"\n**S3-2 『要確認』フラグの当たり具合**（税務 FAQ、第1.0〜5.1版の {len(rows)} 件。"
          f"フラグ = 対応づけた要件（類似度 1 位）が後の版で変わった。正解 = その FAQ が次の FAQ 版で削除されたか回答が変わった）\n\n"
          f"| | FAQ が変わった | FAQ は変わらず |\n|---|---|---|\n| 要確認フラグあり | {tp} | {fp} |\n| フラグなし | {fn} | {tn} |\n\n"
          f"適合率 {tp / max(tp + fp, 1):.2f}、再現率 {tp / max(tp + fn, 1):.2f}"
          f"（FAQ が変わった割合 = {(tp + fn) / max(len(rows), 1):.2f}）\n")
md.append("<details><summary>Cypher</summary>\n\n```cypher\n" + S3_FLAG.strip() + "\n```\n</details>\n")
summary["s3_flag"] = {"n": len(rows), "tp": tp, "fp": fp, "fn": fn, "tn": tn}

s3c = run("S3-3 最新（第6.0版）の税務 FAQ のうち、掲載後に対象要件が変わったもの（要確認リスト）", """
MATCH (f:Faq {spec_id: 'zeimu', faq_version: '6.0'})
MATCH (first:Faq {fid: f.fid}) WHERE NOT ()-[:NEXT]->(first)
MATCH (f)-[a:ABOUT {rank: 1}]->(r:Requirement)
MATCH (sv:SpecVersion {spec_id: 'zeimu', version: first.faq_version})
MATCH (r)-[v:IN_VERSION]->(w:SpecVersion) WHERE w.ord > sv.ord AND v.change IN $changed
RETURN f.no AS No, first.faq_version AS 初出, left(f.question, 50) AS 質問, r.req_id AS 対象要件,
       round(a.score, 3) AS 類似度, collect(DISTINCT w.version + ':' + v.change) AS 要件の変更
ORDER BY 類似度 DESC LIMIT 15""", changed=CHANGED)
summary["s3_review_list"] = len(s3c)

# =====================================================================  S4
section("S4 標準仕様書間の依存関係と整合性",
        "業務間のデータ連携（データ要件・連携要件）と各業務の標準仕様書を突き合わせ、改定時に調整が要る相手と、仕様書どうしの食い違いを洗い出す。")
s4a = run("S4-1 連携のハブ業務（連携先・連携元の業務数。外部システムを除く）", """
MATCH (b:Business) WHERE NOT b.external
OPTIONAL MATCH (b)-[o:FLOWS]->(x:Business) WHERE NOT x.external AND x <> b
WITH b, count(DISTINCT x) AS 提供先, sum(o.n) AS 提供連携数
OPTIONAL MATCH (y:Business)-[i:FLOWS]->(b) WHERE NOT y.external AND y <> b
RETURN b.biz_id AS ID, b.name AS 業務, 提供先, 提供連携数, count(DISTINCT y) AS 受取元
ORDER BY 提供先 DESC LIMIT 12""")
summary["s4_hubs"] = s4a[:5]

run("S4-2 仕様書間の依存（データ連携の本数が多い組合せ）", """
MATCH (s1:Spec)-[:IMPLEMENTS_BIZ]->(:Business)-[f:FLOWS]->(:Business)<-[:IMPLEMENTS_BIZ]-(s2:Spec)
WHERE s1 <> s2
RETURN s1.name AS 提供側の仕様書, s2.name AS 受取側の仕様書, sum(f.n) AS 連携数
ORDER BY 連携数 DESC LIMIT 12""")

# 1 つのセルに「0020002/0020004」のように複数の機能IDが書かれることがあるので、ID ごとにばらして照合する
ref_rows = q("MATCH (k:Link) WHERE k.spec_ref IS NOT NULL RETURN DISTINCT k.spec_ref AS ref")
ref_ids = sorted({x for r in ref_rows for x in re.findall(r"\d{7}", r["ref"])})
s4c_raw = q("""UNWIND $ids AS id
MATCH (b:Business {biz_id: substring(id, 0, 3)})<-[:IMPLEMENTS_BIZ]-(s:Spec)
OPTIONAL MATCH (r:Requirement {uid: s.spec_id + ':' + id})
RETURN s.name AS 参照先の仕様書, s.latest AS 仕様書の版, id,
       CASE WHEN r IS NULL THEN '機能IDが見つからない' WHEN r.deleted THEN '最新版で削除済み' ELSE 'OK' END AS 状態""", ids=ref_ids)
agg = {}
for r in s4c_raw:
    agg.setdefault((r["参照先の仕様書"], r["仕様書の版"], r["状態"]), []).append(r["id"])
s4c = [{"参照先の仕様書": k[0], "仕様書の版": k[1], "状態": k[2], "機能ID数": len(v), "例": v[:6] if k[2] != "OK" else v[:3]}
       for k, v in sorted(agg.items(), key=lambda kv: (kv[0][2] == "OK", kv[0][0]))]
md.append("\n**S4-3 不整合 A: 連携仕様が参照する機能IDが、業務の標準仕様書（最新版）に無い／削除済み**"
          "（『標準仕様書関連箇所』の機能IDを 1 件ずつ照合。就学 017・018 は仕様書が無いので対象外）\n\n" + table(s4c) + "\n")
summary["s4_ref_mismatch"] = [r for r in s4c if r["状態"] != "OK"]

s4d = run("S4-4 不整合 B: 連携は実装必須（◎）なのに、対応する機能要件は必須ではない", """
MATCH (k:Link)-[:REALIZES]->(r:Requirement)-[:IN_SPEC]->(s:Spec)
WHERE k.impl_type = '◎' AND r.impl IS NOT NULL AND r.impl <> '実装必須' AND NOT r.deleted
RETURN s.name AS 仕様書, r.impl AS 要件の実装区分, count(DISTINCT r) AS 要件数,
       collect(DISTINCT r.req_id + ' ' + left(r.func_name, 20))[0..3] AS 例
ORDER BY 要件数 DESC""", maxw=110)
summary["s4_impl_mismatch"] = sum(r["要件数"] for r in s4d)

s4e = run("S4-5 不整合 C: 連携が片側の仕様にしか書かれていない（提供側の Output と受取側の Input の対応なし）", """
MATCH (a:Business)-[:SENDS]->(k:Link)-[:TO]->(b:Business)
WHERE NOT a.external AND NOT b.external AND a <> b
WITH a, b, k, [x IN k.declared_by WHERE x STARTS WITH a.biz_id + ':O'] AS outs,
     [x IN k.declared_by WHERE x STARTS WITH b.biz_id + ':I'] AS ins
WITH a, b, k, size(outs) > 0 AS has_out, size(ins) > 0 AS has_in
RETURN CASE WHEN has_out AND has_in THEN '両側に記載' WHEN has_out THEN '提供側のみ' ELSE '受取側のみ' END AS 状態,
       count(*) AS 連携数, collect(a.name + '→' + b.name + ' ' + k.link_id)[0..4] AS 例
ORDER BY 連携数 DESC""", maxw=120)
summary["s4_one_sided"] = s4e

s4f = run("S4-6 不整合 D: 同じ名前のデータ項目なのに、業務によって型・桁数が違う（多い順）", """
MATCH (i:DataItem)-[:OF_BIZ]->(b:Business)
WITH i.name AS 項目, collect(DISTINCT coalesce(i.type, '') + '/' + coalesce(i.length, '')) AS 型桁,
     collect(DISTINCT b.name) AS 業務
WHERE size(型桁) >= 2 AND size(業務) >= 3
RETURN 項目, size(業務) AS 業務数, size(型桁) AS 定義の種類, 型桁[0..5] AS 型と桁数の例
ORDER BY 業務数 DESC LIMIT 15""")
n_incons = q("""MATCH (i:DataItem) WITH i.name AS n, collect(DISTINCT coalesce(i.type,'') + '/' + coalesce(i.length,'')) AS v,
               count(DISTINCT i.biz_id) AS b WHERE b >= 2 RETURN count(*) AS shared, sum(CASE WHEN size(v) >= 2 THEN 1 ELSE 0 END) AS incons""")[0]
md.append(f"\n2 業務以上に出てくる項目名 {n_incons['shared']} 件のうち、型・桁数の定義が割れているもの: {n_incons['incons']} 件\n")
summary["s4_dataitem"] = n_incons

run("S4-7 版のずれ: 業務の標準仕様書の最新版と、その業務のデータ要件・連携要件の版", """
MATCH (s:Spec)-[:IMPLEMENTS_BIZ]->(b:Business) WHERE NOT s.common
RETURN s.name AS 仕様書, s.latest AS 仕様書の最新版, collect(DISTINCT b.name + ' ' + coalesce(b.data_req_version, '-')) AS データ要件の版
ORDER BY 仕様書""", maxw=120)

(OUT / "std_usecases_report.md").write_text("\n".join(md))
(OUT / "std_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=str))
print(json.dumps({k: v for k, v in summary.items() if k != "stats"}, ensure_ascii=False, indent=1, default=str)[:6000])
driver.close()
