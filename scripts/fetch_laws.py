"""自治体業務に関係の深い法令を e-Gov 法令API v2 から取得する.

law2markdown 同梱の downloader は API v1 (elaws.e-gov.go.jp) を使うが、
本環境では v1 に TLS 接続できないため v2 (laws.e-gov.go.jp/api/2) を利用する。
取得した XML は law2markdown の `convert` にそのまま渡せる（内側の <Law> を自動検出する）。

usage: python scripts/fetch_laws.py              # 既存 38 法令
       python scripts/fetch_laws.py --set std    # 標準化対象事務の根拠法令
"""

from __future__ import annotations

import json
import subprocess
import xml.etree.ElementTree as ET
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "raw_xml"
API = "https://laws.e-gov.go.jp/api/2"
UA = {"User-Agent": "law-graph-experiment/0.1"}

# 自治体業務の分野別に選定（分野は後でグラフの Domain ノードになる）
LAWS: dict[str, list[str]] = {
    "自治制度・組織": [
        "地方自治法",
        "地方自治法施行令",
        "地方公務員法",
        "地方公営企業法",
        "市町村の合併の特例に関する法律",
    ],
    "財政・税": [
        "地方財政法",
        "地方税法",
        "地方交付税法",
        "地方公共団体の財政の健全化に関する法律",
    ],
    "行政手続・救済・情報": [
        "行政手続法",
        "行政不服審査法",
        "行政事件訴訟法",
        "国家賠償法",
        "個人情報の保護に関する法律",
        "公文書等の管理に関する法律",
    ],
    "デジタル・住民記録": [
        "住民基本台帳法",
        "戸籍法",
        "行政手続における特定の個人を識別するための番号の利用等に関する法律",
        "情報通信技術を活用した行政の推進等に関する法律",
        "地方公共団体情報システムの標準化に関する法律",
        "デジタル社会形成基本法",
    ],
    "福祉・医療・子育て": [
        "生活保護法",
        "介護保険法",
        "国民健康保険法",
        "児童福祉法",
        "子ども・子育て支援法",
        "障害者の日常生活及び社会生活を総合的に支援するための法律",
        "社会福祉法",
        "高齢者の医療の確保に関する法律",
    ],
    "防災・危機管理": [
        "災害対策基本法",
        "災害救助法",
        "被災者生活再建支援法",
        "武力攻撃事態等における国民の保護のための措置に関する法律",
    ],
    "まちづくり・環境": [
        "都市計画法",
        "建築基準法",
        "廃棄物の処理及び清掃に関する法律",
        "空家等対策の推進に関する特別措置法",
    ],
    "選挙": ["公職選挙法"],
}

# 自治体システム標準化の調査用（--set std）。標準化対象事務の根拠法令と、その施行令・施行規則。
# 既存 38 法令と重なるもの（住基法・戸籍法・地方税法・介護保険法など）は LAWS 側で取得済み。
LAWS_STD: dict[str, list[str]] = {
    "標準化制度": [
        "地方公共団体情報システムの標準化に関する法律第二条第一項に規定する標準化対象事務を定める政令",
        "地方公共団体情報システムの標準化に関する法律第二条第一項に規定する標準化対象事務を定める政令に規定するデジタル庁令・総務省令で定める事務を定める命令",
    ],
    "住民記録・戸籍・選挙": [
        "住民基本台帳法施行令",
        "住民基本台帳法施行規則",
        "戸籍法施行規則",
        "公職選挙法施行令",
        "公職選挙法施行規則",
    ],
    "税務": ["地方税法施行令", "地方税法施行規則"],
    "就学": [
        "学校教育法",
        "学校教育法施行令",
        "学校教育法施行規則",
        "就学困難な児童及び生徒に係る就学奨励についての国の援助に関する法律",
        "学校保健安全法",
    ],
    "健康管理": ["健康増進法", "予防接種法", "母子保健法", "感染症の予防及び感染症の患者に対する医療に関する法律"],
    "子ども・子育て": [
        "児童手当法",
        "児童手当法施行令",
        "児童扶養手当法",
        "児童扶養手当法施行令",
        "子ども・子育て支援法施行令",
        "就学前の子どもに関する教育、保育等の総合的な提供の推進に関する法律",
    ],
    "福祉": [
        "生活保護法施行規則",
        "中国残留邦人等の円滑な帰国の促進並びに永住帰国した中国残留邦人等及び特定配偶者の自立の支援に関する法律",
        "身体障害者福祉法",
        "知的障害者福祉法",
        "精神保健及び精神障害者福祉に関する法律",
        "特別児童扶養手当等の支給に関する法律",
        "障害者の日常生活及び社会生活を総合的に支援するための法律施行令",
        "介護保険法施行令",
        "介護保険法施行規則",
    ],
    "医療保険・年金": [
        "国民健康保険法施行令",
        "国民健康保険法施行規則",
        "高齢者の医療の確保に関する法律施行令",
        "国民年金法",
        "国民年金法施行令",
    ],
    "人口動態・火葬": ["人口動態調査令", "統計法", "墓地、埋葬等に関する法律", "墓地、埋葬等に関する法律施行規則"],
}


def curl(url: str) -> bytes:
    """urllib はプロキシ経由で chunked 応答が途切れることがあるため curl を使う."""
    return subprocess.run(
        ["curl", "-sSf", "--retry", "5", "--retry-all-errors", "--compressed",
         "-A", UA["User-Agent"], url],
        check=True, capture_output=True, timeout=600,
    ).stdout


def get_json(url: str) -> dict:
    return json.loads(curl(url))


def resolve_law_id(title: str) -> dict | None:
    q = urllib.parse.urlencode({"law_title": title, "limit": 50})
    data = get_json(f"{API}/laws?{q}")
    for item in data.get("laws", []):
        rev = item.get("current_revision_info") or item.get("revision_info") or {}
        if rev.get("law_title") == title and rev.get("repeal_status") in (None, "None", ""):
            return {**item.get("law_info", {}), **rev}
    return None


def main() -> None:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", choices=["base", "std"], default="base",
                    help="base: 既存の 38 法令（catalog.json） / std: 標準化対象事務の根拠法令（catalog_std.json）")
    args = ap.parse_args()
    laws, catalog_name = (LAWS, "catalog.json") if args.set == "base" else (LAWS_STD, "catalog_std.json")
    RAW.mkdir(exist_ok=True)
    catalog = []
    for domain, titles in laws.items():
        for title in titles:
            info = resolve_law_id(title)
            if not info:
                print(f"!! not found: {title}")
                continue
            law_id = info["law_id"]
            out = RAW / f"{law_id}.xml"
            if not out.exists():
                q = urllib.parse.urlencode({"response_format": "xml", "law_full_text_format": "xml"})
                try:
                    data = curl(f"{API}/law_data/{law_id}?{q}")
                    ET.fromstring(data)  # 途中切れ検出
                    out.write_bytes(data)
                except Exception as e:
                    print(f"!! download failed: {title}: {e.__class__.__name__}")
                    continue
                time.sleep(0.5)
            catalog.append(
                {
                    "domain": domain,
                    "law_id": law_id,
                    "title": title,
                    "law_num": info.get("law_num"),
                    "law_type": info.get("law_type"),
                    "abbrev": info.get("abbrev"),
                    "category": info.get("category"),
                    "promulgation_date": info.get("promulgation_date"),
                    "amendment_enforcement_date": info.get("amendment_enforcement_date"),
                    "amendment_law_title": info.get("amendment_law_title"),
                }
            )
            print(f"ok {law_id} {title} ({out.stat().st_size // 1024} KB)")
    (ROOT / catalog_name).write_text(json.dumps(catalog, ensure_ascii=False, indent=2))
    print(f"{len(catalog)} laws")


if __name__ == "__main__":
    main()
