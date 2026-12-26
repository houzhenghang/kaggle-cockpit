import {
  App,
  applyDocumentTheme,
  applyHostStyleVariables,
} from "@modelcontextprotocol/ext-apps";
import { renderCvLbScatter, renderTrendChart } from "./charts.js";
import type {
  CompetitionView,
  LeaderboardRow,
  OverviewSnapshot,
  SubmissionItem,
} from "./types.js";

type TabId = "overview" | "leaderboard" | "submissions" | "kernels";
type LbSlice = "around" | "gold" | "top";

const app = new App({ name: "Kaggle Cockpit", version: "0.2.0" }, {});

const state = {
  snapshot: null as OverviewSnapshot | null,
  tab: "overview" as TabId,
  selectedSlug: "",
  lbSlice: "around" as LbSlice,
  busy: false,
  busyLabel: "",
  pollTimer: null as number | null,
  toast: null as { msg: string; kind: "info" | "ok" | "error" } | null,
  toastTimer: null as number | null,
  // Draft forms (preserved across re-renders)
  cvDraft: {
    experiment: "",
    cv_score: "",
    lb_score: "",
    submission_ref: "",
    compute_source: "colab-a100",
    notes: "",
  },
  watchDraft: {
    slug: "",
    label: "",
    direction: "auto",
    daily_limit: "5",
    target_medal: "gold",
  },
  workspaceDraft: "",
};

function esc(v: unknown): string {
  return String(v ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function fmtScore(v: number | string | null | undefined): string {
  if (v === null || v === undefined || v === "") return "—";
  const num = Number(String(v).replace(/,/g, ""));
  if (!Number.isFinite(num)) return String(v);
  if (Math.abs(num) >= 1000) return num.toLocaleString("en-US", { maximumFractionDigits: 2 });
  return num.toFixed(5).replace(/\.?0+$/, "");
}

function fmtTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 16);
  const mm = String(d.getMonth() + 1).padStart(2, "0");
  const dd = String(d.getDate()).padStart(2, "0");
  const hh = String(d.getHours()).padStart(2, "0");
  const mi = String(d.getMinutes()).padStart(2, "0");
  return `${mm}-${dd} ${hh}:${mi}`;
}

function medalPill(medal: string | undefined): string {
  if (medal === "gold") return `<span class="pill pill-gold">🥇 金牌区</span>`;
  if (medal === "silver") return `<span class="pill pill-silver">🥈 银牌区</span>`;
  if (medal === "bronze") return `<span class="pill pill-bronze">🥉 铜牌区</span>`;
  return `<span class="pill pill-none">冲牌中</span>`;
}

function statusPill(status: string | undefined): string {
  const s = (status || "UNCHECKED").toUpperCase();
  if (s === "COMPLETE") return `<span class="pill pill-ok">COMPLETE</span>`;
  if (s === "RUNNING" || s === "QUEUED" || s === "PENDING")
    return `<span class="pill pill-accent">${esc(s)}</span>`;
  if (s === "ERROR" || s === "CHECK_FAILED")
    return `<span class="pill pill-danger">${esc(s)}</span>`;
  return `<span class="pill pill-none">未探测</span>`;
}

function showToast(msg: string, kind: "info" | "ok" | "error" = "info") {
  state.toast = { msg, kind };
  if (state.toastTimer !== null) window.clearTimeout(state.toastTimer);
  state.toastTimer = window.setTimeout(() => {
    state.toast = null;
    render();
  }, 4500);
  render();
}

function applySnapshot(snap: OverviewSnapshot | undefined) {
  if (!snap || typeof snap !== "object" || !("competitions" in snap)) return;
  state.snapshot = snap;
  if (
    !state.selectedSlug ||
    !snap.competitions.some((c) => c.slug === state.selectedSlug)
  ) {
    state.selectedSlug =
      snap.selected_competition || snap.competitions[0]?.slug || "";
  }
  if (!state.workspaceDraft && snap.preferences?.workspace_dir) {
    state.workspaceDraft = snap.preferences.workspace_dir;
  }
  syncPolling(snap.preferences?.poll_interval_seconds || 0);
  if (snap.notice) {
    showToast(snap.notice, "ok");
  }
  render();
}

function syncPolling(seconds: number) {
  if (state.pollTimer !== null) {
    window.clearInterval(state.pollTimer);
    state.pollTimer = null;
  }
  if (seconds > 0) {
    state.pollTimer = window.setInterval(() => {
      if (!state.busy) {
        void callTool(
          "get_kaggle_overview",
          { competition: state.selectedSlug, refresh_live: false },
          ""
        );
      }
    }, seconds * 1000);
  }
}

async function callTool(
  name: string,
  args: Record<string, unknown>,
  busyLabel: string
) {
  if (state.busy && busyLabel) return;
  if (busyLabel) {
    state.busy = true;
    state.busyLabel = busyLabel;
    render();
  }
  try {
    const res = await app.callServerTool({ name, arguments: args });
    if (res.isError) {
      const errText =
        (res.structuredContent as { error?: string } | undefined)?.error ||
        (res.content?.[0] && "text" in res.content[0] ? res.content[0].text : "操作失败");
      showToast(String(errText), "error");
    } else if (res.structuredContent) {
      applySnapshot(res.structuredContent as unknown as OverviewSnapshot);
    }
  } catch (err) {
    showToast(`调用失败：${err instanceof Error ? err.message : String(err)}`, "error");
  } finally {
    if (busyLabel) {
      state.busy = false;
      state.busyLabel = "";
      render();
    }
  }
}

function activeComp(): CompetitionView | null {
  const comps = state.snapshot?.competitions || [];
  return comps.find((c) => c.slug === state.selectedSlug) || comps[0] || null;
}

function openExternal(url: string) {
  if (!url) return;
  const caps = app.getHostCapabilities();
  if (caps?.openLinks) {
    void app.openLink({ url });
  } else {
    window.open(url, "_blank", "noopener,noreferrer");
  }
}

function copyText(text: string) {
  navigator.clipboard?.writeText(text).then(
    () => showToast("已复制到剪贴板", "ok"),
    () => showToast("复制失败", "error")
  );
}

/* ---------- Views ---------- */

function renderCompCard(c: CompetitionView): string {
  const ls = c.latest_snapshot;
  const u = ls?.user;
  const cut = ls?.cutoffs;
  const q = c.quota;
  const pctUsed = Math.min(100, Math.round((q.used_today_utc / Math.max(1, q.daily_limit)) * 100));
  const fillCls = q.remaining_today === 0 ? "danger" : q.remaining_today === 1 ? "warn" : "";

  let deltaHtml = "";
  if (c.diff?.rank_delta !== null && c.diff?.rank_delta !== undefined) {
    const d = c.diff.rank_delta;
    if (d > 0) deltaHtml = `<span class="pill pill-ok">▲ +${d}</span>`;
    else if (d < 0) deltaHtml = `<span class="pill pill-danger">▼ ${d}</span>`;
    else deltaHtml = `<span class="pill pill-none">持平</span>`;
  }

  const daysLeft =
    c.meta?.days_left !== null && c.meta?.days_left !== undefined
      ? c.meta.days_left >= 0
        ? `剩 ${c.meta.days_left} 天`
        : "已截止"
      : "";

  const displayScore =
    u?.score !== null && u?.score !== undefined
      ? fmtScore(u.score)
      : fmtScore(c.best_submission_score);

  const gapLabel = (gap: number | null | undefined, ranksTo?: number | null) => {
    if (gap === null || gap === undefined) return "—";
    if (ranksTo !== null && ranksTo !== undefined && ranksTo <= 0) return "已达线 ✓";
    if (gap <= 0) {
      return ranksTo !== null && ranksTo !== undefined && ranksTo > 0
        ? `同分差 ${ranksTo} 名`
        : "已达线 ✓";
    }
    return `差 ${fmtScore(gap)}`;
  };

  return `
  <div class="card">
    <div class="card-head">
      <div>
        <div class="card-title">${esc(c.label)}</div>
        <div class="card-slug">${esc(c.slug)}${daysLeft ? `<span style="white-space:nowrap;"> · ${esc(daysLeft)}</span>` : ""}</div>
      </div>
      <div style="display:flex;gap:4px;align-items:center;flex-wrap:wrap;justify-content:flex-end;flex-shrink:0;">
        ${medalPill(u?.medal)}
        ${deltaHtml}
      </div>
    </div>

    <div class="rank-hero">
      <div>
        ${
          u?.rank
            ? `<span class="rank-num">#${u.rank}</span> <span class="rank-total">/ ${ls?.total_teams ?? "?"} (${u.percentile}%)</span>`
            : `<span class="rank-num" style="font-size:15px;color:var(--text-secondary)">暂无排名快照</span>`
        }
      </div>
      <div class="score-val" title="当前分数">${displayScore}</div>
    </div>

    <div class="cutoff-row">
      <div class="cutoff-cell">
        <div class="cutoff-name">🥇 金线 (#${cut?.gold_rank ?? "-"})</div>
        <div class="cutoff-score">${fmtScore(cut?.gold_score)}</div>
        <div class="cutoff-gap">${gapLabel(u?.gap_to_gold, u?.ranks_to_gold)}</div>
      </div>
      <div class="cutoff-cell">
        <div class="cutoff-name">🥈 银线 (#${cut?.silver_rank ?? "-"})</div>
        <div class="cutoff-score">${fmtScore(cut?.silver_score)}</div>
        <div class="cutoff-gap">${gapLabel(u?.gap_to_silver, u?.ranks_to_silver)}</div>
      </div>
      <div class="cutoff-cell">
        <div class="cutoff-name">🏆 Rank #1</div>
        <div class="cutoff-score">${fmtScore(cut?.top1_score)}</div>
        <div class="cutoff-gap">${gapLabel(u?.gap_to_top1, u?.rank ? u.rank - 1 : null)}</div>
      </div>
    </div>

    <div class="quota-row">
      <div class="quota-meta">
        <span>今日配额 <b>${q.used_today_utc}/${q.daily_limit}</b> · 剩 <b>${q.remaining_today}</b> 次${
    q.pending_count > 0 ? ` · ${q.pending_count} 评测中` : ""
  }</span>
        <span>${esc(q.reset_in_label)} 后重置</span>
      </div>
      <div class="progress-track">
        <div class="progress-fill ${fillCls}" style="width:${pctUsed}%"></div>
      </div>
    </div>

    ${
      c.cv_analysis.overfit_alert
        ? `<div class="banner banner-warn" style="padding:5px 8px;font-size:11px;">⚠️ ${esc(
            c.cv_analysis.overfit_alert
          )}</div>`
        : ""
    }

    <div class="card-actions">
      <button class="btn btn-sm btn-primary" data-act="fetch-lb" data-slug="${esc(c.slug)}" ${
        state.busy ? "disabled" : ""
      }>抓最新榜单</button>
      <button class="btn btn-sm" data-act="goto-lb" data-slug="${esc(c.slug)}">榜单 & Diff</button>
      <button class="btn btn-sm" data-act="goto-sub" data-slug="${esc(c.slug)}">提交 & CV</button>
      <button class="btn btn-sm" data-act="open-url" data-url="${esc(c.url)}">官网 ↗</button>
    </div>
  </div>`;
}

function renderOverviewTab(snap: OverviewSnapshot): string {
  const comps = snap.competitions;
  const medalCount = comps.filter((c) => {
    const m = c.latest_snapshot?.user?.medal;
    return m === "gold" || m === "silver" || m === "bronze";
  }).length;
  const goldCount = comps.filter((c) => c.latest_snapshot?.user?.medal === "gold").length;
  const totalRem = comps.reduce((acc, c) => acc + (c.quota?.remaining_today || 0), 0);
  const runningKernels = snap.kernels.filter((k) => k.status === "RUNNING").length;

  return `
    <div class="kpi-strip">
      <div class="kpi-box">
        <div class="kpi-label">关注比赛</div>
        <div class="kpi-val">${comps.length}</div>
        <div class="kpi-sub">${snap.workspace.csv_count} 份本地榜单可同步</div>
      </div>
      <div class="kpi-box">
        <div class="kpi-label">奖牌区</div>
        <div class="kpi-val">${medalCount} <span class="tiny">(🥇${goldCount})</span></div>
        <div class="kpi-sub">按 Kaggle 官方奖牌线计算</div>
      </div>
      <div class="kpi-box">
        <div class="kpi-label">今日剩余总配额</div>
        <div class="kpi-val">${totalRem}</div>
        <div class="kpi-sub">UTC 00:00 重置 (${esc(comps[0]?.quota?.reset_in_label || "—")})</div>
      </div>
      <div class="kpi-box">
        <div class="kpi-label">我的 Kernels</div>
        <div class="kpi-val">${snap.kernels.length}</div>
        <div class="kpi-sub">${runningKernels > 0 ? `${runningKernels} 运行中` : "可在 Kernels 页探测状态"}</div>
      </div>
    </div>

    ${
      comps.length === 0
        ? `<div class="card">
            <div class="card-title">还没有关注比赛</div>
            <div class="muted">可以一键扫描本地工作区自动导入，或在「Kernels & 设置」中手动添加比赛 slug。</div>
            <div class="card-actions">
              <button class="btn btn-primary" data-act="scan-ws" ${state.busy ? "disabled" : ""}>扫描并导入本地工作区</button>
              <button class="btn" data-act="switch-tab" data-tab="kernels">手动添加比赛</button>
            </div>
          </div>`
        : `<div class="comp-grid">${comps.map(renderCompCard).join("")}</div>`
    }
  `;
}

function renderCompSwitcher(snap: OverviewSnapshot): string {
  if (snap.competitions.length === 0) return "";
  return `<div class="comp-pills">
    ${snap.competitions
      .map(
        (c) =>
          `<button class="comp-pill ${c.slug === state.selectedSlug ? "active" : ""}" data-act="select-comp" data-slug="${esc(
            c.slug
          )}">${esc(c.label)}</button>`
      )
      .join("")}
  </div>`;
}

function renderLeaderboardTab(snap: OverviewSnapshot): string {
  const c = activeComp();
  if (!c) return `<div class="empty-chart">请先添加关注的比赛。</div>`;
  const ls = c.latest_snapshot;
  const diff = c.diff;

  let rows: LeaderboardRow[] = [];
  if (ls) {
    if (state.lbSlice === "around") rows = ls.around_user.length ? ls.around_user : ls.top_rows;
    else if (state.lbSlice === "gold") rows = ls.gold_zone_rows.length ? ls.gold_zone_rows : ls.top_rows;
    else rows = ls.top_rows;
  }

  const userTeam = ls?.user?.team_name;

  return `
    ${renderCompSwitcher(snap)}

    <div class="card">
      <div class="section-title">
        <span>${esc(c.label)} · 榜单趋势 (${c.snapshot_count} 份快照)</span>
        <div style="display:flex;gap:6px;">
          <button class="btn btn-sm btn-primary" data-act="fetch-lb" data-slug="${esc(c.slug)}" ${
            state.busy ? "disabled" : ""
          }>抓最新全量榜单</button>
          <button class="btn btn-sm" data-act="open-url" data-url="${esc(c.url)}/leaderboard">Kaggle 榜单 ↗</button>
        </div>
      </div>

      ${renderTrendChart(c.trend, c.direction)}

      ${
        diff
          ? `<div class="kpi-strip">
              <div class="kpi-box">
                <div class="kpi-label">排名变化 (vs 上次)</div>
                <div class="kpi-val" style="color:${
                  (diff.rank_delta ?? 0) > 0 ? "var(--ok)" : (diff.rank_delta ?? 0) < 0 ? "var(--danger)" : "inherit"
                }">${
              diff.rank_delta !== null
                ? `${diff.rank_delta > 0 ? "▲ +" : diff.rank_delta < 0 ? "▼ " : ""}${diff.rank_delta}`
                : "—"
            }</div>
                <div class="kpi-sub">${fmtTime(diff.prev_captured_at)} → ${fmtTime(diff.curr_captured_at)}</div>
              </div>
              <div class="kpi-box">
                <div class="kpi-label">我的分数变动</div>
                <div class="kpi-val">${diff.score_delta !== null ? (diff.score_delta > 0 ? "+" : "") + fmtScore(diff.score_delta) : "—"}</div>
                <div class="kpi-sub">${diff.score_improved === true ? "分数提升 ✓" : diff.score_improved === false ? "无提升" : "—"}</div>
              </div>
              <div class="kpi-box">
                <div class="kpi-label">金牌线内卷度</div>
                <div class="kpi-val">${
                  diff.gold_score_delta !== null
                    ? (diff.gold_score_delta > 0 ? "+" : "") + fmtScore(diff.gold_score_delta)
                    : "—"
                }</div>
                <div class="kpi-sub">${diff.gold_harder ? "金线变卷了 ⚠️" : "金线稳定"}</div>
              </div>
              <div class="kpi-box">
                <div class="kpi-label">参赛总队伍变化</div>
                <div class="kpi-val">${diff.teams_delta >= 0 ? "+" : ""}${diff.teams_delta}</div>
                <div class="kpi-sub">当前 ${ls?.total_teams ?? 0} 队</div>
              </div>
            </div>`
          : `<div class="tiny">有 2 份及以上快照后自动计算 Diff（排名变动、金牌线内卷幅度与附近对手变动）。</div>`
      }
    </div>

    <div class="card">
      <div class="section-title">
        <span>关键区间榜单</span>
        <div class="sub-tabs">
          <button class="btn btn-sm ${state.lbSlice === "around" ? "btn-primary" : ""}" data-act="lb-slice" data-slice="around">我的附近</button>
          <button class="btn btn-sm ${state.lbSlice === "gold" ? "btn-primary" : ""}" data-act="lb-slice" data-slice="gold">金牌线</button>
          <button class="btn btn-sm ${state.lbSlice === "top" ? "btn-primary" : ""}" data-act="lb-slice" data-slice="top">Top 10</button>
        </div>
      </div>

      ${
        rows.length === 0
          ? `<div class="empty-chart">暂无榜单数据，点击上方「抓最新全量榜单」立即获取。</div>`
          : `<div class="table-wrap">
              <table>
                <thead>
                  <tr><th>Rank</th><th>Team</th><th>Score</th><th>Subs</th><th>最近提交</th></tr>
                </thead>
                <tbody>
                  ${rows
                    .map((r) => {
                      const isMe = userTeam && r.team_name === userTeam;
                      return `<tr class="${isMe ? "highlight-row" : ""}">
                        <td class="mono">#${r.rank}</td>
                        <td>${esc(r.team_name)}${isMe ? ' <span class="pill pill-accent">你</span>' : ""}</td>
                        <td class="mono">${fmtScore(r.score)}</td>
                        <td class="mono">${r.submission_count}</td>
                        <td class="tiny">${esc(r.last_submission_date.slice(0, 16))}</td>
                      </tr>`;
                    })
                    .join("")}
                </tbody>
              </table>
            </div>`
      }
    </div>
  `;
}

function renderSubmissionsTab(snap: OverviewSnapshot): string {
  const c = activeComp();
  if (!c) return `<div class="empty-chart">请先添加关注的比赛。</div>`;
  const cv = c.cv_analysis;

  return `
    ${renderCompSwitcher(snap)}

    <div class="card">
      <div class="section-title">
        <span>CV vs LB 相关性 & 过拟合追踪</span>
        <span class="tiny">${cv.paired_entries} 组已配对 · r = ${cv.pearson_r ?? "—"} · 均差(LB-CV) = ${
          cv.mean_gap !== null ? fmtScore(cv.mean_gap) : "—"
        }</span>
      </div>

      ${
        cv.overfit_alert
          ? `<div class="banner banner-warn">⚠️ ${esc(cv.overfit_alert)}</div>`
          : ""
      }

      ${renderCvLbScatter(c.cv_logs)}

      <form id="cv-form" class="form-grid">
        <div class="field">
          <label>实验名称 *</label>
          <input class="input" name="experiment" placeholder="例: q4b_lora24_fold5" value="${esc(
            state.cvDraft.experiment
          )}" required />
        </div>
        <div class="field">
          <label>本地 CV 分数 *</label>
          <input class="input" name="cv_score" type="number" step="any" placeholder="例: 0.9125" value="${esc(
            state.cvDraft.cv_score
          )}" required />
        </div>
        <div class="field">
          <label>Public LB 分数</label>
          <input class="input" name="lb_score" type="number" step="any" placeholder="可后补" value="${esc(
            state.cvDraft.lb_score
          )}" />
        </div>
        <div class="field">
          <label>算力来源</label>
          <select class="select" name="compute_source">
            ${["colab-a100", "colab-l4", "colab-t4", "kaggle-gpu", "local"]
              .map(
                (src) =>
                  `<option value="${src}" ${
                    state.cvDraft.compute_source === src ? "selected" : ""
                  }>${src}</option>`
              )
              .join("")}
          </select>
        </div>
        <div class="field">
          <label>备注 / 改动</label>
          <input class="input" name="notes" placeholder="特征/种子/融合权重..." value="${esc(
            state.cvDraft.notes
          )}" />
        </div>
        <div class="field" style="justify-content:flex-end;">
          <label>&nbsp;</label>
          <button type="submit" class="btn btn-primary" ${state.busy ? "disabled" : ""}>+ 记录实验</button>
        </div>
      </form>

      ${
        c.cv_logs.length > 0
          ? `<div class="table-wrap">
              <table>
                <thead>
                  <tr><th>实验</th><th>CV</th><th>LB</th><th>LB-CV</th><th>算力</th><th>备注</th><th></th></tr>
                </thead>
                <tbody>
                  ${c.cv_logs
                    .map((l) => {
                      const gap = l.lb_score !== null ? l.lb_score - l.cv_score : null;
                      return `<tr>
                        <td><b>${esc(l.experiment)}</b><div class="tiny">${fmtTime(l.timestamp)}</div></td>
                        <td class="mono">${fmtScore(l.cv_score)}</td>
                        <td class="mono">${fmtScore(l.lb_score)}</td>
                        <td class="mono">${gap !== null ? (gap > 0 ? "+" : "") + fmtScore(gap) : "—"}</td>
                        <td><span class="pill pill-none">${esc(l.compute_source || "—")}</span></td>
                        <td class="tiny">${esc(l.notes)}</td>
                        <td><button class="btn btn-sm btn-danger" data-act="del-cv" data-id="${esc(l.id)}">删</button></td>
                      </tr>`;
                    })
                    .join("")}
                </tbody>
              </table>
            </div>`
          : ""
      }
    </div>

    <div class="card">
      <div class="section-title">
        <span>最近提交 (${c.submissions.length}) · 今日 UTC ${c.quota.used_today_utc}/${c.quota.daily_limit}</span>
        <span class="tiny">点击「记 CV」可把该提交 LB 分一键带入上方表单</span>
      </div>
      ${
        c.submissions.length === 0
          ? `<div class="empty-chart">暂无提交记录。</div>`
          : `<div class="table-wrap">
              <table>
                <thead>
                  <tr><th>状态</th><th>时间</th><th>Public</th><th>文件名 & 说明</th><th>操作</th></tr>
                </thead>
                <tbody>
                  ${c.submissions
                    .map(
                      (s: SubmissionItem) => `<tr>
                        <td>${statusPill(s.status)}</td>
                        <td class="tiny mono">${fmtTime(s.date)}</td>
                        <td class="mono"><b>${fmtScore(s.public_score)}</b></td>
                        <td>
                          <div class="mono" style="font-size:11.5px;">${esc(s.file_name)}</div>
                          <div class="tiny">${esc(s.description.slice(0, 100))}</div>
                          ${
                            s.error_description
                              ? `<div class="tiny" style="color:var(--danger)">${esc(s.error_description)}</div>`
                              : ""
                          }
                        </td>
                        <td>
                          <button class="btn btn-sm" data-act="prefill-cv" data-ref="${esc(s.ref)}" data-lb="${esc(
                            s.public_score || ""
                          )}" data-name="${esc(s.file_name)}">记 CV</button>
                        </td>
                      </tr>`
                    )
                    .join("")}
                </tbody>
              </table>
            </div>`
      }
    </div>
  `;
}

function renderKernelsTab(snap: OverviewSnapshot): string {
  const watchedSet = new Set(snap.watched_kernels || []);
  const sortedKernels = [...snap.kernels].sort((a, b) => {
    const ap = watchedSet.has(a.ref) ? 0 : 1;
    const bp = watchedSet.has(b.ref) ? 0 : 1;
    return ap - bp;
  });

  return `
    <div class="card">
      <div class="section-title">
        <span>我的 Kaggle Kernels (${sortedKernels.length})</span>
        <button class="btn btn-sm btn-primary" data-act="probe-kernels" ${
          state.busy ? "disabled" : ""
        }>批量探测前 6 个实时状态</button>
      </div>
      ${
        sortedKernels.length === 0
          ? `<div class="empty-chart">暂未拉取到远端 Kernel。</div>`
          : `<div class="kernel-list">
              ${sortedKernels
                .map((k) => {
                  const pinned = watchedSet.has(k.ref);
                  return `<div class="kernel-item">
                    <div style="min-width:0;flex:1;">
                      <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                        ${statusPill(k.status)}
                        <b>${esc(k.title)}</b>
                        ${pinned ? `<span class="pill pill-gold">置顶</span>` : ""}
                      </div>
                      <div class="tiny mono">${esc(k.ref)} · 上次运行 ${fmtTime(k.last_run_time)}</div>
                      ${
                        k.failure_message
                          ? `<div class="tiny" style="color:var(--danger);margin-top:2px;">❌ ${esc(
                              k.failure_message
                            )}</div>`
                          : ""
                      }
                    </div>
                    <div style="display:flex;gap:5px;flex-wrap:wrap;">
                      <button class="btn btn-sm" data-act="probe-one-kernel" data-ref="${esc(k.ref)}" ${
                        state.busy ? "disabled" : ""
                      }>查状态</button>
                      <button class="btn btn-sm" data-act="pin-kernel" data-ref="${esc(k.ref)}">${
                        pinned ? "取消置顶" : "置顶"
                      }</button>
                      <button class="btn btn-sm" data-act="copy-text" data-text="kaggle kernels output ${esc(
                        k.ref
                      )} -p ./out">复制拉取</button>
                      <button class="btn btn-sm" data-act="open-url" data-url="${esc(k.url)}">打开 ↗</button>
                    </div>
                  </div>`;
                })
                .join("")}
            </div>`
      }
    </div>

    <div class="card">
      <div class="section-title">
        <span>关注比赛管理</span>
      </div>
      <form id="watch-form" class="form-grid">
        <div class="field">
          <label>比赛 Slug 或链接 *</label>
          <input class="input" name="slug" placeholder="例: santa-2026" value="${esc(
            state.watchDraft.slug
          )}" required />
        </div>
        <div class="field">
          <label>显示简称</label>
          <input class="input" name="label" placeholder="可选" value="${esc(state.watchDraft.label)}" />
        </div>
        <div class="field">
          <label>评分方向</label>
          <select class="select" name="direction">
            <option value="auto" ${state.watchDraft.direction === "auto" ? "selected" : ""}>自动识别</option>
            <option value="higher" ${state.watchDraft.direction === "higher" ? "selected" : ""}>越高越好</option>
            <option value="lower" ${state.watchDraft.direction === "lower" ? "selected" : ""}>越低越好</option>
          </select>
        </div>
        <div class="field">
          <label>每日提交上限</label>
          <input class="input" name="daily_limit" type="number" min="1" max="200" value="${esc(
            state.watchDraft.daily_limit
          )}" />
        </div>
        <div class="field" style="justify-content:flex-end;">
          <label>&nbsp;</label>
          <button type="submit" class="btn btn-primary" ${state.busy ? "disabled" : ""}>+ 添加 / 更新</button>
        </div>
      </form>

      ${
        snap.competitions.length > 0
          ? `<div class="table-wrap">
              <table>
                <thead><tr><th>比赛</th><th>方向</th><th>每日上限</th><th>快照数</th><th>操作</th></tr></thead>
                <tbody>
                  ${snap.competitions
                    .map(
                      (c) => `<tr>
                        <td><b>${esc(c.label)}</b> <span class="tiny mono">(${esc(c.slug)})</span></td>
                        <td>${c.direction === "lower" ? "越低越好 ↓" : "越高越好 ↑"}</td>
                        <td class="mono">${c.daily_limit}</td>
                        <td class="mono">${c.snapshot_count}</td>
                        <td><button class="btn btn-sm btn-danger" data-act="unwatch" data-slug="${esc(
                          c.slug
                        )}">移除</button></td>
                      </tr>`
                    )
                    .join("")}
                </tbody>
              </table>
            </div>`
          : ""
      }
    </div>

    <div class="card">
      <div class="section-title">
        <span>本地 Kaggle 工作区同步</span>
        <span class="tiny">${
          snap.workspace.exists
            ? `已识别 ${snap.workspace.csv_count} 份榜单 CSV · ${snap.workspace.local_kernel_count} 个本地 Kernel`
            : "路径未找到"
        }</span>
      </div>
      <div style="display:flex;gap:6px;flex-wrap:wrap;">
        <input class="input" id="ws-dir-input" style="flex:1;min-width:220px;" value="${esc(
          state.workspaceDraft || snap.preferences.workspace_dir
        )}" placeholder="/path/to/your/kaggle-workspace" />
        <button class="btn btn-primary" data-act="scan-ws" ${state.busy ? "disabled" : ""}>扫描并导入快照</button>
      </div>
    </div>
  `;
}

function render() {
  const root = document.getElementById("app");
  if (!root) return;
  const snap = state.snapshot;

  if (!snap) {
    root.innerHTML = `<div class="shell"><div class="card"><div class="card-title">正在加载 Kaggle Cockpit...</div><div class="muted">正在连接本地 Kaggle 认证并读取关注比赛与榜单快照。</div></div></div>`;
    return;
  }

  const pollSec = snap.preferences?.poll_interval_seconds ?? 60;
  const lbSyncSec = snap.preferences?.lb_sync_interval_seconds ?? 900;
  const autoSync = snap.auto_sync;
  const syncBadge = autoSync?.rate_limited_until
    ? `<span class="pill pill-danger">限流冷却中</span>`
    : autoSync?.in_progress
      ? `<span class="pill pill-accent">后台同步中</span>`
      : autoSync?.enabled !== false && lbSyncSec > 0
        ? `<span class="pill pill-ok">自动同步开</span>`
        : `<span class="pill pill-none">仅手动</span>`;

  let bodyHtml = "";
  if (state.tab === "overview") bodyHtml = renderOverviewTab(snap);
  else if (state.tab === "leaderboard") bodyHtml = renderLeaderboardTab(snap);
  else if (state.tab === "submissions") bodyHtml = renderSubmissionsTab(snap);
  else bodyHtml = renderKernelsTab(snap);

  root.innerHTML = `
  <div class="shell">
    <div class="topbar">
      <div class="brand">
        <div class="brand-mark">K</div>
        <div>
          <div class="brand-title">Kaggle Cockpit</div>
          <div class="brand-sub">
            ${
              snap.auth.authenticated
                ? `<span class="pill pill-ok">@${esc(snap.auth.username)}</span>`
                : `<span class="pill pill-danger">未认证</span>`
            }
            <span>更新于 ${fmtTime(snap.updated_at)}</span>
            ${syncBadge}
            ${state.busy ? `<span class="pill pill-accent">⏳ ${esc(state.busyLabel)}</span>` : ""}
          </div>
        </div>
      </div>

      <div class="top-actions">
        <select class="select" id="poll-select" title="界面自动读取缓存间隔（零 API 消耗）">
          <option value="0" ${pollSec === 0 ? "selected" : ""}>界面手动</option>
          <option value="30" ${pollSec === 30 ? "selected" : ""}>界面 30s</option>
          <option value="60" ${pollSec === 60 ? "selected" : ""}>界面 60s</option>
          <option value="120" ${pollSec === 120 ? "selected" : ""}>界面 2m</option>
        </select>
        <select class="select" id="lb-sync-select" title="后台自动抓取全量榜单间隔（成绩变化时也会立即自动抓）">
          <option value="0" ${lbSyncSec === 0 ? "selected" : ""}>榜单手动</option>
          <option value="300" ${lbSyncSec === 300 ? "selected" : ""}>榜单 5m</option>
          <option value="900" ${lbSyncSec === 900 ? "selected" : ""}>榜单 15m</option>
          <option value="1800" ${lbSyncSec === 1800 ? "selected" : ""}>榜单 30m</option>
          <option value="3600" ${lbSyncSec === 3600 ? "selected" : ""}>榜单 60m</option>
        </select>
        <button class="btn" data-act="sync-all-lbs" ${state.busy ? "disabled" : ""}>抓全部榜单</button>
        <button class="btn" data-act="scan-ws" ${state.busy ? "disabled" : ""}>导入本地快照</button>
        <button class="btn btn-primary" data-act="refresh-all" ${state.busy ? "disabled" : ""}>刷新</button>
      </div>
    </div>

    ${
      !snap.auth.authenticated
        ? `<div class="banner banner-danger">⚠️ Kaggle 未认证：${esc(
            snap.auth.error || "请配置 ~/.kaggle/access_token 或 kaggle.json"
          )}</div>`
        : ""
    }

    ${
      snap.warnings.length > 0
        ? `<div class="banner banner-warn">⚠️ 部分在线刷新回退到了本地缓存：${esc(snap.warnings[0])}</div>`
        : ""
    }

    <div class="tabs">
      <button class="tab-btn ${state.tab === "overview" ? "active" : ""}" data-act="switch-tab" data-tab="overview">总览</button>
      <button class="tab-btn ${state.tab === "leaderboard" ? "active" : ""}" data-act="switch-tab" data-tab="leaderboard">榜单 & Diff</button>
      <button class="tab-btn ${state.tab === "submissions" ? "active" : ""}" data-act="switch-tab" data-tab="submissions">提交 & CV/LB</button>
      <button class="tab-btn ${state.tab === "kernels" ? "active" : ""}" data-act="switch-tab" data-tab="kernels">Kernels & 设置</button>
    </div>

    ${bodyHtml}
  </div>
  ${
    state.toast
      ? `<div class="toast ${state.toast.kind}">${esc(state.toast.msg)}</div>`
      : ""
  }
  `;

  bindEvents();
}

function bindEvents() {
  document.querySelectorAll<HTMLElement>("[data-act]").forEach((el) => {
    el.addEventListener("click", () => {
      const act = el.dataset.act;
      if (act === "switch-tab") {
        state.tab = (el.dataset.tab as TabId) || "overview";
        render();
      } else if (act === "select-comp") {
        state.selectedSlug = el.dataset.slug || "";
        render();
      } else if (act === "goto-lb") {
        state.selectedSlug = el.dataset.slug || "";
        state.tab = "leaderboard";
        render();
      } else if (act === "goto-sub") {
        state.selectedSlug = el.dataset.slug || "";
        state.tab = "submissions";
        render();
      } else if (act === "lb-slice") {
        state.lbSlice = (el.dataset.slice as LbSlice) || "around";
        render();
      } else if (act === "open-url") {
        openExternal(el.dataset.url || "");
      } else if (act === "copy-text") {
        copyText(el.dataset.text || "");
      } else if (act === "refresh-all") {
        void callTool(
          "get_kaggle_overview",
          { competition: state.selectedSlug, refresh_live: true },
          "正在刷新 Kaggle 实时数据..."
        );
      } else if (act === "sync-all-lbs") {
        void callTool(
          "app_sync_all_leaderboards",
          {},
          "正在顺序抓取全部关注比赛榜单..."
        );
      } else if (act === "fetch-lb") {
        const slug = el.dataset.slug || state.selectedSlug;
        if (slug) {
          void callTool(
            "fetch_leaderboard_snapshot",
            { competition: slug },
            `正在抓取 ${slug} 全量榜单...`
          );
        }
      } else if (act === "scan-ws") {
        const inputEl = document.getElementById("ws-dir-input") as HTMLInputElement | null;
        const dir = inputEl ? inputEl.value.trim() : state.workspaceDraft;
        state.workspaceDraft = dir;
        void callTool(
          "scan_local_workspace",
          { workspace_dir: dir, import_snapshots: true },
          "正在扫描并导入本地工作区..."
        );
      } else if (act === "probe-kernels") {
        const refs = (state.snapshot?.kernels || []).slice(0, 6).map((k) => k.ref);
        void callTool(
          "app_check_kernel_statuses",
          { kernel_refs: refs },
          "正在批量探测 Kernel 状态..."
        );
      } else if (act === "probe-one-kernel") {
        const ref = el.dataset.ref || "";
        if (ref) {
          void callTool(
            "app_check_kernel_statuses",
            { kernel_refs: [ref] },
            `正在查询 ${ref} 状态...`
          );
        }
      } else if (act === "pin-kernel") {
        const ref = el.dataset.ref || "";
        if (ref) {
          void callTool("app_update_settings", { toggle_watched_kernel: ref }, "更新置顶...");
        }
      } else if (act === "unwatch") {
        const slug = el.dataset.slug || "";
        if (slug) {
          void callTool(
            "watch_competition",
            { slug, action: "remove" },
            `正在移除 ${slug}...`
          );
        }
      } else if (act === "del-cv") {
        const id = el.dataset.id || "";
        if (id) {
          void callTool("delete_cv_experiment", { entry_id: id }, "删除记录中...");
        }
      } else if (act === "prefill-cv") {
        state.cvDraft.submission_ref = el.dataset.ref || "";
        state.cvDraft.lb_score = el.dataset.lb || "";
        if (!state.cvDraft.experiment) {
          state.cvDraft.experiment = (el.dataset.name || "").replace(/\.csv$/i, "");
        }
        showToast("已将 LB 分数填入上方 CV 记录表单", "info");
        render();
      }
    });
  });

  const pollSel = document.getElementById("poll-select") as HTMLSelectElement | null;
  pollSel?.addEventListener("change", () => {
    const val = Number(pollSel.value);
    void callTool("app_update_settings", { poll_interval_seconds: val }, "保存界面刷新间隔...");
  });

  const lbSyncSel = document.getElementById("lb-sync-select") as HTMLSelectElement | null;
  lbSyncSel?.addEventListener("change", () => {
    const val = Number(lbSyncSel.value);
    void callTool(
      "app_update_settings",
      { lb_sync_interval_seconds: val, auto_sync_enabled: val > 0 },
      "保存榜单同步间隔..."
    );
  });

  const cvForm = document.getElementById("cv-form") as HTMLFormElement | null;
  cvForm?.addEventListener("submit", (e) => {
    e.preventDefault();
    const fd = new FormData(cvForm);
    const experiment = String(fd.get("experiment") || "").trim();
    const cvStr = String(fd.get("cv_score") || "").trim();
    const lbStr = String(fd.get("lb_score") || "").trim();
    const compute_source = String(fd.get("compute_source") || "").trim();
    const notes = String(fd.get("notes") || "").trim();
    if (!experiment || !cvStr) return;

    const payload: Record<string, unknown> = {
      competition: state.selectedSlug,
      experiment,
      cv_score: Number(cvStr),
      submission_ref: state.cvDraft.submission_ref,
      compute_source,
      notes,
    };
    if (lbStr) payload.lb_score = Number(lbStr);

    state.cvDraft = {
      experiment: "",
      cv_score: "",
      lb_score: "",
      submission_ref: "",
      compute_source,
      notes: "",
    };
    void callTool("log_cv_experiment", payload, "正在保存实验记录...");
  });

  const watchForm = document.getElementById("watch-form") as HTMLFormElement | null;
  watchForm?.addEventListener("submit", (e) => {
    e.preventDefault();
    const fd = new FormData(watchForm);
    const slug = String(fd.get("slug") || "").trim();
    if (!slug) return;
    const label = String(fd.get("label") || "").trim();
    const direction = String(fd.get("direction") || "auto");
    const daily_limit = Number(fd.get("daily_limit") || 5);
    state.watchDraft = {
      slug: "",
      label: "",
      direction: "auto",
      daily_limit: "5",
      target_medal: "gold",
    };
    void callTool(
      "watch_competition",
      { slug, action: "add", label, direction, daily_limit },
      `正在添加比赛 ${slug}...`
    );
  });
}

/* ---------- Bootstrap MCP App ---------- */

app.ontoolinput = () => {
  if (!state.snapshot) render();
};

app.ontoolresult = (result) => {
  if (result.structuredContent) {
    applySnapshot(result.structuredContent as unknown as OverviewSnapshot);
  }
};

app.onhostcontextchanged = (ctx) => {
  if (ctx.theme) applyDocumentTheme(ctx.theme);
  if (ctx.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
};

async function init() {
  render();
  await app.connect();
  const ctx = app.getHostContext();
  if (ctx?.theme) applyDocumentTheme(ctx.theme);
  if (ctx?.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
}

void init();
