"""標準仕様書（機能要件 Excel）・標準化対象事務・FAQ から、標準化レイヤのグラフデータを抽出する.

入力
  results/func_req_inventory.json   棚卸し結果（ワークブックごとの版・ファイル・zip メンバー）
  raw_specs/                         機能要件 Excel（fetch_specs.py で取得）
  raw_xml/504CO0000000001.xml        標準化対象事務を定める政令（号ごとに事務を定義）
  results/faq_entries.json           FAQ（parse_faq.py の出力）
  graph_data_std.json                法令レイヤ（extract.py --with-std）。条文 uid の存在確認に使う

出力: graph_std_layer.json
  specs / affairs / requirements / req_versions / cites(要件→条文, 明示引用) / faqs

usage: python scripts/extract_std.py
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import inventory_func_req as inv  # noqa: E402  Excel 読み込み・見出し検出・列の役割判定を流用

CATALOG = json.loads((ROOT / "catalog.json").read_text()) + json.loads((ROOT / "catalog_std.json").read_text())
LAW_BY_ID = {c["law_id"]: c for c in CATALOG}
TITLE2ID = {c["title"]: c["law_id"] for c in CATALOG}

# 仕様書 → 標準化対象事務（政令の号）と、条文中の単独「法」が指す主たる法令
SPEC_AFFAIR = {
    "jidouteate": 1, "kosodate": 2, "jumin": 3, "fuhyo": 4, "inkan": 5, "senkyo": 6, "zeimu": 7,
    "koseki": 8, "jinkou": 8, "kasou": 8, "kenko": 10, "jifu": 11, "seiho": 12, "shogai": 13,
    "kaigo": 14, "kokuho": 15, "kouki": 16, "nenkin": 17,
    # kenshin（特定健診）は政令の号に明示されていないため事務に結びつけない
}
SPEC_PRIMARY_LAW = {
    "jumin": "住民基本台帳法", "fuhyo": "住民基本台帳法", "koseki": "戸籍法", "senkyo": "公職選挙法",
    "zeimu": "地方税法", "kenko": "健康増進法", "jifu": "児童扶養手当法", "seiho": "生活保護法",
    "shogai": "障害者の日常生活及び社会生活を総合的に支援するための法律", "kaigo": "介護保険法",
    "kokuho": "国民健康保険法", "kouki": "高齢者の医療の確保に関する法律", "nenkin": "国民年金法",
    "jidouteate": "児童手当法", "kosodate": "子ども・子育て支援法", "jinkou": "人口動態調査令",
    "kasou": "墓地、埋葬等に関する法律", "kenshin": "高齢者の医療の確保に関する法律",
}

KNUM = "〇一二三四五六七八九十百千"
NUM = rf"[0-9０-９{KNUM}]+"
CITE_RE = re.compile(rf"第({NUM})条((?:の{NUM})*)")
IMPL_MAP = [
    (r"^◎$|実装必須", "実装必須"),
    (r"^○$|^〇$|標準オプション", "標準オプション"),
    (r"^×$|実装不可", "実装不可"),
]


def nfkc(s: str) -> str:
    return unicodedata.normalize("NFKC", s or "").strip()


def to_int(s: str) -> int:
    s = nfkc(s)
    if s.isdigit():
        return int(s)
    total, cur = 0, 0
    for ch in s:
        if ch in "〇一二三四五六七八九":
            cur = "〇一二三四五六七八九".index(ch)
        elif ch in "十百千":
            total += (cur or 1) * {"十": 10, "百": 100, "千": 1000}[ch]
            cur = 0
    return total + cur


def art_key(main: str, branches: str) -> str:
    parts = [str(to_int(main))] + [str(to_int(b)) for b in re.findall(NUM, branches or "")]
    return "_".join(parts)


def law_aliases() -> list[tuple[str, str]]:
    """(法令名または略称, law_id) を長い順に。"""
    al = {}
    for c in CATALOG:
        al[c["title"]] = c["law_id"]
        for a in re.split(r"[,、，]", c.get("abbrev") or ""):
            if len(a.strip()) >= 2:
                al.setdefault(a.strip(), c["law_id"])
    return sorted(al.items(), key=lambda x: -len(x[0]))


ALIASES = law_aliases()
KANJI_RUN = re.compile(r"[一-龥々ァ-ヶー・、]+$")


def resolve_cites(text: str, spec_id: str, article_uids: set[str]) -> tuple[list[dict], int]:
    """要件文中の「…法第X条」を条文 uid に解決する。戻り値: (解決できた引用, 解決できなかった数).

    「第X条」の直前の漢字の並び（ひらがな・記号で区切る）を見て、
      1. 既知の法令名・略称で終わる → その法令
      2. ちょうど「法」「令」「規則」「施行令」「施行規則」→ 仕様書の主たる法令（とその施行令・施行規則）
      3. 「同法」→ 直前に解決した法令（なければ主たる法令）
      4. それ以外（未収録の法令、条例など）→ 未解決
    """
    primary = TITLE2ID.get(SPEC_PRIMARY_LAW.get(spec_id, ""))
    ptitle = LAW_BY_ID[primary]["title"] if primary else ""
    out, miss, last = [], 0, None
    for m in CITE_RE.finditer(text):
        run = KANJI_RUN.search(text[max(0, m.start() - 60): m.start()])
        token = run.group(0).split("、")[-1] if run else ""
        law_id = next((lid for name, lid in ALIASES if token.endswith(name)), None)
        if law_id is None:
            if token in ("法", "法律"):
                law_id = primary
            elif token in ("令", "施行令"):
                law_id = primary if ptitle.endswith("令") else TITLE2ID.get(ptitle + "施行令")
            elif token in ("規則", "施行規則"):
                law_id = TITLE2ID.get(ptitle + "施行規則")
            elif token == "同法":
                law_id = last or primary
        uid = f"{law_id}#{art_key(m.group(1), m.group(2))}" if law_id else None
        if uid and uid in article_uids:
            out.append({"law_id": law_id, "uid": uid, "raw": (token[-12:] + m.group(0))[:40]})
            last = law_id
        else:
            miss += 1
    return out, miss


def norm_impl(vals: list[str]) -> str | None:
    for v in vals:
        for pat, lab in IMPL_MAP:
            if re.search(pat, nfkc(v)):
                return lab
    return None


def load_member(wb: dict) -> bytes:
    raw = (ROOT / wb["file"]).read_bytes()
    if not wb.get("member"):
        return raw
    z = zipfile.ZipFile(io.BytesIO(raw))
    for zi in z.infolist():
        if inv.sdecode(zi.filename, zi.flag_bits).replace("\\", "/") == wb["member"]:
            return z.read(zi)
    raise KeyError(wb["member"])


def order_cols(cols: list[str], cs: list[int], ver: str) -> list[int]:
    """同じ役割の列が複数あるときの優先順: その版の列（「6.0版機能ID」）→ 新・無印 → 旧・他版."""
    def rank(c: int) -> tuple[int, int]:
        h = cols[c]
        named = 0 if re.search(r"機能ID|要件ID|機能要件", h) else 1  # 「No.」「NO」より「機能ID」を優先
        if re.search(rf"(^|第){re.escape(ver)}版", h):
            return (0, named)
        if re.search(r"旧|[0-9.]+版", h):
            return (2, named)
        return (1, named)
    return sorted(cs, key=rank)


def stale_workbook(wb: dict, ver: str, versions) -> bool:
    """要件シート名が別の版（「…_1.2版」）を名乗り、その版の Excel が別にあるブック.

    国民年金の 001323718.xlsx（目録では版の記載なし）は 1.2 版の再掲だが 1.3 版に入っており、1.3 版に 1.2 版の
    ID が残って見えた（1.3 で欠番になった ID が 1.4 まで続くように見える）。
    """
    for s in wb.get("sheets") or []:
        m = re.search(r"(\d+\.\d+)版", str(s.get("sheet") or s.get("title") or s.get("name") or ""))
        if s.get("kind") == "requirement_list" and m and m.group(1) != ver and m.group(1) in versions:
            return True
    return False


def extract_requirements(article_uids: set[str]):
    invj = json.loads((ROOT / "results/func_req_inventory.json").read_text())["specs"]
    reqs: dict[str, dict] = {}
    rvers: list[dict] = []
    stats = Counter()
    for sid, spec in invj.items():
        for ver, vent in sorted(spec["versions"].items(), key=lambda x: inv.vkey(x[0])):
            if ver == "未付番":
                continue
            for wb in vent["workbooks"]:
                if wb.get("error") or not wb.get("sheets"):
                    continue
                if stale_workbook(wb, ver, spec["versions"]):
                    stats["wb_stale_version"] += 1
                    continue
                if re.search(r"見え消し|見消", (wb.get("member") or "") + wb.get("doc_text", "")):
                    continue
                # 棚卸しの判定は見出しを正規化していない（税務 6.0 の指定都市版は「6.0版機能ＩＤ」で other_table になる）ので、
                # 見出しを NFKC にかけて要件一覧かどうかを判定し直す
                def looks_req(s: dict) -> bool:
                    r = inv.assign_roles([nfkc(c) for c in s.get("columns") or []])
                    return bool((r.get("req_text") and (r.get("req_id") or r.get("func_name"))) or (r.get("req_id") and r.get("impl_class")))
                if not any((s.get("kind") == "requirement_list" or looks_req(s)) and not s.get("redline_sheet") for s in wb["sheets"]):
                    continue
                try:
                    data = load_member(wb)
                    sheets = inv.read_xls(data) if wb.get("format") == "xls" else inv.read_xlsx(data)
                except Exception as e:  # noqa: BLE001
                    stats["wb_error"] += 1
                    print("  !", sid, ver, wb["file"], e, file=sys.stderr)
                    continue
                for name, _state, rows in sheets:
                    if re.search(r"見消|見え消", name):
                        continue
                    hd = inv.detect_header(rows)
                    if not hd:
                        continue
                    hdr, cols = hd
                    cols = [nfkc(c) for c in cols]  # 「6.0版機能ＩＤ」などの全角を揃える
                    roles = inv.assign_roles(cols)
                    is_req = (roles.get("req_text") and (roles.get("req_id") or roles.get("func_name"))) or \
                             (roles.get("req_id") and roles.get("impl_class"))
                    if not is_req or re.search(r"エラー.?アラート", name):
                        continue
                    id_cols = order_cols(cols, roles.get("req_id", []), ver)
                    text_cols = order_cols(cols, roles.get("req_text", []), ver)
                    change_cols = [c for c in roles.get("change", []) if re.search(r"改定種別|変更区分|改定区分", cols[c])]
                    last_fn: dict[int, str] = {}
                    for r in rows[hdr[-1] + 1:]:
                        get = lambda c: nfkc(r[c]) if c is not None and c < len(r) and r[c] else ""  # noqa: E731
                        # 大中小分類はセル結合で空になるので直前の値を引き継ぐ
                        fn_parts = []
                        for c in roles.get("func_name", []):
                            v = get(c)
                            if v:
                                last_fn[c] = v
                            if last_fn.get(c) and last_fn[c] not in fn_parts:
                                fn_parts.append(last_fn[c])
                        rid = next((get(c) for c in id_cols if get(c)), "")
                        text = next((get(c) for c in text_cols if get(c)), "")
                        if not rid and not text:
                            continue
                        if not text:
                            text = " / ".join(fn_parts)
                        rationale = " ".join(get(c) for c in roles.get("req_rationale", []) if get(c))
                        note = " ".join(get(c) for c in roles.get("note", []) if get(c))
                        impl_raw = [get(c) for c in roles.get("impl_class", []) if get(c)]
                        impl = norm_impl(impl_raw)
                        change = " ".join(get(c) for c in change_cols if get(c))
                        if "欠番" in rid:  # 「欠番 (0280654)」= その ID の要件は削除
                            rid = re.sub(r"[^0-9A-Za-z]", "", rid)
                            change = change or "削除"
                        if rid and not re.search(r"[0-9A-Za-z]", rid):
                            rid = ""
                        if re.fullmatch(r"\d{6}", rid):  # 数値セルで先頭の 0 が落ちた機能ID（250526 → 0250526）
                            rid = rid.zfill(7)
                        prev_id = ""
                        two = re.findall(r"(?<!\d)\d{7}(?!\d)", rid)
                        if len(two) >= 2 and re.fullmatch(r"[\d\s/,、→\-]+", rid):
                            # 後期高齢 1.2 の分割行は ID 欄に「元ID 新ID」（0250022 0250373）と書く。新 ID をこの行の ID にし、元 ID を残す
                            prev_id, rid = two[0], two[-1]
                        key = rid or hashlib.sha1((name + "|" + " / ".join(fn_parts) + "|" + text[:80]).encode()).hexdigest()[:10]
                        uid = f"{sid}:{key}"
                        h = hashlib.sha1(text.encode()).hexdigest()[:12]
                        rec = reqs.setdefault(uid, {"uid": uid, "spec_id": sid, "req_id": rid, "first_version": ver})
                        rec.update({"func_name": " / ".join(fn_parts)[:200], "text": text[:2000],
                                    "rationale": rationale[:2000], "note": note[:500], "impl": impl,
                                    "sheet": name, "last_version": ver})
                        if prev_id:
                            rec["split_from"] = prev_id
                        rvers.append({"uid": uid, "spec_id": sid, "version": ver, "impl": impl,
                                      "change": change[:40], "text_hash": h})
                        stats["rows"] += 1
        print(f"  {sid}: {sum(1 for r in reqs.values() if r['spec_id'] == sid)} requirements", file=sys.stderr)
    # 同じ版の中で同じ uid が複数行（帳票要件など）に出ることがあるので、版×uid で重複を除く
    seen, uniq = set(), []
    for v in rvers:
        k = (v["uid"], v["version"])
        if k not in seen:
            seen.add(k)
            uniq.append(v)
    # 明示的な条文引用（最新の本文・考え方・備考から）
    cites, miss = [], 0
    for r in reqs.values():
        found, m = resolve_cites(" ".join([r["text"], r["rationale"], r["note"]]), r["spec_id"], article_uids)
        miss += m
        for f in {x["uid"]: x for x in found}.values():
            cites.append({"req": r["uid"], "article": f["uid"], "raw": f["raw"]})
    stats["cites"], stats["cite_unresolved"] = len(cites), miss
    return list(reqs.values()), uniq, cites, stats


def extract_affairs() -> list[dict]:
    root = ET.parse(ROOT / "raw_xml/504CO0000000001.xml").getroot()
    out = []
    titles = sorted(TITLE2ID, key=len, reverse=True)
    for i, it in enumerate(root.find(".//MainProvision").iter("Item"), 1):
        text = re.sub(r"\s+", "", "".join(it.find("ItemSentence").itertext()))
        bare = re.sub(r"（[^（）]*(（[^（）]*）[^（）]*)*）", "", text)
        laws, rest = [], bare
        for t in titles:  # 長い名前から照合し、照合した部分は消す（「…法施行令」と「…法」の二重計上を防ぐ）
            if t in rest:
                laws.append(TITLE2ID[t])
                rest = rest.replace(t, "")
        out.append({"no": i, "text": bare[:600], "laws": laws})
    return out


def extract_faqs() -> list[dict]:
    p = ROOT / "results/faq_entries.json"
    if not p.exists():
        return []
    ents = json.loads(p.read_text())
    ents = ents["entries"] if isinstance(ents, dict) else ents
    out = []
    for e in ents:
        q = nfkc(e.get("question", ""))
        qkey = re.sub(r"[\s、。,.・「」（）()]", "", q)[:120]
        out.append({"spec_id": e["spec_id"], "faq_version": e.get("faq_version"), "no": str(e.get("no", "")),
                    "category": e.get("category") or "", "question": q[:1500],
                    "answer": nfkc(e.get("answer", ""))[:3000],
                    "fid": f"{e['spec_id']}:{hashlib.sha1(qkey.encode()).hexdigest()[:10]}",
                    "file": e.get("file", "")})
    return out


def main() -> None:
    law = json.loads((ROOT / "graph_data_std.json").read_text())
    article_uids = {a["uid"] for a in law["articles"]}
    cat = json.loads((ROOT / "spec_catalog.json").read_text())["specs"]
    specs = []
    for sid, s in cat.items():
        if s.get("excluded"):
            continue
        specs.append({"spec_id": sid, "name": s["name"], "ministry": s["ministry"], "common": s.get("common", False),
                      "affair_no": SPEC_AFFAIR.get(sid),
                      "primary_law": TITLE2ID.get(SPEC_PRIMARY_LAW.get(sid, "")),
                      "versions": s["versions"]})
    reqs, rvers, cites, stats = extract_requirements(article_uids)
    out = {"specs": specs, "affairs": extract_affairs(), "requirements": reqs, "req_versions": rvers,
           "cites": cites, "faqs": extract_faqs()}
    (ROOT / "graph_std_layer.json").write_text(json.dumps(out, ensure_ascii=False))
    for k, v in out.items():
        print(f"{k:14s} {len(v)}")
    print(dict(stats))


if __name__ == "__main__":
    main()
