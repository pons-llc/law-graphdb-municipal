"""標準化調査のレポートページ (results/std_report.html) を結果ファイルから生成する.

数値はすべて results/std_summary.json, std_compare.json, std_grounding_eval.json,
eval_std/judge_result.json, eval_std/agent_answers.json から埋め込む（手入力しない）。
usage: python scripts/build_page_std.py
"""

from __future__ import annotations

import json
from html import escape as E
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
R = ROOT / "results"
S = json.loads((R / "std_summary.json").read_text())
C = json.loads((R / "std_compare.json").read_text())
G = json.loads((R / "std_grounding_eval.json").read_text())
J = json.loads((ROOT / "eval_std" / "judge_result.json").read_text())["summary"]
A = json.loads((ROOT / "eval_std" / "agent_answers.json").read_text()).get("meta", {})
QA = json.loads((ROOT / "eval_std" / "qa.json").read_text())
QA = QA if isinstance(QA, list) else QA["tasks"]
NAMES = {s["spec_id"]: s["name"].replace("システム標準仕様書", "").replace("標準仕様書", "")
         for s in json.loads((ROOT / "graph_std_layer.json").read_text())["specs"]}
STAT = {x["要素"]: x["件数"] for x in S["stats"]}


def n(x: int) -> str:
    return f"{x:,}"


def bar(v: float | None, cls: str = "") -> str:
    """値 0..1 の横棒（HTML の % 幅）。値は右の列に出す。"""
    w = 0 if v is None else round(v * 100)
    return f'<span class="bar {cls}"><i style="width:{w}%"></i></span>'


# ---------------------------------------------------------------- 列挙 8 問
SHORT = {"T1": "住基から受け取る業務", "T2": "住基法が根拠の政令の号", "T3": "住民記録6.0版「修正」の機能ID",
         "T4": "税務FAQ 5.0版で新規の質問", "T5": "「旧氏」の項目を持つ業務", "T6": "戸籍が振り仮名を渡す業務",
         "T7": "戸籍法を明示引用する仕様書", "T8": "最新版にない参照機能ID"}
res = C["results"]
METH = [("graph", "グラフ", "g"), ("rag_top10", "RAG", "r"), ("agent", "MDエージェント", "a")]
enum_rows = []
for t in QA:
    tid = t["id"]
    cells = "".join(
        f'<td class="v">{bar(res[tid].get(m, {}).get("recall"), c)}<b>{res[tid].get(m, {}).get("recall", 0):.2f}</b></td>'
        for m, _, c in METH)
    enum_rows.append(f'<tr><th scope="row"><span class="tid">{tid}</span> {E(SHORT.get(tid, tid))}</th>'
                     f'<td class="num">{C["gold_sizes"][tid]}</td>{cells}</tr>')
avg = {m: sum(res[t["id"]].get(m, {}).get("recall", 0) for t in QA) / len(QA) for m, _, _ in METH}

# ---------------------------------------------------------------- 課題 1
LABEL = {"bm25": "全文検索（全法令）", "vector": "ベクトル（全法令）", "hybrid": "ハイブリッド（全法令）",
         "graph_vec": "グラフで絞ったベクトル", "graph_hyb": "グラフで絞ったハイブリッド"}
s1_rows = "".join(
    f'<tr class="{"hl" if k == "graph_hyb" else ""}"><th scope="row">{LABEL[k]}</th>'
    f'<td class="v">{bar(v["hit5"], "g" if k.startswith("graph") else "q")}<b>{v["hit5"]:.2f}</b></td>'
    f'<td class="num">{v["hit1"]:.2f}</td><td class="num">{v["hit10"]:.2f}</td></tr>'
    for k, v in G["summary"].items())
cov = sorted(S["s1_coverage"], key=lambda r: -r["明示率"])
cov_rows = "".join(f'<tr><th scope="row">{E(r["仕様書"].replace("システム標準仕様書", "").replace("標準仕様書", ""))}</th>'
                   f'<td class="num">{n(r["要件数"])}</td><td class="v">{bar(r["明示率"] / 10, "q")}<b>{r["明示率"]}%</b></td></tr>'
                   for r in cov)


def stack(d: dict) -> str:
    tot = sum(d.values())
    parts = [("correct", "妥当", "ok"), ("related", "関連条文・別の要件", "mid"), ("wrong", "誤り", "ng")]
    seg = "".join(f'<i class="{c}" style="flex:{d[k]}" title="{lab} {d[k]}"></i>' for k, lab, c in parts if d[k])
    key = "".join(f'<span><i class="{c}"></i>{lab} {d[k]}</span>' for k, lab, c in parts)
    return f'<div class="stk">{seg}</div><div class="key">{key}<span class="tot">計 {tot} 件</span></div>'


# ---------------------------------------------------------------- 課題 2
s2_blocks = []
for case in S["s2"]:
    rows = "".join(
        f'<tr class="{"hl" if ch["経路"].startswith("グラフ全") else ""}"><th scope="row">{E(ch["経路"])}</th>'
        f'<td class="v">{bar(ch["再現率"], "g" if not ch["経路"].startswith("（") else "q")}<b>{ch["再現率"]:.2f}</b></td>'
        f'<td class="num">{ch["適合率"]:.2f}</td><td class="num">{ch["予測"]}</td></tr>' for ch in case["channels"])
    truth = "、".join(NAMES.get(x, x) for x in case["truth"])
    s2_blocks.append(f'<div class="case"><h4>{E(case["case"])}</h4><p class="small">正解 {len(case["truth"])} 本: {E(truth)}</p>'
                     f'<div class="scroll"><table><thead><tr><th>経路</th><th>再現率</th><th>適合率</th><th>予測数</th></tr></thead>'
                     f'<tbody>{rows}</tbody></table></div></div>')

# ---------------------------------------------------------------- 課題 3
f3 = S["s3_flag"]
prec = f3["tp"] / (f3["tp"] + f3["fp"])
rec = f3["tp"] / (f3["tp"] + f3["fn"])
base = (f3["tp"] + f3["fn"]) / f3["n"]

# ---------------------------------------------------------------- 課題 4
one = {r["状態"]: r["連携数"] for r in S["s4_one_sided"]}
ref_miss = sum(r["機能ID数"] for r in S["s4_ref_mismatch"])
ref_rows = "".join(f'<tr><td>{E(r["参照先の仕様書"])} {E(r["仕様書の版"])}</td><td>{E(r["状態"])}</td>'
                   f'<td class="num">{r["機能ID数"]}</td><td><code>{E(", ".join(r["例"]))}</code></td></tr>'
                   for r in S["s4_ref_mismatch"])
hubs = S["s4_hubs"][:10]
hmax = max(h["提供先"] for h in hubs)
hub_rows = "".join(f'<tr><th scope="row">{E(h["ID"])} {E(h["業務"])}</th>'
                   f'<td class="v">{bar(h["提供先"] / hmax, "g")}<b>{h["提供先"]}</b></td><td class="num">{h["受取元"]}</td></tr>'
                   for h in hubs)
di = S["s4_dataitem"]
FIG = [(ref_miss, "連携仕様が参照する機能IDのうち、最新版の仕様書に無いもの"),
       (S["s4_impl_mismatch"], "連携は実装必須（◎）なのに、対応する要件は必須でないもの"),
       (one.get("受取側のみ", 0) + one.get("提供側のみ", 0), f"片側の仕様にしか書かれていない連携（全 {n(sum(one.values()))} 件中）"),
       (di["incons"], f"業務によって型・桁数が違うデータ項目名（{n(di['shared'])} 件中）")]
figs = "".join(f'<div class="fg"><b>{n(v)}</b><span>{E(t)}</span></div>' for v, t in FIG)

secs = [("q4", "仕様書間の整合"), ("q1", "根拠法令"), ("q2", "制度改正の影響"), ("q3", "FAQの有効性"),
        ("cmp", "検索方式の比較"), ("next", "今後に向けて"), ("lim", "限界")]
nav = "".join(f'<a href="#{k}">{v}</a>' for k, v in secs)

HTML = f"""<!DOCTYPE html>
<html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>標準仕様書グラフ検証</title>
<meta name="claude:search" content="自治体システム標準化の標準仕様書（機能要件・FAQ・データ要件と連携要件）を法令グラフに重ね、根拠法令、制度改正の影響、FAQの有効性、仕様書間の整合をグラフDBで検証したレポート。グラフ・RAG・MDエージェントの列挙精度の比較表と、方式別の横棒グラフを載せた新聞の図解面のような技術レポート。">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Libre+Franklin:wght@400;600;800&family=Noto+Sans+JP:wght@400;700;900&display=swap" rel="stylesheet">
<style>
/* VOICE work: 調査結果の報告。結論を先に、数字は表と棒で
   IDEA 新聞の図解面。見出しが発見、その下に注記つきの図
   PICTURE 列挙 8 問 × 3 方式の再現率マトリクス（グラフだけが全部埋まる）
   COLOUR 淡いピンクの地、墨、ティール＝グラフ、クラレット＝不整合と失敗
   TYPE Libre Franklin 800 + Noto Sans JP
   LAYOUT 上段: 見出しと結論の左、マトリクスの右。下に不整合の数字。スマホは縦積み */
:root{{color-scheme:light dark;--bg:light-dark(#ffe3dc,#1c1512);--card:light-dark(#fff4f0,#261c18);--ink:light-dark(#1a1817,#f4e9e4);--mute:light-dark(#5e5350,#b9aaa4);--rule:light-dark(#e9bcb0,#4a3a34);--g:light-dark(#0d7680,#3fb5bf);--c:light-dark(#990f3d,#f06a92);--q:light-dark(#b9a8a2,#6d5d57)}}
:root[data-theme=light]{{color-scheme:light}}:root[data-theme=dark]{{color-scheme:dark}}
*{{box-sizing:border-box;min-width:0}}
body{{margin:0;background:var(--bg);color:var(--ink);font:16px/1.7 "Noto Sans JP","Libre Franklin",system-ui,sans-serif;overflow-x:clip}}
.band{{padding:clamp(28px,4vw,56px) max(5vw,16px)}}
.wrap{{max-width:1240px;margin:0 auto}}
h1,h2,h3,h4{{font-family:"Libre Franklin","Noto Sans JP",sans-serif;font-weight:800;line-height:1.15;letter-spacing:-.01em;text-wrap:balance;margin:0}}
h1{{font-size:clamp(30px,4vw,46px);font-weight:900}}
h2{{font-size:clamp(24px,2.6vw,32px);margin-bottom:12px}}
h3{{font-size:19px;margin:28px 0 8px}}h4{{font-size:17px;margin:0 0 4px}}
p{{margin:0 0 12px;max-width:68ch}}.small{{font-size:14px;color:var(--mute)}}
.top{{display:grid;grid-template-columns:minmax(0,5fr) minmax(0,7fr);gap:clamp(24px,4vw,56px);align-items:start}}
.lede{{font-size:18px;margin-top:16px}}
.nav{{display:flex;gap:6px 18px;flex-wrap:wrap;margin-top:22px;font-size:15px}}
.nav a{{color:var(--ink);text-decoration:none;border-bottom:2px solid var(--g);padding:8px 0}}
.panel{{background:var(--card);border-top:3px solid var(--ink);padding:16px 18px 12px}}
.panel h3{{margin:0 0 4px}}
table{{border-collapse:collapse;width:100%;font-size:15px}}
th,td{{text-align:left;padding:7px 8px;border-bottom:1px solid var(--rule);vertical-align:middle}}
thead th{{font-size:13px;color:var(--mute);font-weight:600;border-bottom:1px solid var(--ink)}}
tbody th{{font-weight:400}}
.num{{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}}
td.v{{white-space:nowrap;width:30%}}td.v b{{display:inline-block;width:3.2em;text-align:right;font-weight:600;font-variant-numeric:tabular-nums;font-size:14px}}
.bar{{display:inline-block;width:calc(100% - 3.6em);height:12px;background:color-mix(in srgb,var(--q) 25%,transparent);vertical-align:middle}}
.bar i{{display:block;height:100%;background:var(--ink)}}.bar.g i{{background:var(--g)}}.bar.r i{{background:var(--c)}}.bar.a i{{background:var(--mute)}}.bar.q i{{background:var(--q)}}
tr.hl th{{font-weight:700}}
.tid{{font-family:"Libre Franklin";font-weight:800;color:var(--mute);margin-right:4px}}
.figs{{display:grid;grid-template-columns:repeat(auto-fit,minmax(13em,1fr));gap:0;border-top:3px solid var(--ink)}}
.fg{{padding:14px 16px 14px 0;border-bottom:1px solid var(--rule)}}
.fg b{{display:block;font:900 clamp(34px,4vw,48px)/1 "Libre Franklin",sans-serif;color:var(--c)}}.fg span{{font-size:14px}}
.cols{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:clamp(20px,3vw,44px)}}
.cases{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:24px}}
.stk{{display:flex;height:26px;margin:8px 0 6px}}.stk i{{display:block}}
.ok{{background:var(--g)}}.mid{{background:var(--q)}}.ng{{background:var(--c)}}
.key{{display:flex;flex-wrap:wrap;gap:4px 16px;font-size:14px}}.key i{{display:inline-block;width:12px;height:12px;margin-right:5px;vertical-align:-1px}}.key .tot{{color:var(--mute)}}
.cm{{display:grid;grid-template-columns:auto 1fr 1fr;max-width:420px;font-size:15px}}
.cm div{{padding:10px;border-bottom:1px solid var(--rule);text-align:right;font-variant-numeric:tabular-nums}}
.steps{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:0 clamp(20px,3vw,40px);counter-reset:s}}
.step{{border-top:3px solid var(--ink);padding:14px 0 18px}}.step h3{{margin:0 0 8px;font-size:18px}}
.step h3::before{{counter-increment:s;content:counter(s);display:inline-block;width:1.6em;height:1.6em;line-height:1.6em;text-align:center;margin-right:8px;background:var(--g);color:var(--bg);font-size:14px}}
.step p{{font-size:15px}}.step .tag{{font-size:13px;color:var(--mute)}}
@media(max-width:900px){{.steps{{grid-template-columns:repeat(2,minmax(0,1fr))}}}}
@media(max-width:600px){{.steps{{grid-template-columns:minmax(0,1fr)}}}}
.cm .h{{text-align:left;color:var(--mute);font-size:13px}}.cm .tp{{background:color-mix(in srgb,var(--g) 22%,transparent);font-weight:700}}
.dark{{background:var(--ink);color:var(--bg)}}.dark .small{{color:color-mix(in srgb,var(--bg) 75%,var(--ink))}}
ul{{padding-left:1.2em;margin:0 0 12px}}li{{margin-bottom:6px;max-width:72ch}}
code{{font-size:13px;overflow-wrap:anywhere}}
pre,.scroll{{overflow-x:auto}}html{{scroll-padding-top:16px}}
@media(max-width:900px){{.top,.cols{{grid-template-columns:minmax(0,1fr)}}.cases{{grid-template-columns:minmax(0,1fr)}}}}
@media(max-width:600px){{table{{font-size:13px}}th,td{{padding:6px 4px}}td.v{{width:40%}}.lede{{font-size:16px}}}}
</style></head><body>

<header class="band"><div class="wrap top">
<div>
<h1>グラフDBが確実に効くのは、標準仕様書どうしの食い違いの発見だった</h1>
<p class="lede">標準仕様書 21 本の機能要件 {n(STAT["Requirement"])} 件・FAQ・業務間連携を法令グラフに重ねて 4 つの課題を試した。仕様書間の整合と構造をたどる列挙ではグラフが確実に答えたが、根拠条文の推定と古い FAQ の検出は、類似度に頼る限り実用の精度に届かなかった。</p>
<p class="small">データは 2026-12-08 時点。数値はすべて結果ファイルから生成（scripts/build_page_std.py）。</p>
<nav class="nav">{nav}</nav>
</div>
<div class="panel">
<h3>「全部挙げて」8 問の再現率</h3>
<p class="small">正解は抽出 JSON から別のコードで数えた。平均: グラフ {avg["graph"]:.2f}、RAG {avg["rag_top10"]:.2f}、MDエージェント {avg["agent"]:.2f}</p>
<div class="scroll"><table><thead><tr><th>問</th><th class="num">正解</th><th>グラフ</th><th>RAG</th><th>MDエージェント</th></tr></thead>
<tbody>{"".join(enum_rows)}</tbody></table></div>
</div>
</div></header>

<section class="band dark" id="q4"><div class="wrap">
<h2>課題 4: 仕様書間の食い違いは、Cypher 1 本ずつで出る</h2>
<p class="small">データ要件・連携要件（業務間の連携 {n(STAT["Link"])} 件、データ項目 {n(STAT["DataItem"])} 件）と各業務の機能要件を突き合わせた。</p>
<div class="figs">{figs}</div>
</div></section>

<section class="band"><div class="wrap cols">
<div>
<h3>最新版の仕様書に無い機能IDを参照する連携</h3>
<p>税務は第6.0版で削除した要件を、データ要件・連携要件がまだ参照している。連携仕様の改定が仕様書の改定に追いついていない可能性がある。</p>
<div class="scroll"><table><thead><tr><th>参照先</th><th>状態</th><th class="num">ID数</th><th>機能ID</th></tr></thead><tbody>{ref_rows}</tbody></table></div>
<p class="small">「0020002/0020004」のように 1 セルに複数のIDを書いた参照も 1 件ずつ照合した。</p>
</div>
<div>
<h3>改定の影響が広いハブ業務</h3>
<p>住民基本台帳の仕様を変えると、データを受け取る {hubs[0]["提供先"]} 業務の確認が要る。</p>
<div class="scroll"><table><thead><tr><th>業務</th><th>提供先の業務数</th><th class="num">受取元</th></tr></thead><tbody>{hub_rows}</tbody></table></div>
</div>
</div></section>

<section class="band" id="q1" style="background:var(--card)"><div class="wrap">
<h2>課題 1: 根拠条文は、ほとんどの要件に書かれていない</h2>
<div class="cols">
<div>
<h3>明示的に条文を引用している要件の割合</h3>
<div class="scroll"><table><thead><tr><th>仕様書（最新版）</th><th class="num">要件数</th><th>明示率</th></tr></thead><tbody>{cov_rows}</tbody></table></div>
<p class="small">棒の右端は 10%。法令名まで解決できた引用だけを数えた（解決率 41%）。</p>
</div>
<div>
<h3>根拠条文の推定: グラフで法令を絞ると上がる</h3>
<p>正解は明示引用 {G["n_gold_edges"]} 本（{G["n_queries"]} 要件）。クエリから条文番号を除いて測った。グラフの絞り込みは正解の法令の {round(G["candidate_law_coverage"] * 100)}% を含む。</p>
<div class="scroll"><table><thead><tr><th>方式</th><th>Hit@5</th><th class="num">Hit@1</th><th class="num">Hit@10</th></tr></thead><tbody>{s1_rows}</tbody></table></div>
<h3>引用のない要件に付けた推定（1 位）を抜き取ると</h3>
{stack(J["grounded"])}
<p style="margin-top:12px">誤りの多くは、EUC・検索・印刷・履歴管理のような根拠条文を持たないシステム機能に、語の似た条文を当てたもの。「根拠のない要件」と「推定に失敗した要件」を分けられないので、推定は人が確認する候補リストにとどまる。</p>
</div>
</div>
</div></section>

<section class="band" id="q2"><div class="wrap">
<h2>課題 2: 改正の影響は、法令よりデータ項目を伝って広がる</h2>
<p>改正の起点（法令と概念語）から影響を受ける仕様書を予測し、後の版で実際にその概念を含む要件が変わった仕様書と比べた。L1 事務の根拠法令、L2 明示引用、L3 推定根拠、D1 そのデータ項目を受け取る業務。</p>
<div class="cases">{"".join(s2_blocks)}</div>
<p style="margin-top:16px">法令の経路は、その法令を直接の根拠にする事務（戸籍・人口動態・火葬など）しか返さない。旧氏のように住民情報を受け取る税・福祉の仕様書へ広がる改正は、データ項目の経路を足して初めて拾えた。ただし D1 は広く拾いすぎるので、概念語の全文検索と組み合わせて絞る。正解は「概念語を含む要件が後で変わった仕様書」という近似。</p>
</div></section>

<section class="band" id="q3" style="background:var(--card)"><div class="wrap cols">
<div>
<h2>課題 3: 古くなった FAQ は、この方法では見つからなかった</h2>
<p>税務 FAQ（第1.0〜5.1版の {f3["n"]} 件）で、「FAQ に結んだ要件が後の版で変わった」を要確認の目印にした。正解は、次の版で FAQ が削除されたか回答が変わったもの。</p>
<p>適合率 <b>{prec:.2f}</b>、再現率 <b>{rec:.2f}</b>。FAQ が変わる割合は {base:.2f} なので、当てずっぽうより悪い。FAQ が機能IDを書くのは約 1% で、FAQ と要件を確実に結ぶ手がかりがない。</p>
</div>
<div>
<div class="cm" role="table" aria-label="要確認フラグの当たり外れ">
<div class="h"></div><div class="h">FAQ が変わった</div><div class="h">変わらず</div>
<div class="h">フラグあり</div><div class="tp">{f3["tp"]}</div><div>{f3["fp"]}</div>
<div class="h">フラグなし</div><div>{f3["fn"]}</div><div>{f3["tn"]}</div>
</div>
<h3>FAQ → 要件の対応を抜き取ると</h3>
{stack(J["about"])}
<p style="margin-top:12px">経費・適合確認・変更手続のような方針の FAQ が、同じ少数の一般的な要件に集まる。FAQ の改訂は要件の改定より、運用方針の整理で起きているように見える。</p>
</div>
</div></section>

<section class="band" id="cmp"><div class="wrap cols">
<div>
<h2>検索方式の比較: 数え上げはグラフ、探索はエージェント</h2>
<ul>
<li>RAG は表の行を数件返すだけで「全部」を数えられない。前回の法令検索と同じ結果。</li>
<li>MDエージェント（Sonnet、Markdown を grep）は 8 問で約 {round(A.get("seconds", 0))} 秒・{n(A.get("tokens", 0))} トークン。T8 で 1 セルに複数並んだIDの 2 つめと、前の版にしか無いIDを見落とした。T4 では句点の有無だけが違う質問を新規と数えた。</li>
<li>グラフは 1 問数ミリ秒で、何度でも同じ答えを返す。</li>
</ul>
</div>
<div>
<h3>グラフの満点は割り引いて読む</h3>
<p>正解とグラフは同じ抽出結果から作っている。測ったのは「抽出したデータを正しくたどれるか」で、抽出の正しさではない。また Cypher も書き方しだいで漏れる。課題 4 のクエリは最初、1 セルに複数並んだIDを照合し漏らして 15 件中 2 件を落としていた（直して一致）。</p>
</div>
</div></section>

<section class="band" id="next"><div class="wrap">
<h2>今後に向けて: 整合チェックを運用に乗せ、推定は「書いてもらう」と「概念」で置き換える</h2>
<p>効いたもの・効かなかったものから、次に打つ手を優先順に並べた。</p>
<div class="steps">
<div class="step"><h3>整合チェックを版ごとに回す</h3><p>課題 4 のクエリは推定を含まない照合なので、仕様書やデータ要件の新しい版が出るたびに回し、前回との差分だけを見る回帰チェックにできる。所管に伝える前に、今回の件数を原本の Excel で確かめる。</p><p class="tag">すぐできる</p></div>
<div class="step"><h3>根拠条文は「列」で持ってもらう</h3><p>推定が外れる主因は検索方式ではなく、要件の大半が根拠条文を持たない一般機能であること。要件を「法定の手続・記載事項」と「一般機能」に先に分け、前者だけ候補を出して人が確定する。本筋は機能要件一覧に根拠条文の列を設けてもらうこと。</p><p class="tag">要件の分類から</p></div>
<div class="step"><h3>改正の影響は「概念」を軸にたどる</h3><p>旧氏・振り仮名の影響は、法令の参照ではなくデータ項目を伝って広がった。概念のノードに法令の定義語・データ項目・要件を結べば、改正 → 項目 → 受取業務 → 仕様書と一本でたどれる。正解は改定概要・新旧対照から実際の改定として作り直す。</p><p class="tag">グラフの拡張</p></div>
<div class="step"><h3>FAQ は種類を分け、食い違いで判定する</h3><p>方針・運用の FAQ と、個別の機能・帳票の FAQ を分け、後者だけを要件に結ぶ。古さは「結んだ要件が変わったか」ではなく、「新しい版の本文と回答が食い違うか」を LLM に判定させる形に変える。</p><p class="tag">方法の作り直し</p></div>
<div class="step"><h3>版をまたいで要件をつなぐ</h3><p>機能IDが版で振り直される仕様書がある。改定概要の新旧番号や本文の類似度で同じ要件をつなぎ、本文も版ごとに持つ。Excel の表記の揺れで照合が何度も漏れたので、件数の急な増減を検知するチェックも入れる。</p><p class="tag">データの持ち方</p></div>
<div class="step"><h3>独立した正解を作り、推定は必ず抜き取る</h3><p>グラフの満点は抽出と同じ材料で測った結果。業務担当者に要件と根拠条文の対応を 50 件ほど付けてもらい、独立した正解セットを作る。推定の関係は使う前に抜き取りで測る（今回 40 件の判定は 1 分程度）。次はエージェントに Cypher を道具として持たせる組み合わせを試す。</p><p class="tag">評価</p></div>
</div>
</div></section>

<section class="band" id="lim" style="background:var(--card)"><div class="wrap">
<h2>限界</h2>
<ul>
<li>同じ仕様書で版ごとに機能IDを振り直しているものがある（国民年金・特定健診・後期高齢・税務）。版をまたいだ追跡は、IDが続いている範囲でしか正しくない。</li>
<li>要件の本文は最新版だけを持ち、版ごとには実装区分・改定種別・本文のハッシュだけを持つ。</li>
<li>国民健康保険の機能要件は第1.7版だけ。文部科学省の 2 本（就学）は取得していない。</li>
<li>推定リンク（根拠条文 {n(STAT["GROUNDED_IN"])} 本、FAQ → 要件 {n(STAT["ABOUT"])} 本）は類似度による候補で、確定した関係として使わない。</li>
</ul>
<p class="small">詳細と再現手順: docs/standardization.md、results/std_usecases_report.md</p>
</div></section>
</body></html>
"""
(R / "std_report.html").write_text(HTML)
print("wrote", R / "std_report.html", len(HTML))
