"""AWS（東京）で運用した場合のトークン量・月額コスト試算.

実測:
  - RAG/3層構成のコンテキスト量: 36問の実際の検索結果から文字数を計測
  - MDエージェント: サブエージェント実行ログの usage（17 API呼び出し）
前提（明示）:
  - 日本語 1文字 ≈ 1トークン（Claude の現行トークナイザでの概算。±30% 程度の幅を見込む）
  - LLM 単価: Amazon Bedrock 東京リージョン内推論 = 一次API単価 × 1.1（グローバル推論なら ×1.0）
  - キャッシュ書込 1.25×入力単価（5分TTL）、キャッシュ読取は Opus/Sonnet 5.5 で 0.05×、Haiku は 0.1×
  - インフラ: Fargate ARM 東京 vCPU $0.04045/h, GB $0.00442/h、EC2 t4g.medium $0.043/h、730h/月
usage: python scripts/cost_model.py  -> results/cost.json
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np

os.environ.setdefault("HF_HUB_OFFLINE", "1")
from sentence_transformers import SentenceTransformer  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
QA = json.loads((ROOT / "eval" / "qa.json").read_text())
G = json.loads((ROOT / "graph_data.json").read_text())
chunks = json.loads((ROOT / "eval" / "vec" / "chunks.json").read_text())
emb = np.load(ROOT / "eval" / "vec" / "emb.npy")
model = SentenceTransformer(str(ROOT / "tools" / "models" / "ruri-v3-130m"), device="cpu")

TOK_PER_CHAR = 1.0
SYSTEM_TOK = 800  # 回答生成用システムプロンプト
OUT_TOK = 600  # 回答の長さ（根拠条文付きの数段落）

# ---- 単価（一次API, $/MTok）: input, output, cache_read
PRICE = {"Haiku 5.5": (0.10, 0.50, 0.01), "Sonnet 5.5": (2.00, 10.00, 0.10), "Opus 5.5": (4.00, 20.00, 0.20)}
REGION = 1.1  # Bedrock 東京リージョン内推論

arts = {a["uid"]: a for a in G["articles"]}
nbrs: dict[str, set] = {}
for e in G["intra"] + [{"src": c["src"], "dst": c["dst"]} for c in G["cross"]]:
    nbrs.setdefault(e["src"], set()).add(e["dst"])
    nbrs.setdefault(e["dst"], set()).add(e["src"])
periods: dict[str, set] = {}
for p in G["periods"]:
    periods.setdefault(p["src"], set()).add(p["text"])
actors: dict[str, set] = {}
for d in G["duties"]:
    actors.setdefault(d["src"], set()).add(f"{d['actor']}:{d['modality']}")


def search(qtext: str):
    qv = model.encode(["検索クエリ: " + qtext], normalize_embeddings=True)[0]
    order = np.argsort(-(emb @ qv))
    return order


rag5, rag10, three = [], [], []
for item in QA["lookup"]:
    order = search(item["q"])
    rag5.append(sum(len(chunks[i]["text"]) for i in order[:5]))
    rag10.append(sum(len(chunks[i]["text"]) for i in order[:10]))
    # 3層: 上位3条文の全文（各 2,000字で打切り）+ 近傍の見出し（各条最大10件）+ 期間・主体
    top3, seen = [], set()
    for i in order:
        u = chunks[i]["uid"]
        if u not in seen:
            seen.add(u)
            top3.append(u)
        if len(top3) == 3:
            break
    ctx = 0
    for u in top3:
        a = arts[u]
        ctx += min(len(a["text"]), 2000) + len(a["label"]) + 20
        for n in list(nbrs.get(u, []))[:10]:
            b = arts.get(n)
            if b:
                ctx += len(b["law_id"]) + len(b["label"]) + 10
        ctx += sum(len(x) + 2 for x in periods.get(u, [])) + sum(len(x) + 2 for x in actors.get(u, []))
    three.append(ctx)

ctx = {
    "RAG（上位5チャンク）": float(np.mean(rag5)),
    "RAG（上位10チャンク）": float(np.mean(rag10)),
    "3層（上位3条＋グラフ近傍）": float(np.mean(three)),
}
# グラフ定型: LLMなし。結果をLLMで要約させる場合は T2 の結果（54条の見出し）程度
t2_rows = [a for a in G["articles"] if a["law_id"] == "409AC0000000123"]
kaigo_jorei = {d["src"] for d in G["delegations"] if d["type"] == "条例" and d["src"].startswith("409AC0000000123")}
ctx["グラフ定型＋LLM要約"] = float(sum(len(arts[u]["label"]) + 30 for u in kaigo_jorei))


def llm_cost(in_tok, out_tok, m, cache_read=0.0, cache_write=0.0):
    pi, po, pr = PRICE[m]
    pr_eff = pr if m != "Haiku 5.5" else pi * 0.1
    usd = in_tok * pi + out_tok * po + cache_read * pr_eff + cache_write * pi * 1.25
    return usd / 1e6 * REGION


per_query = {}
for name, chars in ctx.items():
    in_tok = SYSTEM_TOK + chars * TOK_PER_CHAR + 40
    per_query[name] = {"input_tokens": round(in_tok), "output_tokens": OUT_TOK,
                       **{m: llm_cost(in_tok, OUT_TOK, m) for m in PRICE}}
per_query["グラフ定型（LLMなし）"] = {"input_tokens": 0, "output_tokens": 0, **{m: 0.0 for m in PRICE}}

# ---- エージェント: 実測ログ
AG = {"api_calls": 17, "cache_write": 82316, "cache_read": 827142, "input": 34, "output": 15030, "questions": 42,
      "base_context": 28394}
growth = (AG["cache_write"] - AG["base_context"]) / (AG["api_calls"] - 1)  # 1呼び出しあたり追加文脈
out_per_call = AG["output"] / AG["api_calls"]
agent_measured = {m: llm_cost(AG["input"], AG["output"], m, AG["cache_read"], AG["cache_write"]) / AG["questions"]
                  for m in PRICE}


def agent_session(base, calls):
    """1問=1セッション. 各呼び出しで文脈が growth ずつ伸び、既出部分はキャッシュ読取."""
    write = base + growth * (calls - 1)
    read = sum(base + growth * i for i in range(calls - 1))
    out = out_per_call * calls
    return write, read, out


agent_models = {}
for label, base, calls in [("エージェント・条文検索（軽量プロンプト5k, 3往復）", 5000, 3),
                           ("エージェント・列挙/影響分析（軽量プロンプト5k, 8往復）", 5000, 8),
                           ("エージェント・条文検索（Claude Code相当28k, 3往復）", AG["base_context"], 3)]:
    w, r, o = agent_session(base, calls)
    agent_models[label] = {"input_tokens": round(w + r), "output_tokens": round(o),
                           **{m: llm_cost(0, o, m, r, w) for m in PRICE}}
per_query.update(agent_models)
per_query["エージェント（実測・42問一括）"] = {"input_tokens": round((AG["cache_read"] + AG["cache_write"]) / 42),
                                       "output_tokens": round(AG["output"] / 42), **agent_measured}

# ---- インフラ（月額, 東京）
H = 730
VCPU, GB = 0.04045, 0.00442
def fargate(v, g):
    return (v * VCPU + g * GB) * H


infra = {
    "Neo4j（EC2 t4g.medium 2vCPU/4GB + EBS 20GB）": 0.043 * H + 20 * 0.096,
    "Neo4j（Fargate 1vCPU/4GB）": fargate(1, 4),
    "埋め込み＋検索API（Fargate 1vCPU/2GB）": fargate(1, 2),
    "エージェント実行環境（Fargate 0.5vCPU/1GB）": fargate(0.5, 1),
    "週次の法令更新バッチ（Fargate 2vCPU/8GB×30分×月4.3回）": (2 * VCPU + 8 * GB) * 0.5 * 4.3,
}
arch_infra = {
    "ベクトルRAG": infra["埋め込み＋検索API（Fargate 1vCPU/2GB）"],
    "MDエージェント": infra["エージェント実行環境（Fargate 0.5vCPU/1GB）"],
    "グラフ定型": infra["Neo4j（EC2 t4g.medium 2vCPU/4GB + EBS 20GB）"],
    "3層構成": infra["Neo4j（EC2 t4g.medium 2vCPU/4GB + EBS 20GB）"] + infra["埋め込み＋検索API（Fargate 1vCPU/2GB）"],
}
arch_query = {"ベクトルRAG": "RAG（上位5チャンク）", "MDエージェント": "エージェント・条文検索（軽量プロンプト5k, 3往復）",
              "グラフ定型": "グラフ定型（LLMなし）", "3層構成": "3層（上位3条＋グラフ近傍）"}
monthly = {}
for arch, iq in arch_infra.items():
    for vol in (3000, 30000):
        for m in PRICE:
            monthly[f"{arch}|{vol}|{m}"] = round(iq + infra["週次の法令更新バッチ（Fargate 2vCPU/8GB×30分×月4.3回）"]
                                                 + per_query[arch_query[arch]][m] * vol, 1)

out = {"context_chars": ctx, "per_query": per_query, "infra_monthly": infra, "arch_infra": arch_infra,
       "monthly": monthly, "agent_growth_per_call": round(growth), "agent_out_per_call": round(out_per_call)}
(ROOT / "results" / "cost.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
for k, v in per_query.items():
    print(f"{k:42s} in={v['input_tokens']:>7} out={v['output_tokens']:>5}  " +
          "  ".join(f"{m}=${v[m]:.4f}" for m in PRICE))
print({k: round(v, 1) for k, v in infra.items()})
for arch in arch_infra:
    print(arch, {f"{vol}/{m}": monthly[f"{arch}|{vol}|{m}"] for vol in (3000, 30000) for m in PRICE})
