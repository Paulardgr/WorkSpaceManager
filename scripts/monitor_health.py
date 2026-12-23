#!/usr/bin/env python3
"""Sonda /health del API Gateway con ticketing en GitHub Issues y registro DORA."""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def check_health(url: str, timeout: float) -> tuple[bool, str]:
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            if 200 <= resp.status < 300:
                return True, f"HTTP {resp.status}: {body.strip()}"
            return False, f"HTTP {resp.status}: {body.strip()}"
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}: {exc.reason}"
    except Exception as exc:
        return False, str(exc)


def github_request(repo: str, token: str, method: str, path: str, payload: dict | None = None) -> dict:
    url = f"https://api.github.com/repos/{repo}{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "User-Agent": "wsm-monitor-health",
        },
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def append_incident_event(events_file: Path, event: dict) -> None:
    if not events_file.exists():
        return
    data = json.loads(events_file.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        incidents = data.setdefault("incidents", [])
        incidents.append(event)
    elif isinstance(data, list):
        data.append(event)
    events_file.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Monitor /health and manage GitHub incident issues.")
    parser.add_argument("--url", default=os.getenv("HEALTH_URL", "http://localhost:8082/health"))
    parser.add_argument("--interval", type=float, default=float(os.getenv("POLL_INTERVAL", "15")))
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--threshold", type=int, default=int(os.getenv("FAILURE_THRESHOLD", "3")))
    parser.add_argument("--repo", default=os.getenv("GITHUB_REPO", "Paulardgr/WorkSpaceManager"))
    parser.add_argument("--token-env", default="GITHUB_TOKEN")
    parser.add_argument("--state-file", default="/tmp/wsm_monitor_state.json")
    parser.add_argument("--events-file", default=os.getenv("DORA_EVENTS_FILE", "evidencias/paso6/dora_events.json"))
    parser.add_argument("--once", action="store_true", help="Ejecuta una sola comprobación")
    args = parser.parse_args()

    token = os.getenv(args.token_env, "").strip()
    state_path = Path(args.state_file)
    state = {"consecutive_failures": 0, "open_incident": None}
    if state_path.exists():
        state = json.loads(state_path.read_text(encoding="utf-8"))

    while True:
        ok, detail = check_health(args.url, args.timeout)
        now = utc_now_iso()

        if ok:
            state["consecutive_failures"] = 0
            incident = state.get("open_incident")
            if incident:
                incident["restored_at"] = now
                incident["closed_at"] = now
                if token:
                    issue_num = incident["issue_number"]
                    github_request(
                        args.repo,
                        token,
                        "POST",
                        f"/issues/{issue_num}/comments",
                        {"body": f"Servicio recuperado (`{detail}`). `restored_at`: `{now}`"},
                    )
                    github_request(
                        args.repo,
                        token,
                        "PATCH",
                        f"/issues/{issue_num}",
                        {"state": "closed"},
                    )
                append_incident_event(Path(args.events_file), incident)
                state["open_incident"] = None
                print(f"[RECOVERY] {now} - {detail}", flush=True)
            else:
                print(f"[OK] {now} - {detail}", flush=True)
        else:
            state["consecutive_failures"] = int(state.get("consecutive_failures", 0)) + 1
            print(
                f"[FAIL {state['consecutive_failures']}/{args.threshold}] {now} - {detail}",
                flush=True,
            )
            if state["consecutive_failures"] >= args.threshold and not state.get("open_incident"):
                issue_number = None
                issue_url = None
                if token:
                    created = github_request(
                        args.repo,
                        token,
                        "POST",
                        "/issues",
                        {
                            "title": f"[incident] wsm-apigateway /health failed ({detail})",
                            "body": f"Sonda `{args.url}` falló {state['consecutive_failures']} veces.\n`detected_at`: `{now}`",
                            "labels": ["incident"],
                        },
                    )
                    issue_number = created.get("number")
                    issue_url = created.get("html_url")
                state["open_incident"] = {
                    "issue_number": issue_number,
                    "issue_url": issue_url,
                    "detected_at": now,
                    "detail": detail,
                }
                print(f"[INCIDENT OPENED] #{issue_number} at {now}", flush=True)

        state_path.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        if args.once:
            break
        time.sleep(args.interval)

    return 0


if __name__ == "__main__":
    sys.exit(main())
