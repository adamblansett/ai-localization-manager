import argparse
import json
import sys
from pathlib import Path
from typing import Any

import httpx


def _resolve_token(
    client: httpx.Client,
    *,
    api_url: str,
    token: str | None,
    email: str | None,
    password: str | None,
) -> str:
    if token:
        return token.strip()
    if email and password:
        resp = client.post(
            f"{api_url.rstrip('/')}/api/v1/auth/login",
            json={"email": email, "password": password},
        )
        resp.raise_for_status()
        return str(resp.json()["access_token"])
    raise ValueError("Provide either --token or --email and --password.")


def run_gate_command(
    *,
    api_url: str,
    project_id: str,
    token: str | None = None,
    email: str | None = None,
    password: str | None = None,
    fail_on_missing: bool = True,
    fail_on_stale: bool = True,
    fail_on_qa_errors: bool = True,
    require_approved: bool = False,
    json_output: bool = False,
    http_client: httpx.Client | None = None,
) -> int:
    """Execute CI missing-key gate against the API and return process exit code."""
    owned = http_client is None
    client = http_client or httpx.Client(timeout=20.0)
    try:
        auth_token = _resolve_token(
            client,
            api_url=api_url,
            token=token,
            email=email,
            password=password,
        )
        resp = client.post(
            f"{api_url.rstrip('/')}/api/v1/projects/{project_id}/review/ci-gate",
            headers={"Authorization": f"Bearer {auth_token}"},
            json={
                "fail_on_missing": fail_on_missing,
                "fail_on_stale": fail_on_stale,
                "fail_on_qa_errors": fail_on_qa_errors,
                "require_approved": require_approved,
            },
        )
        resp.raise_for_status()
        data: dict[str, Any] = resp.json()

        if json_output:
            print(json.dumps(data, indent=2))
        else:
            status_label = "PASSED" if data.get("passed") else "BLOCKED"
            print(f"L10n Release Gate: {status_label} (exit_code={data.get('exit_code')})")
            for issue in data.get("blocking_issues", []):
                keys = ", ".join(issue.get("keys", [])[:5])
                print(f"  - [{issue.get('locale')}] {issue.get('message')} ({keys})")
        return int(data.get("exit_code", 1))
    finally:
        if owned:
            client.close()


def run_export_command(
    *,
    api_url: str,
    project_id: str,
    locale: str,
    fmt: str,
    output: str,
    approved_only: bool = True,
    token: str | None = None,
    email: str | None = None,
    password: str | None = None,
    http_client: httpx.Client | None = None,
) -> int:
    """Export localized bundle from the API to a file on disk."""
    owned = http_client is None
    client = http_client or httpx.Client(timeout=20.0)
    try:
        auth_token = _resolve_token(
            client,
            api_url=api_url,
            token=token,
            email=email,
            password=password,
        )
        resp = client.get(
            f"{api_url.rstrip('/')}/api/v1/projects/{project_id}/review/export",
            headers={"Authorization": f"Bearer {auth_token}"},
            params={
                "locale": locale,
                "format": fmt,
                "approved_only": str(approved_only).lower(),
            },
        )
        resp.raise_for_status()
        payload = resp.json()
        out_path = Path(output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(str(payload["content"]), encoding="utf-8")
        print(f"Exported {payload['key_count']} key(s) to {out_path}")
        return 0
    finally:
        if owned:
            client.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="l10n-gate",
        description="CI/CD gate and bundle export CLI for AI Localization Manager.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    check_p = sub.add_parser("check", help="Evaluate localization CI release gate.")
    check_p.add_argument("--api-url", default="http://127.0.0.1:8000")
    check_p.add_argument("--project-id", required=True)
    check_p.add_argument("--token", default=None)
    check_p.add_argument("--email", default=None)
    check_p.add_argument("--password", default=None)
    check_p.add_argument("--no-fail-missing", action="store_true")
    check_p.add_argument("--no-fail-stale", action="store_true")
    check_p.add_argument("--no-fail-qa", action="store_true")
    check_p.add_argument("--require-approved", action="store_true")
    check_p.add_argument("--json", action="store_true", dest="json_output")

    export_p = sub.add_parser("export", help="Export localized resource bundle.")
    export_p.add_argument("--api-url", default="http://127.0.0.1:8000")
    export_p.add_argument("--project-id", required=True)
    export_p.add_argument("--locale", required=True)
    export_p.add_argument("--format", default="json", dest="fmt")
    export_p.add_argument("--output", required=True)
    export_p.add_argument("--include-unapproved", action="store_true")
    export_p.add_argument("--token", default=None)
    export_p.add_argument("--email", default=None)
    export_p.add_argument("--password", default=None)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "check":
        return run_gate_command(
            api_url=args.api_url,
            project_id=args.project_id,
            token=args.token,
            email=args.email,
            password=args.password,
            fail_on_missing=not args.no_fail_missing,
            fail_on_stale=not args.no_fail_stale,
            fail_on_qa_errors=not args.no_fail_qa,
            require_approved=args.require_approved,
            json_output=args.json_output,
        )
    return run_export_command(
        api_url=args.api_url,
        project_id=args.project_id,
        locale=args.locale,
        fmt=args.fmt,
        output=args.output,
        approved_only=not args.include_unapproved,
        token=args.token,
        email=args.email,
        password=args.password,
    )


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
