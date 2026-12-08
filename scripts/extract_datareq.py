"""データ要件・連携要件標準仕様書 / 共通機能機能要件 から graph_datareq.json を生成する。
使い方: .venv/bin/python -I scripts/extract_datareq.py
入力: spec_catalog.json (specs.data_req / specs.common_func)。zip はメモリ上でのみ読む。"""
import io, json, re, sys, time, unicodedata, zipfile
from pathlib import Path
import openpyxl

ROOT = Path(__file__).resolve().parent.parent
T0 = time.time()


def s(v):
    # セル値を文字列化（整数風の float は整数に）
    if v is None:
        return ''
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def member_name(i):
    # CP932 のファイル名を復元
    if i.flag_bits & 0x800:
        return i.filename
    try:
        return i.filename.encode('cp437').decode('cp932')
    except Exception:
        return i.filename


def rows_of(data, sheet_pred):
    wb = openpyxl.load_workbook(io.BytesIO(data) if isinstance(data, bytes) else data, read_only=True)
    for ws in wb.worksheets:
        if sheet_pred(ws.title):
            yield ws.title, [list(r) for r in ws.iter_rows(values_only=True)]


def find_col(header, name, start=0):
    # ヘッダ文字列（改行除去）から列位置を探す
    for j in range(start, len(header)):
        if header[j].replace('\n', '').replace(' ', '') == name:
            return j
    return None


def pad5(x):
    return x.zfill(5) if x.isdigit() else x


catalog = json.load(open(ROOT / 'spec_catalog.json', encoding='utf-8'))
specs = catalog['specs']
businesses = {}
links, link_items, data_items = {}, set(), {}

# --- 最新版の各論 zip を列挙 ---
targets = []
for d in specs['data_req']['documents']:
    if d.get('category') != 'main' or not (d.get('file') or '').endswith('.zip'):
        continue
    m = re.match(r'(\d{3})\s*(.+)', d.get('row') or '')
    if not m:  # 総論
        continue
    targets.append((m.group(1), m.group(2).strip(), d.get('version'), ROOT / d['file']))
    businesses[m.group(1)] = dict(biz_id=m.group(1), name=m.group(2).strip(), data_req_version=d.get('version'))
skipped = {}


def parse_links(biz, data):
    for title, rows in rows_of(data, lambda t: 'Input' in t or 'Output' in t):
        kind = 'I' if 'Input' in title else 'O'
        hr = next((k for k, r in enumerate(rows) if len(r) > 1 and s(r[1]) == '連携ID'), None)
        if hr is None:
            continue
        h = [s(v) for v in rows[hr]]
        h2 = [s(v) for v in rows[hr + 1]] if hr + 1 < len(rows) else []
        ids, names = rows[hr - 5], rows[hr - 4]
        c = {k: find_col(h, k) for k in ['連携ID', '枝番', '標準仕様書関連箇所', '連携機能名Lv1', '連携機能名Lv2', '機能説明', '実装類型']}
        cf = {k: find_col(h2, k) for k in ['データ項目ID', 'データ項目名', '連携頻度', 'API連携']}
        cf['file'] = next((j for j, v in enumerate(h2) if v.startswith('ファイル')), None)
        mstart = find_col(h2, '連携先・連携方向') or 8
        cols = {}
        for j in range(mstart, len(ids)):
            i_ = s(ids[j])
            if re.fullmatch(r'\d{1,3}|-', i_):
                nm = unicodedata.normalize('NFKC', re.sub(r'\s+', '', s(names[j]))) if j < len(names) else ''  # 改行・全角を正規化
                cols[j] = i_.zfill(3) if i_ != '-' else 'EXT:' + nm
                if i_ == '-':
                    businesses.setdefault(cols[j], dict(biz_id=cols[j], name=nm, external=True))
        cur, lv1, lv2 = None, '', ''
        for r in rows[hr + 2:]:
            g = lambda j: s(r[j]) if j is not None and j < len(r) else ''
            if g(c['連携ID']):
                cur = dict(link_id=g(c['連携ID']), branch=g(c['枝番']))
                lv1 = g(c['連携機能名Lv1']) or lv1  # 枝番行は Lv1 が空
                lv2 = g(c['連携機能名Lv2'])
                base = dict(owner_biz=biz, func_lv1=lv1, func_lv2=lv2, description=g(c['機能説明'])[:300],
                            impl_type=g(c['実装類型']), spec_ref=g(c['標準仕様書関連箇所']),
                            api=g(cf['API連携']) == '○' if kind == 'O' else False,
                            file=g(cf['file']) == '○' if kind == 'O' else False,
                            frequency=g(cf['連携頻度']) if kind == 'O' else '')
                for j, cb in cols.items():
                    if j < len(r) and s(r[j]) == kind:
                        row = dict(cur, **base, counterpart_biz=cb, direction=kind)
                        links[tuple(row[k] for k in ('link_id', 'branch', 'owner_biz', 'counterpart_biz', 'direction', 'description'))] = row
            elif kind == 'O' and cur and cf['データ項目ID'] is not None:
                k0 = cf['データ項目ID']
                ib, no, nm = g(k0), g(k0 + 1), g(cf['データ項目名'])
                if ib.isdigit() and no.isdigit():
                    for j, cb in cols.items():
                        if j < len(r) and s(r[j]) == 'O':
                            link_items.add((cur['link_id'], cur['branch'], cb, ib.zfill(3), pad5(no), nm))


def parse_items(data, first_only=True, biz_hint=None):
    for title, rows in rows_of(data, lambda t: True):
        hr = next((k for k, r in enumerate(rows) if len(r) > 1 and s(r[1]) == 'データ項目ID'), None)
        if hr is None:
            continue
        h = [s(v) for v in rows[hr]]
        ci = {k: find_col(h, k) for k in ['データ項目', 'グループ', 'データ型', '桁数', 'コード', '項目定義']}
        for r in rows[hr + 2:]:
            g = lambda j: s(r[j]) if j is not None and j < len(r) else ''
            b, no = g(1), g(2)
            if not (b.isdigit() and no.isdigit()):
                continue
            data_items[(b.zfill(3), pad5(no))] = dict(
                biz_id=b.zfill(3), item_no=pad5(no), name=g(ci['データ項目']), group=g(ci['グループ']),
                type=unicodedata.normalize('NFKC', g(ci['データ型'])), length=g(ci['桁数']),
                code_id=g(ci['コード']), definition=g(ci['項目定義'])[:200])
        if first_only:
            break


for biz, name, ver, path in targets:
    z = zipfile.ZipFile(path)
    got = False
    for i in z.infolist():
        n = member_name(i)
        if not n.endswith('.xlsx') or '参考' in n:
            continue
        if '機能別連携仕様' in n:
            parse_links(biz, z.read(i)); got = True
        elif '基本データリスト' in n:
            parse_items(z.read(i)); got = True
    if not got:
        skipped[biz] = 'データリスト/連携仕様 xlsx なし'
# 005 など連携仕様のない業務の記録
for biz in businesses:
    if not any(k[2] == biz for k in links) and not businesses[biz].get('external'):
        skipped.setdefault(biz, '連携仕様なし（連携リンク0件）')

# --- 共通機能: 項目定義書 と 機能要件 ---
common_funcs = []
for d in specs['common_func']['documents']:
    f = d.get('file')
    if not f or not f.endswith('.xlsx') or d.get('category') not in ('main', 'func_req'):
        continue
    row = d.get('row') or ''
    if '項目定義書' in row:
        parse_items(ROOT / f)
    elif d.get('category') == 'func_req' and row == '機能要件':
        for _, rows in rows_of(ROOT / f, lambda t: t == '共通機能'):
            hr = next(k for k, r in enumerate(rows) if s(r[0]) == '大項目')
            h = [s(v) for v in rows[hr]]
            ci = {k: find_col(h, k) for k in ['大項目', '中項目', '小項目', '機能名称', '機能ID', '機能要件', '実装区分']}
            rel_cols = [j for j, v in enumerate(h) if j >= 11 and re.match(r'\d{3}_', v)]
            for r in rows[hr + 1:]:
                g = lambda j: s(r[j]) if j is not None and j < len(r) else ''
                fid = g(ci['機能ID'])
                if not re.fullmatch(r'\d{7}', fid):
                    continue
                rel = []
                for j in rel_cols:
                    for x in re.findall(r'\d{7}', g(j)):
                        if {'biz_id': x[:3], 'func_id': x} not in rel:
                            rel.append({'biz_id': x[:3], 'func_id': x})
                cb = fid[:3]
                businesses.setdefault(cb, dict(biz_id=cb, name=re.sub(r'^\d{3}\s*', '', g(ci['大項目'])), data_req_version=None, common_func=True))
                common_funcs.append(dict(func_id=fid, common_biz=cb, lv1=g(ci['大項目']), lv2=g(ci['中項目']), lv3=g(ci['小項目']),
                                         name=g(ci['機能名称']), text=g(ci['機能要件'])[:300], impl=g(ci['実装区分']), related=rel))

out = dict(
    businesses=sorted(businesses.values(), key=lambda b: b['biz_id']),
    links=list(links.values()),
    link_items=[dict(link_id=a, branch=b, counterpart_biz=c, item_biz=d, item_no=e, item_name=f)
                for a, b, c, d, e, f in sorted(link_items)],
    data_items=list(data_items.values()),
    common_funcs=common_funcs,
)
with open(ROOT / 'graph_datareq.json', 'w', encoding='utf-8') as fp:
    json.dump(out, fp, ensure_ascii=False)
for k, v in out.items():
    print(k, len(v))
print('skipped', skipped)
print('elapsed %.1fs' % (time.time() - T0))
