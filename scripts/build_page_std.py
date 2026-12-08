"""標準化調査のレポートページ (results/std_report.html) を、課題別ユースケースの検証結果から生成する.

数値と文章の材料はすべて results/std_verification.json（scripts/verify_std.py の出力）から埋め込む。
usage: python scripts/build_page_std.py
"""

from __future__ import annotations

import json
from html import escape as E
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
V = json.loads((ROOT / "results" / "std_verification.json").read_text())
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


board = "".join(
    f'<div class="col"><h3>課題 {t}<br><span>{E(name)}</span></h3>' +
    "".join(f'<a class="chip {VERDICT.get(u["verdict"], "mid")}" href="#{u["id"].lower()}"><span>{E(u["title"])}</span><b>{E(u["verdict"])}</b></a>'
            for u in UC if u["topic"] == t) + "</div>" for t, name in TOPICS.items())
sections = "".join(
    f'<section class="band t{t}" id="topic{t}"><div class="wrap"><h2>課題 {t}: {E(name)}</h2>'
    + "".join(card(u) for u in UC if u["topic"] == t) + "</div></section>" for t, name in TOPICS.items())
n_ok = sum(1 for u in UC if VERDICT.get(u["verdict"]) == "ok")

HTML = f"""<!DOCTYPE html>
<html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>標準仕様書グラフ検証</title>
<meta name="claude:search" content="自治体システム標準化の標準仕様書（機能要件・FAQ・データ要件と連携要件）を法令グラフに重ね、4 つの課題ごとに具体的な業務の場面を置いてグラフDBで答えを出し、正解や元の資料と照らして確かめた検証レポート。課題別の判定ボードと、ユースケースごとの場面・たどる道・答え・確かめ方・方式比較を並べた技術レポート。">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Libre+Franklin:wght@600;800&family=Noto+Sans+JP:wght@400;700;900&display=swap" rel="stylesheet">
<style>
/* VOICE work: 検証の記録。結論を先に、各ユースケースは同じ型で
   IDEA 新聞の図解面の「判定表」。課題ごとの列に、ユースケースの判定を並べる
   PICTURE 4 列の判定ボード（ユースケース {len(UC)} 件、色で判定）
   COLOUR 淡いピンクの地、墨、ティール＝使える、灰＝条件付き、クラレット＝使えない
   TYPE Libre Franklin 800 + Noto Sans JP
   LAYOUT 見出しと結論の下に判定ボード、続いて課題ごとの帯にユースケースのカード。スマホは 1 列 */
:root{{color-scheme:light dark;--bg:light-dark(#ffe3dc,#1c1512);--card:light-dark(#fff6f3,#261c18);--ink:light-dark(#1a1817,#f4e9e4);--mute:light-dark(#5e5350,#b9aaa4);--rule:light-dark(#e9bcb0,#4a3a34);--g:light-dark(#0d7680,#3fb5bf);--c:light-dark(#990f3d,#f06a92);--q:light-dark(#8a7a74,#9d8b84)}}
:root[data-theme=light]{{color-scheme:light}}:root[data-theme=dark]{{color-scheme:dark}}
*{{box-sizing:border-box;min-width:0}}
body{{margin:0;background:var(--bg);color:var(--ink);font:16px/1.7 "Noto Sans JP",system-ui,sans-serif;overflow-x:clip}}
.band{{padding:clamp(28px,4vw,56px) max(5vw,16px)}}.wrap{{max-width:1240px;margin:0 auto}}
h1,h2,h3{{font-family:"Libre Franklin","Noto Sans JP",sans-serif;font-weight:800;line-height:1.2;text-wrap:balance;margin:0}}
h1{{font-size:clamp(28px,3.6vw,44px);font-weight:900;max-width:22em}}h2{{font-size:clamp(22px,2.4vw,30px);margin-bottom:18px}}h3{{font-size:18px}}
p{{margin:0 0 10px;max-width:70ch}}.lede{{font-size:18px;margin:14px 0 6px}}.small{{font-size:14px;color:var(--mute)}}
.board{{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:16px;margin-top:26px}}
.col h3{{font-size:16px;border-top:3px solid var(--ink);padding-top:8px;margin-bottom:8px}}.col h3 span{{font-weight:400;font-size:14px;color:var(--mute)}}
.chip{{display:block;text-decoration:none;color:var(--ink);background:var(--card);border-left:6px solid var(--q);padding:9px 10px;margin-bottom:8px;min-height:44px}}
.chip span{{display:block;font-size:14px;line-height:1.45}}.chip b{{display:block;font-size:13px;margin-top:3px}}
.chip.ok{{border-color:var(--g)}}.chip.ok b{{color:var(--g)}}.chip.ng{{border-color:var(--c)}}.chip.ng b{{color:var(--c)}}.chip.mid b{{color:var(--mute)}}
.key{{display:flex;flex-wrap:wrap;gap:4px 18px;font-size:14px;margin-top:6px}}.key i{{display:inline-block;width:12px;height:12px;margin-right:6px;vertical-align:-1px}}
.t2,.t4{{background:var(--card)}}.t2 .uc,.t4 .uc{{background:var(--bg)}}
.uc{{background:var(--card);padding:18px 20px 14px;margin-bottom:22px;border-top:3px solid var(--ink)}}
.uc header{{display:flex;flex-wrap:wrap;align-items:baseline;gap:6px 12px;margin-bottom:10px}}
.uc .id{{font:800 14px "Libre Franklin";color:var(--mute)}}.uc h3{{font-size:20px;flex:1 1 16em}}
.v{{font-size:13px;font-weight:700;padding:2px 10px;color:#fff;white-space:nowrap}}.v.ok{{background:var(--g)}}.v.mid{{background:var(--q)}}.v.ng{{background:var(--c)}}
dl{{display:grid;grid-template-columns:9em minmax(0,1fr);gap:6px 16px;margin:0 0 12px}}dt{{font-size:14px;color:var(--mute);font-weight:700}}dd{{margin:0;max-width:72ch}}
dd.path{{font-size:14px}}
table{{border-collapse:collapse;width:100%;font-size:15px}}th,td{{text-align:left;padding:7px 8px;border-bottom:1px solid var(--rule);vertical-align:middle}}
table.res th{{font-weight:400;width:38%}}td.m{{width:22%}}
.bar{{display:block;height:10px;background:color-mix(in srgb,var(--q) 25%,transparent)}}.bar i{{display:block;height:100%;background:var(--g)}}
.mini td,.mini th{{font-size:14px;padding:4px 8px}}.n{{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}}
.ex{{font-size:14px;margin:10px 0 0;padding-left:10px;border-left:2px solid var(--rule);max-width:none}}
details{{margin-top:10px;font-size:14px}}summary{{cursor:pointer;color:var(--g);font-weight:700;padding:6px 0}}
.spot{{margin:6px 0;padding-left:1.2em}}.spot li{{margin-bottom:4px}}
.lesson{{margin:14px 0 0;padding:10px 12px;background:color-mix(in srgb,var(--g) 12%,transparent);max-width:none}}
.lesson::before{{content:"分かったこと　";font-weight:700}}
.next{{padding-left:1.3em;margin:0}}.next li{{margin-bottom:12px;max-width:78ch}}
.scroll{{overflow-x:auto}}html{{scroll-padding-top:12px}}
@media(max-width:900px){{.board{{grid-template-columns:repeat(2,minmax(0,1fr))}}}}
@media(max-width:600px){{.board{{grid-template-columns:minmax(0,1fr)}}dl{{grid-template-columns:minmax(0,1fr)}}dt{{margin-top:4px}}table.res th{{width:auto}}td.m{{display:none}}table{{font-size:14px}}}}
</style></head><body>

<header class="band"><div class="wrap">
<h1>課題ごとに実務の場面を置いて確かめると、グラフで解けたのは「数え上げ」と「突き合わせ」だった</h1>
<p class="lede">標準仕様書 21 本の機能要件・FAQ・業務間の連携を法令グラフに重ね、4 つの課題に {len(UC)} 件のユースケースを置いた。グラフでそのまま答えられたのは {n_ok} 件。根拠条文の推定と、古くなった FAQ の検出は、今の方法では使えなかった。</p>
<p class="small">各ユースケースは、場面 → グラフでたどる道 → グラフの答え → 確かめ方（正解の作り方）→ 他の方式との比較、の順に書いた。データは 2026-12-08 時点。</p>
<div class="board">{board}</div>
<div class="key"><span><i style="background:var(--g)"></i>そのまま使える</span><span><i style="background:var(--q)"></i>条件付き</span><span><i style="background:var(--c)"></i>使えない</span></div>
</div></header>
{sections}
<section class="band t2" id="next"><div class="wrap">
<h2>今後に向けて</h2>
<ol class="next">
<li><b>突き合わせは、版が出るたびに回す。</b>課題 4 の照合は推定を含まないので、仕様書やデータ要件の新しい版ごとに回し、前回との差分だけを見る。ただし U4B で分かったとおり、答えは抽出の正しさ次第。指摘を外に出す前に、数件は元の Excel で確かめる。</li>
<li><b>根拠条文は、推定より仕様書に書いてもらう。</b>条文番号を書いた要件は全体の 2% 未満で、番号の無い要件の大半は根拠条文を持たない一般機能。要件を「法定の手続・記載事項」と「一般機能」に分け、前者だけ候補を出して人が確定する。本筋は機能要件一覧に根拠条文の列を設けること。</li>
<li><b>改正の影響は「概念」を軸にたどる。</b>旧氏・振り仮名は、法令の参照ではなく住民情報のデータ項目を伝って広がった。概念のノードに法令の定義語・データ項目・要件を結び、改正 → 項目 → 受け取る業務 → 仕様書と一本でたどれるようにする。正解は改定概要・新旧対照から実際の改定として作り直す。</li>
<li><b>FAQ は種類を分け、食い違いで判定する。</b>方針・運用の FAQ と個別機能の FAQ を分け、後者だけを要件に結ぶ。古さは「結んだ要件が変わったか」ではなく、新しい版の本文と回答が食い違うかを LLM に判定させる。</li>
<li><b>版をまたいで要件をつなぎ、本文も版ごとに持つ。</b>機能IDを版で振り直す仕様書がある。全角の見出しのような表記の揺れで抽出が漏れたので、版ごとの件数の急な増減を検知するチェックも入れる。</li>
<li><b>正解を抽出から独立させる。</b>グラフの答えと正解が同じ抽出から作られている問いがある。業務担当者に要件と根拠条文の対応を 50 件ほど付けてもらう、原本で抜き取り確認する、を評価の前提にする。</li>
</ol>
</div></section>
<section class="band"><div class="wrap">
<h2>比べた方式</h2>
<p><b>グラフ</b>: Neo4j に入れた関係を Cypher でたどる。<b>全文検索・RAG</b>: 要件や表の行を文字の一致で検索し、上位の行から答えを読む。<b>MDエージェント</b>: Sonnet が Markdown に書き出した仕様書と条文を grep しながら答える（グラフは使わない）。</p>
<p class="small">生成元: scripts/verify_std.py → scripts/build_page_std.py。詳細と再現手順は docs/standardization.md。</p>
</div></section>
</body></html>
"""
(ROOT / "results" / "std_report.html").write_text(HTML)
print("wrote results/std_report.html", len(HTML))
