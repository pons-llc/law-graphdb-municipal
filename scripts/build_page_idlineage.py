"""機能IDの系譜レポート（results/std_id_lineage.json → .md と .html）.

usage: python scripts/build_page_idlineage.py
出力: results/std_id_lineage.md, results/std_id_lineage.html
"""

from __future__ import annotations

import html
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
D = json.loads((ROOT / "results" / "std_id_lineage.json").read_text())
MAIN_URL = "https://claude.ai/artifact/PSJNoeTEi1btWujwiXyL1D"
E = html.escape

K_DOC, K_INF, K_DEL, K_NONE = "資料で後継をたどれる", "後継は推定のみ（同じ機能名称・ほぼ同じ本文）", "改定履歴で削除（後継なし）", "後継が見つからない"
KS = [(K_DOC, "資料でたどれる", "g"), (K_INF, "推定でしかたどれない", "c"), (K_DEL, "削除（後継なし）", "q"), (K_NONE, "不明", "q2")]

# 元IDの書き方（資料を読んで確認したもの）
WHERE = {
    "nenkin": "1.4・1.5版の「備考(改定内容等)」に「機能ID:0260001から変更」と文章で書く",
    "kenshin": "入れ替わりなし（0.9→1.0 の業務ID付け替えだけ）",
    "kouki": "1.0・1.1版は「機能ID (旧)」列。1.2版は ID 欄に「0250022 0250373」（元ID 新ID）と並べる",
    "seiho": "2.0版の「備考(改版説明)」に「機能ID:0210004から機能ID:0211209に分割」。2.1版以降はほぼ書かれない",
    "jidouteate": "1.1版の「旧機能ID」列。2.0版で入れ替わった ID はおおむね追える",
    "zeimu": "3.0・4.0版の「第3.0版への改定理由」列などに文章で書く。4.1→5.0 以降はほぼ書かれない",
}
CAUSE = {
    "nenkin": "1.0版は通し番号「No.」だけで、機能IDは 1.1版で初めて付いた。これを除くと入れ替わりは 1.15 倍",
    "kenshin": "0.9版は業務ID 099、1.0版で 040 に付け替え（本文は同じ）。これを除くと入れ替わりはゼロ",
    "kouki": "修正・分割で元IDを欠番にし新しく付番。ただし 1.2版の分割 64 件は元IDを残したまま新IDを足した",
    "seiho": "2.0版の大改定（分割 339 件）と、2.3版の修正 101 件で ID が入れ替わった",
    "jidouteate": "2.0版の改定（児童手当の制度改正）で 45 件が欠番、後継に新しく付番",
    "zeimu": "3.0版の修正 116 件・分割 21 件と、5.0〜6.0版の修正で ID が入れ替わった",
}


def totals(s: dict) -> Counter:
    c = Counter()
    for t in s["transitions"]:
        if not t["special"]:
            c.update(t["gone_class"])
    return c


ALL = Counter()
for s in D["specs"].values():
    ALL.update(totals(s))
N = sum(ALL.values())
pct = lambda a, b: round(100 * a / b) if b else 0  # noqa: E731


def bar(c: Counter) -> str:
    n = sum(c.values())
    if not n:
        return '<span class="small">入れ替わりなし</span>'
    segs = "".join(f'<i class="{cls}" style="width:{100 * c.get(k, 0) / n:.2f}%" title="{lab} {c.get(k, 0)}"></i>' for k, lab, cls in KS if c.get(k))
    return f'<span class="sbar">{segs}</span>'


def trans_rows(s: dict) -> str:
    out = []
    for t in s["transitions"]:
        if not (t["gone"] or t["new"]):
            continue
        g = t["gone_class"]
        nc = "、".join(f"{k} {v}" for k, v in list(t["new_change"].items())[:4])
        note = f'<br><span class="small">{E(t["special"])}</span>' if t["special"] else ""
        out.append(f'<tr><th class="nw">{t["from"]}→{t["to"]}</th><td class="n">{t["gone"]}</td><td class="n">{g.get(K_DOC, 0)}</td><td class="n">{g.get(K_INF, 0)}</td>'
                   f'<td class="n">{g.get(K_DEL, 0) + g.get(K_NONE, 0)}</td><td class="n">{t["new"]}</td><td>{E(nc)}{note}</td></tr>')
    return "".join(out)


def examples(s: dict) -> str:
    out = []
    for t in s["transitions"]:
        if t["special"]:
            continue
        for e in t["examples"][:2]:
            if not e["succ"]:
                continue
            how = "資料に記載" if e["class"] == K_DOC else f"推定（類似度 {e['sim']}）"
            out.append(f'<li><b>{t["from"]}→{t["to"]}</b> {e["gone"]} → {", ".join(e["succ"][:2])}（{how}）<br>'
                       f'<span class="small">旧: {E(e["gone_text"][:60])}…<br>新: {E(e["succ_text"][:60])}…</span></li>')
    return "".join(out[:4])


cards = []
md_rows = []
for sid, s in D["specs"].items():
    c = totals(s)
    n = sum(c.values())
    cards.append(f"""<section class="spec" id="{sid}">
<header><h3>{E(s["name"])}</h3><span class="ratio"><b>{s["ratio"]:.2f}</b> 倍 → 付番体系の変更を除くと <b>{s["ratio_adj"]:.2f}</b> 倍</span></header>
<dl><dt>入れ替わりの原因</dt><dd>{E(CAUSE[sid])}</dd><dt>元IDの書き方</dt><dd>{E(WHERE[sid])}</dd>
<dt>欠番 {n} 件の後継</dt><dd>{bar(c)}<span class="small">資料 {c.get(K_DOC, 0)}・推定のみ {c.get(K_INF, 0)}・削除 {c.get(K_DEL, 0)}・不明 {c.get(K_NONE, 0)}</span></dd></dl>
<details><summary>版ごとの内訳と例</summary><div class="scroll"><table class="mini"><thead><tr><th>版</th><th class="n">欠番</th><th class="n">資料</th><th class="n">推定</th><th class="n">削除・不明</th><th class="n">新規ID</th><th>新規IDの変更区分（多い順）</th></tr></thead>
<tbody>{trans_rows(s)}</tbody></table></div><ul class="exs">{examples(s)}</ul></details>
</section>""")
    md_rows.append(f"| {s['name']} | {s['ratio']:.2f} | {s['ratio_adj']:.2f} | {n} | {c.get(K_DOC, 0)} | {c.get(K_INF, 0)} | {c.get(K_DEL, 0)} | {c.get(K_NONE, 0)} | {WHERE[sid]} |")

RECENT = [t for sid, fs in (("seiho", ("2.0", "2.1", "2.2")), ("zeimu", ("4.1", "5.0", "5.1"))) for t in D["specs"][sid]["transitions"] if t["from"] in fs]
RECENT_N, RECENT_DOC = sum(t["gone"] for t in RECENT), sum(t["gone_class"].get(K_DOC, 0) for t in RECENT)
doc, inf, dele, none = ALL[K_DOC], ALL[K_INF], ALL[K_DEL], ALL[K_NONE]
moved = doc + inf + none

RECS = [
    ("改定履歴に「元の機能ID」列を足す", "修正・分割で新しく付番した行に、元の機能ID（分割なら同じ元IDを複数行に）を書く。いまは欠番側に「削除」、新規側に「新規付番」と別々に書かれ、どれとどれが対応するかは書かれていない。"),
    ("書く場所と書き方を全仕様書でそろえる", "旧ID列、備考の文章、ID欄に 2 つ並べる、改定理由の文章、と仕様書ごとに書き方が違う。列名と書式（7 桁の ID だけ、区切りは改行）を様式で決める。"),
    ("分割で元IDを残すかどうかを方針どおりにそろえる", "後期高齢 1.2版の分割 64 件は元IDを残したまま新IDを足しており、管理方針の「分割は元IDを欠番」と違う。どちらかに統一する。"),
    ("系譜を機械可読で配る", "元ID→新IDの対応表を CSV で配れば、ベンダーや自治体は適合確認や差分取り込みにそのまま使える。グラフDBでは (:Requirement)-[:SUCCEEDS]->(:Requirement) の辺になり、どの版の要件がいまのどの要件に当たるかを一度でたどれる。"),
]

HTML = f"""<!DOCTYPE html>
<html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>機能IDはなぜ入れ替わるのか</title>
<meta name="claude:search" content="自治体システム標準化の標準仕様書で機能IDが大きく入れ替わる 6 業務（国民年金・特定健診等・後期高齢支援・生活保護・児童手当・税務）について、原因と、元の機能IDへの紐付けがどこまで資料に書かれているかを調べた報告。">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Libre+Franklin:wght@600;800&family=Noto+Sans+JP:wght@400;700;900&display=swap" rel="stylesheet">
<style>
/* VOICE work: 関係者向けの調査メモ。本報告書の続き。結論を先に、根拠は数字で
   PICTURE 欠番になった ID の後継が「資料でたどれる／推定でしか／削除」に分かれる横帯
   COLOUR 本報告書と同じ。淡いピンクの地、墨、ティール＝資料でたどれる、クラレット＝推定でしか、灰＝削除
   TYPE Libre Franklin 800 + Noto Sans JP */
:root{{color-scheme:light dark;--bg:light-dark(#ffe3dc,#1c1512);--card:light-dark(#fff6f3,#261c18);--ink:light-dark(#1a1817,#f4e9e4);--mute:light-dark(#5e5350,#b9aaa4);--rule:light-dark(#e9bcb0,#4a3a34);--g:light-dark(#0d7680,#3fb5bf);--c:light-dark(#990f3d,#f06a92);--q:light-dark(#8a7a74,#9d8b84);--q2:light-dark(#c9b8b1,#6b5a54)}}
:root[data-theme=light]{{color-scheme:light}}:root[data-theme=dark]{{color-scheme:dark}}
*{{box-sizing:border-box;min-width:0}}
body{{margin:0;background:var(--bg);color:var(--ink);font:16px/1.75 "Noto Sans JP",system-ui,sans-serif;overflow-x:clip}}
.band{{padding:clamp(28px,4vw,56px) max(5vw,16px)}}.wrap{{max-width:1100px;margin:0 auto}}.alt{{background:var(--card)}}
h1,h2,h3{{font-family:"Libre Franklin","Noto Sans JP",sans-serif;font-weight:800;line-height:1.25;text-wrap:balance;margin:0}}
h1{{font-size:clamp(30px,4vw,46px);font-weight:900;max-width:18em}}h2{{font-size:clamp(22px,2.4vw,28px);margin-bottom:14px}}h3{{font-size:20px}}
p{{margin:0 0 10px;max-width:72ch}}.lede{{font-size:18px;margin:16px 0 8px;max-width:64ch}}.small{{font-size:14px;color:var(--mute)}}
a{{color:var(--g)}}.back{{font-size:15px;display:inline-block;padding:8px 0}}
.big{{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:clamp(12px,2vw,28px);margin:26px 0 10px}}
.big div{{border-top:4px solid var(--q);padding-top:8px}}.big div.g{{border-color:var(--g)}}.big div.c{{border-color:var(--c)}}
.big b{{display:block;font:900 clamp(30px,4vw,44px)/1.1 "Libre Franklin"}}.big .g b{{color:var(--g)}}.big .c b{{color:var(--c)}}.big span{{font-size:14px}}
.sbar{{display:flex;height:14px;margin:4px 0 2px;background:color-mix(in srgb,var(--q) 20%,transparent)}}.sbar i{{display:block;height:100%}}
.sbar .g{{background:var(--g)}}.sbar .c{{background:var(--c)}}.sbar .q{{background:var(--q)}}.sbar .q2{{background:var(--q2)}}
.key{{display:flex;flex-wrap:wrap;gap:4px 16px;font-size:14px;margin:6px 0 0}}.key i{{display:inline-block;width:12px;height:12px;margin-right:6px;vertical-align:-1px}}
.key .g{{background:var(--g)}}.key .c{{background:var(--c)}}.key .q{{background:var(--q)}}.key .q2{{background:var(--q2)}}
ol.find{{padding-left:1.3em;margin:0}}ol.find li{{margin-bottom:12px;max-width:80ch}}
.specs{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:clamp(16px,2.4vw,28px)}}
.spec{{background:var(--card);padding:16px 18px 12px;border-top:3px solid var(--ink)}}.alt .spec{{background:var(--bg)}}
.spec header{{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 14px;margin-bottom:8px}}.ratio{{font-size:14px;color:var(--mute)}}.ratio b{{font:800 18px "Libre Franklin";color:var(--ink)}}
dl{{display:grid;grid-template-columns:8.5em minmax(0,1fr);gap:6px 14px;margin:0}}dt{{font-size:14px;color:var(--mute);font-weight:700}}dd{{margin:0;font-size:15px}}
details{{margin-top:10px;font-size:14px}}summary{{cursor:pointer;color:var(--g);font-weight:700;padding:6px 0}}
table{{border-collapse:collapse;width:100%;font-size:15px}}th,td{{text-align:left;padding:6px 8px;border-bottom:1px solid var(--rule);vertical-align:top}}
thead th{{font-size:13px;color:var(--mute);border-bottom:1px solid var(--ink)}}.mini td,.mini th{{font-size:13px;padding:4px 6px}}.n{{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}}.nw{{white-space:nowrap}}
.exs{{padding-left:1.2em;margin:10px 0 0}}.exs li{{margin-bottom:6px}}.scroll{{overflow-x:auto}}
.rule td:first-child{{font-weight:700;white-space:nowrap}}
.recs{{padding-left:1.3em;margin:0}}.recs li{{margin-bottom:10px;max-width:80ch}}
@media(max-width:860px){{.specs{{grid-template-columns:minmax(0,1fr)}}.big{{grid-template-columns:repeat(2,minmax(0,1fr))}}}}
@media(max-width:600px){{dl{{grid-template-columns:minmax(0,1fr)}}.rule td:first-child{{white-space:normal}}}}
</style></head><body>

<header class="band"><div class="wrap">
<a class="back" href="{MAIN_URL}">← 本報告書「標準化に本当に必要なのは、データ整理だった」</a>
<h1>機能IDはなぜ入れ替わるのか。入れ替わりは方針どおり、足りないのは元IDへの紐付けだった</h1>
<p class="lede">本報告書で、機能IDが版をまたいで大きく入れ替わる仕様書が 6 つあった（国民年金・特定健診等・後期高齢支援・生活保護・児童手当・税務）。元の Excel とデジタル庁の ID 管理方針を突き合わせると、入れ替わりの大半は方針どおりの「修正・分割で元IDを欠番にして新しく付番」だった。問題は、新しい ID がどの元IDから来たのかが、欠番になった ID {N} 件のうち {pct(doc, N)}% にしか書かれていないことだ。</p>
<div class="big">
<div class="g"><b>{doc}</b><span>資料で後継をたどれる（{pct(doc, N)}%）</span></div>
<div class="c"><b>{inf}</b><span>後継は本文の類似度でしか推定できない（{pct(inf, N)}%）</span></div>
<div><b>{dele}</b><span>改定履歴で削除、後継なし</span></div>
<div><b>{none}</b><span>後継が見つからない</span></div>
</div>
<span class="sbar" style="height:20px">{''.join(f'<i class="{cls}" style="width:{100 * ALL[k] / N:.2f}%"></i>' for k, _l, cls in KS)}</span>
<div class="key">{''.join(f'<span><i class="{cls}"></i>{lab}</span>' for _k, lab, cls in KS)}</div>
<p class="small" style="margin-top:8px">数えたのは、付番体系そのものが変わった 2 か所（国民年金 1.0→1.1、特定健診等 0.9→1.0）を除く、版の移り変わりで消えた 7 桁の機能ID。</p>
</div></header>

<section class="band alt"><div class="wrap">
<h2>分かったこと</h2>
<ol class="find">
<li><b>6 つのうち 2 つは、入れ替わりではなく付番体系の変更だった。</b>国民年金は 1.0版に機能IDがなく（「No.」の通し番号だけ）、特定健診等は 0.9版の業務ID 099 を 1.0版で 040 に付け替えた。本文はほぼ同じで、これを除くと国民年金は 2.08 倍→1.15 倍、特定健診等は 1.85 倍→1.00 倍になる。</li>
<li><b>残りの入れ替わりは、ID 管理方針どおりの欠番と新規付番だった。</b>方針（表3）は、修正（一部追加・一部削除）と分割では元の機能IDを欠番にし新しく付番する、と決めている。新しい ID の変更区分を見ると、生活保護 2.3版の 101 件、税務 5.1版の 39 件などがすべて「修正」で、その数だけ旧 ID が欠番になっている。</li>
<li><b>ところが、元IDへの紐付けは様式に欄がない。</b>改定履歴シートには、欠番側に「削除」、新しい側に「新規付番」と別々に書かれるだけで、どれとどれが対応するかの欄がない。紐付けを書くかどうか、どこに書くかは仕様書の担当ごとに違い、旧ID列・備考の文章・ID欄に 2 つ並べる・改定理由の文章の 4 通りがあった。</li>
<li><b>最近の版ほど書かれていない。</b>生活保護 2.1〜2.3版と税務 4.1〜6.0版では、欠番 {RECENT_N} 件のうち資料でたどれるのは {RECENT_DOC} 件しかない。後継は同じ機能名称・ほぼ同じ本文の要件として推定はできるが、推定は推定で、適合確認の根拠には使えない。</li>
<li><b>方針と違う付け方も 1 か所あった。</b>後期高齢支援 1.2版の分割 64 件は、元IDを欠番にせず残したまま、ID 欄に「元ID 新ID」と並べて新しい ID を足している。</li>
</ol>
</div></section>

<section class="band"><div class="wrap">
<h2>ID 管理方針が決めていること</h2>
<p>デジタル庁「地方公共団体の基幹業務システムの統一・標準化における各種IDの管理方針【第1.5版】」（令和8年2月27日）。機能ID は業務ID 3 桁＋機能コード 4 桁で、重複も欠番の再利用もせず、一度付けた ID は変えない。</p>
<div class="scroll"><table class="rule"><thead><tr><th>改定の種類</th><th>元の機能ID</th><th>新しい機能ID</th></tr></thead><tbody>
<tr><td>削除</td><td>欠番</td><td>なし</td></tr>
<tr><td>分割</td><td>欠番</td><td>2 つ以上を新しく付番</td></tr>
<tr><td>修正（一部追加・一部削除）</td><td>欠番</td><td>新しく付番</td></tr>
<tr><td>新規追加</td><td>なし</td><td>新しく付番</td></tr>
<tr><td>訂正・補記・実装類型の修正</td><td colspan="2">同じ ID のまま</td></tr>
</tbody></table></div>
<p class="small" style="margin-top:10px">「標準仕様書と適合確認に関する考え方」は、この方針で ID を運用し、機能IDごとに適合基準日を示すとしている。どの新 ID がどの元IDの後継かは、方針にも改定履歴の様式にも欄がない。</p>
</div></section>

<section class="band alt"><div class="wrap">
<h2>仕様書ごとの内訳</h2>
<p class="small">倍率は、これまでのすべての版に出てきた機能IDの数を最新版の数で割ったもの。</p>
<div class="specs">{''.join(cards)}</div>
</div></section>

<section class="band" id="recs"><div class="wrap">
<h2>デジタル庁への提言</h2>
<ol class="recs">{''.join(f'<li><b>{E(a)}</b> {E(b)}</li>' for a, b in RECS)}</ol>
</div></section>

<section class="band alt"><div class="wrap">
<h2>調べ方と注意点</h2>
<ul class="recs">
<li>元の Excel を直接読み、改定履歴シートの変更状況、機能要件シートの旧ID列（「旧機能ID」「機能ID (旧)」など）、改定理由・備考の列で「から変更」「に分割」などと書かれた同じ業務の機能IDを拾った。見え消し版は除いた。</li>
<li>資料に紐付けがないものは、要件文の埋め込み（ruri-v3-130m）で最も近い新しい ID を探し、機能名称が同じで類似度 0.90 以上、または類似度 0.97 以上のときだけ「推定」とした。目で見た例はほとんどが同じ要件の言い回し違いだったが、確かめたのは一部だけ。</li>
<li>「削除（後継なし）」は改定履歴に削除とあり、類似の後継も見つからないもの。改定履歴には「削除（機能要件の修正による）」のように修正が理由の削除もあり、その一部は後継が書かれていないだけの可能性がある。</li>
<li>再現: <code>python scripts/id_lineage_std.py</code> → <code>python scripts/build_page_idlineage.py</code>。</li>
</ul>
<a class="back" href="{MAIN_URL}">← 本報告書へ戻る</a>
</div></section>
</body></html>
"""

(ROOT / "results" / "std_id_lineage.html").write_text(HTML)

MD = f"""# 機能IDはなぜ入れ替わるのか（ID の系譜）

本報告書: [標準化に本当に必要なのは、データ整理だった]({MAIN_URL})

機能IDが版をまたいで大きく入れ替わる 6 業務について、原因と、元の機能IDへの紐付けがどこまで資料に書かれているかを調べた。

## 結論

- 国民年金（1.0版は「No.」だけ）と特定健診等（業務ID 099→040）は付番体系の変更。これを除くと倍率は 1.15 と 1.00。
- 残りの入れ替わりは ID 管理方針（表3）どおりの「修正・分割で元IDを欠番、新しく付番」。
- 欠番 {N} 件のうち、資料で後継をたどれるのは {doc} 件（{pct(doc, N)}%）。{inf} 件（{pct(inf, N)}%）は本文の類似度でしか推定できない。削除（後継なし）{dele} 件、不明 {none} 件。
- 改定履歴の様式に「元の機能ID」の欄がなく、紐付けの書き方が仕様書ごとに 4 通りある。生活保護 2.1 版以降と税務 4.1→5.0 以降は、ほぼ書かれていない。
- 後期高齢支援 1.2版の分割 64 件は元IDを欠番にせず残している（方針と違う）。

## 仕様書ごと

| 業務 | 倍率 | 体系変更を除く | 欠番 | 資料 | 推定のみ | 削除 | 不明 | 元IDの書き方 |
|---|---:|---:|---:|---:|---:|---:|---:|---|
{chr(10).join(md_rows)}

## デジタル庁への提言

{chr(10).join(f"{i}. **{a}** {b}" for i, (a, b) in enumerate(RECS, 1))}

## 再現

`python scripts/id_lineage_std.py`（results/std_id_lineage.json）→ `python scripts/build_page_idlineage.py`
"""
(ROOT / "results" / "std_id_lineage.md").write_text(MD)
print("ok", N, doc, inf, dele, none)
