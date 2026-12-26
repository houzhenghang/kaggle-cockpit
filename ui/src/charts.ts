import type { CvLogEntry, TrendPoint } from "./types.js";

function fmtNum(v: number): string {
  if (Math.abs(v) >= 10000) return v.toLocaleString("en-US", { maximumFractionDigits: 0 });
  if (Math.abs(v) >= 1000) return v.toLocaleString("en-US", { maximumFractionDigits: 1 });
  if (Math.abs(v) >= 10) return v.toFixed(3).replace(/\.?0+$/, "");
  return v.toFixed(5).replace(/\.?0+$/, "");
}

function shortDate(iso: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(5, 16);
  const mm = String(d.getMonth() + 1).padStart(2, "0");
  const dd = String(d.getDate()).padStart(2, "0");
  const hh = String(d.getHours()).padStart(2, "0");
  const mi = String(d.getMinutes()).padStart(2, "0");
  return `${mm}-${dd} ${hh}:${mi}`;
}

export function renderTrendChart(
  trend: TrendPoint[],
  direction: "higher" | "lower"
): string {
  const pts = trend.filter((p) => p.score !== null || p.gold_score !== null);
  if (pts.length === 0) {
    return `<div class="empty-chart">暂无历史榜单快照。点击上方「抓最新榜单」或「导入本地快照」即可生成趋势曲线。</div>`;
  }

  const W = 560;
  const H = 175;
  const padR = 16;
  const padT = 18;
  const padB = 30;
  const plotH = H - padT - padB;

  const vals: number[] = [];
  for (const p of pts) {
    if (p.score !== null) vals.push(p.score);
    if (p.gold_score !== null) vals.push(p.gold_score);
  }
  let minV = Math.min(...vals);
  let maxV = Math.max(...vals);
  if (Math.abs(maxV - minV) < 1e-9) {
    const bump = Math.abs(minV) * 0.02 || 1;
    minV -= bump;
    maxV += bump;
  } else {
    const margin = (maxV - minV) * 0.14;
    minV -= margin;
    maxV += margin;
  }

  const ticks = [0, 0.5, 1].map((f) => {
    const v = direction === "lower" ? minV + f * (maxV - minV) : maxV - f * (maxV - minV);
    const y = padT + f * plotH;
    return { y, label: fmtNum(v) };
  });
  const maxTickLen = Math.max(...ticks.map((t) => t.label.length), 6);
  const padL = Math.max(70, maxTickLen * 7 + 16);
  const plotW = W - padL - padR;

  const xOf = (i: number) =>
    pts.length === 1 ? padL + plotW / 2 : padL + (i / (pts.length - 1)) * plotW;

  // For lower-is-better, invert Y so BETTER score is always visually HIGHER!
  const yOf = (v: number) => {
    const t = (v - minV) / (maxV - minV);
    return direction === "lower" ? padT + t * plotH : padT + (1 - t) * plotH;
  };

  const userCoords = pts
    .map((p, i) => (p.score !== null ? { x: xOf(i), y: yOf(p.score), p } : null))
    .filter((x): x is { x: number; y: number; p: TrendPoint } => x !== null);

  const goldCoords = pts
    .map((p, i) => (p.gold_score !== null ? { x: xOf(i), y: yOf(p.gold_score), p } : null))
    .filter((x): x is { x: number; y: number; p: TrendPoint } => x !== null);

  const pathOf = (arr: Array<{ x: number; y: number }>) =>
    arr.map((c, idx) => `${idx === 0 ? "M" : "L"}${c.x.toFixed(1)},${c.y.toFixed(1)}`).join(" ");

  const firstLabel = shortDate(pts[0].captured_at);
  const lastLabel = shortDate(pts[pts.length - 1].captured_at);

  return `
  <div class="chart-wrap">
    <div class="chart-legend">
      <span><i class="dot dot-user"></i>我的分数</span>
      <span><i class="dot dot-gold"></i>金牌线</span>
      <span class="chart-hint">${direction === "lower" ? "越靠上越优（分数越低越好）" : "越靠上越优（分数越高越好）"}</span>
    </div>
    <svg viewBox="0 0 ${W} ${H}" class="svg-chart" role="img" aria-label="Leaderboard trend">
      ${ticks
        .map(
          (t) => `
        <line x1="${padL}" y1="${t.y.toFixed(1)}" x2="${W - padR}" y2="${t.y.toFixed(1)}" class="chart-grid"/>
        <text x="${padL - 6}" y="${(t.y + 3.5).toFixed(1)}" text-anchor="end" class="chart-axis">${t.label}</text>
      `
        )
        .join("")}
      ${
        goldCoords.length > 1
          ? `<path d="${pathOf(goldCoords)}" fill="none" stroke="#f59e0b" stroke-width="2" stroke-dasharray="5 4"/>`
          : ""
      }
      ${goldCoords
        .map(
          (c) =>
            `<circle cx="${c.x.toFixed(1)}" cy="${c.y.toFixed(1)}" r="3.5" fill="#f59e0b"><title>金线 ${fmtNum(
              c.p.gold_score!
            )} (${shortDate(c.p.captured_at)})</title></circle>`
        )
        .join("")}
      ${
        userCoords.length > 1
          ? `<path d="${pathOf(userCoords)}" fill="none" stroke="#0ea5e9" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/>`
          : ""
      }
      ${userCoords
        .map(
          (c) =>
            `<circle cx="${c.x.toFixed(1)}" cy="${c.y.toFixed(1)}" r="4.5" fill="#0ea5e9" stroke="var(--bg-primary)" stroke-width="1.5"><title>我的分数 ${fmtNum(
              c.p.score!
            )} (#${c.p.rank ?? "-"}) · ${shortDate(c.p.captured_at)}</title></circle>`
        )
        .join("")}
      <text x="${padL}" y="${H - 8}" text-anchor="start" class="chart-axis">${firstLabel}</text>
      ${
        pts.length > 1
          ? `<text x="${W - padR}" y="${H - 8}" text-anchor="end" class="chart-axis">${lastLabel}</text>`
          : ""
      }
    </svg>
  </div>`;
}

export function renderCvLbScatter(logs: CvLogEntry[]): string {
  const paired = logs.filter((l) => l.lb_score !== null);
  if (paired.length === 0) {
    return `<div class="empty-chart">记录至少 1 条同时含 CV 与 LB 分数的实验后，这里会绘制 CV vs LB 散点图并检测过拟合。</div>`;
  }

  const W = 440;
  const H = 160;
  const padL = 60;
  const padR = 16;
  const padT = 14;
  const padB = 28;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;

  const cvs = paired.map((p) => p.cv_score);
  const lbs = paired.map((p) => p.lb_score as number);

  const expand = (arr: number[]) => {
    let lo = Math.min(...arr);
    let hi = Math.max(...arr);
    if (Math.abs(hi - lo) < 1e-9) {
      const b = Math.abs(lo) * 0.02 || 1;
      return [lo - b, hi + b];
    }
    const m = (hi - lo) * 0.14;
    return [lo - m, hi + m];
  };

  const [minX, maxX] = expand(cvs);
  const [minY, maxY] = expand(lbs);

  const xOf = (v: number) => padL + ((v - minX) / (maxX - minX)) * plotW;
  const yOf = (v: number) => padT + (1 - (v - minY) / (maxY - minY)) * plotH;

  return `
  <div class="chart-wrap">
    <svg viewBox="0 0 ${W} ${H}" class="svg-chart" role="img" aria-label="CV vs LB scatter">
      <line x1="${padL}" y1="${padT}" x2="${padL}" y2="${H - padB}" class="chart-grid"/>
      <line x1="${padL}" y1="${H - padB}" x2="${W - padR}" y2="${H - padB}" class="chart-grid"/>
      <text x="${padL - 6}" y="${padT + 4}" text-anchor="end" class="chart-axis">${fmtNum(maxY)}</text>
      <text x="${padL - 6}" y="${H - padB}" text-anchor="end" class="chart-axis">${fmtNum(minY)}</text>
      <text x="${padL}" y="${H - 8}" text-anchor="start" class="chart-axis">CV ${fmtNum(minX)}</text>
      <text x="${W - padR}" y="${H - 8}" text-anchor="end" class="chart-axis">CV ${fmtNum(maxX)}</text>
      ${paired
        .map((p, idx) => {
          const cx = xOf(p.cv_score);
          const cy = yOf(p.lb_score as number);
          const isLatest = idx === 0;
          return `<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="${isLatest ? 5.5 : 4}" fill="${
            isLatest ? "#f59e0b" : "#0ea5e9"
          }" stroke="var(--bg-primary)" stroke-width="1.5"><title>${p.experiment}: CV=${p.cv_score}, LB=${
            p.lb_score
          }</title></circle>`;
        })
        .join("")}
    </svg>
  </div>`;
}
