"""長い会話の計測を集計する．usage: python summarize_session.py sessions.jsonl

同じ時間帯に続けて計測すると，後のセッションは前のセッションの土台キャッシュを使い回し，1 回目より安くなる．
そこで，最初の呼び出しで読んだキャッシュを「書き込んだ」とみなし，新しく始めた場合の費用にそろえる．
区間は，セッションを単位にしたブートストラップの 95% 区間．
"""

import json
import random
import sys
from pathlib import Path
from statistics import mean, stdev

from measure import PRICE

ARMS = {"py": ".py", "noout": ".ipynb 出力なし", "ipynb": ".ipynb 出力あり"}
KINDS = ["読む", "質問", "修正", "実行", "追加", "追記", "別作業"]


def load(path: Path) -> list[dict]:
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    for r in rows:
        shared = r["first_call_read"] if r["turn"] == 1 else 0
        r["usd"] = r["turn_usd"] + shared * (PRICE["write_1h"] - PRICE["read"]) / 1e6
    return rows


def totals(rows: list[dict], arm: str, kind: str | None = None) -> list[float]:
    out: dict[int, float] = {}
    for r in rows:
        if r["arm"] == arm and kind in (None, r["kind"]):
            out[r["trial"]] = out.get(r["trial"], 0) + r["usd"]
    return [out[t] for t in sorted(out)]


def interval(a: list[float], b: list[float], stat, n: int = 10_000) -> tuple[float, float]:
    rng = random.Random(0)
    v = sorted(stat(mean(rng.choices(a, k=len(a))), mean(rng.choices(b, k=len(b)))) for _ in range(n))
    return v[int(n * 0.025)], v[int(n * 0.975)]


def diff(a: float, b: float) -> float:
    return a - b


def ratio(a: float, b: float) -> float:
    return a / b


def main() -> None:
    rows = load(Path(sys.argv[1]))
    print("| 条件 | n | 平均 | 標準偏差 | 最小 | 最大 | .py との比 | 95% 区間 |\n|---|---|---|---|---|---|---|---|")
    base = totals(rows, "py")
    for arm, name in ARMS.items():
        v = totals(rows, arm)
        lo, hi = interval(v, base, ratio)
        ci = "" if arm == "py" else f"{lo:.3f}〜{hi:.3f}"
        print(f"| {name} | {len(v)} | {mean(v):.4f} | {stdev(v):.4f} | {min(v):.4f} | {max(v):.4f} "
              f"| {mean(v) / mean(base):.3f} | {ci} |")
    print("\n| 作業 | 条件 | .py との差 USD | 95% 区間 |\n|---|---|---|---|")
    for kind in KINDS:
        for arm in ("noout", "ipynb"):
            a, b = totals(rows, arm, kind), totals(rows, "py", kind)
            lo, hi = interval(a, b, diff)
            print(f"| {kind} | {ARMS[arm]} | {mean(a) - mean(b):+.4f} | {lo:+.4f}〜{hi:+.4f} |")


if __name__ == "__main__":
    main()
