"""自治体向けユースケース実験. 結果を results/usecases_report.md に出力する.

usage: python scripts/usecases.py
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from neo4j import GraphDatabase

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results"
OUT.mkdir(exist_ok=True)
driver = GraphDatabase.driver("bolt://127.0.0.1:7687", auth=("neo4j", "lawgraph-pass"))
md: list[str] = []
summary: dict = {}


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


def section(title: str, purpose: str, cypher: str) -> None:
    md.append(f"\n## {title}\n\n**業務上の狙い**: {purpose}\n")
    md.append("<details><summary>Cypher</summary>\n\n```cypher\n" + cypher.strip() + "\n```\n</details>\n")


# =====================================================================
md.append("# 法令グラフDB 自治体向けユースケース実験レポート\n")
stats = q("""CALL () { MATCH (n) RETURN labels(n)[0] AS k, count(*) AS c
              UNION ALL MATCH ()-[r]->() RETURN type(r) AS k, count(*) AS c }
             RETURN k AS 要素, c AS 件数 ORDER BY c DESC""")
md.append("### グラフ規模\n\n" + table(stats))
summary["stats"] = stats

# ---------------------------------------------------------------- UC1
c1 = """
MATCH (l:Law)-[:HAS_ARTICLE]->(a:Article)-[d:DELEGATES]->(:DelegationType {name:'条例'})
RETURN l.domain AS 分野, l.title AS 法令, count(DISTINCT a) AS 条例委任条文数,
       l.last_amendment_enforced AS 直近改正施行日
ORDER BY 条例委任条文数 DESC"""
section("UC1 条例委任事項の棚卸し（例規担当）",
        "法律が「条例で定める」と自治体に委ねている事項を法令横断で洗い出し、"
        "例規集との突合・未整備条例の発見・法改正時の例規改正チェックリストに使う。", c1)
r = q(c1)
md.append(table(r))
c1b = """
MATCH (l:Law {domain:'福祉・医療・子育て'})-[:HAS_ARTICLE]->(a)-[d:DELEGATES]->(:DelegationType {name:'条例'})
WHERE l.last_amendment_enforced >= date('2025-01-01')
RETURN l.title AS 法令, a.label AS 条, d.para AS 項, d.sentence AS 委任文
ORDER BY l.title, a.num LIMIT 15"""
md.append("\n**ドリルダウン**: 2025年以降に改正施行された福祉系法令の条例委任条文（例規改正チェック候補）\n\n"
          "```cypher\n" + c1b.strip() + "\n```\n")
md.append(table(q(c1b), maxw=110))
summary["uc1_total"] = q("MATCH (a)-[:DELEGATES]->(:DelegationType {name:'条例'}) RETURN count(DISTINCT a) AS n")[0]["n"]

# ---------------------------------------------------------------- UC2
c2 = """
MATCH (target:Article {uid: $uid})
MATCH p = (src:Article)-[:REFERS_TO|CITES*1..2]->(target)
WITH target, src, min(length(p)) AS hop
MATCH (l:Law {law_id: src.law_id})
RETURN l.domain AS 分野, l.title AS 法令, hop AS ホップ, count(DISTINCT src) AS 影響条文数,
       collect(DISTINCT src.label)[..4] AS 例
ORDER BY ホップ, 影響条文数 DESC"""
section("UC2 法改正の影響範囲分析（法務・政策法務）",
        "ある条文が改正されたとき、それを直接・間接に参照している条文（他法令含む）を辿り、"
        "影響を受ける所管課・例規・システム改修を事前に把握する。"
        "例: 指定都市制度（地方自治法 第252条の19）の改正を想定。", c2)
r = q(c2, uid="322AC0000000067#252_19")
md.append(table(r, maxw=90))
summary["uc2_laws"] = len({x["法令"] for x in r})
summary["uc2_articles"] = sum(x["影響条文数"] for x in r)

c2b = """
MATCH (l:Law) WHERE l.last_amendment_enforced >= date('2026-01-01')
OPTIONAL MATCH (l)-[:HAS_ARTICLE]->(a)<-[:CITES]-(s:Article) WHERE s.law_id <> l.law_id
RETURN l.title AS 法令, l.last_amendment_enforced AS 改正施行日, l.last_amendment_law AS 改正法,
       count(DISTINCT s.law_id) AS 被引用法令数
ORDER BY 改正施行日 DESC"""
md.append("\n**2026年に改正施行された法令と、他法令からの被引用数（影響の広がりの目安）**\n\n```cypher\n" + c2b.strip() + "\n```\n")
md.append(table(q(c2b), maxw=60))

# ---------------------------------------------------------------- UC3
c3 = """
MATCH (l:Law)-[:HAS_ARTICLE]->(a)-[r:ASSIGNS]->(x:Actor)
WHERE x.name IN ['市町村長','市町村','普通地方公共団体の長','市町村の選挙管理委員会','保護の実施機関']
RETURN l.domain AS 分野,
  sum(CASE r.modality WHEN '義務' THEN 1 ELSE 0 END) AS 義務,
  sum(CASE r.modality WHEN '努力義務' THEN 1 ELSE 0 END) AS 努力義務,
  sum(CASE r.modality WHEN '権限' THEN 1 ELSE 0 END) AS 権限,
  sum(CASE r.modality WHEN '原則' THEN 1 ELSE 0 END) AS 原則,
  sum(CASE r.modality WHEN '禁止' THEN 1 ELSE 0 END) AS 禁止,
  count(*) AS 計
ORDER BY 計 DESC"""
section("UC3 主体別 権限・義務マップ（業務棚卸し・BPR・標準化）",
        "「市町村長は、…しなければならない」等の文から、市町村側の主体に課された義務・権限・努力義務を"
        "分野別に集計。業務一覧（事務事業の法的根拠）作成、システム標準化の要件確認、新任管理職の所管把握に使う。", c3)
md.append(table(q(c3)))
c3b = """
MATCH (l:Law {domain:'防災・危機管理'})-[:HAS_ARTICLE]->(a)-[r:ASSIGNS {modality:'義務'}]->(x:Actor)
WHERE x.name IN ['市町村長','市町村']
WITH l, a, x, r ORDER BY a.num
WITH l, collect({条: a.label, 主体: x.name, 規定文: r.sentence})[..4] AS rows
UNWIND rows AS row
RETURN l.title AS 法令, row.条 AS 条, row.主体 AS 主体, row.規定文 AS 規定文"""
md.append("\n**ドリルダウン**: 防災分野で市町村（長）に課された義務\n\n```cypher\n" + c3b.strip() + "\n```\n")
md.append(table(q(c3b), maxw=120))

# ---------------------------------------------------------------- UC4
c4 = """
MATCH (l:Law)-[:HAS_ARTICLE]->(a)-[h:HAS_PERIOD]->(p:Period)
WHERE p.kind = '以内' AND l.title IN $laws
  AND h.sentence =~ '.*(届出|届け出|申請|請求|決定|通知|裁決|訴え).*'
  AND NOT h.sentence =~ '.*(事業者|開設者|法人|理事|清算人).*'
WITH l, a, p, h ORDER BY p.days
WITH l, a, collect(p.text)[0] AS 期間, min(p.days) AS 日数換算, collect(h.sentence)[0] AS 規定文
RETURN l.title AS 法令, a.label AS 条, 期間, 日数換算, 規定文
ORDER BY 法令, 日数換算 LIMIT 40"""
WINDOW_LAWS = ["住民基本台帳法", "戸籍法", "生活保護法", "行政不服審査法", "行政事件訴訟法",
               "国民健康保険法", "災害対策基本法", "行政手続法", "個人情報の保護に関する法律"]
section("UC4 法定期限一覧（窓口・進捗管理）",
        "住民向け窓口に関わる法令（住基・戸籍・生活保護・行政不服審査 等）から、届出・申請・決定・通知などの法定期限を横断抽出し、窓口案内や処理期限アラート（業務システムの期限設定）の根拠表を作る。", c4)
md.append(table(q(c4, laws=WINDOW_LAWS), maxw=110))
c4b = """
MATCH (p:Period)<-[:HAS_PERIOD]-(a) WITH p, count(*) AS n, collect(DISTINCT a.law_title)[..5] AS laws
RETURN p.text AS 期間表現, n AS 出現数, laws AS 主な法令 ORDER BY n DESC LIMIT 10"""
md.append("\n**期間表現の頻度**\n\n" + table(q(c4b)))

# ---------------------------------------------------------------- UC5
c5 = """
MATCH (t:Term)<-[d:DEFINES]-(a:Article)
WHERE t.name IN $terms
RETURN t.name AS 用語, a.law_title AS 法令, a.label AS 定義条文, d.definition AS 定義文
ORDER BY 用語, 法令"""
section("UC5 法令間の用語定義の比較（窓口・法務相談）",
        "同じ言葉でも法令ごとに定義・範囲が異なる（例:「本人」「指定都市」「個人番号」）。"
        "定義元条文を並べて比較し、部署間の解釈ずれ・窓口での誤案内を防ぐ。", c5)
shared = q("""MATCH (t:Term)<-[:DEFINES]-(a) WITH t, count(DISTINCT a.law_id) AS n WHERE n >= 2
              RETURN t.name AS 用語, n AS 定義法令数 ORDER BY n DESC LIMIT 15""")
md.append("**複数法令で定義されている用語（上位）**\n\n" + table(shared))
md.append("\n**定義の比較例**\n\n" + table(q(c5, terms=["本人", "個人番号", "要配慮個人情報"]), maxw=120))
summary["uc5_shared_terms"] = q("""MATCH (t:Term)<-[:DEFINES]-(a) WITH t, count(DISTINCT a.law_id) AS n
                                   WHERE n >= 2 RETURN count(t) AS n""")[0]["n"]

# ---------------------------------------------------------------- UC6
c6 = """
MATCH (s:Article)-[:CITES]->(t:Article)
MATCH (ls:Law {law_id: s.law_id}), (lt:Law {law_id: t.law_id})
WHERE ls.domain <> lt.domain
RETURN ls.domain AS 引用元分野, lt.domain AS 引用先分野, count(*) AS 引用数,
       collect(DISTINCT ls.title + '→' + lt.title)[..3] AS 例
ORDER BY 引用数 DESC LIMIT 15"""
section("UC6 庁内連携マップ（分野間の法的依存関係）",
        "分野（≒所管部署）をまたぐ条文引用を集計し、制度改正時に協議すべき部署の組合せや、"
        "共通基盤（税・住基・マイナンバー・行政手続）への依存度を可視化する。", c6)
md.append(table(q(c6), maxw=100))
c6b = """
MATCH (l:Law)-[:HAS_ARTICLE]->(a)-[:CITES_LAW]->(e:ExternalLaw)
WITH e, count(DISTINCT l) AS n, collect(DISTINCT l.domain) AS domains
WHERE n >= 2
RETURN e.title AS 未収録法令, n AS 引用元法令数, domains AS 引用元分野 ORDER BY n DESC LIMIT 12"""
md.append("\n**収録外で複数法令から引用されている法令（次に取り込むべき候補）**\n\n```cypher\n" + c6b.strip() + "\n```\n")
md.append(table(q(c6b)))

# ---------------------------------------------------------------- UC7
c7 = """
MATCH (a:Article)-[:CITES]-(b:Article)
WHERE a.law_id IN $disaster AND NOT b.law_id IN $disaster
RETURN a.law_title AS 防災法令, a.label AS 条, b.law_title AS 連携先法令, b.label AS 連携先条
ORDER BY a.law_title, a.num LIMIT 20"""
section("UC7 災害対応の根拠チェーン（防災・危機管理）",
        "発災時に必要となる手続（避難指示→避難所→罹災証明→生活再建支援）の根拠条文と、"
        "個人情報・住民記録など他分野との接点を辿る。防災計画・BCP・受援計画の根拠整理に使う。", c7)
disaster = [x["law_id"] for x in q("MATCH (l:Law {domain:'防災・危機管理'}) RETURN l.law_id AS law_id")]
md.append(table(q(c7, disaster=disaster), maxw=60))
c7b = """
MATCH (s:Article {uid:'336AC0000000223#60'}), (t:Article {uid:'410AC0100000066#3'})
MATCH p = shortestPath((s)-[:REFERS_TO|CITES|HAS_ARTICLE|INCLUDES*..8]-(t))
RETURN [n IN nodes(p) | coalesce(n.law_title + ' ' + n.label, n.title, n.name)] AS 経路"""
md.append("\n**避難指示（災対法60条）から被災者生活再建支援金（支援法3条）までの最短経路**\n\n```cypher\n" + c7b.strip() + "\n```\n")
md.append(table(q(c7b), maxw=400))
c7c = """
CALL db.index.fulltext.queryNodes('article_text', '避難行動要支援者 OR 個別避難計画') YIELD node, score
WITH node, score LIMIT 6
OPTIONAL MATCH (node)-[:CITES|REFERS_TO]->(r)
RETURN node.law_title AS 法令, node.label AS 条, round(score,2) AS score,
       collect(DISTINCT r.law_title + ' ' + r.label)[..4] AS 参照先"""
md.append("\n**全文検索×グラフ: 「避難行動要支援者」関連条文と参照先**\n\n" + table(q(c7c), maxw=100))

# ---------------------------------------------------------------- UC8
c8 = """
MATCH (a:Article)
OPTIONAL MATCH (a)<-[r:REFERS_TO|CITES]-(s)
WITH a, count(r) AS indeg, count(DISTINCT s.law_id) AS from_laws
WHERE indeg > 0
RETURN a.law_title AS 法令, a.label AS 条, indeg AS 被参照数, from_laws AS 参照元法令数
ORDER BY from_laws DESC, indeg DESC LIMIT 15"""
section("UC8 重要条文ランキング（職員研修・ナレッジ整備）",
        "被参照数・参照元法令の多様性が高い条文は制度の“要”。新任職員研修の必修条文リストや、"
        "FAQ・業務マニュアルで優先的に解説すべき条文の選定に使う。", c8)
md.append(table(q(c8)))

# ---------------------------------------------------------------- UC9 GraphRAG 検索実験
QA = [
    ("引っ越してきた人の転入届はいつまでに出す必要がありますか", "342AC0000000081#22"),
    ("処分に不服があるときの審査請求はいつまでにできますか", "426AC0000000068#18"),
    ("災害の被災者から罹災証明書の交付を求められた場合", "336AC0000000223#90_2"),
    ("特定空家等の所有者に除却や修繕を勧告できますか", "426AC1000000127#22"),
    ("生活保護の申請があったときの決定と通知の期限", "325AC0000000144#24"),
    ("市町村長が住民に避難指示を出す権限", "336AC0000000223#60"),
    ("行政機関が保有個人情報を目的外に利用や提供できる場合", "415AC0000000057#69"),
    ("住民が職員の違法な公金支出について監査を求める制度", "322AC0000000067#242"),
    ("不利益処分の前に行う聴聞の通知に記載する事項", "405AC0000000088#15"),
    ("災害救助法による救助の種類 避難所や応急仮設住宅", "322AC0000000118#4"),
    ("被災世帯に支給する被災者生活再建支援金", "410AC0100000066#3"),
    ("要介護認定を受けるための申請手続", "409AC0000000123#27"),
]
LUCENE_SPECIAL = re.compile(r'[+\-&|!(){}\[\]^"~*?:\\/？、。]')


def ft(question: str, k: int) -> list[dict]:
    text = LUCENE_SPECIAL.sub(" ", question)
    return q("""CALL db.index.fulltext.queryNodes('article_text', $t) YIELD node, score
                RETURN node.uid AS uid, node.caption AS caption, score LIMIT $k""", t=text, k=k)


def graph_rerank(question: str, k: int, pool: int = 30) -> list[dict]:
    """全文検索候補 pool 件を、グラフ構造で再スコアリングする.
    - 候補集合内で他候補から参照される条文（局所ハブ）を加点
    - 条見出し（caption）が質問語と重なる条文を加点
    - 定義条文（DEFINES のみで本文が薄い）を減点
    """
    cands = ft(question, pool)
    if not cands:
        return []
    uids = [c["uid"] for c in cands]
    local = {r["uid"]: r["n"] for r in q("""
        UNWIND $uids AS u MATCH (a:Article {uid: u})
        OPTIONAL MATCH (a)<-[:REFERS_TO|CITES]-(s:Article) WHERE s.uid IN $uids
        OPTIONAL MATCH (a)-[:REFERS_TO|CITES]->(t:Article) WHERE t.uid IN $uids
        RETURN u AS uid, count(DISTINCT s) + count(DISTINCT t) AS n""", uids=uids)}
    defn = {r["uid"] for r in q("""UNWIND $uids AS u MATCH (a:Article {uid:u})-[:DEFINES]->()
                                     WHERE a.caption = '定義' RETURN DISTINCT u AS uid""", uids=uids)}
    qgrams = {question[i : i + 2] for i in range(len(question) - 1)}
    top = cands[0]["score"]
    out = []
    for c in cands:
        cap = c["caption"] or ""
        cap_overlap = len({cap[i : i + 2] for i in range(len(cap) - 1)} & qgrams)
        s = c["score"] / top + 0.15 * local.get(c["uid"], 0) + 0.25 * cap_overlap
        s -= 0.3 if c["uid"] in defn else 0
        out.append({**c, "gscore": s})
    return sorted(out, key=lambda x: -x["gscore"])[:k]


def hit_rank(rows, gold):
    for i, r in enumerate(rows, 1):
        if r["uid"] == gold:
            return i
    return None


section("UC9 GraphRAG 検索実験（問い合わせ対応・生成AI活用）",
        "住民・職員の自然文の質問から根拠条文を探す。全文検索（CJK bigram）単体と、"
        "候補集合のグラフ構造（参照関係・条見出し・定義条文）で再ランキングした場合の Recall を比較し、"
        "さらに上位条文の 1-hop 近傍（参照先・用語定義）を LLM へのコンテキストとして付加できるかを確認する。",
        "CALL db.index.fulltext.queryNodes('article_text', $question) YIELD node, score ...\n"
        "// + 候補集合内の REFERS_TO/CITES 次数・caption 一致・定義条文減点で再スコア（scripts/usecases.py: graph_rerank）")
rows, agg = [], {"ft@1": 0, "ft@5": 0, "g@1": 0, "g@5": 0}
for question, gold in QA:
    a = hit_rank(ft(question, 30), gold)
    b = hit_rank(graph_rerank(question, 30), gold)
    agg["ft@1"] += a == 1
    agg["ft@5"] += bool(a and a <= 5)
    agg["g@1"] += b == 1
    agg["g@5"] += bool(b and b <= 5)
    rows.append({"質問": question, "正解条文": gold, "全文検索の順位": a or ">30", "グラフ再ランク後の順位": b or ">30"})
n = len(QA)
md.append(table(rows, maxw=60))
md.append(f"\n| 手法 | Recall@1 | Recall@5 |\n|---|---|---|\n"
          f"| 全文検索のみ | {agg['ft@1']}/{n} | {agg['ft@5']}/{n} |\n"
          f"| 全文検索 + グラフ再ランク | {agg['g@1']}/{n} | {agg['g@5']}/{n} |\n")
summary["uc9"] = agg | {"n": n}

ctx = q("""
MATCH (a:Article {uid:'325AC0000000144#24'})
OPTIONAL MATCH (a)-[:REFERS_TO|CITES]->(r:Article)
OPTIONAL MATCH (a)-[:ASSIGNS]->(x:Actor)
OPTIONAL MATCH (a)-[:HAS_PERIOD]->(p:Period)
OPTIONAL MATCH (a)-[:DELEGATES]->(d:DelegationType)
RETURN a.law_title + ' ' + a.label AS 起点,
       collect(DISTINCT r.label + ' ' + coalesce(r.caption,'')) AS 参照先条文,
       collect(DISTINCT x.name) AS 主体, collect(DISTINCT p.text) AS 期間, collect(DISTINCT d.name) AS 委任先""")
md.append("\n**LLM 投入用コンテキスト拡張の例**（生活保護法第24条の 1-hop 近傍）\n\n" + table(ctx, maxw=200))

(OUT / "usecases_report.md").write_text("\n".join(md))
(OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=str))
print(json.dumps(summary, ensure_ascii=False, indent=1, default=str))
driver.close()
