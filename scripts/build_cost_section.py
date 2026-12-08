"""results/cost.json から公開レポート用「運用コスト」節の HTML を生成し、テンプレートに差し込む.

usage: python scripts/build_cost_section.py  -> scripts/cost_section.html（テンプレートにも反映）
"""

from __future__ import annotations

import json
from html import escape as E
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
C = json.loads((ROOT / "results" / "cost.json").read_text())
PQ, M = C["per_query"], C["monthly"]
MODELS = ["Haiku 5.5", "Sonnet 5.5", "Opus 5.5"]


def usd(x, d=3):
    return "$0" if x == 0 else (f"${x:,.{d}f}" if x < 1 else f"${x:,.0f}")


ROWS = [
    ("グラフ定型（LLMなし）", "グラフの定型照会（LLMを使わない）"),
    ("RAG（上位5チャンク）", "ベクトルRAG（上位5チャンクで回答生成）"),
    ("3層（上位3条＋グラフ近傍）", "3層構成（上位3条＋グラフの周辺情報）"),
    ("エージェント・条文検索（軽量プロンプト5k, 3往復）", "エージェント・条文検索（1問3往復）"),
    ("エージェント・列挙/影響分析（軽量プロンプト5k, 8往復）", "エージェント・列挙や影響分析（1問8往復）"),
    ("エージェント・条文検索（Claude Code相当28k, 3往復）", "参考：汎用エージェント（基本文脈28k）で条文検索"),
]
pq_html = "\n".join(
    f"<tr><td>{E(label)}</td><td class='num'>{PQ[k]['input_tokens']:,}</td><td class='num'>{PQ[k]['output_tokens']:,}</td>"
    + "".join(f"<td class='num'>{usd(PQ[k][m])}</td>" for m in MODELS) + "</tr>"
    for k, label in ROWS)

ARCH = ["グラフ定型", "ベクトルRAG", "3層構成", "MDエージェント"]
ARCH_LABEL = {"グラフ定型": "グラフの定型照会のみ", "ベクトルRAG": "ベクトルRAG", "3層構成": "3層構成",
              "MDエージェント": "MDエージェント"}
mon_html = "\n".join(
    f"<tr><td>{E(ARCH_LABEL[a])}</td><td class='num'>{usd(C['arch_infra'][a])}</td>"
    + "".join(f"<td class='num'>{usd(M[f'{a}|{v}|{m}'])}</td>" for v in (3000, 30000) for m in ("Haiku 5.5", "Sonnet 5.5"))
    + f"<td class='num'>{usd(M[f'{a}|30000|Opus 5.5'])}</td></tr>"
    for a in ARCH)

mx = max(M[f"{a}|30000|Sonnet 5.5"] for a in ARCH)
bars = "\n".join(
    f'<div class="br"><span class="bl">{E(ARCH_LABEL[a])}</span><span class="bt">'
    f'<i class="b5" style="width:{M[f"{a}|30000|Sonnet 5.5"] / mx * 100:.1f}%"></i>'
    f'<i class="b1" style="width:{C["arch_infra"][a] / mx * 100:.1f}%"></i></span>'
    f'<span class="bv">{usd(M[f"{a}|30000|Sonnet 5.5"])}</span></div>'
    for a in ARCH)

inf = C["infra_monthly"]
infra_html = "\n".join(f"<tr><td>{E(k)}</td><td class='num'>{usd(v, 1)}</td></tr>" for k, v in inf.items())
rag, ag = PQ["RAG（上位5チャンク）"], PQ["エージェント・条文検索（軽量プロンプト5k, 3往復）"]
ag_enum = PQ["エージェント・列挙/影響分析（軽量プロンプト5k, 8往復）"]
ratio, ratio_enum = ag["Sonnet 5.5"] / rag["Sonnet 5.5"], ag_enum["Sonnet 5.5"] / rag["Sonnet 5.5"]

neptune = (ROOT / "scripts" / "neptune_section.html").read_text()  # Neptune 価格は AWS Price List API（東京）から手で転記
section = f"""<section class="band" id="cost">
<div class="wrap">
<h2>運用コスト：件数が増えると差を生むのはLLM費。グラフの定型照会は件数によらず月{usd(M['グラフ定型|30000|Sonnet 5.5'])}で済む</h2>
<p>AWS 東京リージョンで動かす想定の試算です。LLM は Amazon Bedrock の東京リージョン内推論（一次APIの単価×1.1）で計算しました。固定費はどの構成でも月 $20〜$70 程度ですが、エージェントは往復のたびに文脈をすべて読み直すため、1件あたりの LLM 費が RAG の約 {ratio:.0f} 倍（列挙では約 {ratio_enum:.0f} 倍）になります。</p>
<div class="two">
<div>
<h3>月30,000件・Sonnet 5.5 の月額（濃い緑が固定費）</h3>
{bars}
<p class="note">薄い緑の部分が LLM 費です。グラフの定型照会は LLM を使わないので固定費だけになります。</p>
</div>
<div>
<h3>月額の合計（固定費＋LLM費）</h3>
<div class="scroll">
<table>
<thead><tr><th>構成</th><th class="num">固定費</th><th class="num">月3千件 Haiku</th><th class="num">月3千件 Sonnet</th><th class="num">月3万件 Haiku</th><th class="num">月3万件 Sonnet</th><th class="num">月3万件 Opus</th></tr></thead>
<tbody>
{mon_html}
</tbody>
</table>
</div>
</div>
</div>

<h3>問い合わせ1件あたりのトークン数と LLM 費</h3>
<div class="scroll">
<table class="stack">
<thead><tr><th>方式</th><th class="num">入力トークン</th><th class="num">出力トークン</th><th class="num">Haiku 5.5</th><th class="num">Sonnet 5.5</th><th class="num">Opus 5.5</th></tr></thead>
<tbody>
{pq_html}
</tbody>
</table>
</div>
<p class="note">RAG と 3層構成の入力量は、36問の実際の検索結果の文字数から計りました（システムプロンプト800トークン、回答600トークンを加算）。エージェントの値は、今回の実行ログ（Opus 5.5、API呼び出し17回、キャッシュ読取 827,142・書込 82,316・出力 15,030 トークン）から、1往復ごとに文脈が約 {C['agent_growth_per_call']:,} トークン伸びるという実測値を、1問1セッションに当てはめて推定したものです。</p>

<div class="two">
<div>
<h3>AWS 東京の固定費（月額）</h3>
<div class="scroll">
<table>
<thead><tr><th>コンポーネント</th><th class="num">月額</th></tr></thead>
<tbody>
{infra_html}
</tbody>
</table>
</div>
<p class="note">各構成の固定費は、ベクトルRAG＝埋め込み・検索API、MDエージェント＝実行環境、グラフ＝Neo4j（EC2）、3層＝Neo4j＋埋め込み・検索API、に週次バッチを加えたものです。ベクトルは Neo4j のベクトル索引か API コンテナのメモリ上（約27MB）に置く想定です。</p>
</div>
<div>
<h3>試算の前提と注意点</h3>
<ul>
<li>正解率を測ったのは Opus 5.5 のエージェントだけです。Haiku・Sonnet の行は「同じ精度が出るなら」という条件付きです。</li>
<li>日本語は1文字≒1トークンと仮定しました（±30%程度の幅があり得ます）。</li>
<li>Fargate の東京料金は2024年時点の第三者情報、EC2 も第三者サイトの値です。Bedrock の Opus 5.5 の価格は情報源によって食い違いがありました。本番の見積もりは AWS 料金計算ツールで確認してください。</li>
<li>ロードバランサー、ログ、通信費、マネージドのベクトルDB（OpenSearch など）は含めていません。</li>
<li>グローバル推論（東京外での処理を許す場合）なら、LLM 費は約1割下がります。</li>
</ul>
</div>
</div>
{neptune}<div class="rec">
<strong>費用面からも3層構成が妥当です。</strong> 例規・改正影響・期限管理のような定型業務はグラフの画面にして LLM 費をゼロにします。日常の問い合わせは RAG か3層構成（Sonnet で1件約 {usd(PQ['3層（上位3条＋グラフ近傍）']['Sonnet 5.5'])}）で受けます。エージェントは難しい質問と抽出漏れの点検に絞ります。
</div>
</div>
</section>
"""
(ROOT / "scripts" / "cost_section.html").write_text(section)

tpl_path = ROOT / "scripts" / "report_template.html"
tpl = tpl_path.read_text()
if 'id="cost"' not in tpl:
    tpl = tpl.replace('<section class="band mist" id="usecases">', section + '\n<section class="band mist" id="usecases">')
    tpl = tpl.replace('<a href="#usecases">自治体ユースケース</a>', '<a href="#cost">運用コスト</a><a href="#usecases">自治体ユースケース</a>')
    tpl_path.write_text(tpl)
print("section bytes", len(section))
