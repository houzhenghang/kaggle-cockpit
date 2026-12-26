export interface AuthInfo {
  authenticated: boolean;
  username: string;
  auth_method: string;
  config_dir: string;
  error: string | null;
}

export interface CompetitionMeta {
  slug: string;
  ref: string;
  title: string;
  category: string;
  reward: string;
  deadline: string;
  days_left: number | null;
  team_count: number;
  user_has_entered: boolean;
  user_rank: number | null;
  evaluation_metric: string;
  max_daily_submissions: number | null;
  fetched_at: string;
}

export interface DailyQuota {
  daily_limit: number;
  used_today_utc: number;
  error_today_utc: number;
  remaining_today: number;
  pending_count: number;
  next_reset_utc: string;
  reset_in_seconds: number;
  reset_in_label: string;
}

export interface SubmissionItem {
  ref: string;
  file_name: string;
  date: string;
  description: string;
  status: string;
  public_score: string | null;
  private_score: string | null;
  error_description: string | null;
}

export interface LeaderboardRow {
  rank: number;
  team_id: string;
  team_name: string;
  score: number;
  submission_count: number;
  last_submission_date: string;
  members: string;
}

export interface LeaderboardSnapshot {
  captured_at: string;
  source: string;
  source_file: string;
  total_teams: number;
  direction: "higher" | "lower";
  cutoffs: {
    top1_score: number | null;
    gold_rank: number;
    gold_score: number | null;
    silver_rank: number;
    silver_score: number | null;
    bronze_rank: number;
    bronze_score: number | null;
  };
  user: {
    found: boolean;
    username: string;
    team_name: string | null;
    rank: number | null;
    score: number | null;
    percentile: number | null;
    medal: "gold" | "silver" | "bronze" | "none";
    submission_count: number | null;
    last_submission_date: string | null;
    gap_to_top1: number | null;
    gap_to_gold: number | null;
    gap_to_silver: number | null;
    gap_to_bronze: number | null;
    ranks_to_gold: number | null;
    ranks_to_silver: number | null;
    ranks_to_bronze: number | null;
  };
  top_rows: LeaderboardRow[];
  gold_zone_rows: LeaderboardRow[];
  around_user: LeaderboardRow[];
}

export interface SnapshotDiff {
  prev_captured_at: string;
  curr_captured_at: string;
  direction: "higher" | "lower";
  rank_delta: number | null;
  score_delta: number | null;
  score_improved: boolean | null;
  gold_score_delta: number | null;
  gold_harder: boolean | null;
  top1_delta: number | null;
  teams_delta: number;
  nearby_movers: Array<{
    team_name: string;
    rank: number;
    prev_rank: number;
    rank_delta: number;
    score: number;
  }>;
}

export interface TrendPoint {
  captured_at: string;
  source: string;
  total_teams: number;
  rank: number | null;
  score: number | null;
  medal: string | null;
  gold_score: number | null;
  gold_rank: number | null;
  silver_score: number | null;
  bronze_score: number | null;
  top1_score: number | null;
}

export interface CvLogEntry {
  id: string;
  competition: string;
  timestamp: string;
  experiment: string;
  cv_score: number;
  lb_score: number | null;
  submission_ref: string;
  compute_source: string;
  notes: string;
  tags?: string[];
}

export interface CvAnalysis {
  total_entries: number;
  paired_entries: number;
  pearson_r: number | null;
  mean_gap: number | null;
  latest_gap: number | null;
  overfit_alert: string | null;
}

export interface CompetitionView {
  slug: string;
  label: string;
  url: string;
  direction: "higher" | "lower";
  direction_config: "auto" | "higher" | "lower";
  daily_limit: number;
  target_medal: "gold" | "silver" | "bronze";
  notes: string;
  meta: CompetitionMeta | null;
  quota: DailyQuota;
  submissions: SubmissionItem[];
  best_submission_score: number | null;
  snapshot_count: number;
  latest_snapshot: LeaderboardSnapshot | null;
  diff: SnapshotDiff | null;
  trend: TrendPoint[];
  cv_analysis: CvAnalysis;
  cv_logs: CvLogEntry[];
}

export interface KernelItem {
  ref: string;
  title: string;
  author: string;
  last_run_time: string;
  total_votes: number;
  url: string;
  status?: string;
  failure_message?: string | null;
  status_checked_at?: string;
}

export interface LocalKernel {
  id: string;
  title: string;
  code_file: string;
  enable_gpu: boolean;
  enable_internet: boolean;
  competitions: string[];
  path: string;
  rel_path: string;
}

export interface AutoSyncStatus {
  enabled: boolean;
  running: boolean;
  in_progress: boolean;
  last_sync_at: string | null;
  last_lb_sync_at: string | null;
  rate_limited_until: string | null;
  last_error: string | null;
  submissions_sync_interval_seconds: number;
  lb_sync_interval_seconds: number;
}

export interface OverviewSnapshot {
  updated_at: string;
  auth: AuthInfo;
  selected_competition: string;
  competitions: CompetitionView[];
  kernels: KernelItem[];
  watched_kernels: string[];
  all_cv_logs: CvLogEntry[];
  preferences: {
    poll_interval_seconds: number;
    auto_sync_enabled?: boolean;
    submissions_sync_interval_seconds?: number;
    lb_sync_interval_seconds?: number;
    workspace_dir: string;
    data_dir: string;
  };
  auto_sync?: AutoSyncStatus;
  workspace: {
    exists: boolean;
    workspace_dir: string;
    csv_count: number;
    local_kernel_count: number;
    discovered_competitions: string[];
    local_kernels: LocalKernel[];
  };
  warnings: string[];
  notice: string;
}
