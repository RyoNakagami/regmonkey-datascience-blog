"""Claude Code を headless で動かし，操作ごとのトークンと金額を .py / .ipynb で比べる．

usage: python measure.py FIXTURE_DIR OUT_JSONL TRIALS [SCENARIO ...]

1 回目の API 呼び出しの入力 (system prompt + ツール定義 + 指示文) を「土台」とし，
それを除いた増分だけを集計する．
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

MODEL = "claude-opus-5-6"
WORKERS = 12
# USD / MTok．https://platform.claude.com/docs/en/about-claude/pricing (2026-12-24 確認)
PRICE = {"input": 4.0, "write_5m": 5.0, "write_1h": 8.0, "read": 0.20, "output": 20.0}

EDITS = [
    ("n_rows = 5000", "n_rows = 6000"),
    ('sales.filter(pl.col("quantity") >= 1)', 'sales.filter(pl.col("quantity") >= 2)'),
    ('ax.set_title("Revenue")', 'ax.set_title("Daily revenue")'),
    ('.group_by("category")', '.group_by("category", maintain_order=True)'),
    ('ax.set_title("Units")', 'ax.set_title("Daily units")'),
    ('.group_by("month")', '.group_by("month", maintain_order=True)'),
    ('ax.set_title("Orders")', 'ax.set_title("Daily orders")'),
    ('.group_by("weekday")', '.group_by("weekday", maintain_order=True)'),
    ('ax.set_title("Basket")', 'ax.set_title("Daily basket")'),
    ('.group_by("quantity")', '.group_by("quantity", maintain_order=True)'),
]
READ_RULE = (
    "Read {files} with the Read tool so that you see every cell. Read whole files; if a file is "
    "refused as too large, read it in as few cell ranges as possible. "
)
DONE = "Do nothing else. When finished reply with only: done"


def prompt(scenario: str, ext: str, files: list[str]) -> str:
    names = ", ".join(files)
    f = files[0]
    if scenario == "read":
        return READ_RULE.format(files=names) + DONE
    if scenario == "survey":
        return (
            READ_RULE.format(files=names)
            + "Then reply with one line per notebook: file name, seed, weekend_lift."
        )
    if scenario == "edit":
        tool = "Edit" if ext == "py" else "NotebookEdit"
        lines = "\n".join(f"{i}. `{a}` -> `{b}`" for i, (a, b) in enumerate(EDITS, 1))
        return (
            READ_RULE.format(files=names)
            + f"Then make these 10 changes to {f} with the {tool} tool, one tool call per "
            f"message, in order. Do not re-read the file.\n{lines}\n" + DONE
        )
    if scenario == "grep":
        return (
            "Run exactly these three Bash commands, one per message:\n"
            f"1. grep -n 'weekend_lift' *.{ext}\n2. grep -n 'group_by' {f}\n"
            f"3. grep -n 'revenue' {f}\n" + DONE
        )
    if scenario == "grep_noise":  # base64 に偶然一致しやすい短い語
        return f"Run exactly this Bash command once: grep -n 'fig' {f}\n" + DONE
    if scenario == "execute":
        run = f"jupyter nbconvert --log-level=ERROR --to notebook --execute --inplace {Path(f).stem}.ipynb"
        if ext == "py":
            run = f"jupytext --sync -q {f} && {run}"
        return f"Run exactly this Bash command once: {run}\n" + DONE
    if scenario == "check":
        if ext == "ipynb":
            return (
                f"Call Read once on {f} with offset 7 and limit 2 (cells 7-8: the summary_1 table and "
                "the first figure). Then reply with only the top store in summary_1."
            )
        return (
            "1. Run this Bash command: jupyter nbconvert --log-level=ERROR --to markdown nb01.ipynb\n"
            "2. Run: grep -n '^summary_1$' nb01.md\n"
            "3. Read nb01.md from that line with limit 40.\n4. Read nb01_files/nb01_7_0.png.\n"
            "Then reply with only the top store in summary_1."
        )
    raise ValueError(scenario)


def usage_by_call(events: list[dict]) -> list[dict]:
    calls: dict[str, dict] = {}
    for e in events:
        if e.get("type") == "assistant":
            calls[e["message"]["id"]] = e["message"]["usage"]
    return list(calls.values())


def cost(write: int, read: int, uncached: int, output: int, ttl: str) -> float:
    total = write * PRICE[f"write_{ttl}"] + read * PRICE["read"]
    return (total + uncached * PRICE["input"] + output * PRICE["output"]) / 1e6


def edited_ok(path: Path) -> bool:
    if path.suffix == ".py":
        text = path.read_text()
    else:
        nb = json.loads(path.read_text())
        text = "\n".join("".join(c["source"]) for c in nb["cells"])
    return all(new in text and old not in text for old, new in EDITS)


def outputs_left(ipynb: Path) -> int:
    """修正した 10 セルのうち出力が残っているセル数．"""
    cells = json.loads(ipynb.read_text())["cells"]
    hit = [c for c in cells if any(new in "".join(c["source"]) for _, new in EDITS)]
    assert len(hit) == 10
    return sum(bool(c.get("outputs")) for c in hit)


def run(fixture: Path, scenario: str, ext: str, trial: int, log_dir: Path) -> dict:
    with tempfile.TemporaryDirectory(prefix="nbcost_") as tmp:
        work = Path(tmp) / "work"
        shutil.copytree(fixture, work)
        n = 10 if scenario == "survey" else 1
        files = [f"nb{i:02d}.{ext}" for i in range(1, n + 1)]
        env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}
        proc = subprocess.run(
            ["claude", "-p", prompt(scenario, ext, files), "--model", MODEL, "--effort", "low",
             "--tools", "Read,Edit,NotebookEdit,Bash",
             "--allowedTools", "Bash(grep *)", "Bash(jupyter *)", "Bash(jupytext *)",
             "--permission-mode", "acceptEdits", "--setting-sources", "", "--strict-mcp-config",
             "--disable-slash-commands", "--no-session-persistence",
             "--system-prompt", "You are a coding agent. Follow the instructions exactly. Be terse.",
             "--max-budget-usd", "2", "--output-format", "stream-json", "--verbose"],
            cwd=work, env=env, capture_output=True, text=True, timeout=600, check=False,
        )
        (log_dir / f"{scenario}_{ext}_{trial}.jsonl").write_text(proc.stdout)
        events = [json.loads(line) for line in proc.stdout.splitlines() if line.startswith("{")]
        result = next(e for e in events if e.get("type") == "result")
        row = {"scenario": scenario, "ext": ext, "trial": trial, "ok": not result["is_error"]}
        row["answer"] = (result.get("result") or "")[:400]
        if scenario == "edit":
            row["ok"] &= edited_ok(work / files[0])
            if ext == "py":
                subprocess.run(["jupytext", "--sync", "-q", files[0]], cwd=work, check=True)
            row["stale_outputs"] = outputs_left(work / "nb01.ipynb")
            # 修正していない後続セル (n_rows に依存する summary_7) の出力が残っているか
            last = json.loads((work / "nb01.ipynb").read_text())["cells"][18]
            row["downstream_output_left"] = bool(last["outputs"])

    calls = usage_by_call(events)
    size = [c["input_tokens"] + c["cache_creation_input_tokens"] + c["cache_read_input_tokens"]
            for c in calls]
    base = size[0]
    write = sum(c["cache_creation_input_tokens"] for c in calls[1:])
    read = sum(max(c["cache_read_input_tokens"] - base, 0) for c in calls[1:])
    uncached = sum(c["input_tokens"] for c in calls[1:])
    total = result["usage"]
    tools = [b for e in events if e.get("type") == "assistant"
             for b in e["message"]["content"] if b["type"] == "tool_use"]
    errors = sum(bool(b.get("is_error")) for e in events if e.get("type") == "user"
                 and isinstance(e["message"]["content"], list)
                 for b in e["message"]["content"] if b.get("type") == "tool_result")
    row |= {
        "api_calls": len(calls), "tool_calls": len(tools), "tool_errors": errors,
        "tools": [t["name"] for t in tools],
        "base_tokens": base, "context_growth": size[-1] - base,
        "write": write, "read": read, "uncached": uncached,
        "output": total["output_tokens"],
        "thinking": total.get("output_tokens_details", {}).get("thinking_tokens"),
        "marginal_usd_1h": cost(write, read, uncached, total["output_tokens"], "1h"),
        "marginal_usd_5m": cost(write, read, uncached, total["output_tokens"], "5m"),
        "reported_total_usd": result["total_cost_usd"],
        # 自前の単価計算が Claude Code の total_cost_usd と合うかの検算
        "recomputed_total_usd": cost(
            total["cache_creation_input_tokens"], total["cache_read_input_tokens"],
            total["input_tokens"], total["output_tokens"], "1h"),
    }
    return row


def main() -> None:
    fixture, out, trials = Path(sys.argv[1]).resolve(), Path(sys.argv[2]), int(sys.argv[3])
    scenarios = sys.argv[4:] or ["read", "edit", "survey", "grep", "execute", "check"]
    log_dir = out.parent / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    jobs = [(s, e, t) for t in range(1, trials + 1) for s in scenarios for e in ("py", "ipynb")]
    with ThreadPoolExecutor(WORKERS) as pool:
        rows = list(pool.map(lambda j: run(fixture, *j, log_dir), jobs))
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


if __name__ == "__main__":
    main()
