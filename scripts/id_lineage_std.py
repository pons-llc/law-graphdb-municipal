"""機能IDの入れ替わりの原因調べ（ID の系譜）.

デジタル庁「各種IDの管理方針」では、機能要件を分割・一部修正したときは元の機能IDを欠番にして新しい ID を
付番する（一度付与した ID は変えない）。版をまたいで ID が大きく入れ替わる仕様書について、
入れ替わった ID の後継をどこまで資料からたどれるかを調べる。

資料から取るもの（元の Excel を直接読む）:
  - 改定履歴シート: 機能IDごとの「変更状況」（削除／新規付番・新規採番／変更なし）
  - 機能要件シートの旧ID列: 「旧機能ID」「機能ID（旧）」「4.0版機能ID」のような、前の ID を書いた列
  - 機能要件シートのほかのセルに書かれた、同じ業務の別の機能ID（「0210001 を分割」など）
資料から取れないときだけ、要件文の類似度（ruri-v3-130m、eval_std/vec）で後継の候補を付け、「推定」と明記する。

usage: python scripts/id_lineage_std.py
出力: results/std_id_lineage.json, results/std_id_lineage.md
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import extract_std as ex  # noqa: E402

inv = ex.inv
SPECS = ["nenkin", "kenshin", "kouki", "seiho", "jidouteate", "zeimu"]
NAMES = {"nenkin": "国民年金", "kenshin": "特定健診等", "kouki": "後期高齢支援", "seiho": "生活保護", "jidouteate": "児童手当", "zeimu": "税務"}
OLD_COL = re.compile(r"旧.*ID|ID.*旧|^(\d+\.\d+)版機能ID$")
SIM_TH = 0.90
# 方針どおりの「修正・分割」ではない、ID の付け方そのものが変わった版
SPECIAL = {("nenkin", "1.0", "1.1"): "1.0版は「No.」の通し番号だけで、機能IDは1.1版で初めて付いた（本文はほぼ同じ）",
           ("kenshin", "0.9", "1.0"): "0.9版は業務ID 099 で付番、1.0版で 040 に付け替え（本文は同じ）"}
LINEAGE = re.compile(r"から(の)?(変更|分割|移動|移行|統合|付番|採番)|に分割|を分割|分割し|統合し|を統合|旧機能ID|欠番")


def vkey(v: str) -> list[int]:
    return [int(x) for x in re.findall(r"\d+", v)]


def norm_id(v) -> str:
    s = ex.nfkc(str(v or "")).strip()
    s = re.sub(r"\.0$", "", s)
    return s.zfill(7) if re.fullmatch(r"\d{6}", s) else s


def scan(sid: str, invj: dict) -> dict:
    hist: dict[str, dict] = {}                 # id -> {status, version}
    oldcol: list[dict] = []                    # {ver, id, col, old}
    mention: list[dict] = []                   # {ver, id, other, col, text}
    for ver, vent in sorted(invj[sid]["versions"].items(), key=lambda x: vkey(x[0])):
        if ver == "未付番":
            continue
        for wb in vent["workbooks"]:
            if wb.get("error") or not wb.get("sheets") or re.search(r"見え消し|見消", (wb.get("member") or "") + wb.get("doc_text", "")):
                continue
            if ex.stale_workbook(wb, ver, invj[sid]["versions"]):
                continue
            try:
                data = ex.load_member(wb)
                sheets = inv.read_xls(data) if wb.get("format") == "xls" else inv.read_xlsx(data)
            except Exception:  # noqa: BLE001
                continue
            for name, _st, rows in sheets:
                if re.search(r"見消|見え消", name):
                    continue
                hd = inv.detect_header(rows)
                if not hd:
                    continue
                hdr, cols = hd
                cols = [ex.nfkc(c) for c in cols]
                body = rows[hdr[-1] + 1:]
                cell = lambda r, i: ex.nfkc(str(r[i])).strip() if i is not None and i < len(r) and r[i] is not None else ""  # noqa: E731
                if "改定履歴" in name:
                    ci = next((i for i, c in enumerate(cols) if re.search(r"^機能ID$|機能ID$", c) and "変更" not in c), None)
                    si = next((i for i, c in enumerate(cols) if "変更状況" in c), None)
                    vi = next((i for i, c in enumerate(cols) if c.startswith("版")), None)
                    cur_v = ""
                    for r in body:
                        cur_v = cell(r, vi) or cur_v
                        fid, st = norm_id(cell(r, ci)), cell(r, si)
                        if re.fullmatch(r"\d{7}", fid) and st:
                            hist[fid] = {"status": st, "version": re.sub(r"[^0-9.]", "", cur_v) or ver}
                    continue
                roles = inv.assign_roles(cols)
                if not roles.get("req_id"):
                    continue
                id_cols = ex.order_cols(cols, roles.get("req_id", []), ver)
                cur_col = id_cols[0]
                olds = [i for i, c in enumerate(cols) if i != cur_col and OLD_COL.search(c)
                        and not re.fullmatch(rf"{re.escape(ver)}版機能ID", c)]
                for r in body:
                    fid = norm_id(cell(r, cur_col))
                    if not re.fullmatch(r"\d{7}", fid):
                        continue
                    for i in olds:
                        o = cell(r, i)
                        if o and norm_id(o) != fid:
                            oldcol.append({"ver": ver, "id": fid, "col": cols[i], "old": norm_id(o)})
                    for i, c in enumerate(cols):
                        if i == cur_col or i in olds:
                            continue
                        t = cell(r, i)
                        # 系譜の記載とみなすのは、改定理由・備考の列で「から変更」「に分割」などの言い回しを伴うものだけ
                        # （「機能ID:0100628と異なり」のような単なる参照は数えない）
                        if not re.search(r"改定|改版|備考", c) or not LINEAGE.search(t):
                            continue
                        for m in set(re.findall(r"(?<!\d)(\d{7})(?!\d)", t)):
                            if m != fid and m[:3] == fid[:3]:
                                mention.append({"ver": ver, "id": fid, "other": m, "col": c[:30], "text": t[:120]})
    return {"hist": hist, "oldcol": oldcol, "mention": mention}


REDLINE_DIR = ROOT / "raw_specs"
RED_PAIR = re.compile(r"機能ID[:：]?\s*(\d{6,7})\s*(から|に)(の)?(変更|分割|統合|移動)")


def zname(i) -> str:
    n = i.filename
    if not (i.flag_bits & 0x800):
        try:
            n = n.encode("cp437").decode("cp932")
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
    return n


def scan_redline(sid: str) -> list[dict]:
    """見え消し版（本体とは別に公開）に書かれた元ID→新IDの対応.

    - 税務: 機能要件シートに「5.1版機能ID」「6.0版機能ID」のように前版と当版の ID 列が並ぶ（3.0版以降）
    - 国民年金: 「改定履歴詳細」シートに「機能ID:0260108から変更」「機能ID:0260496に変更」と書く
    raw_specs/<sid>_redline/ に置いたファイルだけを読む（収集は手作業、元データなので git には入れない）.
    """
    import io
    import zipfile
    d = REDLINE_DIR / f"{sid}_redline"
    if not d.exists():
        return []
    books = []  # (ver, bytes)
    for f in sorted(d.iterdir()):
        ver = re.sub(r"^v|\.(zip|xlsx)$", "", f.name)
        if f.suffix == ".zip":
            z = zipfile.ZipFile(f)
            for i in z.infolist():
                if re.search(r"機能要件.*\.xlsx$", zname(i)) and "帳票" not in zname(i):
                    books.append((ver, z.read(i)))
        elif f.suffix == ".xlsx":
            books.append((ver, f.read_bytes()))
    pairs = []
    for ver, data in books:
        try:
            sheets = inv.read_xlsx(data)
        except Exception:  # noqa: BLE001
            continue
        for name, _st, rows in sheets:
            hd = inv.detect_header(rows)
            if not hd:
                continue
            hdr, cols = hd
            cols = [ex.nfkc(c) for c in cols]
            body = rows[hdr[-1] + 1:]
            cell = lambda r, i: ex.nfkc(str(r[i])).strip() if i < len(r) and r[i] is not None else ""  # noqa: E731
            vcols = sorted(((vkey(m.group(1)), i) for i, c in enumerate(cols) if (m := re.fullmatch(r"(\d+\.\d+)版?機能ID", c))))
            if len(vcols) >= 2:
                oi, ni = vcols[-2][1], vcols[-1][1]
                for r in body:
                    o, n = norm_id(cell(r, oi)), norm_id(cell(r, ni))
                    if re.fullmatch(r"\d{7}", o) and re.fullmatch(r"\d{7}", n) and o != n:
                        pairs.append({"ver": ver, "old": o, "new": n, "how": f"見え消し版の「{cols[oi]}」「{cols[ni]}」列"})
                continue
            if "改定履歴詳細" in name:
                ci = next((i for i, c in enumerate(cols) if c == "機能ID"), None)
                ti = next((i for i, c in enumerate(cols) if c == "改定履歴"), None)
                if ci is None or ti is None:
                    continue
                for r in body:
                    me = norm_id(cell(r, ci))
                    for m in RED_PAIR.finditer(cell(r, ti)):
                        other = norm_id(m.group(1))
                        if other == me or not re.fullmatch(r"\d{7}", me):
                            continue
                        o, n = (other, me) if m.group(2) == "から" else (me, other)
                        pairs.append({"ver": ver, "old": o, "new": n, "how": "見え消し版の「改定履歴詳細」シート"})
    return pairs


def main() -> None:
    invj = json.loads((ROOT / "results" / "func_req_inventory.json").read_text())["specs"]
    std = json.loads((ROOT / "graph_std_layer.json").read_text())
    REQ = {r["uid"]: r for r in std["requirements"]}
    ids = json.loads((ROOT / "eval_std" / "vec" / "req_ids.json").read_text())
    emb = np.load(ROOT / "eval_std" / "vec" / "req_emb.npy")
    row = {u: i for i, u in enumerate(ids)}
    versions = defaultdict(lambda: defaultdict(set))
    change = {}
    for v in std["req_versions"]:
        rid = v["uid"].split(":", 1)[1]
        versions[v["spec_id"]][v["version"]].add(rid)
        change[(v["spec_id"], v["version"], rid)] = v["change"] or ""
    out = {"rule": "各種IDの管理方針（デジタル庁）表3: 削除・分割・修正（一部追加/一部削除）は元の機能IDを欠番にして新規付番。訂正・補記・実装類型の修正は同じIDのまま",
           "specs": {}}
    for sid in SPECS:
        sc = scan(sid, invj)
        vs = sorted(versions[sid], key=vkey)
        link = defaultdict(set)  # old id -> new ids（資料に書かれた紐付け）
        src = {}  # (old, new) -> どこに書かれていたか
        for x in sc["oldcol"]:
            link[x["old"]].add(x["id"])
            src.setdefault((x["old"], x["id"]), "旧ID列（「機能ID (旧)」「旧機能ID」）")
        for x in sc["mention"]:
            link[x["other"]].add(x["id"])
            src.setdefault((x["other"], x["id"]), "備考・改定理由の文章（「…から変更」「…に分割」）")
        for r in std["requirements"]:  # ID 欄に「元ID 新ID」と書かれた分割行（extract_std.py が split_from に残す）
            if r["spec_id"] == sid and r.get("split_from"):
                link[r["split_from"]].add(r["req_id"])
                src.setdefault((r["split_from"], r["req_id"]), "ID 欄に元ID と新ID を並べて記載")
        red = scan_redline(sid)
        rlink = defaultdict(set)
        for x in red:
            rlink[x["old"]].add(x["new"])
            src.setdefault((x["old"], x["new"]), x["how"].replace("「改定履歴詳細」シート", "改定履歴詳細シート").split("の「")[0] if "列" not in x["how"] else "見え消し版の前版・当版の ID 列")
        used = Counter()
        acc = Counter()  # 見え消し版の対応を正解として、類似度による推定の当たり外れ
        trans = []
        for a, b in zip(vs, vs[1:]):
            A, B = versions[sid][a], versions[sid][b]
            seven = lambda xs: sorted(x for x in xs if re.fullmatch(r"\d{7}", x))  # noqa: E731
            gone, new = seven(A - B), seven(B - A)
            cls = Counter()
            ex_rows = []
            for g in gone:
                h = sc["hist"].get(g, {}).get("status", "")
                succ = sorted(link.get(g, set()) & B)
                rsucc = sorted(rlink.get(g, set()) & B)
                sim = None
                if new and f"{sid}:{g}" in row:
                    gi = emb[row[f"{sid}:{g}"]]
                    # 後継の候補は 7 桁の機能ID だけ（ID 欄が空の行に付けた仮のキーは除く）
                    cand = [(float(emb[row[f'{sid}:{n}']] @ gi), n) for n in new if f"{sid}:{n}" in row and re.fullmatch(r"\d{7}", n)]
                    if cand:
                        sim = max(cand)
                same_fn = bool(sim) and (REQ.get(f"{sid}:{g}", {}).get("func_name") or "x") == (REQ.get(f"{sid}:{sim[1]}", {}).get("func_name") or "y")
                inferred = bool(sim) and ((sim[0] >= SIM_TH and same_fn) or sim[0] >= 0.97)
                if rsucc and inferred and not succ:
                    acc["当たり" if sim[1] in rsucc else "外れ"] += 1
                if succ:
                    k = "資料で後継をたどれる"
                elif rsucc:
                    k = "見え消し版でだけたどれる"
                    succ = rsucc
                elif inferred:
                    k = "後継は推定のみ（同じ機能名称・ほぼ同じ本文）"
                elif re.search(r"削除|欠番", h):
                    k = "改定履歴で削除（後継なし）"
                else:
                    k = "後継が見つからない"
                cls[k] += 1
                if k in ("資料で後継をたどれる", "見え消し版でだけたどれる"):
                    used[src.get((g, succ[0]), "?")] += 1
                if len(ex_rows) < 3 and k != "改定履歴で削除（後継なし）" and not (ex_rows and ex_rows[-1]["class"] == k):
                    ex_rows.append({"gone": g, "status": h, "class": k, "succ": succ or ([sim[1]] if sim else []),
                                    "sim": round(sim[0], 3) if sim else None, "same_func": same_fn,
                                    "gone_text": (REQ.get(f"{sid}:{g}", {}).get("text") or "")[:80],
                                    "succ_text": (REQ.get(f"{sid}:{(succ or [sim[1] if sim else ''])[0]}", {}).get("text") or "")[:80]})
            nc = Counter(change.get((sid, b, n), "") or "（記載なし）" for n in new)
            trans.append({"from": a, "to": b, "n_from": len(A), "n_to": len(B), "kept": len(A & B), "gone": len(gone), "new": len(new),
                          "gone_class": dict(cls), "special": SPECIAL.get((sid, a, b), ""), "new_change": dict(nc.most_common()), "examples": ex_rows})
        allids = set().union(*versions[sid].values())
        # 付番体系が変わる前の版（年金 1.0 の No.、特定健診 0.9 の 099）だけにある ID を除いた比
        pre = {a for (x, a, _b) in SPECIAL if x == sid}
        adj = {i for v, xs in versions[sid].items() if v not in pre for i in xs if re.fullmatch(r"\d{7}", i)}
        out["specs"][sid] = {"name": NAMES[sid], "versions": vs, "ratio": round(len(allids) / len(versions[sid][vs[-1]]), 2), "ratio_adj": round(len(adj) / len(versions[sid][vs[-1]]), 2),
                             "n_latest": len(versions[sid][vs[-1]]),
                             "hist_ids": len(sc["hist"]), "hist_status": dict(Counter(re.sub(r"[（(].*", "", h["status"]).strip() for h in sc["hist"].values()).most_common(6)),
                             "oldcol": dict(Counter(f'{x["ver"]}: {x["col"]}' for x in sc["oldcol"]).most_common(6)),
                             "oldcol_samples": sc["oldcol"][:3], "mentions": len(sc["mention"]), "mention_samples": sc["mention"][:3],
                             "transitions": trans, "redline_pairs": len(red), "redline_how": dict(Counter(x["how"] for x in red)),
                             "inference_check": dict(acc), "sources_used": dict(used.most_common())}
    (ROOT / "results" / "std_id_lineage.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    for sid, s in out["specs"].items():
        print(f"\n{sid} {s['name']} ratio={s['ratio']} hist={s['hist_ids']} {s['hist_status']}")
        print("  oldcol:", s["oldcol"], "mentions:", s["mentions"], "redline:", s["redline_pairs"], s["inference_check"])
        for t in s["transitions"]:
            if t["gone"] or t["new"]:
                print(f"  {t['from']}->{t['to']}: gone {t['gone']} {t['gone_class']} | new {t['new']} {t['new_change']}")


if __name__ == "__main__":
    main()
