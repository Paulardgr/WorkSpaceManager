#!/usr/bin/env python3

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from urllib.error import URLError
from urllib.request import Request, urlopen


def run_git(args: list[str]) -> str:
    res = subprocess.run(["git", *args], capture_output=True, text=True, check=True)
    return res.stdout.strip()


def parse_iso(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(timezone.utc)


def fetch_json(url: str, token: str | None) -> object | None:
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "dora-metrics-poc"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = Request(url, headers=headers)
    try:
        with urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except (URLError, TimeoutError, json.JSONDecodeError):
        return None


def get_repo_slug() -> str | None:
    env_repo = os.environ.get("GITHUB_REPOSITORY")
    if env_repo:
        return env_repo
    try:
        remote = run_git(["remote", "get-url", "origin"])
    except subprocess.CalledProcessError:
        return None
    if remote.endswith(".git"):
        remote = remote[:-4]
    if "github.com/" in remote:
        return remote.split("github.com/", 1)[1]
    if "github.com:" in remote:
        return remote.split("github.com:", 1)[1]
    return None


def main() -> int:
    days = int(os.environ.get("DORA_WINDOW_DAYS", "30"))
    branch = os.environ.get("DORA_BRANCH", "develop")
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    slug = get_repo_slug()

    log_raw = run_git(["log", branch, f"--since={days} days ago", "--pretty=format:%H|%aI|%cI|%s"])
    commits = []
    for line in log_raw.splitlines():
        if not line.strip():
            continue
        sha, author_ts, committer_ts, subj = line.split("|", 3)
        commits.append(
            {
                "sha": sha[:7],
                "author_dt": parse_iso(author_ts),
                "committer_dt": parse_iso(committer_ts),
                "subject": subj,
            }
        )

    lead_times_hours = [
        max(0.0, (c["committer_dt"] - c["author_dt"]).total_seconds() / 3600.0)
        for c in commits
    ]
    avg_lead_time_h = (sum(lead_times_hours) / len(lead_times_hours)) if lead_times_hours else 0.0

    runs_data = None
    issues_data = None
    if slug:
        runs_resp = fetch_json(
            f"https://api.github.com/repos/{slug}/actions/runs?per_page=50", token
        )
        if isinstance(runs_resp, dict) and isinstance(runs_resp.get("workflow_runs"), list):
            runs_data = runs_resp["workflow_runs"]

        issues_resp = fetch_json(
            f"https://api.github.com/repos/{slug}/issues?state=all&per_page=100", token
        )
        if isinstance(issues_resp, list):
            issues_data = [i for i in issues_resp if isinstance(i, dict) and "pull_request" not in i]

    successful_develop_runs = []
    if runs_data is not None:
        successful_develop_runs = [
            r for r in runs_data
            if r.get("head_branch") == branch and r.get("conclusion") == "success"
        ]
        deployments_count = len(successful_develop_runs)
        df_source = "github_actions_success_runs"
    else:
        deployments_count = len(commits)
        df_source = "git_commits_fallback"

    failure_labels = {"incident", "production-failure", "hotfix"}
    incident_issues = []
    if issues_data is not None:
        for issue in issues_data:
            labels = {lbl.get("name", "") for lbl in issue.get("labels", []) if isinstance(lbl, dict)}
            if labels & failure_labels:
                incident_issues.append(issue)

    failed_runs = [r for r in (runs_data or []) if r.get("conclusion") == "failure"]
    total_events = max(deployments_count, 1)
    failure_numerator = len(incident_issues) if issues_data is not None else len(failed_runs)
    cfr_pct = (failure_numerator / total_events) * 100.0

    mttr_hours_list = []
    for issue in incident_issues:
        if issue.get("state") == "closed" and issue.get("created_at") and issue.get("closed_at"):
            created = parse_iso(issue["created_at"])
            closed = parse_iso(issue["closed_at"])
            mttr_hours_list.append(max(0.0, (closed - created).total_seconds() / 3600.0))
    mttr_hours = (sum(mttr_hours_list) / len(mttr_hours_list)) if mttr_hours_list else None

    report = {
        "repository": slug or "local-only",
        "branch": branch,
        "window_days": days,
        "deployment_frequency": {
            "count": deployments_count,
            "per_day": round(deployments_count / max(days, 1), 4),
            "source": df_source,
        },
        "lead_time_for_changes_hours": {
            "sample_commits": len(commits),
            "average_hours": round(avg_lead_time_h, 2),
            "note": "Aproximación local (committer - author). Para PR real, contrastar con merged_at - first_commit.",
        },
        "change_failure_rate_pct": {
            "incidents_or_failures": failure_numerator,
            "deployments_denominator": deployments_count,
            "value_pct": round(cfr_pct, 2),
            "source": "github_issues_labels" if issues_data is not None else "github_actions_failures",
        },
        "mttr_hours": {
            "closed_incidents_sampled": len(mttr_hours_list),
            "average_hours": round(mttr_hours, 2) if mttr_hours is not None else None,
            "note": "Requiere al menos un issue cerrado con etiqueta incident/production-failure/hotfix.",
        },
        "workflow_context_note": (
            "En el PoC, el workflow heredado CI/CD Pipeline falló mientras POC CI - WorkSpaceManager "
            "permaneció en verde; filtrar por workflow_id evita inflar CFR con pipelines no productivos."
        ),
    }

    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
