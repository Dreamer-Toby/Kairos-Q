---
name: kairos-chart
description: Read Kairos-Q cached stock/index bars and create, edit, or remove persistent chart support, resistance, and trend lines when the user asks an agent to annotate Kairos charts. Does not place trades.
---

# Kairos chart annotations

Use the local Kairos-Q project at `/Users/yaobingchen/Studio/Kairos-Q` in this installation. If moved, locate its `src/agent/chart.py` before running commands. Run commands from the project directory with its `.venv/bin/python`.

Read `.venv/bin/python -m src.agent.chart help` for the current API. `ChartAgent` and the module's `help()` expose the same interface in Python.

1. Read `symbols`, then `bars --symbol CODE --interval 1d --tail 60` (or `1wk`) to inspect actual cached prices, dates, currency and price basis. This interface never fetches market data. If history is missing, report it or update it through the normal authorized app workflow.
2. Read `list --symbol CODE` before changes. Create only the lines the user requested; label the reasoning in the line name. Prices must match the displayed adjusted basis, or index points for indices. Do not draw raw/source prices on adjusted charts.
3. Use `horizontal` or `trend`. Omit `--id` to create; use a returned id to revise a specific line. `--important` makes a line thicker and starred. Use `delete --symbol CODE --id ID` only for a specifically intended removal. Other user/agent annotations must survive.
4. Read `list` to verify the stored result. The app and agents share `daily.sqlite`; refresh the app to see an external edit. Daily and weekly views share annotations. Weekly trend endpoints map to their calendar week's displayed bar; two dates in the same week cannot form a visible weekly trend. Endpoints outside loaded history remain stored but are not drawn in that view.

Names are descriptive annotations, not investment recommendations or executable orders. Use a user-specified level when supplied; otherwise derive requested annotations from actual cached bars and explain the basis. Saved price levels do not automatically rebase after future splits/dividends, so inspect them after corporate actions.

For verification, use global `--db /private/tmp/kairos-chart-test.sqlite` or `ChartAgent(db_path=...)`; do not leave test lines in the user's live chart.
