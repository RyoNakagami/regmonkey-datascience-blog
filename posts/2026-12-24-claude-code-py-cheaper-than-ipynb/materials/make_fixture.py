"""20 セル・図 6 枚・表 7 つの notebook を .py (percent) と実行済み .ipynb の両方で作る．

usage: python make_fixture.py OUT_DIR [N_NOTEBOOKS]
"""

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HEADER = """\
# ---
# jupyter:
#   jupytext:
#     formats: ipynb,py:percent
#     text_representation:
#       extension: .py
#       format_name: percent
#   kernelspec:
#     display_name: Python 3 (ipykernel)
#     language: python
#     name: python3
# ---

"""


def fig_cell(i: int, title: str, y: str, color: str) -> str:
    return f'''# %%
fig, ax = plt.subplots(figsize=(8, 4))
plot_df = daily.sort("date").with_columns(
    pl.col("{y}").rolling_mean(window_size={5 + i}).alias("smooth")
)
ax.plot(plot_df["date"], plot_df["{y}"], color="lightgray", linewidth=0.8, label="daily")
ax.plot(plot_df["date"], plot_df["smooth"], color="{color}", linewidth=1.8, label="rolling")
ax.axhline(plot_df["{y}"].mean(), color="black", linestyle="--", linewidth=0.8)
ax.set_title("{title}")
ax.set_xlabel("date")
ax.set_ylabel("{y}")
ax.legend(loc="upper left")
fig.tight_layout()
plt.show()
'''


def table_cell(i: int, key: str, limit: int) -> str:
    return f'''# %%
summary_{i} = (
    sales.filter(pl.col("quantity") >= {i})
    .group_by("{key}")
    .agg(
        pl.len().alias("orders"),
        pl.col("amount").sum().round(1).alias("revenue"),
        pl.col("amount").mean().round(2).alias("avg_amount"),
        pl.col("amount").median().round(2).alias("median_amount"),
        pl.col("quantity").sum().alias("units"),
    )
    .sort("revenue", descending=True)
    .head({limit})
)
summary_{i}
'''


def notebook(no: int) -> str:
    cells = [
        f"# %% [markdown]\n# # 売上 EDA {no:02d}\n# 仮説: 週末は平日より売上が高い\n",
        f'# %% tags=["parameters"]\nseed = {40 + no}\nn_rows = 5000\nweekend_lift = {1 + no / 20:.2f}\n',
        '''# %%
import random
from datetime import date, timedelta

import matplotlib.pyplot as plt
import polars as pl

# %matplotlib inline
pl.Config.set_tbl_rows(12)
''',
        '''# %%
rng = random.Random(seed)
start = date(2025, 1, 1)
rows = []
for _ in range(n_rows):
    d = start + timedelta(days=rng.randrange(365))
    lift = weekend_lift if d.weekday() >= 5 else 1.0
    quantity = rng.randint(1, 9)
    rows.append(
        {
            "date": d,
            "store": rng.choice(["tokyo", "osaka", "nagoya", "fukuoka", "sapporo"]),
            "category": rng.choice(["food", "drink", "book", "toy", "wear", "tool"]),
            "quantity": quantity,
            "amount": round(quantity * rng.gauss(100, 20) * lift, 1),
        }
    )
sales = pl.DataFrame(rows).with_columns(
    pl.col("date").dt.month().alias("month"),
    pl.col("date").dt.weekday().alias("weekday"),
)
''',
        '''# %%
daily = (
    sales.group_by("date")
    .agg(
        pl.col("amount").sum().alias("revenue"),
        pl.col("quantity").sum().alias("units"),
        pl.len().alias("orders"),
    )
    .sort("date")
    .with_columns((pl.col("revenue") / pl.col("orders")).alias("basket"))
)
''',
        "# %% [markdown]\n# ## 集計\n# 店舗・カテゴリ・曜日などで比べる\n",
        table_cell(1, "store", 10),
        fig_cell(1, "Revenue", "revenue", "tab:blue"),
        table_cell(2, "category", 10),
        fig_cell(2, "Units", "units", "tab:orange"),
        table_cell(3, "month", 12),
        fig_cell(3, "Orders", "orders", "tab:green"),
        table_cell(4, "weekday", 7),
        fig_cell(4, "Basket", "basket", "tab:red"),
        table_cell(5, "quantity", 9),
        fig_cell(5, "Revenue (long window)", "revenue", "tab:purple"),
        table_cell(6, "date", 12),
        fig_cell(6, "Units (long window)", "units", "tab:brown"),
        '''# %%
is_weekend = pl.col("weekday") >= 6
summary_7 = (
    sales.with_columns(is_weekend.alias("weekend"))
    .group_by("weekend")
    .agg(
        pl.col("amount").mean().round(2).alias("mean"),
        pl.col("amount").std().round(2).alias("std"),
        pl.len().alias("count"),
    )
    .sort("weekend")
)
summary_7
''',
        "# %% [markdown]\n# ## まとめ\n# 週末と平日の平均を比べ，仮説を判断する\n",
    ]
    assert len(cells) == 20
    return HEADER + "\n".join(cells)


def build(out: Path, no: int) -> None:
    py = out / f"nb{no:02d}.py"
    py.write_text(notebook(no))
    subprocess.run(["jupytext", "--sync", "-q", py], check=True)
    subprocess.run(
        ["jupyter", "nbconvert", "--log-level=ERROR", "--to", "notebook",
         "--execute", "--inplace", py.with_suffix(".ipynb")],
        check=True,
        stderr=subprocess.DEVNULL,
    )
    nb = json.loads(py.with_suffix(".ipynb").read_text())
    data = [o.get("data", {}) for c in nb["cells"] for o in c.get("outputs", [])]
    figures = sum("image/png" in d for d in data)
    tables = sum("text/html" in d for d in data)
    assert (len(nb["cells"]), figures, tables) == (20, 6, 7), (figures, tables)


def main() -> None:
    out = Path(sys.argv[1])
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    out.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda no: build(out, no), range(1, count + 1)))


if __name__ == "__main__":
    main()
