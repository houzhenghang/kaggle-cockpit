---
name: kaggle-cockpit
description: Interactive Kaggle competition cockpit & MCP App dashboard for Antigravity. Use whenever the user asks to check Kaggle leaderboard ranks, Gold/Silver/Bronze medal cutoffs and gaps, snapshot diffs, remaining daily UTC submission quota, CV vs LB tracking/overfitting, remote Kaggle Kernel statuses or outputs, or wants to submit predictions or open the Kaggle Cockpit side-pane panel.
---

# Kaggle Cockpit

Use `kaggle-cockpit`'s MCP tools (`kaggle-cockpit_kaggle`) directly whenever the user works on Kaggle competitions, leaderboards, submissions, kernels, or CV/LB experiment tracking.

## Available MCP Tools

| Tool | When to use |
| :--- | :--- |
| `open_kaggle_cockpit` | User wants to open or preview the interactive **Kaggle Cockpit** dashboard in the side pane / sidebar. |
| `get_kaggle_overview` | Quick status summary across all watched competitions (ranks, medal cutoffs, diffs, daily UTC quota, CV/LB, kernels). Pass `refresh_live=False` for an instant cached read. |
| `watch_competition` | Add, update, or remove a competition (`slug`, `label`, `direction="auto"|"higher"|"lower"`, `daily_limit`, `target_medal`). |
| `fetch_leaderboard_snapshot` | Download the full live public leaderboard CSV for a competition, compute official Gold/Silver/Bronze medal cutoffs & gaps, and diff against the previous snapshot. |
| `list_competition_submissions` | Fetch recent submissions + exact UTC daily quota usage and midnight reset countdown. |
| `submit_kaggle_file` | Submit a local prediction file to Kaggle (always verify file + daily quota and confirm with the user first). |
| `list_kaggle_kernels` | List the user's Kaggle Kernels and probe live execution statuses (`RUNNING`/`COMPLETE`/`ERROR`). |
| `get_kaggle_kernel_status` | Probe live status and any failure message for one specific `username/slug` kernel. |
| `pull_kaggle_kernel_output` | Download output files and logs from a completed Kaggle Kernel. |
| `log_cv_experiment` / `delete_cv_experiment` | Log local CV score alongside Public LB score, submission ref, and compute source (`colab-a100`, `colab-l4`, `kaggle-gpu`, `local`) to monitor CV-LB correlation and overfitting. |
| `scan_local_workspace` | Scan a local workspace (e.g. `~/kaggle`) for historical `*-publicleaderboard*.csv` snapshots and `kernel-metadata.json` files and import them into the cockpit. |

## Recommended Workflows

1. **Daily Gold-Push Check-in**: Call `open_kaggle_cockpit` (or `get_kaggle_overview`) to check current rank, gap to Gold/Silver/Bronze, how much Gold cutoff moved since the last snapshot, and remaining daily UTC submission slots.
2. **After Training on Colab (`colab-monitor`) or Local GPU**:
   - Record the experiment via `log_cv_experiment` with `compute_source="colab-a100"` (or `colab-l4` / `local`) and the local CV score.
   - Check remaining daily quota (`list_competition_submissions`) before deciding whether to spend a submission slot.
   - After submitting and receiving a Public LB score, update/log the paired CV + LB entry to watch for CV–LB divergence.
3. **Monitoring Kaggle Kernels**: Use `list_kaggle_kernels(check_status_top=5)` or `get_kaggle_kernel_status` to check running notebooks, then `pull_kaggle_kernel_output` once `COMPLETE`.
