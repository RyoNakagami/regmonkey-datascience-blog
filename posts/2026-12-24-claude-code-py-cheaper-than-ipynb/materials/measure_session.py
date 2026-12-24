"""別シナリオ: 1 つの長い会話で notebook を直し，続けて無関係な作業もしたときの費用を比べる．

usage: python measure_session.py FIXTURE_DIR OUT_DIR [TRIALS] [ARM ...]

ARM は py / ipynb (出力あり) / noout (出力なし)．Claude Code の標準の system prompt と標準ツールを使い，
同じ 12 個の依頼を 1 つのセッションに順に送る．修正箇所と手段は Claude に任せる．
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import measure
from measure_noout import strip

EFFORT = "medium"
WORKERS = 12
MD = "jupyter nbconvert --log-level=ERROR --to markdown"
INPLACE = "jupyter nbconvert --log-level=ERROR --to notebook --execute --inplace nb01.ipynb"
TAIL = "実行結果は nb01.md と nb01_files/*.png に書き出されるので，必要な部分だけ読む．"
RULES = {
    "py": "コードは nb01.py を編集する (jupytext の percent 形式．nb01.ipynb とペア)．nb01.ipynb は直接編集しない．"
          f"実行は `jupytext --sync -q nb01.py && {INPLACE} && {MD} nb01.ipynb`．{TAIL}",
    "ipynb": f"コードは nb01.ipynb を編集する．実行は `{INPLACE} && {MD} nb01.ipynb`．{TAIL}",
    "noout": "コードは nb01.ipynb を編集する．nb01.ipynb に実行結果は保存しない．"
             f"実行は `{MD} --execute nb01.ipynb`．{TAIL}",
}
TURNS = [
    ("読む", "{f} を読んで，何を分析しているか3行で教えて．"),
    ("質問", "「週末は平日より売上が高い」という仮説は，どのセルで確かめている？"),
    ("修正", "データ件数を 6000 に増やして．まだ実行しなくていい．"),
    ("修正", "図のタイトルが何の値か分かりにくい．6枚とも先頭に「Daily 」を付けて．まだ実行しなくていい．"),
    ("修正", "集計表の median_amount は使わないので，すべての表から消して．まだ実行しなくていい．"),
    ("実行", "実行して，売上が一番大きい店舗とカテゴリを教えて．"),
    ("追加", "summary_7 のセルの直後に，週末の平均が平日より何％高いかを計算して lift_pct という変数に入れ，"
             "表示するセルを追加して．実行して値も教えて．"),
    ("追加", "summary_3 のセルの直後に，店舗別の月次売上の折れ線グラフのセルを追加して．実行して，図を見て気づいたことを1行で教えて．"),
    ("追記", "最後の「まとめ」のセルに，分かったことを2行で書き足して．実行はしなくていい．"),
    ("別作業", "notebook とは別の作業．utils.py に，数値のリストと窓幅を受け取って移動平均を返す関数 rolling_mean を，"
               "標準ライブラリだけで作って．test_utils.py に assert で簡単なテストを書いて，python で実行して．"),
    ("別作業", "rolling_mean で窓幅が 0 以下なら ValueError を出すようにして，テストも足して実行して．"),
    ("別作業", "utils.py に中央値の移動版 rolling_median も追加して，テストも足して実行して．"),
]
# 許可は auto モードに任せ，危険な操作は明示的に拒否する
DENIED = ["Agent", "Workflow", "Bash(sudo *)", "Bash(git push*)", "Bash(git reset --hard*)",
          "Read(./.env)", "Read(./.env.*)", "Read(./**/*.pem)", "Read(./**/*credentials*.json)"]


def sources(path: Path) -> list[str]:
    if path.suffix == ".py":
        return path.read_text().split("# %%")
    return ["".join(c["source"]) for c in json.loads(path.read_text())["cells"]]


def verify(work: Path, arm: str) -> dict[str, bool]:
    cells = sources(work / ("nb01.py" if arm == "py" else "nb01.ipynb"))
    text = "\n".join(cells)

    def after(anchor: str, word: str) -> bool:
        i = next(k for k, c in enumerate(cells) if anchor in c)
        return word in cells[i + 1]

    nb = json.loads((work / "nb01.ipynb").read_text())
    has_output = any(c.get("outputs") for c in nb["cells"])
    test = subprocess.run([sys.executable, "test_utils.py"], cwd=work, capture_output=True, check=False)
    return {
        "n_rows": "n_rows = 6000" in text,
        "titles": sum(f'set_title("Daily {t}' in text for t in
                      ("Revenue\"", "Units\"", "Orders\"", "Basket\"", "Revenue (long", "Units (long")) == 6,
        "median": "median_amount" not in text,
        "lift_pct": after("summary_7 =", "lift_pct"),
        "monthly_plot": after("summary_3 =", "store"),
        "summary": len(cells[-1].strip().splitlines()) >= 4,
        "outputs_policy": has_output == (arm != "noout"),
        "utils": test.returncode == 0 and "rolling_median" in (work / "utils.py").read_text(),
    }


def run(fixture: Path, arm: str, trial: int, out: Path) -> list[dict]:
    with tempfile.TemporaryDirectory(prefix="nbsession_") as tmp:
        work = Path(tmp) / "work"
        work.mkdir()
        for src in fixture.glob("nb01.*"):
            if arm == "py" or src.suffix == ".ipynb":
                shutil.copy(src, work)
        if arm == "noout":
            strip(work, Path(tmp) / "s")
            shutil.copy(Path(tmp) / "s" / "nb01.ipynb", work)
        env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}
        name = f"{arm}_{trial}"
        with (out / "logs" / f"{name}.jsonl").open("w") as log, (out / "logs" / f"{name}.err").open("w") as err:
            proc = subprocess.Popen(
                ["claude", "-p", "--model", measure.MODEL, "--effort", EFFORT,
                 "--append-system-prompt", RULES[arm],
                 "--disallowedTools", *DENIED,
                 "--permission-mode", "auto", "--setting-sources", "", "--strict-mcp-config",
                 "--disable-slash-commands", "--no-session-persistence", "--max-budget-usd", "4",
                 "--input-format", "stream-json", "--output-format", "stream-json", "--verbose"],
                cwd=work, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err, text=True)
            rows, seen, before = [], set(), 0.0
            for turn, (kind, text) in enumerate(TURNS, 1):
                text = text.format(f="nb01.py" if arm == "py" else "nb01.ipynb")
                proc.stdin.write(json.dumps({"type": "user", "message": {"role": "user", "content": text}}) + "\n")
                proc.stdin.flush()
                calls, tools, errors = {}, [], 0
                for line in proc.stdout:
                    log.write(line)
                    e = json.loads(line)
                    if e["type"] == "assistant":
                        if e["message"]["id"] not in seen:
                            calls[e["message"]["id"]] = e["message"]["usage"]
                        tools += [b["name"] for b in e["message"]["content"] if b["type"] == "tool_use"]
                    elif e["type"] == "user" and isinstance(e["message"]["content"], list):
                        errors += sum(bool(b.get("is_error")) for b in e["message"]["content"])
                    elif e["type"] == "result":
                        break
                seen |= set(calls)
                u, last = e["usage"], list(calls.values())[-1]
                rows.append({
                    "arm": arm, "trial": trial, "turn": turn, "kind": kind, "error": e["is_error"],
                    "api_calls": len(calls), "tools": tools, "tool_errors": errors,
                    "denied": len(e.get("permission_denials", [])),
                    "write_5m": u["cache_creation"]["ephemeral_5m_input_tokens"],
                    "write_1h": u["cache_creation"]["ephemeral_1h_input_tokens"],
                    "read": u["cache_read_input_tokens"], "uncached": u["input_tokens"], "output": u["output_tokens"],
                    "thinking": u.get("output_tokens_details", {}).get("thinking_tokens"),
                    "first_call_read": next(iter(calls.values()))["cache_read_input_tokens"],
                    "context_end": last["input_tokens"] + last["cache_creation_input_tokens"] + last["cache_read_input_tokens"],
                    "turn_usd": e["total_cost_usd"] - before, "session_usd": e["total_cost_usd"],
                    "models": sorted(e["modelUsage"]), "answer": (e.get("result") or "")[:300],
                })
                before = e["total_cost_usd"]
                if e["is_error"]:  # 利用制限など．途中までの値は使わない
                    proc.kill()
                    raise RuntimeError(f"turn {turn}: {e.get('result')}")
            proc.stdin.close()
            proc.wait(60)
        checks = verify(work, arm)
        shutil.copytree(work, out / "final" / name)
    for r in rows:
        r["checks"] = checks
    return rows


def main() -> None:
    fixture, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    trials = int(sys.argv[3]) if len(sys.argv) > 3 else 3
    arms = sys.argv[4:] or list(RULES)
    (out / "logs").mkdir(parents=True)
    jobs = [(a, t) for t in range(1, trials + 1) for a in arms]
    failed = 0
    with ThreadPoolExecutor(WORKERS) as pool, (out / "sessions.jsonl").open("w") as f:
        futures = {pool.submit(run, fixture, a, t, out): f"{a}_{t}" for a, t in jobs}
        for done in as_completed(futures):  # 終わったセッションから保存する
            if done.exception():
                failed += 1
                print(f"FAILED {futures[done]}: {done.exception()!r}", file=sys.stderr, flush=True)
                if failed >= 3:  # 利用制限などで失敗が続くときは，残りを始めない
                    pool.shutdown(wait=False, cancel_futures=True)
                    break
                continue
            f.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in done.result()))
            f.flush()


if __name__ == "__main__":
    main()
