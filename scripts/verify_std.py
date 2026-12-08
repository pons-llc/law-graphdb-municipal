"""課題別ユースケースの検証: 4 つの課題ごとに、具体的な場面 → 問い → グラフの答え → 確かめ方 → 他の方式、を 1 本にまとめる.

前提: Neo4j に標準化レイヤがロード済み（load_std.py, link_std.py）、usecases_std.py と eval_compare_std.py を実行済み。
読むもの:
  results/std_summary.json, std_compare.json, std_grounding_eval.json
  eval_std/agent_answers.json, agent_answers_uc.json   MD エージェント（Sonnet）の回答
  eval_std/judge_result.json                           推定リンクの抜き取り判定
  eval_std/judge_uc1a.json                             U1A の候補プールの判定（無ければプールを書き出して終わる）
  eval_std/raw_spotcheck.json                          課題 4 の指摘を元の Excel で確かめた結果
出力: results/std_verification.json, results/std_verification.md

usage: python scripts/verify_std.py
"""

from __future__ import annotations

import json
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from neo4j import GraphDatabase

ROOT = Path(__file__).resolve().parent.parent
R, EV = ROOT / "results", ROOT / "eval_std"
driver = GraphDatabase.driver("bolt://127.0.0.1:7687", auth=("neo4j", "lawgraph-pass"))
CHANGED = ["新規追加", "追加", "修正", "分割・修正", "修正・補記", "補記", "分割", "削除", "訂正・補記"]


def q(cy, **p):
    return [r.data() for r in driver.execute_query(cy, **p)[0]]


def load(p: Path, default=None):
    return json.loads(p.read_text()) if p.exists() else default


S = load(R / "std_summary.json")
C = load(R / "std_compare.json")
GE = load(R / "std_grounding_eval.json")
AG = load(EV / "agent_answers.json", {}).get("answers", {})
AGM = load(EV / "agent_answers.json", {}).get("meta", {})
AU = load(EV / "agent_answers_uc.json", {})
AUA = AU.get("answers", {})
JUDGE = load(EV / "judge_result.json", {}).get("summary", {})
SPOT = load(EV / "raw_spotcheck.json", {}).get("claims", [])

SPEC = {r["s"]: r["n"].replace("システム標準仕様書", "").replace("標準仕様書", "")
        for r in q("MATCH (s:Spec) RETURN s.spec_id AS s, s.name AS n")}
BIZ = {r["b"]: r["n"] for r in q("MATCH (b:Business) RETURN b.biz_id AS b, b.name AS n")}


def sp(ids) -> str:
    return "、".join(SPEC.get(x, x) for x in sorted(ids)) or "なし"


def bz(ids) -> str:
    return "、".join(f"{BIZ.get(x, x)}" for x in sorted(ids)) or "なし"


def score(found: set, gold: set) -> dict:
    tp = len(found & gold)
    return {"found": len(found), "correct": tp, "gold": len(gold),
            "recall": round(tp / len(gold), 2) if gold else None,
            "precision": round(tp / len(found), 2) if found else None,
            "missed": sorted(gold - found), "extra": sorted(found - gold)}


def cmp_result(tid: str, method: str) -> dict:
    """std_compare.json の結果を score() と同じ形（出した数・正しかった数・正解数）にそろえる."""
    m = C["results"][tid].get(method, {})
    if not m:
        return {}
    tp = round((m.get("recall") or 0) * m["n_gold"])
    return {"found": m["n_found"], "correct": tp, "gold": m["n_gold"], "recall": m.get("recall"), "precision": m.get("precision")}


UC: list[dict] = []


def add(**kw):
    UC.append(kw)


# =========================================================================================== 課題 1
# U1A 条文 → 要件の逆引き（住民基本台帳法第7条 住民票の記載事項）
ART = "342AC0000000081#7"
explicit = q("""MATCH (r:Requirement)-[:CITES_ARTICLE]->(:Article {uid: $a}) WHERE NOT r.deleted
                RETURN r.uid AS uid, r.func_name AS f""", a=ART)
exp_ids = {r["uid"] for r in explicit}
inferred = q("""MATCH (r:Requirement)-[g:GROUNDED_IN]->(:Article {uid: $a}) WHERE NOT r.deleted AND g.rank <= 3
                RETURN r.uid AS uid, g.rank AS rank, g.score AS score, r.func_name AS f, left(r.text, 200) AS t""", a=ART)
inf_ids = {r["uid"] for r in inferred} - exp_ids


def bigrams(s: str) -> list[str]:
    s = re.sub(r"\s", "", s)
    return [s[i:i + 2] for i in range(len(s) - 1)]


def bm25_reqs(query: str, k: int) -> list[str]:
    rows = q("""MATCH (r:Requirement) WHERE NOT r.deleted
                RETURN r.uid AS uid, coalesce(r.func_name,'') + ' ' + coalesce(r.text,'') + ' ' + coalesce(r.rationale,'') + ' ' + coalesce(r.note,'') AS t""")
    tf = [Counter(bigrams(r["t"])) for r in rows]
    ln = [sum(t.values()) or 1 for t in tf]
    avg = sum(ln) / len(ln)
    df = Counter()
    for t in tf:
        df.update(t.keys())
    n = len(rows)
    sc = []
    qs = set(bigrams(query))
    for i, t in enumerate(tf):
        s = 0.0
        for w in qs:
            f = t.get(w)
            if f:
                idf = math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5))
                s += idf * f * 2.2 / (f + 1.2 * (0.25 + 0.75 * ln[i] / avg))
        sc.append(s)
    return [rows[i]["uid"] for i in sorted(range(n), key=lambda i: -sc[i])[:k]]


U1A_Q = "住民基本台帳法第7条 住民票の記載事項"
rag_ids = set(bm25_reqs(U1A_Q, 20))
agent_ids = set(AUA.get("U1A", []))
pool = (exp_ids | inf_ids | rag_ids | agent_ids)
jp = EV / "judge_uc1a.json"
if not jp.exists():
    info = {r["uid"]: r for r in q("""UNWIND $ids AS u MATCH (r:Requirement {uid: u})
             RETURN r.uid AS uid, r.spec_id AS spec, r.func_name AS func, left(r.text, 400) AS req, left(r.rationale, 200) AS why""",
                                    ids=sorted(pool - exp_ids))}
    art = q("MATCH (a:Article {uid: $a}) RETURN a.text AS t", a=ART)[0]["t"]
    (EV / "pool_uc1a.json").write_text(json.dumps({"article": "住民基本台帳法 第七条（住民票の記載事項）", "article_text": art,
                                                   "candidates": list(info.values())}, ensure_ascii=False, indent=1))
    print(f"wrote pool_uc1a.json ({len(pool - exp_ids)} candidates to judge); judge them into judge_uc1a.json and rerun")
    sys.exit(0)
judged = load(jp)["labels"]  # uid -> correct / related / wrong
gold1a = exp_ids | {u for u, v in judged.items() if v == "correct"}
m_graph = score(exp_ids | inf_ids, gold1a)
m_exp = score(exp_ids, gold1a)
m_rag = score(rag_ids, gold1a)
m_ag = score(agent_ids, gold1a) if agent_ids else None
by_spec = Counter(u.split(":")[0] for u in gold1a)
add(id="U1A", topic=1, title="条文が改正されたら、どの要件を見直すか",
    scene="住民票の記載事項を定める住民基本台帳法第7条が改正された。標準仕様書の担当者として、最新版の機能要件のうち見直しが要るものを洗い出したい。",
    path="条文 ← CITES_ARTICLE（要件に書かれた条文番号）← 要件、と 条文 ← GROUNDED_IN（推定の根拠条文、上位 3 位以内）← 要件",
    answer=f"明示的に第7条を引用する要件 {len(exp_ids)} 件と、推定で第7条が根拠とされた要件 {len(inf_ids)} 件。",
    truth=f"各方式が出した候補をすべて集め（{len(pool)} 件）、明示引用 {len(exp_ids)} 件はそのまま正解、残りは Sonnet が条文と要件を読んで判定した。"
          f"正解は {len(gold1a)} 件（{sp(by_spec)}）。",
    methods=[{"name": "グラフ（明示引用のみ）", **m_exp},
             {"name": "グラフ（明示＋推定）", **m_graph},
             {"name": "全文検索（要件 上位20件）", **m_rag}] + ([{"name": "MDエージェント", **m_ag}] if m_ag else []),
    verdict="候補出しには使える",
    note=f"明示引用だけだと正解 {len(gold1a)} 件のうち {m_exp['correct']} 件しか拾えない（MDエージェントも条文番号の grep で同じ {m_ag['correct'] if m_ag else '?'} 件）。"
         f"推定を足すと {m_graph['correct']} 件まで拾えるが、出した {m_graph['found']} 件のうち {m_graph['found'] - m_graph['correct']} 件は誤りか近いが別の要件なので、"
         "人が確認する候補リストとして使う。条文単位の逆引きは、法令の側から影響を洗い出す入口として使える。")

# U1B 要件 → 根拠条文（順引き）
labels = {r["u"]: f'{r["t"]} {r["l"]}' for r in q("""MATCH (a:Article)<-[:HAS_ARTICLE]-(l:Law) WHERE a.uid IN $u
          RETURN a.uid AS u, l.title AS t, a.label AS l""",
                                                    u=sorted({x for e in GE["examples"] for k in ("gold", "graph_hyb", "hybrid") for x in e[k]}))}
ok = next((e for e in GE["examples"] if e["graph_hyb"][:1] and e["graph_hyb"][0] in e["gold"] and e["hybrid"][0] not in e["gold"]), None) \
    or next(e for e in GE["examples"] if e["graph_hyb"][0] in e["gold"])
ng = next(e for e in GE["examples"] if not set(e["graph_hyb"][:5]) & set(e["gold"]))
ex_req = {r["uid"]: r for r in q("UNWIND $u AS x MATCH (r:Requirement {uid: x}) RETURN r.uid AS uid, r.func_name AS f, left(r.text, 120) AS t",
                                  u=[ok["uid"], ng["uid"]])}
gs = GE["summary"]
add(id="U1B", topic=1, title="この要件の根拠条文はどれか",
    scene="ベンダーや自治体から「この機能要件はどの条文に基づくのか」と問われた。要件に条文番号が書かれていない。",
    path="要件 → 仕様書 → 標準化対象事務 → 根拠法令（＋主たる法令の施行令・施行規則）で候補の法令を絞り、その条文から要件に近いものを検索する",
    answer=f"上位 5 件に正解の条文が入る割合 {gs['graph_hyb']['hit5']:.2f}（全法令から探す場合 {gs['hybrid']['hit5']:.2f}）。"
           f"候補の法令に正解の法令が入る割合 {GE['candidate_law_coverage']:.2f}。",
    truth=f"条文番号が書かれている要件 {GE['n_queries']} 件について、番号を隠して探させ、書かれていた条文（{GE['n_gold_edges']} 本）を正解とした。"
          f"さらに番号の無い要件に付けた推定 1 位を 40 件抜き取り、Sonnet が判定した。",
    examples=[{"kind": "当たった例", "req": ex_req.get(ok["uid"], {}), "gold": [labels.get(x, x) for x in ok["gold"]],
               "top": [labels.get(x, x) for x in ok["graph_hyb"][:3]]},
              {"kind": "外れた例", "req": ex_req.get(ng["uid"], {}), "gold": [labels.get(x, x) for x in ng["gold"]],
               "top": [labels.get(x, x) for x in ng["graph_hyb"][:3]]}],
    methods=[{"name": {"bm25": "全文検索（全法令）", "vector": "ベクトル（全法令）", "hybrid": "ハイブリッド（全法令）",
                        "graph_vec": "グラフで絞ったベクトル", "graph_hyb": "グラフで絞ったハイブリッド"}[k],
              "hit1": v["hit1"], "hit5": v["hit5"]} for k, v in gs.items()],
    judge=JUDGE.get("grounded"),
    verdict="単独では使えない",
    note="条文番号のある要件では上位 5 件に半分入るが、番号の無い要件の推定 1 位は 40 件中 "
         f"{JUDGE.get('grounded', {}).get('correct', '?')} 件しか妥当でない。番号の無い要件の多くは、EUC・印刷・検索など根拠条文を持たない機能だった。")

# U1C 根拠の書かれ方の把握
cov = S["s1_coverage"]
tot = sum(r["要件数"] for r in cov)
tot_exp = sum(r["明示引用あり"] for r in cov)
add(id="U1C", topic=1, title="根拠条文が書かれていない要件はどれだけあるか",
    scene="法令改正のたびに要件を確認する体制を作りたい。まず、要件から根拠条文をどれだけ機械的に引けるかを知りたい。",
    path="仕様書 ← 要件（最新版）→ CITES_ARTICLE の有無を数える",
    answer=f"最新版の要件 {tot:,} 件のうち、法令名まで特定できる条文番号を書いた要件は {tot_exp} 件（{tot_exp / tot * 100:.1f}%）。"
           f"最も多い選挙でも {cov[0]['明示率']}%、{sum(1 for r in cov if r['明示引用あり'] == 0)} 本の仕様書は 0 件。",
    truth="集計なので正解との照合は不要。ただし「法第X条」「同法」のように法令名を確定できない書き方（527 件）は数えていない。",
    table=[{"仕様書": r["仕様書"].replace("システム標準仕様書", "").replace("標準仕様書", ""), "要件数": r["要件数"],
            "明示引用あり": r["明示引用あり"], "明示率": r["明示率"]} for r in cov],
    verdict="グラフで即答できる",
    note="要件から根拠条文を引ける仕組みは、今の仕様書の書き方ではほとんど成り立たない。課題 1 を進めるには、仕様書側に根拠条文の列が要る。")

# =========================================================================================== 課題 2
for uid, case_name, kw, chain_tid, chain_desc in [
        ("U2A", "戸籍法改正（氏名の振り仮名）", "振り仮名", "T6", "戸籍（003）が振り仮名を含む項目を渡している業務"),
        ("U2B", "住民基本台帳法施行令改正（旧氏の記載）", "旧氏", "T5", "基本データリストに「旧氏」を含む項目を持つ業務")]:
    case = next(c for c in S["s2"] if c["case"] == case_name)
    truth = set(case["truth"])
    ch = {c["経路"]: set(c["予測した仕様書"]) for c in case["channels"]}
    law = ch["L1 事務の根拠法令"] | ch["L2 条文の明示引用"] | ch["L3 推定根拠（1位）"]
    data = ch["D1 データ連携（該当項目を受け取る業務）"]
    ft = ch["（比較）全文検索 上位50要件"]
    ag = set(AUA.get(uid, []))
    chain = set(q("""MATCH (:Business {biz_id:'003'})-[:SENDS]->(k:Link)-[:TO]->(b:Business)
                     WHERE NOT b.external AND b.biz_id <> '003' AND any(x IN coalesce(k.items, []) WHERE x CONTAINS '振り仮名' OR x CONTAINS 'フリガナ')
                     RETURN collect(DISTINCT b.biz_id) AS a""")[0]["a"]) if chain_tid == "T6" else \
        set(q("MATCH (i:DataItem)-[:OF_BIZ]->(b:Business) WHERE i.name CONTAINS '旧氏' RETURN collect(DISTINCT b.biz_id) AS a")[0]["a"])
    add(id=uid, topic=2, title=f"{case_name}で、どの仕様書の改定が要るか",
        scene=f"{case_name.split('（')[0]}が公布された。各府省の仕様書担当として、「{kw}」の扱いを変える必要がある仕様書を改正の時点で洗い出したい。",
        path="法令 ← 事務（根拠法令）← 仕様書 / 法令の条文 ← 明示引用・推定根拠 ← 要件 → 仕様書 / 起点の業務 → 連携（項目名に概念語）→ 受け取る業務 → 仕様書",
        answer=f"法令の経路で {len(law)} 本（{sp(law)}）、データ連携の経路で {len(data)} 本、合わせて {len(law | data)} 本。"
               f"参考: {chain_desc}は {len(chain)} 業務（{bz(chain)}）。",
        truth=f"後の版で、「{kw}」を含む機能要件が追加・修正・削除された仕様書を正解とした（{len(truth)} 本: {sp(truth)}）。"
              "改正が原因だったかまでは確かめていない近似。",
        methods=[{"name": "グラフ: 法令の経路", **score(law, truth)},
                 {"name": "グラフ: データ連携の経路", **score(data, truth)},
                 {"name": "グラフ: 両方の和", **score(law | data, truth)},
                 {"name": "全文検索（要件 上位50件）", **score(ft, truth)}]
        + ([{"name": "MDエージェント", **score(ag, truth)}] if ag else []),
        verdict="法令だけでは足りない",
        note="")
u2a, u2b = UC[-2], UC[-1]
u2a["note"] = ("振り仮名は法令の経路で戸籍・附票・住民記録を拾えたが、税・介護・子育てなど、住民情報を受け取って氏名を扱う仕様書を落とした。"
               "連携データに振り仮名の項目がまだ少なく、データ連携の経路も効かなかった。")
u2b["note"] = ("旧氏は、法令の経路では住民記録・戸籍しか拾えず、データ連携の経路（旧氏の項目を受け取る業務）で印鑑・税・年金を拾えた。"
               "ただし受け取るだけで改定が要らない仕様書まで拾うので、適合率は低い。")

t2 = C["results"]["T2"]
affairs = q("""MATCH (:Law {law_id:'342AC0000000081'})<-[:BASED_ON]-(a:Affair) OPTIONAL MATCH (s:Spec)-[:COVERS]->(a)
               RETURN a.no AS no, left(a.text, 40) AS t, collect(s.spec_id) AS specs ORDER BY no""")
add(id="U2C", topic=2, title="この法律を改正すると、どの標準化対象事務に及ぶか",
    scene="住民基本台帳法の改正案を検討している。標準化対象事務のうち、どれが影響を受けうるかを事前に把握したい。",
    path="法令 ← BASED_ON ← 標準化対象事務（政令の号）← COVERS ← 仕様書",
    answer=f"政令の {len(affairs)} 号（" + "、".join(f"第{a['no']}号" for a in affairs) + f"）、仕様書 {len({s for a in affairs for s in a['specs']})} 本"
           f"（{sp({s for a in affairs for s in a['specs']})}）。",
    truth="標準化対象事務を定める政令の XML から、各号が掲げる法律を読み取って正解とした。",
    methods=[{"name": "グラフ", **cmp_result("T2", "graph")}, {"name": "RAG（上位10行）", **cmp_result("T2", "rag_top10")},
             {"name": "MDエージェント", **cmp_result("T2", "agent")}],
    verdict="グラフで即答できる",
    note="RAG は政令の表の行を半分しか拾えなかった。1 本の法律が 4 つの号にまたがるので、行を検索するだけでは「すべて」に届かない。")

# =========================================================================================== 課題 3
# 正解: 第5.0版で削除された FAQ と、回答の 15% 以上が書き換わった FAQ。ページ番号の付け替えのような小さな修正は除く
pairs = q("""MATCH (f:Faq {spec_id:'zeimu', faq_version:'4.1'}) OPTIONAL MATCH (f)-[:NEXT]->(n:Faq)
             RETURN f.no AS no, f.answer AS a, n.answer AS b""")
import difflib  # noqa: E402
ratio = {r["no"]: (difflib.SequenceMatcher(None, r["a"] or "", r["b"]).ratio() if r["b"] is not None else 0.0) for r in pairs}
truth3 = {no for no, x in ratio.items() if x < 0.85}
minor3 = {no for no, x in ratio.items() if 0.85 <= x < 1.0}
all41 = {r["no"] for r in q("MATCH (f:Faq {spec_id:'zeimu', faq_version:'4.1'}) RETURN f.no AS no")}
flag1 = {r["no"] for r in q("""MATCH (f:Faq {spec_id:'zeimu', faq_version:'4.1'})-[a:ABOUT]->(r:Requirement) WHERE a.rank = 1
    OPTIONAL MATCH (r)-[v:IN_VERSION]->(:SpecVersion {key:'zeimu@5.0'})
    WITH f, v WHERE v IS NULL OR v.change IN $c RETURN DISTINCT f.no AS no""", c=CHANGED)}
flag3 = {r["no"] for r in q("""MATCH (f:Faq {spec_id:'zeimu', faq_version:'4.1'})-[a:ABOUT]->(r:Requirement)
    OPTIONAL MATCH (r)-[v:IN_VERSION]->(:SpecVersion {key:'zeimu@5.0'})
    WITH f, v WHERE v IS NULL OR v.change IN $c RETURN DISTINCT f.no AS no""", c=CHANGED)}
ag3 = set(AUA.get("U3A", []))
deleted41 = {r["no"] for r in q("""MATCH (f:Faq {spec_id:'zeimu', faq_version:'4.1'}) WHERE NOT (f)-[:NEXT]->() RETURN f.no AS no""")}
add(id="U3A", topic=3, title="仕様書が改定されたとき、どの FAQ を見直すか",
    scene="税務システム標準仕様書が第4.1版から第5.0版に改定された。FAQ はまだ第4.1版のまま。FAQ の担当として、見直しが要る FAQ を先に絞り込みたい。",
    path="FAQ → ABOUT（質問と回答に近い要件、類似度で付与）→ 要件 → IN_VERSION（第5.0版で追加・修正・削除されたか）",
    answer=f"第4.1版の FAQ {len(all41)} 件のうち、結びつけた要件（1 位）が第5.0版で変わったもの {len(flag1)} 件、上位 3 件まで広げると {len(flag3)} 件を要確認とした。",
    truth=f"第5.0版の FAQ で実際に削除されたか、回答の 15% 以上が書き換わったものを正解とした（{len(truth3)} 件。うち削除 {len(deleted41)} 件）。"
          f"ほかに {len(minor3)} 件は小さな修正（参照ページ番号の付け替えなど）で、正解に含めていない。",
    methods=[{"name": "全部見直す（比較の基準）", **score(all41, truth3)},
             {"name": "グラフ: 結んだ要件（1位）が変わった", **score(flag1, truth3)},
             {"name": "グラフ: 結んだ要件（上位3）が変わった", **score(flag3, truth3)}]
    + ([{"name": "MDエージェント（第5.0版の FAQ は見ずに予測）", **score(ag3, truth3)}] if ag3 else []),
    judge=JUDGE.get("about"),
    verdict="今の方法では使えない",
    note=f"第5.0版では {len(all41)} 件中 {len(truth3)} 件が大きく変わったが、グラフの目印はほとんど当たらなかった。"
         "FAQ と要件の結びつき（類似度）が 40 件中 "
         f"{JUDGE.get('about', {}).get('correct', '?')} 件しか正しくない。FAQ の変更の多くは、結びつけた要件の改定とは別の理由（方針の整理、参照先の変更など）で起きているように見える。")

t4 = C["results"]["T4"]
add(id="U3B", topic=3, title="新しい版で、どの FAQ が増えたか",
    scene="税務の FAQ 第5.0版が公開された。前の版から何が増えたかを、自治体向けの説明資料にまとめたい。",
    path="FAQ（第5.0版）に、同じ質問の第4.1版の FAQ が無いもの（質問文を正規化して照合し、NEXT で版をつないである）",
    answer=f"{t4['graph']['n_found']} 件。",
    truth="抽出した FAQ を、句読点と空白を除いた質問文で照合して正解とした。",
    methods=[{"name": "グラフ", **cmp_result("T4", "graph")}, {"name": "RAG（上位10行）", **cmp_result("T4", "rag_top10")},
             {"name": "MDエージェント", **cmp_result("T4", "agent")}],
    verdict="グラフで即答できる",
    note="MDエージェントは、句点の有無だけが違う質問を新しい質問と数えた。RAG は 1 行ずつ取るので、前の版と比べられない。")

t3 = C["results"]["T3"]
add(id="U3C", topic=3, title="新しい版で、どの要件が修正されたか",
    scene="住民記録システム標準仕様書の第6.0版が出た。FAQ や手引きの見直しの前に、修正された要件の一覧がほしい。",
    path="要件 → IN_VERSION（第6.0版、改定種別「修正」）",
    answer=f"{t3['graph']['n_found']} 件。",
    truth="機能要件 Excel の「改定種別」列から数えた。",
    methods=[{"name": "グラフ", **cmp_result("T3", "graph")}, {"name": "RAG（上位10行）", **cmp_result("T3", "rag_top10")},
             {"name": "MDエージェント", **cmp_result("T3", "agent")}],
    verdict="グラフで即答できる",
    note="版ごとの改定種別を関係に持たせてあるので一覧は一発で出る。ただし版で機能IDを振り直す仕様書（国民年金・税務など）では追跡が切れる。")

# =========================================================================================== 課題 4
t1 = C["results"]["T1"]
g1 = set(q("""MATCH (:Business {biz_id:'001'})-[:FLOWS]->(b:Business) WHERE NOT b.external AND b.biz_id <> '001'
              RETURN collect(DISTINCT b.biz_id) AS a""")[0]["a"])
top_items = q("""MATCH (:Business {biz_id:'001'})-[:SENDS]->(k:Link)-[:CARRIES]->(i:DataItem)
                 RETURN i.name AS n, count(DISTINCT k) AS c ORDER BY c DESC LIMIT 5""")
add(id="U4A", topic=4, title="この業務の仕様を変えたら、どこと調整が要るか",
    scene="住民記録システム標準仕様書（住民基本台帳）の改定を検討している。データを受け取っている業務の担当と調整したい。",
    path="業務（住民基本台帳 001）→ SENDS → 連携 → TO → 受け取る業務、連携 → CARRIES → データ項目",
    answer=f"{len(g1)} 業務（{bz(g1)}）。よく渡している項目は " + "、".join(f"{r['n']}（{r['c']} 連携）" for r in top_items) + "。",
    truth="データ要件・連携要件の連携一覧（提供側の O 行と受取側の I 行の両方）から数えた。",
    methods=[{"name": "グラフ", **cmp_result("T1", "graph")}, {"name": "RAG（上位10行）", **cmp_result("T1", "rag_top10")},
             {"name": "MDエージェント", **cmp_result("T1", "agent")}],
    verdict="グラフで即答できる",
    note="RAG は連携表の数行しか返さないので、24 業務を数えられない。MDエージェントは正解したが、業務ごとのファイルを順に読む必要がある。")

t8 = C["results"]["T8"]
spot = {c["no"]: c for c in SPOT}
add(id="U4B", topic=4, title="連携仕様が、消えた要件を参照していないか",
    scene="データ要件・連携要件の改定作業。各連携の「標準仕様書関連箇所」に書いた機能IDが、業務の標準仕様書の最新版にまだあるかを確かめたい。",
    path="連携 → 標準仕様書関連箇所の機能ID（1 セルに複数あれば分ける）→ 要件 → 最新版に残っているか",
    answer=f"{sum(r['機能ID数'] for r in S['s4_ref_mismatch'])} 件。" + "、".join(
        f"{r['参照先の仕様書'].replace('システム標準仕様書', '')}で{r['状態']} {r['機能ID数']} 件（{', '.join(r['例'][:4])}{' ほか' if r['機能ID数'] > 4 else ''}）"
        for r in S["s4_ref_mismatch"]) + "。",
    truth="抽出 JSON から別のコードで数えた。さらに 5 件を、元の Excel（機能要件と連携要件）を開いて確かめた。"
          "この確認で、税務 第6.0版の指定都市向けの機能要件（120 件）を抽出し漏らしていたことが分かり、直してから数え直した"
          "（見出しの「機能ＩＤ」が全角で、要件一覧と判定されていなかった）。下の確認結果 1・3 の「refuted」は、修正前の指摘が誤りだったことを示す。",
    spot=[spot[i] for i in range(1, 6) if i in spot],
    methods=[{"name": "グラフ", **cmp_result("T8", "graph")}, {"name": "RAG（上位10行）", **cmp_result("T8", "rag_top10")},
             {"name": "MDエージェント", **cmp_result("T8", "agent")}],
    verdict="グラフで即答できる",
    note="グラフの答えは抽出の正しさに左右される。原本を開いて数件確かめるだけで抽出漏れが見つかったので、指摘を外に出す前の原本確認は欠かせない。"
         "MDエージェントは 1 セルに複数並んだIDの 2 つめを見落とした（グラフのクエリも最初は同じ見落としをしていた）。"
         "なお MDエージェントの回答は、抽出漏れを直す前の Markdown を読んだもの。")

mis = q("""MATCH (k:Link)-[:REALIZES]->(r:Requirement)-[:IN_SPEC]->(s:Spec)
           WHERE k.impl_type = '◎' AND r.impl IS NOT NULL AND r.impl <> '実装必須' AND NOT r.deleted
           RETURN DISTINCT s.spec_id + ':' + r.req_id AS u, r.impl AS impl""")
gmis = {r["u"] for r in mis}
ag4 = set(AUA.get("U4C", []))
impl_c = Counter(r["impl"] for r in mis)
add(id="U4C", topic=4, title="連携は必須なのに、機能は任意になっていないか",
    scene="ある連携をデータ要件・連携要件では実装必須（◎）としているのに、その連携を使う機能が業務の標準仕様書では標準オプションだと、ベンダーは実装すべきか迷う。そうした食い違いを洗い出したい。",
    path="連携（実装類型 ◎）→ REALIZES → 要件（最新版の実装区分が実装必須でない）",
    answer=f"{len(gmis)} 件（" + "、".join(f"{k} {v} 件" for k, v in impl_c.most_common()) + "）。",
    truth="グラフの結果を基準に、MDエージェントの答えと突き合わせた。さらに 3 件を元の Excel で確かめた。",
    spot=[spot[i] for i in range(6, 9) if i in spot],
    methods=[{"name": "グラフ", "found": len(gmis)}] + ([{"name": "MDエージェント（グラフとの一致）", **score(ag4, gmis)}] if ag4 else []),
    verdict="グラフで即答できる",
    note="◎ が付くのは連携の実装であって、元の機能が任意なら連携も任意に読める。食い違いかどうかの最終判断は所管の解釈が要る。")

one = {r["状態"]: r["連携数"] for r in S["s4_one_sided"]}
di = S["s4_dataitem"]
add(id="U4D", topic=4, title="データ項目の定義や連携の記載が、業務間でそろっているか",
    scene="データ要件・連携要件の横並び点検。同じ連携が提供側と受取側の両方に書かれているか、同じ項目の型・桁数がそろっているかを確かめたい。",
    path="業務 → SENDS → 連携（どちらの業務の表に書かれていたか）／ データ項目（項目名で突き合わせ、型・桁数を比べる）",
    answer=f"業務間の連携 {sum(one.values()):,} 件のうち、受取側にしか書かれていないもの {one.get('受取側のみ', 0)} 件、提供側にしか書かれていないもの {one.get('提供側のみ', 0)} 件。"
           f"2 業務以上に出てくる項目名 {di['shared']:,} 件のうち、型・桁数が割れているもの {di['incons']} 件（生年月日が DATE/10・X/8・X/7、個人番号が X/12・9/10 など）。",
    truth="照合は未実施。項目名が同じでも意味が違うもの（備考・メモなど）を含むので、件数は上限。",
    methods=[{"name": "グラフ", "found": one.get("受取側のみ", 0) + one.get("提供側のみ", 0) + di["incons"]}],
    verdict="点検リストとして使える",
    note="意味の同じ項目をまとめる辞書があれば、本当の食い違いだけに絞れる。")

# ------------------------------------------------------------------------------------------- 出力
TOPICS = {1: "機能要件と根拠法令の関係", 2: "制度改正が複数の事務に及ぼす影響", 3: "仕様書の改定と過去の FAQ の有効性", 4: "仕様書間の依存と整合"}
out = {"topics": TOPICS, "usecases": UC, "agent_meta": {"T": AGM, "U": AU.get("meta", {})}}
(R / "std_verification.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))


def fmt(v):
    return "—" if v is None else (f"{v:.2f}" if isinstance(v, float) else str(v))


md = ["# 課題別ユースケースの検証", "",
      "4 つの課題ごとに、実務の場面を置き、グラフで答えを出し、その答えを確かめた記録です。"
      "「再現率」は正解のうち見つけた割合、「適合率」は出した答えのうち正しかった割合です。", ""]
for t, name in TOPICS.items():
    md.append(f"## 課題 {t}: {name}\n")
    for u in (x for x in UC if x["topic"] == t):
        md += [f"### {u['id']} {u['title']}（判定: {u['verdict']}）", "",
               f"- **場面**: {u['scene']}", f"- **グラフのたどり方**: {u['path']}", f"- **グラフの答え**: {u['answer']}",
               f"- **確かめ方**: {u['truth']}", ""]
        rows = [m for m in u.get("methods", []) if "recall" in m]
        if rows:
            md += ["| 方式 | 出した数 | 正しかった数 | 再現率 | 適合率 |", "|---|---|---|---|---|"]
            md += [f"| {m['name']} | {m.get('found', m.get('n_found', '—'))} | {m.get('correct', '—')} | {fmt(m.get('recall'))} | {fmt(m.get('precision'))} |" for m in rows]
            md.append("")
        if u.get("examples"):
            for e in u["examples"]:
                md.append(f"- {e['kind']}: 「{e['req'].get('f', '')}」{e['req'].get('t', '')[:80]}… → 正解 {'、'.join(e['gold'])}／推定上位 {'、'.join(e['top'])}")
            md.append("")
        if u.get("spot"):
            md += [f"- 原本での確認 {c['no']}: {c['result']} — {c['evidence']}" for c in u["spot"]] + [""]
        md += [f"**分かったこと**: {u['note']}", ""]
(R / "std_verification.md").write_text("\n".join(md))
print("wrote std_verification.{json,md}", len(UC), "use cases")
