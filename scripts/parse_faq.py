#!/usr/bin/env python
"""標準仕様書 FAQ の各エントリを抽出して results/faq_entries.json に出力する。

- 税務(zeimu)FAQ PDF: pdftotext -bbox の単語座標から表の列境界を求めて分割
- xlsx のFAQ(data_req/common_func): openpyxl で行を読む（"見え消し版"シートは除外）
- moji FAQ PDF: pdftotext -layout の空行区切りで簡易分割
使い方: .venv/bin/python -I scripts/parse_faq.py
"""
import json, re, subprocess, sys, html
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CAT = ROOT / "spec_catalog.json"
OUT = ROOT / "results" / "faq_entries.json"

# 機能ID(7桁, 先頭0)・連携ID(001o005形式)・章節番号
RE_FUNC = re.compile(r"(?<![\d.])0\d{6}(?![\d])")
RE_LINK = re.compile(r"(?<!\d)\d{3}[oi]\d{3}(?!\d)")
RE_SEC = re.compile(r"(?<![\d.])\d{1,2}(?:\.\d{1,2}){1,4}(?![\d.])")
RE_UPD = re.compile(r"\d{4}[/-]\d{1,2}[/-]\d{1,2}更新")
CJK = r"[　-鿿＀-￯]"


def norm(s):
    return re.sub(r"\s+", " ", s or "").strip()


def refs(text):
    # 全角数字を半角にしてから抽出
    t = text.translate(str.maketrans("０１２３４５６７８９", "0123456789"))
    return (sorted(set(RE_FUNC.findall(t)) | set(RE_LINK.findall(t))),
            sorted(set(RE_SEC.findall(t))))


def join_words(words):
    """単語列を行ごとに連結。日本語どうしの間は空白を入れない。"""
    words = sorted(words, key=lambda w: (round(w[1] / 4), w[0]))
    lines, cur, cy = [], [], None
    for x0, y0, x1, y1, t in words:
        if cy is None or abs(y0 - cy) > 4:
            if cur: lines.append(cur)
            cur, cy = [], y0
        cur.append((x0, t))
    if cur: lines.append(cur)
    text = ""
    for ln in lines:
        s = ""
        for _, t in sorted(ln):
            s += (" " if s and not (re.match(CJK, s[-1]) or re.match(CJK, t[0])) else "") + t
        if text and not (re.match(CJK, text[-1]) or re.match(CJK, s[0])):
            text += " "
        text += s
    return re.sub(r"(?<=%s) (?=%s)" % (CJK, CJK), "", text).strip()


def parse_zeimu_pdf(path):
    xml = subprocess.run(["pdftotext", "-bbox", str(path), "-"], capture_output=True,
                         text=True, check=True).stdout
    pages = []
    for pm in re.finditer(r"<page [^>]*>(.*?)</page>", xml, re.S):
        ws = []
        for m in re.finditer(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">(.*?)</word>', pm.group(1)):
            x0, y0, x1, y1 = map(float, m.groups()[:4])
            ws.append((x0, y0, x1, y1, html.unescape(m.group(5))))
        pages.append(ws)
    # 列境界: 文書全体の単語区間の和集合の隙間(幅の大きい上位3つ)
    iv = sorted((w[0], w[2]) for p in pages for w in p if 100 < w[1] < 745)
    gaps, cur = [], iv[0][1]
    for a, b in iv[1:]:
        if a > cur + 1.5: gaps.append((a - cur, cur, a))
        cur = max(cur, b)
    top = sorted(sorted(gaps, reverse=True)[:3], key=lambda g: g[1])
    if len(top) < 3: raise ValueError("列境界を検出できない: %s" % path)
    b1, b2, b3 = [(g[1] + g[2]) / 2 for g in top]
    entries, curr = [], None
    for pno, ws in enumerate(pages, 1):
        # 先頭ページのヘッダ行(No./分類/質問内容/ご回答, FAQ)を除外
        hdr_y = max([w[3] for w in ws if w[4] in ("分類", "質問内容", "ご回答")] or [0])
        for w in sorted(ws, key=lambda w: (w[1], w[0])):
            x0, y0, x1, y1, t = w
            if y0 > 745 or y0 < hdr_y or (pno == 1 and y0 < 100):
                continue
            if x1 <= b1 and re.fullmatch(r"\d{1,3}", t):
                curr = {"no": t, "page": pno, "c": [], "q": [], "a": []}
                entries.append(curr)
                continue
            if curr is None or x1 <= b1:
                continue
            col = "c" if x0 < b2 else ("q" if x0 < b3 else "a")
            curr[col].append(w)
    out = []
    for e in entries:
        out.append({"no": e["no"], "category": join_words(e["c"]).replace(" ", "") or None,
                    "question": join_words(e["q"]), "answer": join_words(e["a"]),
                    "updated": None, "page": e["page"]})
    return out


def parse_xlsx(path):
    import openpyxl
    wb = openpyxl.load_workbook(path, data_only=True)
    out = []
    ws = wb.worksheets[0]  # 見え消し版は2枚目以降なので使わない
    rows = list(ws.iter_rows(values_only=True))
    hi = next(i for i, r in enumerate(rows) if r and r[0] and str(r[0]).strip() in ("＃", "#", "No.", "No"))
    hdr = [norm(str(c)) if c else "" for c in rows[hi]]
    ci = {h: i for i, h in enumerate(hdr) if h}
    qi, ai = ci.get("質問"), ci.get("回答")
    di = ci.get("掲載日")
    extra = [h for h in ("業務名", "対象CSP", "対象資料") if h in ci]
    for n, r in enumerate(rows[hi + 1:], 1):
        if not r or qi is None or not r[qi]:
            continue
        no = r[0]
        # 番号が式(=ROW()-2)や欠落のときは連番を使う
        no = str(int(no)) if isinstance(no, (int, float)) else (str(no) if str(no).isdigit() else str(n))
        d = r[di] if di is not None else None
        d = d.strftime("%Y-%m-%d") if hasattr(d, "strftime") else (str(d) if d else None)
        out.append({"no": no, "category": norm(str(r[ci["分類"]])) if "分類" in ci and r[ci["分類"]] else None,
                    "sub": {h: norm(str(r[ci[h]])) for h in extra if r[ci[h]]} or None,
                    "question": str(r[qi]).strip(), "answer": str(r[ai]).strip() if r[ai] else "",
                    "updated": d, "page": None})
    return out


def parse_moji_pdf(path):
    txt = subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True, text=True, check=True).stdout
    lines = txt.splitlines()
    # 列位置はヘッダ行から取得
    h = next(l for l in lines if "質問" in l and "回答" in l)
    qx, ax = h.index("質問") - 3, h.index("回答") - 3
    blocks, cur = [], []
    for l in lines[lines.index(h) + 1:]:
        if l.strip() == "":
            if cur: blocks.append(cur); cur = []
        else: cur.append(l)
    if cur: blocks.append(cur)
    out, pend = [], None
    for b in blocks:
        no = None
        for l in b:
            m = re.match(r"\s{0,12}(\d{1,3})\s{2,}(?=\S)|^\s*(\d{1,3})\s*$", l[:qx + 3] + "  ")
        q = [l[:ax].strip() for l in b]; a = [l[ax:].strip() for l in b]
        nums = [re.match(r"\s*(\d{1,3})\s", l) for l in b]
        no = next((m.group(1) for m in nums if m and m.group(1)), None)
        qt = "".join(re.sub(r"^\s*\d{1,3}\s+", "", l[:ax]).strip() for l in b)
        at = "".join(l[ax:].strip() for l in b)
        d = re.search(r"\d{4}/\d{1,2}/\d{1,2}", at)
        if d: at = at.replace(d.group(0), "").strip()
        if no is None and out: # 番号なしブロックは前エントリの続き
            out[-1]["question"] += qt; out[-1]["answer"] += at; continue
        out.append({"no": no, "category": None, "question": qt, "answer": at,
                    "updated": d.group(0) if d else None, "page": None})
    return out


def main():
    cat = json.load(open(ROOT / "spec_catalog.json"))
    result, notes = [], []
    for spec_id, spec in cat["specs"].items():
        for d in spec.get("documents", []):
            if d.get("category") != "faq" or not d.get("file"):
                continue
            f = ROOT / d["file"]
            try:
                if spec_id == "zeimu" and f.suffix == ".pdf":
                    ents = parse_zeimu_pdf(f)
                elif f.suffix == ".xlsx":
                    ents = parse_xlsx(f)
                elif spec_id == "moji" and f.suffix == ".pdf":
                    ents = parse_moji_pdf(f)
                else:
                    notes.append("skip(PDF, xlsx版あり): %s" % d["file"]); continue
            except Exception as ex:
                notes.append("error %s: %s" % (d["file"], ex)); continue
            for e in ents:
                ids, secs = refs(e["question"] + "\n" + e["answer"])
                m = RE_UPD.findall(e.get("updated") or "")
                result.append({"spec_id": spec_id, "faq_version": d.get("version"), "file": d["file"],
                               "no": e["no"], "category": e["category"], "sub": e.get("sub"),
                               "question": e["question"], "answer": e["answer"],
                               "referenced_ids": ids, "referenced_sections": secs,
                               "updated": e["updated"], "page": e["page"]})
    OUT.parent.mkdir(exist_ok=True)
    json.dump(result, open(OUT, "w"), ensure_ascii=False, indent=1)
    from collections import Counter
    c = Counter((r["spec_id"], r["faq_version"], r["file"].split("/")[-1]) for r in result)
    for k, v in c.items(): print(v, *k)
    for n in notes: print("NOTE", n)


if __name__ == "__main__":
    main()
