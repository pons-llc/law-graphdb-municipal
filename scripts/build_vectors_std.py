"""標準化調査用のベクトル索引（ruri-v3-130m）.

- 条文: 80 法令（graph_data_std.json）。分割は build_vectors.py と同じ（≤400 字、先頭に法令名と条）
- 要件: graph_std_layer.json の requirements（機能名称＋要件文。明示的な条文番号は除いて埋め込む）
- FAQ:  graph_std_layer.json の faqs（質問＋回答の先頭）

usage: python scripts/build_vectors_std.py [--reuse-articles]
出力: eval_std/vec/{art_chunks.json, art_emb.npy, req_ids.json, req_emb.npy, faq_ids.json, faq_emb.npy}
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

import numpy as np

os.environ.setdefault("HF_HUB_OFFLINE", "1")
from sentence_transformers import SentenceTransformer  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from build_vectors import chunks_for  # noqa: E402

OUT = ROOT / "eval_std" / "vec"
MODEL = ROOT / "tools" / "models" / "ruri-v3-130m"
# 「法第二十二条」「令第30条の2」などの条文番号。推定の評価で答えを漏らさないよう、要件側からは除く
CITE_STRIP = re.compile(r"[一-龥ァ-ヶー]{0,20}(?:法|令|規則)第[0-9０-９〇一二三四五六七八九十百千]+条(?:の[0-9０-９〇一二三四五六七八九十百千]+)*"
                        r"(?:第[0-9０-９〇一二三四五六七八九十]+項)?(?:第[0-9０-９〇一二三四五六七八九十]+号)?")


def req_text(r: dict) -> str:
    t = f"{r.get('func_name', '')}\n{r.get('text', '')}"
    return CITE_STRIP.sub("", t)[:600]


def encode(m, texts: list[str], prefix: str) -> np.ndarray:
    return m.encode([prefix + t for t in texts], batch_size=64, normalize_embeddings=True,
                    show_progress_bar=False, convert_to_numpy=True).astype(np.float32)


def main() -> None:
    law = json.loads((ROOT / "graph_data_std.json").read_text())
    std = json.loads((ROOT / "graph_std_layer.json").read_text())
    titles = {x["law_id"]: x["title"] for x in law["laws"]}
    chunks = [{"uid": a["uid"], "text": c} for a in law["articles"] for c in chunks_for(a, titles[a["law_id"]])]
    OUT.mkdir(parents=True, exist_ok=True)
    m = SentenceTransformer(str(MODEL), device="cpu")
    m.max_seq_length = 512
    t0 = time.time()
    if "--reuse-articles" in sys.argv and (OUT / "art_emb.npy").exists():
        print("reuse article embeddings", flush=True)  # 条文は変わっていないとき（要件だけ作り直す）
    else:
        (OUT / "art_chunks.json").write_text(json.dumps(chunks, ensure_ascii=False))
        np.save(OUT / "art_emb.npy", encode(m, [c["text"] for c in chunks], "検索文書: "))
    print(f"articles {len(law['articles'])} chunks {len(chunks)} {time.time() - t0:.0f}s", flush=True)
    reqs = std["requirements"]
    (OUT / "req_ids.json").write_text(json.dumps([r["uid"] for r in reqs]))
    # 要件は「根拠条文を探すクエリ」としても「FAQ から探される文書」としても使う
    np.save(OUT / "req_emb.npy", encode(m, [req_text(r) for r in reqs], "検索クエリ: "))
    print(f"requirements {len(reqs)} {time.time() - t0:.0f}s", flush=True)
    faqs = std["faqs"]
    (OUT / "faq_ids.json").write_text(json.dumps([f"{f['fid']}@{f['faq_version']}" for f in faqs]))
    np.save(OUT / "faq_emb.npy", encode(m, [f"{f['question']}\n{f['answer'][:300]}" for f in faqs], "検索クエリ: "))
    print(f"faqs {len(faqs)} {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
