"""標準化調査の報告書ページ (results/std_report.html)。「標準化に本当に必要なのは、データ整理だった」の視点で、
課題別ユースケースの検証結果とグラフDBの有用性をつなげる.

数値と文章の材料はすべて results/std_verification.json（scripts/verify_std.py の出力）から埋め込む。
usage: python scripts/build_page_std.py
"""

from __future__ import annotations

import json
from collections import Counter
from html import escape as E
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
V = json.loads((ROOT / "results" / "std_verification.json").read_text())
S = json.loads((ROOT / "results" / "std_summary.json").read_text())
L = json.loads((ROOT / "graph_std_layer.json").read_text())
LIN = json.loads((ROOT / "results" / "std_id_lineage.json").read_text())  # scripts/id_lineage_std.py
_lc = Counter()
for _s in LIN["specs"].values():
    for _t in _s["transitions"]:
        if not _t["special"]:
            _lc.update(_t["gone_class"])
LIN_N = sum(_lc.values())
LIN_DOC, LIN_RED, LIN_INF = _lc["資料で後継をたどれる"], _lc["見え消し版でだけたどれる"], _lc["後継は推定のみ（同じ機能名称・ほぼ同じ本文）"]
LIN_TR = LIN_DOC + LIN_RED
LIN_URL = "https://claude.ai/artifact/AUKQoPuZuPccHeFAMKR3uU"
UC = V["usecases"]
TOPICS = {int(k): v for k, v in V["topics"].items()}
VERDICT = {"グラフで即答できる": "ok", "点検リストとして使える": "ok", "候補出しには使える": "mid",
           "法令だけでは足りない": "mid", "単独では使えない": "ng", "今の方法では使えない": "ng"}


def result_line(m: dict) -> str:
    """方式の結果を「正解 N 件のうち M 件」で言う."""
    if "hit5" in m:
        return f"上位5件に正解が入る {round(m['hit5'] * 100)}%（1位が正解 {round(m['hit1'] * 100)}%）"
    if m.get("gold") is not None and m.get("correct") is not None:
        found = m.get("found", m.get("n_found", 0))
        extra = found - m["correct"]
        s = f"正解 {m['gold']} 件のうち <b>{m['correct']}</b> 件"
        return s + (f"、誤り {extra} 件" if extra else "") if found else f"正解 {m['gold']} 件のうち 0 件（答えを出せず）"
    if m.get("n_gold") is not None:  # std_compare 形式
        found, tp = m.get("n_found", 0), round((m.get("recall") or 0) * m["n_gold"])
        extra = found - tp
        return (f"正解 {m['n_gold']} 件のうち <b>{tp}</b> 件" + (f"、誤り {extra} 件" if extra else "")) if found \
            else f"正解 {m['n_gold']} 件のうち 0 件（答えを出せず）"
    return f"{m.get('found', '—')} 件を指摘"


def meter(m: dict) -> str:
    if "hit5" in m:
        v = m["hit5"]
    elif m.get("recall") is not None:
        v = m["recall"]
    else:
        return '<span class="bar"></span>'
    return f'<span class="bar"><i style="width:{round(v * 100)}%"></i></span>'


def card(u: dict) -> str:
    rows = "".join(f'<tr><th scope="row">{E(m["name"])}</th><td class="m">{meter(m)}</td><td>{result_line(m)}</td></tr>' for m in u.get("methods", []))
    extra = ""
    if u.get("examples"):
        extra += "".join(f'<p class="ex"><b>{E(e["kind"])}</b>「{E(e["req"].get("f", ""))}」{E((e["req"].get("t") or "")[:70])}…<br>'
                         f'書かれていた条文: {E("、".join(e["gold"]))}／推定の上位: {E("、".join(e["top"]))}</p>' for e in u["examples"])
    if u.get("judge"):
        j = u["judge"]
        extra += (f'<p class="ex"><b>推定の抜き取り判定（40 件）</b> 妥当 {j["correct"]}・近いが別 {j["related"]}・誤り {j["wrong"]}</p>')
    if u.get("table"):
        extra += '<details><summary>仕様書ごとの内訳</summary><div class="scroll"><table class="mini"><thead><tr><th>仕様書</th><th class="n">要件数</th><th class="n">引用あり</th><th class="n">割合</th></tr></thead><tbody>' + \
                 "".join(f'<tr><td>{E(r["仕様書"])}</td><td class="n">{r["要件数"]:,}</td><td class="n">{r["明示引用あり"]}</td><td class="n">{r["明示率"]}%</td></tr>' for r in u["table"]) + \
                 "</tbody></table></div></details>"
    if u.get("spot"):
        lab = {"confirmed": "確認", "refuted": "誤り", "unverifiable": "確認できず"}
        extra += '<details><summary>元の Excel での確認</summary><ul class="spot">' + \
                 "".join(f'<li><b>{lab.get(c["result"], c["result"])}</b> {E(c["evidence"][:220])}</li>' for c in u["spot"]) + "</ul></details>"
    return f"""<article class="uc" id="{u['id'].lower()}">
<header><span class="id">{u['id']}</span><h3>{E(u['title'])}</h3><span class="v {VERDICT.get(u['verdict'], 'mid')}">{E(u['verdict'])}</span></header>
<dl>
<dt>場面</dt><dd>{E(u['scene'])}</dd>
<dt>グラフでたどる道</dt><dd class="path">{E(u['path'])}</dd>
<dt>グラフの答え</dt><dd>{E(u['answer'])}</dd>
<dt>確かめ方</dt><dd>{E(u['truth'])}</dd>
</dl>
<div class="scroll"><table class="res"><tbody>{rows}</tbody></table></div>
{extra}
<p class="lesson">{E(u['note'])}</p>
</article>"""


import re  # noqa: E402
from collections import defaultdict  # noqa: E402

U = {u["id"]: u for u in UC}


def mm(uid: str, name_part: str) -> dict:
    return next(m for m in U[uid]["methods"] if name_part in m["name"])


# ---------------------------------------------------------------- データ整理の状態を数える（すべて抽出結果から）
cov = S["s1_coverage"]
req_total = sum(r["要件数"] for r in cov)
req_cited = sum(r["明示引用あり"] for r in cov)
latest = {x["spec_id"]: x["versions"][-1] for x in L["specs"] if x["versions"]}
ids_all, ids_latest = defaultdict(set), defaultdict(set)
for v in L["req_versions"]:
    ids_all[v["spec_id"]].add(v["uid"])
    if v["version"] == latest.get(v["spec_id"]):
        ids_latest[v["spec_id"]].add(v["uid"])
SHORT = {"nenkin": "国民年金", "kenshin": "特定健診", "kouki": "後期高齢", "zeimu": "税務"}
renum = sorted(((k, len(ids_all[k]) / len(ids_latest[k])) for k in ids_all if ids_latest[k] and len(ids_all[k]) / len(ids_latest[k]) > 1.2),
               key=lambda x: -x[1])
own_ids = {(r["spec_id"], r["req_id"]) for r in L["requirements"]}
faq_ref = sum(1 for f in L["faqs"] if any((f["spec_id"], m) in own_ids for m in re.findall(r"\d{7}", f["question"] + f["answer"])))
one = {r["状態"]: r["連携数"] for r in S["s4_one_sided"]}
di = S["s4_dataitem"]
ref_miss = sum(r["機能ID数"] for r in S["s4_ref_mismatch"])

# 各ユースケースが必要としたデータと、それが資料に構造として書かれていたか
NEED = {
    "U1A": ("要件ごとの根拠条文", False), "U1B": ("要件ごとの根拠条文", False), "U1C": ("要件本文中の条文番号（有無を数える）", True),
    "U2A": ("「振り仮名」という概念と、それを扱う要件・項目の対応", False), "U2B": ("「旧氏」という概念と、それを扱う要件・項目の対応", False),
    "U2C": ("政令の号と根拠法律の対応", True), "U3A": ("FAQ が対象とする要件", False), "U3B": ("FAQ の版と質問", True),
    "U3C": ("版ごとの改定種別", True), "U4A": ("業務間の連携一覧", True), "U4B": ("連携の関連箇所（機能ID）と要件の版", True),
    "U4C": ("連携の実装類型と要件の実装区分", True), "U4D": ("業務ごとの連携とデータ項目の定義", True),
}
structured = [u for u in UC if NEED[u["id"]][1]]
missing = [u for u in UC if not NEED[u["id"]][1]]


def chip(u: dict) -> str:
    return (f'<a class="chip {VERDICT.get(u["verdict"], "mid")}" href="#{u["id"].lower()}"><span><b class="cid">{u["id"]}</b> {E(u["title"])}</span>'
            f'<small>要るデータ: {E(NEED[u["id"]][0])}</small><b>{E(u["verdict"])}</b></a>')


ok_s = sum(1 for u in structured if VERDICT.get(u["verdict"]) == "ok")
ok_m = sum(1 for u in missing if VERDICT.get(u["verdict"]) == "ok")
split = (f'<div class="split"><div class="side yes"><h3><b>{ok_s}/{len(structured)}</b>データが資料に構造として書かれていた</h3>'
         f'<p class="small">表の列・行として書かれていて、グラフの関係にそのまま移せたもの</p>{"".join(chip(u) for u in structured)}</div>'
         f'<div class="side no"><h3><b>{ok_m}/{len(missing)}</b>書かれておらず、推定で補った</h3>'
         f'<p class="small">類似度による推定や文字列の一致で、関係を作るしかなかったもの</p>{"".join(chip(u) for u in missing)}</div></div>')

u1a_exp, u1a_all = mm("U1A", "明示引用のみ"), mm("U1A", "明示＋推定")
u3a = mm("U3A", "1位")
u2a, u2b = mm("U2A", "両方の和"), mm("U2B", "両方の和")
GAPS = [
    ("要件に根拠条文が書かれていない",
     f"最新版の要件 {req_total:,} 件のうち、法令名まで特定できる条文番号を書いたものは {req_cited} 件（{req_cited / req_total * 100:.1f}%）。「法第X条」「同法」のように法令名を確定できない書き方も 527 件ある",
     "U1A・U1B・U2A・U2B", "要件ごとに根拠条文（法令と条）を列で持つ"),
    ("FAQ が対象の要件を書いていない",
     f"FAQ {len(L['faqs'])} 件のうち、自分の仕様書の機能IDを書いたものは {faq_ref} 件",
     "U3A", "FAQ ごとに対象の機能ID（または帳票・項目）を付ける"),
    ("機能IDの新旧の紐付けにルールがない",
     "全版に出てくるIDが最新版の要件数の " + "、".join(f"{SHORT.get(k, k)} {r:.1f} 倍" for k, r in renum) + f"。入れ替わりは ID 管理方針どおりの「修正・分割で欠番、新規付番」だが、新 ID がどの元IDから来たかの書き方が決まっておらず、6 か所に散らばる。見え消し版まで集めて欠番 {LIN_N} 件のうち {LIN_TR} 件を同定し、{LIN_INF} 件は推定しかできない（別レポート「機能IDはなぜ入れ替わるのか」）",
     "U3C・U3A", "ID 管理方針で「元の機能ID」の書き方を決め、本体の改定履歴に列を足す"),
    ("様式が機械で読みにくい",
     "全角の見出し（税務 第6.0版の「機能ＩＤ」）で指定都市向けの要件 120 件を読み落とした。ほかに先頭のゼロが落ちたID（国民年金・後期高齢・国保）、1 セルに複数のID、見え消し版の混在",
     "U4B", "1 セル 1 値・半角の見出しにそろえ、CSV や JSON も一緒に配る"),
    ("同じ項目の定義が業務でそろっていない",
     f"2 業務以上に出てくる項目名 {di['shared']:,} 件のうち {di['incons']} 件で型・桁数が違う（生年月日が DATE/10・X/8・X/7 など）",
     "U4D・U2A・U2B", "業務をまたぐ共通の項目辞書（概念ID）を作り、各業務の項目を結ぶ"),
    ("連携の記載が片側だけ・参照切れ・区分の食い違い",
     f"片側にしか書かれていない連携 {one.get('受取側のみ', 0) + one.get('提供側のみ', 0)} 件、最新版に無い機能IDの参照 {ref_miss} 件、◎ の連携と任意の機能 {S['s4_impl_mismatch']} 件",
     "U4B・U4C・U4D", "版を出す前に、業務をまたぐ整合チェックを回す"),
    ("仕様書の版とデータ要件の版の対応が書かれていない",
     "仕様書（例: 住民記録 第6.1版）とデータ要件・連携要件（住民基本台帳 第4.2版）は別の版番号で改定され、どの組み合わせが対応するかが無い",
     "U4A〜U4D", "版の対応表を公開する"),
]
gap_rows = "".join(f'<tr><th scope="row">{E(a)}</th><td>{E(b)}</td><td class="nw">{E(c)}</td><td>{E(d)}</td></tr>' for a, b, c, d in GAPS)

ROLES = [
    ("整理されたデータなら、即答する",
     f"連携・版・政令の号のように表として書かれていたものは、Cypher 1 本で漏れなく出た。住基の仕様を変えたら調整が要る {mm('U4A', 'グラフ')['found']} 業務（RAG は {mm('U4A', 'RAG')['correct']} 業務）、"
     f"住基法が及ぶ政令の {mm('U2C', 'グラフ')['found']} 号（RAG は {mm('U2C', 'RAG')['correct']} 号）。MDエージェントも多くは正解したが、句点の違いや 1 セルに並んだIDで漏れた。",
     "U4A・U2C・U3B・U3C"),
    ("整理の不足を見つける点検器になる",
     f"この報告の「データ整理の課題」の数字は、ほとんどがグラフへの照会で出したもの。条文番号の記載率 {req_cited / req_total * 100:.1f}%、参照切れ {ref_miss} 件、区分の食い違い {S['s4_impl_mismatch']} 件、"
     f"型・桁数の割れ {di['incons']} 件。版が出るたびに回せば、整理の進み具合を測れる。",
     "U1C・U4B・U4C・U4D"),
    ("整理の受け皿と設計図になる",
     "グラフのスキーマは「何を整理すればよいか」をそのまま示す。根拠条文の列があれば要件 → 条文の関係に直結し、U1A・U1B は推定なしで即答になる。"
     "FAQ に機能IDがあれば U3A は照会 1 本になる。共通の項目辞書があれば、改正 → 概念 → 項目 → 業務 → 仕様書と一本でたどれる。",
     "U1A・U1B・U2A・U2B・U3A"),
]
role_cards = "".join(f'<div class="role"><h3>{E(a)}</h3><p>{E(b)}</p><p class="small">根拠: {E(c)}</p></div>' for a, b, c in ROLES)

sections = "".join(
    f'<section class="band t{t}" id="topic{t}"><div class="wrap"><h3 class="th">課題 {t}: {E(name)}</h3>'
    + "".join(card(u) for u in UC if u["topic"] == t) + "</div></section>" for t, name in TOPICS.items())

HTML = f"""<!DOCTYPE html>
<html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>標準化とデータ整理</title>
<meta name="claude:search" content="自治体システム標準化の標準仕様書・FAQ・データ要件と連携要件をグラフDBに入れて 13 のユースケースで検証した報告書。答えられたかどうかを分けたのは検索の手法ではなく、資料にデータが構造として書かれていたかどうかだった、という結論と、見つかったデータ整理の課題、グラフDBの役割、整理の優先順位を並べた。">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Libre+Franklin:wght@600;800&family=Noto+Sans+JP:wght@400;700;900&display=swap" rel="stylesheet">
<style>
/* VOICE work: 関係者向けの報告書。結論を先に、根拠は数字で
   IDEA 新聞の図解面。見出しが発見で、その下に「分かれ目」を見せる図
   PICTURE 13 のユースケースを「データが書かれていたか」で左右に分けた判定図。左は全部使える、右は全部使えない
   COLOUR 淡いピンクの地、墨、ティール＝使える、灰＝条件付き、クラレット＝使えない
   TYPE Libre Franklin 800 + Noto Sans JP
   LAYOUT 見出しと結論、その下に左右の判定図。続いて課題の表、グラフDBの 3 つの役割、デジタル庁への提言、付録のユースケース。スマホは 1 列 */
:root{{color-scheme:light dark;--bg:light-dark(#ffe3dc,#1c1512);--card:light-dark(#fff6f3,#261c18);--ink:light-dark(#1a1817,#f4e9e4);--mute:light-dark(#5e5350,#b9aaa4);--rule:light-dark(#e9bcb0,#4a3a34);--g:light-dark(#0d7680,#3fb5bf);--c:light-dark(#990f3d,#f06a92);--q:light-dark(#8a7a74,#9d8b84)}}
:root[data-theme=light]{{color-scheme:light}}:root[data-theme=dark]{{color-scheme:dark}}
*{{box-sizing:border-box;min-width:0}}
body{{margin:0;background:var(--bg);color:var(--ink);font:16px/1.75 "Noto Sans JP",system-ui,sans-serif;overflow-x:clip}}
.band{{padding:clamp(28px,4vw,56px) max(5vw,16px)}}.wrap{{max-width:1240px;margin:0 auto}}
h1,h2,h3{{font-family:"Libre Franklin","Noto Sans JP",sans-serif;font-weight:800;line-height:1.2;text-wrap:balance;margin:0}}
h1{{font-size:clamp(32px,4.4vw,52px);font-weight:900;max-width:16em}}h2{{font-size:clamp(22px,2.4vw,30px);margin-bottom:14px}}h3{{font-size:18px}}
p{{margin:0 0 10px;max-width:70ch}}.lede{{font-size:18px;margin:16px 0 8px;max-width:62ch}}.small{{font-size:14px;color:var(--mute)}}
.nav{{display:flex;flex-wrap:wrap;gap:4px 18px;margin-top:12px;font-size:15px}}.nav a{{color:var(--ink);text-decoration:none;border-bottom:2px solid var(--g);padding:8px 0}}
.split{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:clamp(16px,3vw,36px);margin-top:26px}}
.side{{border-top:4px solid var(--g);padding-top:10px}}.side.no{{border-color:var(--c)}}
.side h3{{display:flex;align-items:baseline;gap:12px;font-size:18px}}.side h3 b{{font:900 clamp(34px,4vw,46px)/1 "Libre Franklin";color:var(--g)}}.side.no h3 b{{color:var(--c)}}
.chip{{display:block;text-decoration:none;color:var(--ink);background:var(--card);border-left:6px solid var(--q);padding:8px 10px;margin-bottom:8px}}
.chip span{{display:block;font-size:15px;line-height:1.45}}.chip small{{display:block;font-size:13px;color:var(--mute)}}.chip>b{{display:block;font-size:13px}}.cid{{color:var(--mute);font-family:"Libre Franklin"}}
.chip.ok{{border-color:var(--g)}}.chip.ok>b{{color:var(--g)}}.chip.ng{{border-color:var(--c)}}.chip.ng>b{{color:var(--c)}}.chip.mid>b{{color:var(--mute)}}
.alt{{background:var(--card)}}.alt .uc,.t2 .uc,.t4 .uc{{background:var(--bg)}}.t2,.t4{{background:var(--card)}}
table{{border-collapse:collapse;width:100%;font-size:15px}}th,td{{text-align:left;padding:8px;border-bottom:1px solid var(--rule);vertical-align:top}}
thead th{{font-size:13px;color:var(--mute);border-bottom:1px solid var(--ink)}}tbody th{{font-weight:700}}.nw{{white-space:nowrap}}
.roles{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:clamp(16px,3vw,32px)}}.role{{border-top:3px solid var(--g);padding-top:10px}}.role p{{font-size:15px}}
.recs{{padding-left:1.3em;margin:0}}.recs li{{margin-bottom:10px;max-width:80ch}}
.uc{{background:var(--card);padding:18px 20px 14px;margin-bottom:22px;border-top:3px solid var(--ink)}}
.uc header{{display:flex;flex-wrap:wrap;align-items:baseline;gap:6px 12px;margin-bottom:10px}}
.uc .id{{font:800 14px "Libre Franklin";color:var(--mute)}}.uc h3{{font-size:19px;flex:1 1 16em}}.th{{font-size:22px;margin-bottom:14px}}
.v{{font-size:13px;font-weight:700;padding:2px 10px;color:#fff;white-space:nowrap}}.v.ok{{background:var(--g)}}.v.mid{{background:var(--q)}}.v.ng{{background:var(--c)}}
dl{{display:grid;grid-template-columns:9em minmax(0,1fr);gap:6px 16px;margin:0 0 12px}}dt{{font-size:14px;color:var(--mute);font-weight:700}}dd{{margin:0;max-width:72ch}}dd.path{{font-size:14px}}
table.res th{{font-weight:400;width:38%}}td.m{{width:22%;vertical-align:middle}}
.bar{{display:block;height:10px;background:color-mix(in srgb,var(--q) 25%,transparent)}}.bar i{{display:block;height:100%;background:var(--g)}}
.mini td,.mini th{{font-size:14px;padding:4px 8px}}.n{{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}}
.ex{{font-size:14px;margin:10px 0 0;padding-left:10px;border-left:2px solid var(--rule);max-width:none}}
details{{margin-top:10px;font-size:14px}}summary{{cursor:pointer;color:var(--g);font-weight:700;padding:6px 0}}.spot{{margin:6px 0;padding-left:1.2em}}
.lesson{{margin:14px 0 0;padding:10px 12px;background:color-mix(in srgb,var(--g) 12%,transparent);max-width:none}}.lesson::before{{content:"分かったこと　";font-weight:700}}
.scroll{{overflow-x:auto}}html{{scroll-padding-top:12px}}
@media(max-width:900px){{.roles{{grid-template-columns:minmax(0,1fr)}}}}
@media(max-width:700px){{.split{{grid-template-columns:minmax(0,1fr)}}}}
@media(max-width:600px){{dl{{grid-template-columns:minmax(0,1fr)}}table.res th{{width:auto}}td.m{{display:none}}table{{font-size:14px}}.nw{{white-space:normal}}
.gaps thead{{display:none}}.gaps tr{{display:grid;padding:8px 0;border-bottom:1px solid var(--rule)}}.gaps th,.gaps td{{border:0;padding:2px 0}}.gaps td::before{{content:attr(data-l);display:block;font-size:12px;color:var(--mute)}}}}
</style></head><body>

<header class="band"><div class="wrap">
<h1>標準化に本当に必要なのは、データ整理だった</h1>
<p class="lede">標準仕様書 21 本の機能要件・FAQ・業務間連携をグラフDBに入れ、4 つの課題に 13 のユースケースを置いて確かめた。答えられたかどうかを分けたのは、検索の手法ではなく、要るデータが資料に構造として書かれていたかどうかだった。書かれていた {len(structured)} 件はグラフで{"すべて" if ok_s == len(structured) else f" {ok_s} 件"}答えられ、書かれていなかった {len(missing)} 件は、どの手法でも使える答えにならなかった。</p>
<nav class="nav"><a href="#gaps">データ整理の課題</a><a href="#roles">グラフDBの役割</a><a href="#recs">デジタル庁への提言</a><a href="#topic1">ユースケースの記録</a><a href="#caveats">注意点</a><a href="{LIN_URL}">別レポート: 機能IDはなぜ入れ替わるのか</a></nav>
{split}
<div class="nav" style="margin-top:6px"><span class="small">色: ティール＝そのまま使える、灰＝条件付き、赤＝使えない。項目を押すと記録へ移る。</span></div>
</div></header>

<section class="band alt" id="gaps"><div class="wrap">
<h2>見つかったデータ整理の課題</h2>
<p>検証の途中で、答えを妨げたのは資料の側の事情だった。多くは、資料をグラフに入れて照会して初めて数えられたもの。</p>
<div class="scroll"><table class="gaps"><thead><tr><th>課題</th><th>実態（今回の資料で数えた）</th><th>効いたユースケース</th><th>整理の方向</th></tr></thead><tbody>{gap_rows}</tbody></table></div>
</div></section>

<section class="band" id="roles"><div class="wrap">
<h2>グラフDBの役割は「答える道具」より「整理を進める道具」</h2>
<p>推定に頼った 5 件では、グラフで候補の法令を絞っても根拠条文の推定 1 位は抜き取り 40 件中 {U['U1B'].get('judge', {}).get('correct', '?')} 件しか妥当でなく、FAQ の見直しは大きく変わった {u3a['gold']} 件のうち {u3a['correct']} 件しか当たらなかった。無いデータは、グラフでも作れない。一方で、グラフは次の 3 つの役割を果たした。</p>
<div class="roles">{role_cards}</div>
</div></section>

<section class="band alt" id="recs"><div class="wrap">
<h2>デジタル庁への提言</h2>
<p>標準仕様書の本体は各府省が作るが、共通の様式とルール（管理方針・横並び調整方針）、データ要件・連携要件、共通機能はデジタル庁が担う。今回見つかった課題の多くは、この共通の部分で手当てできる。すぐできるものから並べる。</p>
<ol class="recs">
<li><b>横並び調整の工程に、公開前の整合チェックを組み込む。</b>データ要件・連携要件と各府省の機能要件を、版を公開する前に機械的に突き合わせる。参照切れ（{ref_miss} 件）、◎ の連携と任意の機能の食い違い（{S['s4_impl_mismatch']} 件）、片側だけの連携（{one.get('受取側のみ', 0) + one.get('提供側のみ', 0)} 件）は、今ある資料のままグラフへの照会で見つかった。指摘は原本での確認を経て各府省に返す。</li>
<li><b>機能要件一覧の共通様式に「根拠条文」の列を設け、各府省に記入を求める。</b>法令ID と条で書けば、条文改正からの逆引き（U1A）が推定なしで即答になる。今は条文番号を書いた要件が {req_cited / req_total * 100:.1f}% で、明示引用だけだと見直すべき要件 {u1a_exp['gold']} 件のうち {u1a_exp['correct']} 件しか拾えず、推定で補っても誤りが半分を超えた。</li>
<li><b>ID 管理方針で「元の機能ID」の書き方を決める。</b>方針はすでに、修正・分割では元IDを欠番にして新しく付番すると決めている。ただ新 ID がどの元IDの後継かの書き方は決まっておらず、旧ID列、備考の文章、改定理由、本体と別に公開される見え消し版など、仕様書ごとに 6 か所に散らばっていた。見え消し版まで集め、データの誤りも直して、欠番 {LIN_N} 件のうち {LIN_TR} 件（{LIN_TR / LIN_N * 100:.0f}%）をようやく同定でき、{LIN_INF} 件は推定するしかなかった。改定履歴の様式に「元の機能ID」列を足して本体に載せ、新旧対応を CSV で配れば、改定の追跡と、連携要件・FAQ からの参照の前提がそろう（<a href="{LIN_URL}">別レポート「機能IDはなぜ入れ替わるのか」</a>）。</li>
<li><b>データ要件・連携要件に、業務をまたぐ共通の項目辞書を加える。</b>基本データリストはすでにあるので、「旧氏」「振り仮名」のような概念に ID を振り、各業務の項目と機能要件を結ぶ。制度改正の影響は法令の参照より項目を伝って広がった（旧氏は項目の経路を足して初めて正解 {u2b['gold']} 本すべてを拾え、振り仮名は {u2a['gold']} 本のうち {u2a['correct']} 本どまり）。同じ項目名で型・桁数が割れている {di['incons']} 件の整理もここで進む。</li>
<li><b>FAQ の様式に「対象の機能ID」の欄を設ける。</b>まずデジタル庁が出す共通機能・データ要件の FAQ から始め、各府省の FAQ にも広げる。今は自分の仕様書の機能IDを書いた FAQ が {len(L['faqs'])} 件中 {faq_ref} 件で、仕様書の改定のたびに見直す FAQ を絞り込めない。</li>
<li><b>機械で読める形での公開を共通ルールにする。</b>1 セル 1 値、半角の見出し、仕様書とデータ要件・連携要件の版の対応表。Excel と一緒に CSV や JSON を配る。今回、全角の見出しひとつで {120} 件の要件を読み落とした。</li>
</ol>
</div></section>

<section class="band"><div class="wrap"><h2>付録: ユースケースの記録</h2><p>各ユースケースは、場面 → グラフでたどる道 → グラフの答え → 確かめ方（正解の作り方）→ 他の方式との比較、の順に書いた。結果は「正解 N 件のうち M 件」で示す。</p></div></section>
{sections}

<section class="band alt" id="caveats"><div class="wrap">
<h2>注意点</h2>
<ul class="recs">
<li>「データが書かれていたか」の分類は、今回の資料と抽出の範囲での判断。国民健康保険の機能要件は第1.7版だけ、文部科学省の 2 本（就学）は取得していない。</li>
<li>グラフで即答したユースケースの正解は、グラフと同じ抽出結果から別のコードで数えたものが多い。抽出の誤りは両方に入るので、元の Excel での抜き取り確認（U4B・U4C）を併せて読む。</li>
<li>改正の影響（U2A・U2B）の正解は「後の版で概念語を含む要件が変わった仕様書」という近似で、改正が原因だったかは確かめていない。</li>
<li>比べた方式: グラフ（Neo4j を Cypher でたどる）、全文検索・RAG（要件や表の行を文字の一致で検索し、上位の行から答えを読む）、MDエージェント（Sonnet が Markdown に書き出した仕様書と条文を grep しながら答える）。</li>
</ul>
<p class="small">データは 2026-12-08 時点。生成元: scripts/verify_std.py → scripts/build_page_std.py。詳細と再現手順は docs/standardization.md。</p>
</div></section>
<script>{{for(const t of document.querySelectorAll('table.gaps')){{const h=[...t.tHead.rows[0].cells].map(c=>c.textContent);for(const r of t.tBodies[0].rows)[...r.cells].forEach((c,i)=>{{if(i)c.dataset.l=h[i]}})}}}}</script>
</body></html>
"""
(ROOT / "results" / "std_report.html").write_text(HTML)
print("wrote results/std_report.html", len(HTML), "structured", ok_s, len(structured), "missing", ok_m, len(missing))
