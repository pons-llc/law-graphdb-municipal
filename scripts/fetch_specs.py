"""自治体システム標準化の標準仕様書・FAQ・改定資料を収集する.

起点はデジタル庁「地方公共団体の基幹業務システムの統一・標準化」ページ。
そこから各制度所管府省の標準仕様書ページ（と、その配下の版別ページ）をたどり、
添付ファイルごとに「どの仕様書の・どの版の・何の資料か」を判定して目録を作る。

調査の目的（README 参照）に必要な種別だけを全版ダウンロードする:
  main(本体) / func_req(機能要件) / form_list(帳票一覧・帳票要件) / revision(改定概要・新旧対照)
  errata(正誤表) / faq / legal(告示・省令・標準化基準) / terms(用語集) / data_req(データ要件・連携要件)
  policy(管理方針・横並び調整方針などの共通文書)
帳票レイアウト・帳票詳細要件・業務フロー・見え消し版は、目録に載せるだけで取得しない
（合計で数 GB になり、今回の調査には使わないため）。--all で全件取得する。

出力:
  raw_specs/<spec_id>/<file>     取得したファイル（.gitignore 対象）
  raw_specs/_pages/*.html        たどったページの HTML（再解析用、.gitignore 対象）
  spec_catalog.json              仕様書と添付ファイルの目録（リポジトリに含める）

usage:
  python scripts/fetch_specs.py --list     # 目録だけ作る（ダウンロードしない）
  python scripts/fetch_specs.py            # 目録を作り、対象種別をダウンロード
  python scripts/fetch_specs.py --only jumin,zeimu
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import time
import unicodedata
from dataclasses import dataclass, field, asdict
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse, urldefrag

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "raw_specs"
PAGES = RAW / "_pages"
CATALOG = ROOT / "spec_catalog.json"
TOP = "https://www.digital.go.jp/policies/local_governments"
UA = "Mozilla/5.0 (compatible; spec-graph-experiment/0.1)"
SLEEP = 0.5

DOC_EXT = {"pdf", "xlsx", "xls", "xlsm", "docx", "doc", "zip", "pptx", "ppt", "csv"}

# 標準化対象事務（標準化法施行令の 20 事務）との対応。
# spec_id -> (仕様書名, 所管, 対象事務, 起点 URL)。起点 URL はデジタル庁ページのリンクから更新する。
SPECS: dict[str, dict] = {
    "jumin":      {"name": "住民記録システム標準仕様書", "ministry": "総務省", "affairs": ["住民基本台帳"]},
    "inkan":      {"name": "印鑑登録システム標準仕様書", "ministry": "総務省", "affairs": ["印鑑登録"]},
    "koseki":     {"name": "戸籍情報システム標準仕様書", "ministry": "法務省", "affairs": ["戸籍"]},
    "fuhyo":      {"name": "戸籍附票システム標準仕様書", "ministry": "総務省", "affairs": ["戸籍の附票"]},
    "senkyo":     {"name": "選挙人名簿管理システム標準仕様書", "ministry": "総務省", "affairs": ["選挙人名簿管理"]},
    "zeimu":      {"name": "税務システム標準仕様書", "ministry": "総務省",
                   "affairs": ["個人住民税", "法人住民税", "固定資産税", "軽自動車税"]},
    # 文科省の 2 本は対象外: www.mext.go.jp が中間証明書を送らず TLS 検証が通らないため（2026-12-08 判断）
    "shugaku":    {"name": "就学事務システム（学齢簿編製等）標準仕様書", "ministry": "文部科学省", "affairs": ["就学"],
                   "excluded": "mext.go.jp の TLS 証明書チェーン不備で取得できないため対象外"},
    "shuenjo":    {"name": "就学事務システム（就学援助）標準仕様書", "ministry": "文部科学省", "affairs": ["就学"],
                   "excluded": "mext.go.jp の TLS 証明書チェーン不備で取得できないため対象外"},
    "kenko":      {"name": "健康管理システム標準仕様書", "ministry": "厚生労働省", "affairs": ["健康管理"]},
    "jifu":       {"name": "児童扶養手当システム標準仕様書", "ministry": "こども家庭庁", "affairs": ["児童扶養手当"]},
    "seiho":      {"name": "生活保護システム標準仕様書", "ministry": "厚生労働省", "affairs": ["生活保護"]},
    "shogai":     {"name": "障害者福祉システム標準仕様書", "ministry": "厚生労働省", "affairs": ["障害者福祉"]},
    "kaigo":      {"name": "介護保険システム標準仕様書", "ministry": "厚生労働省", "affairs": ["介護保険"]},
    "kokuho":     {"name": "国民健康保険システム標準仕様書", "ministry": "厚生労働省", "affairs": ["国民健康保険"]},
    "kouki":      {"name": "後期高齢支援システム標準仕様書", "ministry": "厚生労働省", "affairs": ["後期高齢者医療"]},
    "nenkin":     {"name": "国民年金システム標準仕様書", "ministry": "厚生労働省", "affairs": ["国民年金"]},
    "jidouteate": {"name": "児童手当システム標準仕様書", "ministry": "こども家庭庁", "affairs": ["児童手当"]},
    "kosodate":   {"name": "子ども・子育て支援システム標準仕様書", "ministry": "こども家庭庁", "affairs": ["子ども・子育て支援"]},
    # 以下 3 つは 20 事務に含まれない追加分（事務の位置づけは要確認）
    "jinkou":     {"name": "人口動態調査事務システム標準仕様書", "ministry": "厚生労働省", "affairs": []},
    "kasou":      {"name": "火葬等許可事務システム標準仕様書", "ministry": "厚生労働省", "affairs": []},
    "kenshin":    {"name": "特定健診等システム標準仕様書", "ministry": "厚生労働省", "affairs": []},
    # 共通（デジタル庁）
    "policy":     {"name": "標準仕様書等の管理方針・横並び調整方針ほか", "ministry": "デジタル庁", "affairs": [],
                   "url": TOP, "common": True},
    "common_func": {"name": "共通機能標準仕様書", "ministry": "デジタル庁", "affairs": [],
                    "url": TOP + "/common-feature-specification", "common": True},
    "data_req":   {"name": "データ要件・連携要件標準仕様書", "ministry": "デジタル庁", "affairs": [],
                   "url": TOP + "/specification/", "common": True},
    "moji":       {"name": "文字要件（地方公共団体情報システムにおける文字の標準化）", "ministry": "デジタル庁",
                   "affairs": [], "url": TOP + "/character-specification", "common": True},
}

# 添付の種別判定（上から順に最初に当たったもの）
CATEGORY_RULES: list[tuple[str, str]] = [
    ("faq", r"FAQ|Ｑ＆Ａ|Q&A|Ｑ&Ａ|質疑|よくある|質問と回答|ご質問|御質問|問答"),
    ("errata", r"正誤"),
    ("revision", r"改定概要|改正概要|変更概要|変更の概要|改定の概要|改定内容|主な改定|修正ファイル一覧|新旧対照|変更点|改定箇所|意見照会概要|修正事項一覧|修正一覧"),
    ("legal", r"告示|省令|政令|命令|別表第|標準化基準|細目"),
    ("data_req", r"データ要件|連携要件|基本データリスト|データ標準レイアウト|連携仕様|API"),
    ("func_req", r"機能要件|機能・帳票要件|機能一覧|エラー・アラート"),
    ("layout", r"レイアウト"),
    ("form_detail", r"帳票詳細|帳票印字|諸元"),
    ("form_list", r"帳票一覧|帳票要件"),
    ("bundle", r"別紙\s*[0-9]+\s*[~〜～-]\s*[0-9]+"),  # 国保など: 業務単位で別紙をまとめた zip（最新版のみ取得）
    ("flow", r"業務フロー|ツリー図"),
    ("terms", r"用語"),
    ("policy", r"管理方針|横並び|調整方針|考え方|定め方|基本方針|移行|経過措置|運用について"),
    ("main", r"標準仕様書|本文|一式|溶け込み|概要版|仕様書"),
]
FETCH_CATEGORIES = {"main", "func_req", "form_list", "revision", "errata", "faq", "legal", "terms",
                    "data_req", "policy"}
MAX_BYTES = 60 * 1024 * 1024  # これより大きい添付は取得しない（目録には残す）

FORMAT_RE = re.compile(r"[(（\[［][^)）\]］]*?(KB|MB|PDF|Excel|EXCEL|Word|WORD|ZIP|Zip|zip|PPT|PPTX|xlsx|形式)[^)）\]］]*[)）\]］]")
VERSION_RE = re.compile(r"第?\s*([0-9]+\.[0-9]+)\s*版")
CHILD_PAGE_RE = re.compile(r"標準仕様書.*版|版.*標準仕様書|FAQ|Ｑ＆Ａ|Q&A|質疑|よくある質問|過去の版|はこちら")


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", s)).strip()


@dataclass
class Link:
    url: str
    text: str          # リンク自身の文言
    prev: str          # 直前の非リンク文字列（「別紙2 機能要件」+ リンク「（Excel／161KB）」の形に対応）
    context: list[str] = field(default_factory=list)  # 直近の見出し・版表記
    section: str = ""  # 直近の h2〜h4 見出し
    row: str = ""      # 表の中なら、同じ行でリンクより前のセルの文字列（日付は除く）


class LinkParser(HTMLParser):
    """本文を先頭から読み、リンクごとに直前の文字列と直近の『版』見出しを記録する."""

    HEAD_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6", "dt", "th", "caption", "summary", "strong", "b"}

    def __init__(self, base: str):
        super().__init__(convert_charrefs=True)
        self.base = base
        self.links: list[Link] = []
        self._in_a: str | None = None
        self._a_text: list[str] = []
        self._prev = ""
        self._prev_newer = True          # 直前の非リンク文字列が、直前のリンクより後に出たか
        self._last_label = ""            # 直前のリンク文言から形式・サイズ表記を除いたもの
        self._heads: list[str] = []      # 版を含む直近の文字列（最大 3 件）
        self._tagstack: list[str] = []
        self._skip = 0                   # script/style/header/footer/nav の中
        self._section = ""
        self._in_h: list[str] | None = None
        self._row: list[str] = []
        self._cell: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style", "nav", "footer", "header", "noscript"):
            self._skip += 1
        self._tagstack.append(tag)
        if tag in ("h2", "h3", "h4"):
            self._in_h = []
        if tag == "tr":
            self._row = []
        if tag in ("td", "th"):
            self._cell = []
        if tag == "a" and a.get("href"):
            self._in_a = a["href"]
            self._a_text = []

    def handle_endtag(self, tag):
        if tag in ("script", "style", "nav", "footer", "header", "noscript"):
            self._skip = max(0, self._skip - 1)
        if tag == "a" and self._in_a is not None:
            text = norm("".join(self._a_text))
            url = urldefrag(urljoin(self.base, self._in_a))[0]
            if not self._skip:
                row = " ".join(self._row + ([norm("".join(self._cell))] if self._cell else []))
                # 「（Excel／161KB）」のように形式・サイズだけのリンクは、直前のリンク文言
                # （「別紙2 機能要件（PDF／574KB）」）を名前として引き継ぐ
                core = FORMAT_RE.sub("", text).strip(" ・/／")
                if core:
                    prev = self._prev
                    self._last_label, self._prev_newer = core, False
                else:
                    prev = self._prev if self._prev_newer or not self._last_label else self._last_label
                self.links.append(Link(url, text, prev, list(self._heads), self._section, row[:160]))
                # リンク文言に版があれば（例: 「本文【第1.0版】」）、続く別紙リンクの文脈にする
                # 版番号だけを入れる（「（見え消し）」などの文言は後続リンクに引き継がない）
                m = VERSION_RE.search(text)
                if m:
                    self._heads = (self._heads + [f"第{m.group(1)}版"])[-3:]
            self._in_a = None
        if tag in ("h2", "h3", "h4") and self._in_h is not None:
            self._section = norm("".join(self._in_h))[:100]
            self._in_h = None
            # 見出しに版があればそれを文脈にする。なければ版の文脈を引き継ぐ（国保の「別紙」見出しなど）
            if VERSION_RE.search(self._section):
                self._heads = [self._section[:80]]
            elif tag == "h2":
                self._heads = []  # 版のない大見出し（「標準化基準」など）で版の文脈を切る
        if tag in ("td", "th") and self._cell is not None:
            t = norm("".join(self._cell))
            if t and not re.fullmatch(r"[0-9]{4}年[0-9]{1,2}月[0-9]{1,2}日|-", t):
                self._row.append(t[:60])
            self._cell = None
        if self._tagstack:
            self._tagstack.pop()

    def handle_data(self, data):
        if self._in_h is not None:
            self._in_h.append(data)
        if self._in_a is not None:
            self._a_text.append(data)
            return
        if self._cell is not None:
            self._cell.append(data)
        if self._skip:
            return
        t = norm(data)
        if not t or re.fullmatch(r"[（）()／/、,・\s|｜]*", t):
            return
        self._prev = t[:120]
        self._prev_newer = True
        # 版表記や「見え消し版」を含む短い文字列を見出し相当として持つ
        if len(t) <= 80 and (VERSION_RE.search(t) or "見え消し" in t or "溶け込み" in t or "正誤表対応" in t):
            self._heads.append(t)
            self._heads = self._heads[-3:]


def curl(url: str, out: Path | None = None, max_bytes: int | None = None) -> tuple[int, bytes]:
    cmd = ["curl", "-sSL", "--retry", "4", "--retry-delay", "2", "--retry-all-errors",
           "--connect-timeout", "20", "--max-time", "600", "-A", UA, "-w", "%{http_code}"]
    if max_bytes:
        cmd += ["--max-filesize", str(max_bytes)]
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(out.suffix + ".part")
        cmd += ["-o", str(tmp), url]
        p = subprocess.run(cmd, capture_output=True)
        code = int((p.stdout or b"0")[-3:] or 0) if p.stdout else 0
        if p.returncode == 0 and code == 200:
            tmp.replace(out)
        else:
            tmp.unlink(missing_ok=True)
            if p.returncode == 63 or (code == 200 and p.returncode != 0):
                return -63, b""  # max-filesize 超過（Content-Length がない応答は途中で打ち切られる）
        return code, b""
    cmd += ["-o", "-", url]
    p = subprocess.run(cmd, capture_output=True)
    body, code = p.stdout[:-3], int(p.stdout[-3:] or 0)
    return code, body


def decode(b: bytes) -> str:
    m = re.search(rb'charset=["\']?([\w-]+)', b[:4000])
    enc = m.group(1).decode() if m else "utf-8"
    try:
        return b.decode(enc, "replace")
    except LookupError:
        return b.decode("utf-8", "replace")


def get_page(url: str) -> str | None:
    key = hashlib.sha1(url.encode()).hexdigest()[:12]
    cache = PAGES / f"{key}.html"
    if cache.exists():
        return cache.read_text(encoding="utf-8")
    code, body = curl(url)
    time.sleep(SLEEP)
    if code != 200 or not body:
        print(f"  ! page {code} {url}", file=sys.stderr)
        return None
    s = decode(body)
    PAGES.mkdir(parents=True, exist_ok=True)
    cache.write_text(s, encoding="utf-8")
    return s


def parse_links(url: str, html: str) -> list[Link]:
    p = LinkParser(url)
    p.feed(html)
    return p.links


def ext_of(url: str) -> str:
    path = urlparse(url).path.lower()
    return path.rsplit(".", 1)[-1] if "." in path.rsplit("/", 1)[-1] else ""


def classify(label: str) -> str:
    for cat, pat in CATEGORY_RULES:
        if re.search(pat, label):
            return cat
    return "other"


def version_of(*texts: str) -> str | None:
    for t in texts:
        m = VERSION_RE.search(t or "")
        if m:
            return m.group(1)
    return None


def discover_landing_pages() -> None:
    """デジタル庁ページのリンクから各府省の起点 URL を埋める."""
    html = get_page(TOP)
    if html is None:
        sys.exit("デジタル庁ページを取得できませんでした")
    for ln in parse_links(TOP, html):
        t = ln.text
        if "標準仕様書" not in t or "版" not in t or not re.search(r"【.+】", t):
            continue
        name = re.sub(r"\(第.*", "", t)
        for sid, s in SPECS.items():
            if s.get("common"):
                continue
            if name == norm(s["name"]):
                s["url"] = ln.url
                s["current_version"] = version_of(t)
    missing = [k for k, v in SPECS.items() if not v.get("url")]
    if missing:
        print(f"  ! 起点 URL が見つからない仕様書: {missing}", file=sys.stderr)


def crawl_spec(sid: str, spec: dict) -> list[dict]:
    """起点ページと、その下の版別ページ（深さ 1）から添付を集める."""
    start = spec["url"]
    host = urlparse(start).netloc
    seen_pages = {start}
    queue = [(start, None)]
    docs: dict[str, dict] = {}
    common = bool(spec.get("common"))
    while queue:
        page_url, page_label = queue.pop(0)
        html = get_page(page_url)
        if html is None:
            continue
        for ln in parse_links(page_url, html):
            u = ln.url
            e = ext_of(u)
            if e in DOC_EXT:
                if u not in docs:
                    docs[u] = make_doc(sid, ln, e, page_url, page_label)
                continue
            if page_url != start or u in seen_pages or (e and e not in ("html", "htm")) or urlparse(u).netloc != host:
                continue
            if common:
                # デジタル庁の共通仕様ページ: 配下の子ページ（業務別データ・版別）をたどる
                follow = sid != "policy" and u.startswith(start.rstrip("/") + "/")
            else:
                # 府省ページ: 版別ページ・FAQ ページ・過去版ページ
                follow = bool(CHILD_PAGE_RE.search(ln.text))
            if follow:
                seen_pages.add(u)
                queue.append((u, ln.text))
    if sid == "policy":
        # 起点ページの添付のうち、デジタル庁自身の共通文書だけ残す
        docs = {u: d for u, d in docs.items() if "/assets/contents/" in u}
        for d in docs.values():
            if d["category"] in ("other", "main"):
                d["category"] = "policy"
            d["version"] = version_of(d["text"])  # 共通文書は版管理されていない。隣のリンクの版を引き継がない
    return list(docs.values())


SPEC_DEFAULT_CATEGORY = {"data_req": "data_req", "common_func": "main", "moji": "policy"}


def make_doc(sid: str, ln: Link, ext: str, page_url: str, page_label: str | None) -> dict:
    link_label = norm(f"{ln.prev} {ln.text}")
    ctx = " / ".join(ln.context)
    # 種別はリンク文言＋直前文字列 → 表の行 → 節見出し・ページ名 の順で決める
    cat = "other"
    for lbl in (link_label, ln.row, f"{ln.section} {page_label or ''} {ctx}"):
        cat = classify(lbl)
        if cat != "other":
            break
    if cat == "other":
        cat = SPEC_DEFAULT_CATEGORY.get(sid, "other")
    redline = bool(re.search(r"見え消し|変更箇所記載", f"{link_label} {ln.row}") or
                   (ln.context and "見え消し" in ln.context[-1] and "溶け込み" not in link_label))
    return {
        "url": ln.url, "ext": ext, "text": ln.text, "prev": ln.prev, "row": ln.row,
        "section": ln.section, "context": ctx, "page": page_url, "page_label": page_label,
        "category": cat, "redline": redline,
        "version": version_of(ln.text, ln.prev, ln.row, *reversed(ln.context), page_label or ""),
    }


def should_fetch(d: dict, fetch_all: bool, latest: str | None = None) -> bool:
    if fetch_all:
        return True
    if d["category"] == "bundle":
        return not d["redline"] and d["version"] == latest
    if d["redline"] and d["category"] not in ("revision", "errata"):
        return False
    if d["category"] not in FETCH_CATEGORIES:
        return False
    # 本体の「一式」zip は帳票レイアウト等を含み巨大。個別ファイルで足りる場合は取らない
    if d["category"] == "main" and d["ext"] == "zip" and "一式" in d["text"] + d["prev"]:
        return False
    # 戸籍の「一括版」PDF（100MB 超）は本文＋全別紙の合本。本文と機能・帳票要件は分割版で取る
    if d["category"] == "main" and "一括版" in d["text"] + d["prev"]:
        return False
    if d["ext"] in ("ppt", "pptx"):
        return False
    if re.search(r"フォント|リーフレット", d["text"]):
        return False
    return True


def local_name(d: dict) -> str:
    base = Path(urlparse(d["url"]).path).name
    h = hashlib.sha1(d["url"].encode()).hexdigest()[:6]
    return f"{h}_{base}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true", help="目録だけ作る")
    ap.add_argument("--all", action="store_true", help="全種別を取得する")
    ap.add_argument("--only", help="spec_id をカンマ区切りで")
    args = ap.parse_args()

    RAW.mkdir(exist_ok=True)
    discover_landing_pages()
    only = set(args.only.split(",")) if args.only else None

    prev = json.loads(CATALOG.read_text()) if CATALOG.exists() else {"specs": {}}
    catalog = {"source": TOP, "fetched_at": time.strftime("%Y-%m-%d"), "specs": prev.get("specs", {})}

    for sid, spec in SPECS.items():
        if only and sid not in only:
            continue
        if spec.get("excluded"):
            catalog["specs"][sid] = {"spec_id": sid, **spec, "common": False, "versions": [], "documents": []}
            print(f"[{sid}] 対象外: {spec['excluded']}")
            continue
        if not spec.get("url"):
            continue
        print(f"[{sid}] {spec['name']}  {spec['url']}")
        docs = crawl_spec(sid, spec)
        n_get = n_skip = n_big = n_err = 0
        latest = max((d["version"] for d in docs if d["version"]),
                     key=lambda v: [int(x) for x in v.split(".")], default=None)
        for d in docs:
            d["fetch"] = should_fetch(d, args.all, latest)
            d["file"] = None
            if not d["fetch"] or args.list:
                n_skip += 1
                continue
            out = RAW / sid / local_name(d)
            if not out.exists():
                code, _ = curl(d["url"], out, MAX_BYTES)
                time.sleep(SLEEP)
                if code == -63:
                    d["fetch"] = False
                    d["skip_reason"] = f">{MAX_BYTES // 1024 // 1024}MB"
                    n_big += 1
                    continue
                if code != 200 or not out.exists():
                    d["error"] = f"HTTP {code}"
                    n_err += 1
                    print(f"  ! {code} {d['url']}", file=sys.stderr)
                    continue
            d["file"] = str(out.relative_to(ROOT))
            d["bytes"] = out.stat().st_size
            d["sha256"] = hashlib.sha256(out.read_bytes()).hexdigest()
            n_get += 1
        cats: dict[str, int] = {}
        for d in docs:
            cats[d["category"]] = cats.get(d["category"], 0) + 1
        vers = sorted({d["version"] for d in docs if d["version"]}, key=lambda v: [int(x) for x in v.split(".")])
        print(f"  docs={len(docs)} fetched={n_get} listed_only={n_skip} too_big={n_big} err={n_err} "
              f"versions={vers} cats={cats}")
        catalog["specs"][sid] = {
            "spec_id": sid, **{k: v for k, v in spec.items() if k != "common"},
            "common": bool(spec.get("common")), "versions": vers, "documents": docs,
        }

    CATALOG.write_text(json.dumps(catalog, ensure_ascii=False, indent=1))
    print(f"wrote {CATALOG.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
