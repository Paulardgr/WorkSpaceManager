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


def load_events_file(path: str | None) -> dict | None:
    if not path or not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    return data if isinstance(data, dict) else None


def compute_strict_dora(events: dict | None) -> dict:
    if not events:
        return {
            "status": "insufficient_data",
            "reason": "No se ha proporcionado DORA_EVENTS_FILE con eventos verificados.",
            "by_environment": {},
        }

    deployments = [d for d in events.get("deployments", []) if isinstance(d, dict)]
    incidents = [i for i in events.get("incidents", []) if isinstance(i, dict)]
    envs = sorted(
        {d.get("environment", "unknown") for d in deployments}
        | {i.get("environment", "unknown") for i in incidents}
    )

    by_env: dict[str, dict] = {}
    for env in envs:
        env_deps = [d for d in deployments if d.get("environment", "unknown") == env]
        env_incs = [i for i in incidents if i.get("environment", "unknown") == env]

        lead_times = []
        for d in env_deps:
            if d.get("first_commit_at") and d.get("deployed_at"):
                lt = (parse_iso(d["deployed_at"]) - parse_iso(d["first_commit_at"])).total_seconds() / 3600.0
                lead_times.append(max(0.0, lt))

        attr_failures = sum(1 for i in env_incs if i.get("attributable_to_deployment") is True)
        dep_failures = sum(1 for d in env_deps if d.get("deployment_failed") is True)
        cfr_num = max(attr_failures, dep_failures)
        cfr_pct = round((cfr_num / len(env_deps)) * 100.0, 2) if env_deps else None

        mttr_vals = []
        for i in env_incs:
            if i.get("detected_at") and i.get("restored_at"):
                mttr = (parse_iso(i["restored_at"]) - parse_iso(i["detected_at"])).total_seconds() / 3600.0
                mttr_vals.append(max(0.0, mttr))

        by_env[env] = {
            "deployments_count": len(env_deps),
            "lead_time_hours": {
                "samples": len(lead_times),
                "average_hours": round(sum(lead_times) / len(lead_times), 2) if lead_times else None,
                "status": "ok" if lead_times else "insufficient_data",
            },
            "change_failure_rate_pct": {
                "attributable_failures": cfr_num,
                "deployments_denominator": len(env_deps),
                "value_pct": cfr_pct,
                "status": "ok" if env_deps else "insufficient_data",
            },
            "mttr_hours": {
                "restored_incidents_sampled": len(mttr_vals),
                "average_hours": round(sum(mttr_vals) / len(mttr_vals), 2) if mttr_vals else None,
                "status": "ok" if mttr_vals else "pending_restoration",
            },
            "non_attributable_incidents": sum(1 for i in env_incs if i.get("attributable_to_deployment") is False),
        }

    return {
        "status": "partial_or_verified",
        "by_environment": by_env,
        "production_pending": events.get("production_status", {}),
    }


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

    events_path = os.environ.get("DORA_EVENTS_FILE")
    strict_dora = compute_strict_dora(load_events_file(events_path))

    report = {
        "repository": slug or "local-only",
        "branch": branch,
        "window_days": days,
        "events_file": events_path,
        "strict_dora": strict_dora,
        "auxiliary_approximations": {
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
