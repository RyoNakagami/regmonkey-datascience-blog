"""別シナリオ: 出力を保存しない .ipynb を，measure.py と同じ条件で計測する．

usage: python measure_noout.py FIXTURE_DIR OUT_DIR [TRIALS]

- FIXTURE_DIR の .ipynb から出力をすべて消したコピーを OUT_DIR/stripped に作る
- 出力なしの .ipynb を全操作で TRIALS 回 (既定 3) 計測する
- 前回と条件が変わっていないかを見るため，元の .py と .ipynb の read, edit を 1 回ずつ計測する
"""

import json
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import measure

SCENARIOS = ["read", "edit", "survey", "grep", "grep_noise", "execute", "check"]
# 結果を notebook に保存せず，実行結果を Markdown と PNG にだけ書き出す
RUN = "jupyter nbconvert --log-level=ERROR --to markdown --execute nb01.ipynb"
base_prompt = measure.prompt


def strip(src: Path, dst: Path) -> None:
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("*.py"))
    for path in dst.glob("*.ipynb"):
        nb = json.loads(path.read_text())
        for c in nb["cells"]:
            if c["cell_type"] == "code":
                c["outputs"], c["execution_count"] = [], None
        path.write_text(json.dumps(nb, ensure_ascii=False, indent=1) + "\n")


def prompt(scenario: str, ext: str, files: list[str]) -> str:
    if scenario == "execute":
        return f"Run exactly this Bash command once: {RUN}\n" + measure.DONE
    if scenario == "check":  # .py の check と同じ手順．1 で実行も兼ねる
        old = "jupyter nbconvert --log-level=ERROR --to markdown nb01.ipynb"
        text = base_prompt("check", "py", files)
        assert old in text
        return text.replace(old, RUN)
    return base_prompt(scenario, ext, files)


def measure_arm(arm: str, fixture: Path, jobs: list[tuple], out: Path) -> list[dict]:
    log_dir = out / arm / "logs"
    log_dir.mkdir(parents=True)
    with ThreadPoolExecutor(measure.WORKERS) as pool:
        rows = list(pool.map(lambda j: measure.run(fixture, *j, log_dir), jobs))
    return [{"arm": arm, **r} for r in rows]


def main() -> None:
    fixture, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    trials = int(sys.argv[3]) if len(sys.argv) > 3 else 3
    strip(fixture, out / "stripped")
    rows = measure_arm("saved", fixture, [(s, e, 1) for s in ("read", "edit") for e in ("py", "ipynb")], out)
    measure.prompt = prompt
    jobs = [(s, "ipynb", t) for t in range(1, trials + 1) for s in SCENARIOS]
    rows += measure_arm("noout", out / "stripped", jobs, out)
    (out / "noout.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


if __name__ == "__main__":
    main()
