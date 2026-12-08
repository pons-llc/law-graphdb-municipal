"""law2markdown 出力 (kb/) を読み、グラフ用のノード・エッジを JSON に抽出する.

law2markdown が付与するもの（そのまま利用）:
  - 条文 frontmatter: law_id, article_num, hierarchy_path, part/chapter/section...
  - outbound_references: 同一法令内の条文参照
  - definitions.md: 用語定義レジストリ

本スクリプトで追加抽出するもの（自治体ユースケース向け）:
  - 法令横断の条文引用 (例: 「住民基本台帳法第七条」「法第二条」(施行令→本法))
  - 委任規定: 条例 / 規則 / 政令 / 省令 で定める
  - 主体×規範様式: 「市町村長は、…しなければならない」→ (市町村長)-[義務]
  - 期間・期限: 「三十日以内」等

usage: python scripts/extract.py              -> graph_data.json（38 法令）
       python scripts/extract.py --with-std   -> graph_data_std.json（kb/ + kb_std/ の 80 法令。標準化調査用）
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
WITH_STD = "--with-std" in sys.argv
KBS = [ROOT / "kb"] + ([ROOT / "kb_std"] if WITH_STD else [])
CATALOG = json.loads((ROOT / "catalog.json").read_text())
if WITH_STD:
    _seen = {c["law_id"] for c in CATALOG}
    CATALOG += [c for c in json.loads((ROOT / "catalog_std.json").read_text()) if c["law_id"] not in _seen]
OUT = ROOT / ("graph_data_std.json" if WITH_STD else "graph_data.json")

# ---------------------------------------------------------------- 漢数字
KD = {"〇": 0, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
KU = {"十": 10, "百": 100, "千": 1000}


def kanji2int(s: str) -> int:
    total, cur = 0, 0
    for ch in s:
        if ch in KD:
            cur = KD[ch]
        elif ch in KU:
            total += (cur or 1) * KU[ch]
            cur = 0
        elif ch == "万":
            total = (total + cur) * 10000
            cur = 0
    return total + cur


KNUM = "[〇一二三四五六七八九十百千]+"
# 第二百五十二条の二十六の三 → 252_26_3
ART_RE = rf"第({KNUM})条((?:の{KNUM})*)"


def art_key(main: str, branches: str) -> str:
    parts = [str(kanji2int(main))]
    parts += [str(kanji2int(b)) for b in re.findall(KNUM, branches or "")]
    return "_".join(parts)


# ---------------------------------------------------------------- frontmatter
def split_md(text: str) -> tuple[dict, str]:
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    if not m:
        return {}, text
    return yaml.safe_load(m.group(1)) or {}, m.group(2)


def clean_body(body: str) -> str:
    body = body.split("\n---\n## 参照・関連規定")[0]
    body = re.sub(r"<a id=\"[^\"]+\"></a>", "", body)
    body = re.sub(r"^\*\*階層文脈\*\*.*$", "", body, flags=re.M)
    body = re.sub(r"^#+ .*$", "", body, flags=re.M)
    body = re.sub(r"\*\*（([０-９0-9]+)）\*\*", r"（\1）", body)
    body = re.sub(r"<[^>]+>", " ", body)  # 表の HTML タグ
    return re.sub(r"\n{2,}", "\n", body).strip()


# ---------------------------------------------------------------- 抽出ルール
DELEGATION_PATTERNS = [
    ("条例", re.compile(r"条例で定める|条例の定めるところ|条例で、|条例により")),
    ("規則", re.compile(r"(?<!施行)規則で定める|規則の定めるところ")),
    ("政令", re.compile(r"政令で定める|政令の定めるところ")),
    ("省令", re.compile(r"(?:[^\s、。（]{1,8}省令|内閣府令|主務省令)で定める")),
]

MODALITIES = [  # 文末から判定（上から順に優先）
    ("努力義務", re.compile(r"(?:努めなければならない|努めるものとする|努めなければならないものとする)。?$")),
    ("禁止", re.compile(r"(?:てはならない|ことができない)。?$")),
    ("義務", re.compile(r"(?:なければならない)。?$")),
    ("権限", re.compile(r"(?:ことができる|ことを妨げない)。?$")),
    ("原則", re.compile(r"(?:ものとする)。?$")),
]

# 主語として採用する名詞句の末尾（自治体業務で意味のある主体に限定）
ACTOR_SUFFIX = re.compile(
    r"(市町村長|都道府県知事|市町村|都道府県|特別区|地方公共団体|普通地方公共団体|"
    r"[^\s、。（）]{0,10}(?:大臣|知事|区長|長|委員会|議会|機関|事務所|保険者|審査会|"
    r"国|事業者|住民|選挙人|首長|委員|組合|法人|本部|管理者|審査庁|行政庁))$"
)
ACTOR_NORMALIZE = {
    "普通地方公共団体の長": "普通地方公共団体の長",
    "市町村の長": "市町村長",
    "都道府県の知事": "都道府県知事",
}
LOCAL_GOV_ACTOR = re.compile(
    r"市町村|都道府県|地方公共団体|特別区|区長|知事|議会|教育委員会|選挙管理委員会|"
    r"福祉事務所|監査委員|保険者|実施機関|長$"
)

PERIOD_RE = re.compile(rf"({KNUM})(日|週間|月|箇月|年)(以内|を経過|前まで|以上|を超え)")
UNIT_DAYS = {"日": 1, "週間": 7, "月": 30, "箇月": 30, "年": 365}


def split_sentences(text: str) -> list[str]:
    # 括弧内の「。」で切らないように、括弧深さを追う
    out, buf, depth = [], [], 0
    for ch in text:
        buf.append(ch)
        if ch in "（「":
            depth += 1
        elif ch in "）」":
            depth = max(0, depth - 1)
        elif ch == "。" and depth == 0:
            out.append("".join(buf).strip())
            buf = []
    if "".join(buf).strip():
        out.append("".join(buf).strip())
    return [s for s in out if s]


def strip_parens(s: str) -> str:
    prev = None
    while prev != s:
        prev = s
        s = re.sub(r"（[^（）]*）", "", s)
    return s


def sentence_subject(sent: str) -> str | None:
    s = strip_parens(sent)
    s = re.sub(r"^（[０-９0-9]+）\s*", "", s)
    m = re.match(r"^(?:[^、。]{0,40}?場合(?:において|には|は)?、)?(?:前項[^、]*、)?([^、。]{1,30}?)は、", s)
    if not m:
        return None
    subj = m.group(1).strip()
    # 「A及びB」「A又はB」は先頭の主体を採用せず全体を保持（集計で扱える）
    am = ACTOR_SUFFIX.search(subj)
    if not am:
        return None
    subj = re.sub(r"^(?:当該|前項の|同項の|その|この)", "", subj)
    return ACTOR_NORMALIZE.get(subj, subj) if 1 < len(subj) <= 24 else None


def main() -> None:
    by_id = {c["law_id"]: c for c in CATALOG}
    title2id = {c["title"]: c["law_id"] for c in CATALOG}
    # 略称・正式名の両方を照合（長い名前から優先）
    alias2id: dict[str, str] = dict(title2id)
    for c in CATALOG:
        if c.get("abbrev"):
            for a in re.split(r"[,、，]", c["abbrev"]):
                if len(a.strip()) >= 3:
                    alias2id.setdefault(a.strip(), c["law_id"])
    names_sorted = sorted(alias2id, key=len, reverse=True)
    known_law_re = re.compile(
        "(" + "|".join(map(re.escape, names_sorted)) + r")(?:（[^（）]*(?:（[^（）]*）[^（）]*)*）)?" + ART_RE
    )
    # 未収録法令: 区切り文字の直後から「…法／…法律／…令」+ （法令番号）
    ext_law_re = re.compile(
        r"(?:^|[、。「（）\s]|及び|又は|並びに|若しくは)"
        r"([^\s、。「」（）]{2,40}?(?:法律|法|令|規則))（((?:明治|大正|昭和|平成|令和)[^）]{2,20}号)）"
    )
    parent_law_re = re.compile(rf"(?<![一-龥ぁ-んァ-ン])法{ART_RE}")  # 施行令中の「法第X条」

    laws, articles, divisions = [], [], {}
    intra, cross, ext_cites, defines, delegations, duties, periods = [], [], [], [], [], [], []
    ext_laws: dict[str, dict] = {}

    law_dirs = sorted(p for kb in KBS for p in kb.iterdir() if (p / "index.md").exists())
    for law_dir in law_dirs:
        idx_meta, _ = split_md((law_dir / "index.md").read_text())
        law_id = str(idx_meta.get("law_id", ""))
        cat = by_id.get(law_id)
        if not cat:
            print("skip (not in catalog):", law_dir.name)
            continue
        laws.append(cat | {"dir": law_dir.name})
        parent_id = None
        for suffix in ("施行令", "施行規則"):  # 施行令・施行規則中の「法第X条」は本法を指す
            if cat["title"].endswith(suffix):
                parent_id = title2id.get(cat["title"].removesuffix(suffix))

        art_files = sorted((law_dir / "articles").glob("art_*.md"))
        file2key = {}
        for f in art_files:
            meta, body = split_md(f.read_text())
            num = str(meta.get("article_num", "")).strip()
            if not num:
                continue
            file2key[f.stem] = num
            uid = f"{law_id}#{num}"
            text = clean_body(body)
            caption_m = re.search(r"（([^（）]+)）\s*$", str(meta.get("title", "")))
            hp = str(meta.get("hierarchy_path", ""))
            hp_parts = [p.strip() for p in hp.split(">")][1:-1]
            # 編・章・節… の包含階層
            parent = f"LAW:{law_id}"
            for depth, part in enumerate(hp_parts):
                did = f"{law_id}|" + "|".join(hp_parts[: depth + 1])
                divisions.setdefault(
                    did, {"id": did, "law_id": law_id, "title": part, "depth": depth, "parent": parent}
                )
                parent = did
            label = str(meta.get("title", "")).replace(cat["title"], "", 1).strip()
            articles.append(
                {
                    "uid": uid,
                    "law_id": law_id,
                    "num": num,
                    "label": label,
                    "caption": caption_m.group(1) if caption_m else "",
                    "hierarchy_path": hp,
                    "division": parent,
                    "text": text,
                    "chars": len(text),
                    "file": str(f.relative_to(ROOT)),
                }
            )
            for ref in meta.get("outbound_references") or []:
                intra.append({"src_file": f.stem, "dst_file": str(ref), "law_id": law_id, "src": uid})

            # --- 法令横断引用
            for m in known_law_re.finditer(text):
                dst_law = alias2id[m.group(1)]
                cross.append(
                    {"src": uid, "dst": f"{dst_law}#{art_key(m.group(2), m.group(3))}",
                     "dst_law": dst_law, "raw": m.group(0)[:80]}
                )
            if parent_id:
                for m in parent_law_re.finditer(text):
                    cross.append(
                        {"src": uid, "dst": f"{parent_id}#{art_key(m.group(1), m.group(2))}",
                         "dst_law": parent_id, "raw": m.group(0)[:80], "via": "本法"}
                    )
            for m in ext_law_re.finditer(text):
                name, num_ = m.group(1), m.group(2)
                if any(name.endswith(t) for t in names_sorted):
                    continue  # 収録済み法令（前置き語付き）→ 法令横断引用側で処理済み
                # 「…を設置して電気通信事業法」等の前置き語を除去（簡易）
                name = re.split(r"(?:又は|若しくは|並びに|については|ついては|をして|して|を|が|前に|規定による|による)", name)[-1]
                name = re.sub(r"^(?:同|旧|新|前|この|当該|及び|その他の|者|された)", "", name)
                truncated = name != m.group(1)
                if len(name) < 3 or name in alias2id or (
                    truncated and any(t.endswith(name) for t in names_sorted)
                ):
                    continue
                ext_laws.setdefault(name, {"title": name, "law_num": num_})
                ext_cites.append({"src": uid, "title": name})

            # --- 文単位の抽出
            for para_no, para in enumerate(text.split("\n"), 1):
                for sent in split_sentences(para):
                    for kind, pat in DELEGATION_PATTERNS:
                        if pat.search(sent):
                            delegations.append(
                                {"src": uid, "type": kind, "para": para_no, "sentence": sent[:400]}
                            )
                    subj = sentence_subject(sent)
                    if subj:
                        tail = strip_parens(sent)
                        for mod, pat in MODALITIES:
                            if pat.search(tail):
                                duties.append(
                                    {"src": uid, "actor": subj, "modality": mod, "para": para_no,
                                     "sentence": sent[:400],
                                     "local_gov": bool(LOCAL_GOV_ACTOR.search(subj))}
                                )
                                break
                    for pm in PERIOD_RE.finditer(sent):
                        n = kanji2int(pm.group(1))
                        periods.append(
                            {"src": uid, "text": pm.group(0), "days": n * UNIT_DAYS[pm.group(2)],
                             "kind": pm.group(3), "para": para_no, "sentence": sent[:300]}
                        )

        # intra 参照のファイル名→article_num 解決
        for r in intra:
            if r["law_id"] == law_id and "dst" not in r:
                k = file2key.get(r["dst_file"])
                if k:
                    r["dst"] = f"{law_id}#{k}"

        # --- 用語定義 (definitions.md)
        dpath = law_dir / "definitions.md"
        if dpath.exists():
            dtext = dpath.read_text()
            for block in re.split(r"\n## ", dtext)[1:]:
                tm = re.match(r"<a id=\"[^\"]*\"></a>(.+)", block)
                fm = re.search(r"\*\*定義条文\*\*: \[[^\]]*\]\(\./articles/([^)]+)\.md\)", block)
                dm = re.search(r"\*\*定義文\*\*: (.+)", block)
                sm = re.search(r"\*\*適用範囲\*\*: (.+)", block)
                if tm and fm and fm.group(1) in file2key:
                    defines.append(
                        {"src": f"{law_id}#{file2key[fm.group(1)]}", "term": tm.group(1).strip(),
                         "definition": dm.group(1).strip() if dm else "",
                         "scope": sm.group(1).strip() if sm else ""}
                    )

    intra = [r for r in intra if "dst" in r]
    out = {
        "laws": laws,
        "divisions": list(divisions.values()),
        "articles": articles,
        "intra": [{"src": r["src"], "dst": r["dst"]} for r in intra],
        "cross": cross,
        "ext_laws": list(ext_laws.values()),
        "ext_cites": ext_cites,
        "defines": defines,
        "delegations": delegations,
        "duties": duties,
        "periods": periods,
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False))
    for k, v in out.items():
        print(f"{k:12s} {len(v)}")
    print("top actors:", Counter(d["actor"] for d in duties).most_common(25))
    print("delegation types:", Counter(d["type"] for d in delegations))


if __name__ == "__main__":
    main()
