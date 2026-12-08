"""ベクトル RAG 用インデックス構築（ruri-v3-130m, 日本語特化埋め込み）.

チャンク: 条文本文を段落（行）単位で ≤400 字に詰め、先頭に「法令名 条 見出し」を付与（文脈付きチャンク）。
出力: eval/vec/chunks.json, eval/vec/emb.npy
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import numpy as np

os.environ.setdefault("HF_HUB_OFFLINE", "1")
from sentence_transformers import SentenceTransformer  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "eval" / "vec"
MODEL = ROOT / "tools" / "models" / "ruri-v3-130m"
MAX = 400


def chunks_for(a: dict, law_title: str) -> list[str]:
    head = f"{law_title} {a['label']}".strip()
    out, buf = [], ""
    for line in a["text"].split("\n"):
        line = line.strip()
        if not line:
            continue
        while len(line) > MAX:  # 長大な一文は分割
            if buf:
                out.append(buf)
                buf = ""
            out.append(line[:MAX])
            line = line[MAX - 50 :]  # 50 字オーバーラップ
        if len(buf) + len(line) > MAX and buf:
            out.append(buf)
            buf = ""
        buf = (buf + "\n" + line) if buf else line
    if buf:
        out.append(buf)
    return [f"{head}\n{c}" for c in out] or [head]


def main() -> None:
    g = json.loads((ROOT / "graph_data.json").read_text())
    titles = {law["law_id"]: law["title"] for law in g["laws"]}
    chunks = []
    for a in g["articles"]:
        for c in chunks_for(a, titles[a["law_id"]]):
            chunks.append({"uid": a["uid"], "text": c})
    print("articles", len(g["articles"]), "chunks", len(chunks))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "chunks.json").write_text(json.dumps(chunks, ensure_ascii=False))
    m = SentenceTransformer(str(MODEL), device="cpu")
    m.max_seq_length = 512
    t0 = time.time()
    emb = m.encode(
        ["検索文書: " + c["text"] for c in chunks],
        batch_size=64,
        normalize_embeddings=True,
        show_progress_bar=False,
        convert_to_numpy=True,
    ).astype(np.float32)
    np.save(OUT / "emb.npy", emb)
    print(f"embedded {emb.shape} in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
