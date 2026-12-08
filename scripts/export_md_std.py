"""MD エージェント比較用に、標準化データを grep しやすい Markdown に書き出す（kb_spec/）.

kb_spec/
  affairs.md                         標準化対象事務（政令の号）と根拠法令、仕様書の対応
  specs/<spec_id>/<版>.md            版ごとの機能要件（1 行 1 要件: 機能ID｜改定種別｜実装区分｜機能名称｜要件｜考え方）
  datareq/<業務ID>_<業務名>.md       業務ごとの連携（提供・受取、相手業務、連携ID、受け渡す項目）とデータ項目
  faq/<spec_id>_<版>.md              FAQ（No.｜分類｜質問｜回答）
法令の条文は既存の kb/ と kb_std/（law2markdown の出力）を使う。

usage: python scripts/export_md_std.py
"""

from __future__ import annotations

import json
import re
import shutil
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "kb_spec"


def cell(s: str, n: int = 400) -> str:
    return re.sub(r"\s+", " ", str(s or "")).replace("|", "／")[:n]


def main() -> None:
    std = json.loads((ROOT / "graph_std_layer.json").read_text())
    dr = json.loads((ROOT / "graph_datareq.json").read_text())
    law = {c["law_id"]: c["title"] for c in json.loads((ROOT / "catalog.json").read_text())
           + json.loads((ROOT / "catalog_std.json").read_text())}
    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "specs").mkdir(parents=True)
    (OUT / "datareq").mkdir()
    (OUT / "faq").mkdir()

    specs = {s["spec_id"]: s for s in std["specs"]}
    lines = ["# 標準化対象事務（標準化対象事務を定める政令の号）", "",
             "| 号 | 事務の内容 | 根拠法令 | 対応する標準仕様書 |", "|---|---|---|---|"]
    for a in std["affairs"]:
        sp = [f"{s['name']}（{sid}）" for sid, s in specs.items() if s.get("affair_no") == a["no"]]
        lines.append(f"| {a['no']} | {cell(a['text'], 600)} | {'、'.join(law.get(x, x) for x in a['laws'])} | {'、'.join(sp)} |")
    (OUT / "affairs.md").write_text("\n".join(lines) + "\n")

    reqs = {r["uid"]: r for r in std["requirements"]}
    by_sv = defaultdict(list)
    for v in std["req_versions"]:
        by_sv[(v["spec_id"], v["version"])].append(v)
    for (sid, ver), vs in by_sv.items():
        s = specs.get(sid, {"name": sid})
        d = OUT / "specs" / sid
        d.mkdir(exist_ok=True)
        out = [f"# {s['name']} 第{ver}版 機能要件", "",
               "| 機能ID | 改定種別 | 実装区分 | 機能名称 | 要件 | 要件の考え方・理由 |", "|---|---|---|---|---|---|"]
        for v in vs:
            r = reqs[v["uid"]]
            # 版ごとの本文は持っていないので、最新の本文を載せる（改定種別と実装区分は版ごと）
            out.append(f"| {r['req_id']} | {cell(v['change'], 20)} | {v['impl'] or ''} | {cell(r['func_name'], 80)} | "
                       f"{cell(r['text'])} | {cell(r['rationale'], 300)} |")
        (d / f"{ver}.md").write_text("\n".join(out) + "\n")

    bname = {b["biz_id"]: b["name"] for b in dr["businesses"]}
    items_by_link = defaultdict(set)
    for x in dr["link_items"]:
        items_by_link[(x["link_id"], x["branch"], x["counterpart_biz"])].add(x["item_name"])
    by_owner = defaultdict(list)
    for x in dr["links"]:
        by_owner[x["owner_biz"]].append(x)
    items_by_biz = defaultdict(list)
    for x in dr["data_items"]:
        items_by_biz[x["biz_id"]].append(x)
    for b in dr["businesses"]:
        if b.get("external"):
            continue
        bid = b["biz_id"]
        out = [f"# {bid} {b['name']} データ要件・連携要件（第{b.get('data_req_version') or '-'}版）", "",
               "## 連携（O = この業務が提供、I = この業務が受け取る）", "",
               "| 連携ID | 枝番 | 方向 | 相手業務 | 連携機能名 | 実装類型 | 標準仕様書関連箇所（機能ID） | 受け渡す項目 |",
               "|---|---|---|---|---|---|---|---|"]
        for x in by_owner.get(bid, []):
            cp = x["counterpart_biz"]
            its = "、".join(sorted(items_by_link.get((x["link_id"], x["branch"], cp), [])))
            out.append(f"| {x['link_id']} | {x['branch']} | {x['direction']} | {cp} {bname.get(cp, cp)} | "
                       f"{cell(x.get('func_lv1'), 120)} | {x.get('impl_type') or ''} | {x.get('spec_ref') or ''} | {cell(its, 600)} |")
        out += ["", "## データ項目（基本データリスト）", "", "| 項目番号 | 項目名 | グループ | 型 | 桁数 |", "|---|---|---|---|---|"]
        for x in items_by_biz.get(bid, []):
            out.append(f"| {x['item_no']} | {cell(x['name'], 80)} | {cell(x.get('group'), 40)} | {x.get('type') or ''} | {x.get('length') or ''} |")
        (OUT / "datareq" / f"{bid}_{re.sub(r'[/ ]', '_', b['name'])}.md").write_text("\n".join(out) + "\n")

    by_f = defaultdict(list)
    for f in std["faqs"]:
        by_f[(f["spec_id"], f["faq_version"])].append(f)
    for (sid, ver), fs in by_f.items():
        out = [f"# {specs.get(sid, {'name': sid})['name']} FAQ（第{ver}版）", "", "| No. | 分類 | 質問 | 回答 |", "|---|---|---|---|"]
        out += [f"| {f['no']} | {cell(f['category'], 40)} | {cell(f['question'], 600)} | {cell(f['answer'], 1200)} |" for f in fs]
        (OUT / "faq" / f"{sid}_{ver}.md").write_text("\n".join(out) + "\n")
    n = sum(1 for _ in OUT.rglob("*.md"))
    print(f"wrote {n} files to {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
