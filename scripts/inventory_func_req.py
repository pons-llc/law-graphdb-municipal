#!/usr/bin/env python
"""標準仕様書の機能要件 Excel の構造棚卸し。

使い方: .venv/bin/python -I scripts/inventory_func_req.py
入力: spec_catalog.json / raw_specs/ （ダウンロード済みファイル。信頼しない: 読むだけで実行しない）
出力: results/func_req_inventory.json, results/func_req_inventory.md
zip は展開せずメモリ上で読む（メンバー名は CP932 を復元）。
"""
import io
import json
import re
import sys
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

import openpyxl
import xlrd

ROOT = Path(__file__).resolve().parent.parent
SKIP_SPECS = {"policy", "moji", "data_req", "shugaku", "shuenjo"}
TARGET_CATS = {"func_req", "bundle"}
HDR_SCAN_ROWS = 15      # ヘッダー探索範囲
MAX_COLS = 40

# 法令条文参照（指示どおりの正規表現）
LAW_RE = re.compile(r"(法|令|規則)第[〇一二三四五六七八九十百千0-9]+条")
ID_RE = re.compile(r"^\d{5,8}$")

# 列ヘッダーの役割判定（結合後のヘッダー文字列に対して）
ROLE_PATTERNS = [
    # (role, include, exclude)
    ("req_id", r"機能ID|要件ID|要件番号|機能番号|^No\.?$|^NO\.?$|^番号$|^ID$", r"関係|変更状況|改定"),
    ("func_name", r"機能名称|機能名|大項目|中項目|小項目|大分類|中分類|小分類|^機能$", r"^$"),
    ("req_text", r"機能要件|^要件$|要件内容|^要件\b", r"番号|ID|種別|関係|考え方|理由"),
    ("req_rationale", r"考え方|理由|説明", r"^$"),
    ("impl_class", r"実装区分|実装類型|実装すべき|実装して|実装", r"^$"),
    ("legal_basis", r"根拠法令|根拠条文|関係法令|法令|条文|法的根拠|根拠規定", r"^$"),
    ("basis_other", r"根拠", r"^$"),   # 法令以外の「根拠」列（要確認用）
    ("change", r"改定種別|変更区分|変更|改定|改版|版数|履歴|追加|削除|修正|新旧", r"適合基準日"),
    ("designated_city", r"指定都市", r"^$"),
    ("form_ref", r"帳票", r"^$"),
    ("req_kind", r"要件種別", r"^$"),
    ("conformance_date", r"適合基準日", r"^$"),
    ("note", r"備考", r"^$"),
]
# ヘッダー行の判定に使うキーワード
HDR_KW = re.compile(
    r"機能ID|要件|機能名|実装|考え方|備考|改定|大項目|中項目|小項目|大分類|中分類|小分類|根拠|帳票|番号|No")


def sdecode(name, flag):
    """zip メンバー名の復元（UTF-8 フラグなしは CP437→CP932）。"""
    if flag & 0x800:
        return name
    try:
        return name.encode("cp437").decode("cp932")
    except Exception:
        return name


def norm(v):
    if v is None:
        return ""
    s = str(v).replace("　", " ")
    return re.sub(r"\s+", " ", s).strip()


# ---------- シート読み込み ----------
def read_xlsx(data):
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    out = []
    for ws in wb.worksheets:
        rows = [[norm(c) for c in r[:MAX_COLS]] for r in ws.iter_rows(values_only=True)]
        # 結合セルをヘッダー範囲だけ埋める
        for mr in ws.merged_cells.ranges:
            if mr.min_row > HDR_SCAN_ROWS:
                continue
            if mr.min_row - 1 >= len(rows):
                continue
            v = rows[mr.min_row - 1][mr.min_col - 1] if mr.min_col - 1 < len(rows[mr.min_row - 1]) else ""
            for r in range(mr.min_row, min(mr.max_row, HDR_SCAN_ROWS) + 1):
                if r - 1 >= len(rows):
                    break
                for c in range(mr.min_col, min(mr.max_col, MAX_COLS) + 1):
                    if c - 1 < len(rows[r - 1]):
                        rows[r - 1][c - 1] = v if not rows[r - 1][c - 1] else rows[r - 1][c - 1]
        out.append((ws.title, ws.sheet_state, rows))
    return out


def read_xls(data):
    wb = xlrd.open_workbook(file_contents=data, formatting_info=True)
    out = []
    for sh in wb.sheets():
        rows = [[norm(sh.cell_value(r, c)) for c in range(min(sh.ncols, MAX_COLS))] for r in range(sh.nrows)]
        for rlo, rhi, clo, chi in sh.merged_cells:
            if rlo >= HDR_SCAN_ROWS or rlo >= len(rows):
                continue
            v = rows[rlo][clo] if clo < len(rows[rlo]) else ""
            for r in range(rlo, min(rhi, HDR_SCAN_ROWS, len(rows))):
                for c in range(clo, min(chi, MAX_COLS, len(rows[r]))):
                    if not rows[r][c]:
                        rows[r][c] = v
        out.append((sh.name, "visible", rows))
    return out


# ---------- ヘッダー検出・列の役割 ----------
def kw_score(row):
    return sum(1 for c in row if c and len(c) <= 60 and HDR_KW.search(c))


def is_data_like(row):
    cells = [c for c in row if c]
    if not cells:
        return False
    if any(ID_RE.match(c) for c in cells):
        return True
    return any(c[0].isdigit() for c in cells) or any(len(c) > 25 for c in cells)


def detect_header(rows):
    """(ヘッダー行 index のリスト, 結合済み列ヘッダー) を返す。見つからなければ None。"""
    best, bs = None, 0
    for i, r in enumerate(rows[:HDR_SCAN_ROWS]):
        s = kw_score(r)
        if s > bs:
            best, bs = i, s
    if best is None or bs < 2:
        return None
    hdr = [best]
    # 直前の連続するヘッダー行
    j = best - 1
    while j >= 0 and kw_score(rows[j]) >= 2 and not is_data_like(rows[j]) \
            and len({c for c in rows[j] if c}) >= 2:   # 全セル同一値=結合タイトル行は除外
        hdr.insert(0, j)
        j -= 1
    # 直後の副ヘッダー行（短い文字のみ・データらしくない）
    j = best + 1
    while j < len(rows) and j < best + 3:
        cells = [c for c in rows[j] if c]
        if cells and not is_data_like(rows[j]) and len(cells) >= 2:
            hdr.append(j)
            j += 1
        else:
            break
    ncol = max(len(rows[i]) for i in hdr)
    cols = []
    for c in range(ncol):
        parts = []
        for i in hdr:
            v = rows[i][c] if c < len(rows[i]) else ""
            if v and v not in parts:
                parts.append(v)
        cols.append(" / ".join(parts)[:100])
    return hdr, cols


def assign_roles(cols):
    roles = defaultdict(list)
    for c, h in enumerate(cols):
        if not h:
            continue
        for role, inc, exc in ROLE_PATTERNS:
            if re.search(inc, h) and not (exc != r"^$" and re.search(exc, h)):
                roles[role].append(c)
    return roles


def analyze_sheet(name, state, rows, samples):
    res = {"sheet": name, "state": state, "max_row": len(rows)}
    if re.search(r"見消|見え消", name):
        res["redline_sheet"] = True
    hd = detect_header(rows)
    if not hd:
        res["kind"] = "revision_history_or_other"
        return res
    hdr, cols = hd
    roles = assign_roles(cols)
    is_req = (bool(roles.get("req_text")) and bool(roles.get("req_id") or roles.get("func_name"))) \
        or (bool(roles.get("req_id")) and bool(roles.get("impl_class")))   # 要件文が機能名称列のみの様式
    is_err = bool(re.search(r"エラー.?アラート", name + "".join(cols))) and not roles.get("impl_class")
    res["kind"] = "error_alert_list" if (is_req and is_err) else ("requirement_list" if is_req else "other_table")
    is_req = is_req and not is_err
    if not is_req and res["kind"] == "error_alert_list":
        is_req = True   # 行数等は数えるが要件一覧には含めない
    res["header_rows"] = [i + 1 for i in hdr]          # 1 始まり
    res["columns"] = [h for h in cols]
    if not is_req:
        return res
    data = rows[hdr[-1] + 1:]
    idc = roles.get("req_id", [])
    txc = roles.get("req_text") or roles.get("func_name", [])
    n = 0
    law_rows = 0
    law_cols = Counter()
    for r in data:
        key = [r[c] for c in idc if c < len(r) and r[c]] or [r[c] for c in txc if c < len(r) and r[c]]
        if key:
            n += 1
        hit = False
        for c, v in enumerate(r):
            if v and LAW_RE.search(v):
                hit = True
                law_cols[cols[c] if c < len(cols) and cols[c] else f"col{c}"] += 1
        law_rows += hit and bool(key)
    res["data_rows"] = n
    res["law_ref_rows"] = law_rows
    res["law_ref_pct"] = round(100 * law_rows / n, 1) if n else None
    res["law_ref_by_column"] = dict(law_cols.most_common(5))
    res["roles"] = {}
    for role, cs in roles.items():
        ent = {"columns": [cols[c] for c in cs]}
        if samples:
            seen = []
            for r in data:
                for c in cs:
                    v = r[c] if c < len(r) else ""
                    if v and v not in seen and v not in ("ー", "-"):
                        seen.append(v)
                    if len(seen) >= 3:
                        break
                if len(seen) >= 3:
                    break
            ent["samples"] = [s[:60] for s in seen]
        res["roles"][role] = ent
    # 実装区分の値の種類
    if roles.get("impl_class"):
        vals = Counter()
        for r in data:
            for c in roles["impl_class"]:
                if c < len(r) and r[c] and len(r[c]) <= 14:   # 長文は区分値ではない
                    vals[r[c][:20]] += 1
        res["impl_class_values"] = dict(vals.most_common(8))
    return res


def analyze_workbook(data, ext, samples):
    sheets = read_xls(data) if ext == "xls" else read_xlsx(data)
    return [analyze_sheet(n, s, r, samples) for n, s, r in sheets]


# ---------- 版の決定 ----------
def vkey(v):
    try:
        return tuple(int(x) for x in v.split("."))
    except Exception:
        return (-1,)


def doc_numid(d):
    m = re.search(r"_(\d{6,9})\.", d.get("file") or "")
    return int(m.group(1)) if m else None


def assign_versions(docs, all_docs):
    """版が空の文書は、同 spec で ID が最も近い版付き文書の版に推定割当（version_inferred=True）。
    ID を持たない版付き文書のほうが新しい版が存在する場合は誤推定の恐れがあるため '未付番' にする。"""
    anchors = [(doc_numid(d), d["version"]) for d in all_docs
               if d.get("version") and d.get("file") and doc_numid(d)]
    no_id_vers = {d["version"] for d in all_docs
                  if d.get("version") and d.get("file") and not doc_numid(d)}
    for d in docs:
        d["_ver"], d["_inferred"] = d.get("version"), False
        if d["_ver"]:
            continue
        i = doc_numid(d)
        d["_ver"] = "未付番"
        if i and anchors:
            _, v = min(anchors, key=lambda a: abs(a[0] - i))
            if not any(vkey(x) > vkey(v) for x in no_id_vers):
                d["_ver"], d["_inferred"] = v, True


# ---------- メイン ----------
def main():
    cat = json.loads((ROOT / "spec_catalog.json").read_text())["specs"]
    inv = {}
    problems = []
    for sid, spec in cat.items():
        if sid in SKIP_SPECS:
            continue
        docs = [d for d in spec["documents"] if d.get("file") and d["category"] in TARGET_CATS]
        if not docs:
            continue
        assign_versions(docs, spec["documents"])
        # 最新版 = 版付きの最大（サンプルを取る対象）
        vers = sorted({d["_ver"] for d in docs if d["_ver"] != "未付番"}, key=vkey)
        latest = vers[-1] if vers else None
        ent = {"name": spec["name"], "latest_version": latest, "versions": {}}
        for d in docs:
            v = d["_ver"]
            sm = v == latest
            vent = ent["versions"].setdefault(v, {"workbooks": [], "pdf_only_docs": []})
            base = {"doc_text": d["text"][:80], "category": d["category"], "file": d["file"],
                    "version_inferred": d["_inferred"]}
            path = ROOT / d["file"]
            try:
                raw = path.read_bytes()
            except Exception as e:
                problems.append(f"{sid} {v} {d['file']}: 読み込み失敗 {e}")
                vent["workbooks"].append({**base, "error": str(e)})
                continue
            if d["ext"] == "pdf":
                vent["pdf_only_docs"].append(base)
                continue
            members = []   # (名前, ext, bytes)
            if d["ext"] == "zip":
                try:
                    z = zipfile.ZipFile(io.BytesIO(raw))
                except Exception as e:
                    problems.append(f"{sid} {v} {d['file']}: zip 不正 {e}")
                    vent["workbooks"].append({**base, "error": f"zip: {e}"})
                    continue
                others = []
                for zi in z.infolist():
                    nm = sdecode(zi.filename, zi.flag_bits).replace("\\", "/")
                    if zi.is_dir() or "__MACOSX" in nm or Path(nm).name.startswith("~$"):
                        continue
                    e = nm.rsplit(".", 1)[-1].lower() if "." in nm else ""
                    if e in ("xlsx", "xlsm", "xls"):
                        if zi.flag_bits & 1:
                            problems.append(f"{sid} {v} {nm}: パスワード付き zip メンバー")
                            vent["workbooks"].append({**base, "member": nm, "error": "encrypted"})
                            continue
                        members.append((nm, e, z.read(zi)))
                    else:
                        others.append(nm)
                if others:
                    vent["workbooks"].append({**base, "zip_non_excel_members": others[:20],
                                              "note": "Excel 以外のメンバー（未解析）"})
                if not members:
                    vent["pdf_only_docs"].append({**base, "note": "zip 内に Excel なし"})
            else:
                members.append((None, d["ext"], raw))
            for nm, e, data in members:
                w = {**base, "member": nm, "format": e}
                try:
                    w["sheets"] = analyze_workbook(data, e, sm)
                    w["sheet_names"] = [s["sheet"] for s in w["sheets"]]
                except Exception as ex:
                    w["error"] = f"{type(ex).__name__}: {ex}"
                    problems.append(f"{sid} {v} {nm or d['file']}: 解析失敗 {w['error'][:100]}")
                vent["workbooks"].append(w)
        inv[sid] = ent
        print(sid, latest, {v: len(x["workbooks"]) for v, x in ent["versions"].items()}, file=sys.stderr)
    out = {"problems": problems, "specs": inv}
    (ROOT / "results").mkdir(exist_ok=True)
    (ROOT / "results/func_req_inventory.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    write_md(out)


# ---------- Markdown ----------
def req_sheets(wb):
    return [s for s in wb.get("sheets", []) if s["kind"] == "requirement_list" and not s.get("redline_sheet")]


def vnorm(h):
    """比較用に版番号表記を除去する。"""
    h = re.sub(r"第?[0-9０-９]+(\.|．)[0-9０-９]+版?", "N版", h)
    return re.sub(r"\s+", "", h)


def colsig(wb_list):
    """版内の要件シート列ヘッダーの集合（比較用）。"""
    sig = set()
    for wb in wb_list:
        for s in req_sheets(wb):
            sig.add(tuple(vnorm(h) for h in s["columns"] if h))
    return sig


def write_md(out):
    L = ["# 機能要件 Excel 構造棚卸し", "",
         "自動生成: scripts/inventory_func_req.py。詳細は results/func_req_inventory.json。",
         "要件行数は 要件シート（見消し版シート除く）の ID 列（なければ要件列）が空でない行の合計。",
         "法令参照率 = 条文パターン `(法|令|規則)第N条` を任意セルに含む行の割合。",
         "「未付番」の版は catalog に版情報がなく、ファイル ID が直前の版付き文書の版に推定割当（version_inferred）。", "",
         "## 最新版の一覧", "",
         "| spec | 最新版 | 形式 | 使用シート | 要件行数(概数) | 専用の根拠法令列 | 法令参照率 | 実装区分の値 | 変更/差分列 |",
         "|---|---|---|---|---|---|---|---|---|"]
    pdf_only, changed = [], []
    for sid, e in out["specs"].items():
        lv = e["latest_version"]
        vs = e["versions"]
        v = vs.get(lv) if lv in vs else None
        # 最新版に Excel がなければ「版付き文書(PDF)」のみ。未付番(推定)分を含めて検討
        wbs = [w for w in (v["workbooks"] if v else []) if "sheets" in w]
        fmts = Counter()
        for w in wbs:
            fmts[w["format"] + ("(zip)" if w["member"] else "")] += 1
        if v and v["pdf_only_docs"]:
            fmts["pdf"] += len(v["pdf_only_docs"])
        rs = [s for w in wbs for s in req_sheets(w)]
        n = sum(s["data_rows"] for s in rs)
        lr = sum(s["law_ref_rows"] for s in rs)
        dedicated = sorted({h for s in rs for h in s["roles"].get("legal_basis", {}).get("columns", [])})
        impl = Counter()
        for s in rs:
            for k, c in s.get("impl_class_values", {}).items():
                impl[k] += c
        chg = sorted({h for s in rs for h in s["roles"].get("change", {}).get("columns", [])})
        names = Counter(s["sheet"] for s in rs)
        sheets = "、".join(f"{k}×{c}" if c > 1 else k for k, c in list(names.items())[:3])
        if len(names) > 3:
            sheets += f" 他{len(names) - 3}種"
        if not rs:
            sheets = "(Excel なし)" if not wbs else "(要件シート未検出)"
        fm = "+".join(f"{k}" for k in fmts) or "未確認"
        L.append(f"| {sid} {e['name'][:8]} | {lv} | {fm} | {sheets} | {n or '-'} | "
                 f"{'あり: ' + '、'.join(dedicated)[:40] if dedicated else 'なし'} | "
                 f"{round(100 * lr / n) if n else '-'}% | {'、'.join(list(impl)[:5]) or '-'} | "
                 f"{'、'.join(chg)[:40] if chg else 'なし'} |")
        # PDF のみの版
        for ver, vv in e["versions"].items():
            if ver == "未付番":
                continue
            has_x = any("sheets" in w for w in vv["workbooks"])
            if vv["pdf_only_docs"] and not has_x:
                pdf_only.append(f"{sid} {ver}")
    L += ["", "## 法令条文参照が現れる列（最新版・要件シート、上位）", ""]
    for sid, e in out["specs"].items():
        lv = e["latest_version"]
        agg = Counter()
        for w in e["versions"].get(lv, {"workbooks": []})["workbooks"]:
            for s in req_sheets(w):
                for k, c in s.get("law_ref_by_column", {}).items():
                    agg[k] += c
        if agg:
            L.append(f"- {sid}: " + "、".join(f"{k.split(' / ')[-1][:25]}({c})" for k, c in agg.most_common(3)))
    L += ["", "## 版間のヘッダー構成の安定性", "",
          "要件シートの列ヘッダー（空列除く）の組を版ごとに比較し、最新版と異なる版を列挙。", ""]
    for sid, e in out["specs"].items():
        sigs = {}
        for ver, vv in e["versions"].items():
            sg = colsig(vv["workbooks"])
            if sg:
                sigs[ver] = sg
        if len(sigs) < 2:
            L.append(f"- {sid}: 比較可能な版が1つ以下（Excel のある版: {', '.join(sigs) or 'なし'}）")
            continue
        ref_v = max(sigs, key=lambda x: (x == e["latest_version"], vkey(x)))
        ref = sigs[ref_v]
        diffs = []
        for ver in sorted(sigs, key=vkey):
            if ver == ref_v:
                continue
            miss = {h for t in ref for h in t} - {h for t in sigs[ver] for h in t}
            add = {h for t in sigs[ver] for h in t} - {h for t in ref for h in t}
            if miss or add:
                diffs.append(f"{ver}: 最新比で欠 {sorted(miss)[:4]} / 追加 {sorted(add)[:4]}")
        L.append(f"- {sid}: " + ("全版で列ヘッダー集合が一致（基準 " + ref_v + "）" if not diffs else "差異あり（基準 " + ref_v + "）"))
        for dline in diffs:
            L.append(f"    - {dline}")
    L += ["", "## 補足", "",
          "- kokuho: 機能・帳票要件一覧は業務別の別紙 zip（資格・賦課・給付・収納・滞納・共通）の中にある。別紙 zip は最新版（1.7）だけ取得しているため、版間比較はできない。catalog の func_req の Excel（別添1〜4）は指定都市向けの検討資料で、要件一覧ではない。",
          "- senkyo: 機能要件シートは要件文の列がなく 機能名称+実装区分(実装すべき機能/標準オプション機能)+要件の考え方 の様式。別紙4 エラー・アラート要件は別種別(error_alert_list)として集計から除外。",
          "- 「根拠」列（basis_other）は法令以外の根拠（例: senkyo のエラー・アラートを出す根拠）を含むため legal_basis とは分離。",
          "", "## 機能要件が PDF のみの版（Excel 未取得）", ""]
    L += [f"- {x}" for x in pdf_only] or ["- なし"]
    L += ["", "## 問題・未確認事項", ""]
    L += [f"- {p}" for p in out["problems"]] or ["- 読み込み失敗なし"]
    (ROOT / "results/func_req_inventory.md").write_text("\n".join(L) + "\n")


if __name__ == "__main__":
    main()
