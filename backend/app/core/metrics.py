import re
import threading
from collections import defaultdict
from typing import Any

_UUID_RE = re.compile(
    r"/[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
_NUMERIC_ID_RE = re.compile(r"/\d+(?=/|$)")


def normalize_metric_path(path: str) -> str:
    """Collapse UUIDs and integer IDs in HTTP paths to prevent cardinality explosion."""
    normalized = _UUID_RE.sub("/{id}", path)
    return _NUMERIC_ID_RE.sub("/{id}", normalized)


def _esc_label(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


class MetricsRegistry:
    """In-process Prometheus and JSON telemetry registry."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self._http_requests: dict[tuple[str, str, str], int] = defaultdict(int)
            self._http_duration_sum: dict[tuple[str, str], float] = defaultdict(float)
            self._http_duration_count: dict[tuple[str, str], int] = defaultdict(int)
            self._llm_calls: dict[tuple[str, str], int] = defaultdict(int)
            self._pii_redactions: dict[str, int] = defaultdict(int)
            self._qa_findings: dict[str, int] = defaultdict(int)
            self._background_jobs: dict[tuple[str, str], int] = defaultdict(int)
            self._worker_runs: dict[tuple[str, str, str], int] = defaultdict(int)
            self._audit_chain_healthy: int = 1
            self._audit_chain_events_total: int = 0
            self._qa_gate_runs: dict[str, int] = {"passed": 0, "blocked": 0}
            self._qa_gate_missing_keys_total: int = 0
            self._qa_gate_missing_keys_gauge: int = 0
            self._qa_gate_missing_keys_by_locale: dict[str, int] = {}

    def record_http_request(
        self,
        method: str,
        path: str,
        status_code: int,
        duration_seconds: float,
    ) -> None:
        norm_path = normalize_metric_path(path)
        with self._lock:
            self._http_requests[(method.upper(), norm_path, str(status_code))] += 1
            self._http_duration_sum[(method.upper(), norm_path)] += max(0.0, duration_seconds)
            self._http_duration_count[(method.upper(), norm_path)] += 1

    def record_llm_call(self, *, provider: str, task_kind: str) -> None:
        with self._lock:
            self._llm_calls[(provider, task_kind)] += 1

    def record_pii_redactions(self, pii_types: list[str], count: int) -> None:
        if count <= 0:
            return
        with self._lock:
            for pii_type in pii_types:
                self._pii_redactions[pii_type] += 1
            if not pii_types:
                self._pii_redactions["UNKNOWN"] += count

    def record_qa_findings(self, severities: list[str]) -> None:
        if not severities:
            return
        with self._lock:
            for sev in severities:
                self._qa_findings[sev] += 1

    def record_job_status(self, job_type: str, status: str) -> None:
        with self._lock:
            self._background_jobs[(job_type, status)] += 1

    def record_worker_run(self, *, task: str, status: str, mode: str = "inline") -> None:
        with self._lock:
            self._worker_runs[(task, status, mode)] += 1

    def set_audit_chain_health(self, *, valid: bool, total_events: int) -> None:
        with self._lock:
            self._audit_chain_healthy = 1 if valid else 0
            self._audit_chain_events_total = max(0, total_events)

    def record_qa_missing_key_gate(
        self,
        *,
        passed: bool,
        missing_keys_by_locale: dict[str, int],
    ) -> None:
        verdict = "passed" if passed else "blocked"
        missing_total = sum(max(0, c) for c in missing_keys_by_locale.values())
        with self._lock:
            self._qa_gate_runs[verdict] = self._qa_gate_runs.get(verdict, 0) + 1
            self._qa_gate_missing_keys_total += missing_total
            self._qa_gate_missing_keys_gauge = missing_total
            self._qa_gate_missing_keys_by_locale = {
                loc: max(0, cnt) for loc, cnt in missing_keys_by_locale.items()
            }

    def set_live_missing_keys(
        self,
        *,
        total_missing: int,
        by_locale: dict[str, int],
    ) -> None:
        with self._lock:
            self._qa_gate_missing_keys_gauge = max(0, total_missing)
            self._qa_gate_missing_keys_by_locale = {
                loc: max(0, cnt) for loc, cnt in by_locale.items()
            }

    def summary(self) -> dict[str, Any]:
        with self._lock:
            by_provider: dict[str, int] = defaultdict(int)
            for (prov, _task), val in self._llm_calls.items():
                by_provider[prov] += val

            return {
                "http_requests_total": sum(self._http_requests.values()),
                "llm_calls_total": sum(self._llm_calls.values()),
                "llm_calls_by_provider": dict(by_provider),
                "pii_redactions_total": sum(self._pii_redactions.values()),
                "qa_findings_recorded_total": sum(self._qa_findings.values()),
                "background_jobs_total": sum(self._background_jobs.values()),
                "worker_runs_total": sum(self._worker_runs.values()),
                "audit_chain_healthy": bool(self._audit_chain_healthy),
                "audit_chain_events_total": self._audit_chain_events_total,
                "qa_missing_key_gate_runs_total": sum(self._qa_gate_runs.values()),
                "qa_missing_key_gate_blocked_total": self._qa_gate_runs.get("blocked", 0),
                "qa_missing_key_gate_missing_keys": self._qa_gate_missing_keys_gauge,
            }

    def render_prometheus(self) -> str:
        with self._lock:
            lines: list[str] = [
                "# HELP ai_l10n_http_requests_total Total HTTP requests handled.",
                "# TYPE ai_l10n_http_requests_total counter",
            ]
            for (method, path, code), val in sorted(self._http_requests.items()):
                lines.append(
                    f'ai_l10n_http_requests_total{{method="{_esc_label(method)}",'
                    f'path="{_esc_label(path)}",status="{_esc_label(code)}"}} {val}'
                )

            lines.extend(
                [
                    "# HELP ai_l10n_http_request_duration_seconds_sum "
                    "Cumulative HTTP latency seconds.",
                    "# TYPE ai_l10n_http_request_duration_seconds_sum counter",
                ]
            )
            for (method, path), dur_val in sorted(self._http_duration_sum.items()):
                lines.append(
                    f'ai_l10n_http_request_duration_seconds_sum{{method="{_esc_label(method)}",'
                    f'path="{_esc_label(path)}"}} {dur_val:.6f}'
                )

            lines.extend(
                [
                    "# HELP ai_l10n_http_request_duration_seconds_count "
                    "Count of timed HTTP requests.",
                    "# TYPE ai_l10n_http_request_duration_seconds_count counter",
                ]
            )
            for (method, path), val in sorted(self._http_duration_count.items()):
                lines.append(
                    f'ai_l10n_http_request_duration_seconds_count{{method="{_esc_label(method)}",'
                    f'path="{_esc_label(path)}"}} {val}'
                )

            lines.extend(
                [
                    "# HELP ai_l10n_llm_calls_total Total localization LLM calls.",
                    "# TYPE ai_l10n_llm_calls_total counter",
                ]
            )
            for (prov, task), val in sorted(self._llm_calls.items()):
                lines.append(
                    f'ai_l10n_llm_calls_total{{provider="{_esc_label(prov)}",'
                    f'task="{_esc_label(task)}"}} {val}'
                )

            lines.extend(
                [
                    "# HELP ai_l10n_pii_redactions_total PII spans scrubbed before cloud calls.",
                    "# TYPE ai_l10n_pii_redactions_total counter",
                ]
            )
            for pii_type, val in sorted(self._pii_redactions.items()):
                lines.append(
                    f'ai_l10n_pii_redactions_total{{entity_type="{_esc_label(pii_type)}"}} {val}'
                )

            lines.extend(
                [
                    "# HELP ai_l10n_qa_findings_total QA findings recorded across scans.",
                    "# TYPE ai_l10n_qa_findings_total counter",
                ]
            )
            for sev, val in sorted(self._qa_findings.items()):
                lines.append(
                    f'ai_l10n_qa_findings_total{{severity="{_esc_label(sev)}"}} {val}'
                )

            lines.extend(
                [
                    "# HELP ai_l10n_background_jobs_total Background localization jobs.",
                    "# TYPE ai_l10n_background_jobs_total counter",
                ]
            )
            for (job_type, status), val in sorted(self._background_jobs.items()):
                lines.append(
                    f'ai_l10n_background_jobs_total{{job_type="{_esc_label(job_type)}",'
                    f'status="{_esc_label(status)}"}} {val}'
                )

            lines.extend(
                [
                    "# HELP ai_l10n_audit_chain_healthy "
                    "Live SHA-256 audit hash-chain integrity gauge (1=healthy, 0=tampered).",
                    "# TYPE ai_l10n_audit_chain_healthy gauge",
                    f"ai_l10n_audit_chain_healthy {self._audit_chain_healthy}",
                    "# HELP ai_l10n_audit_chain_events_total "
                    "Total audit events verified in the SHA-256 hash chain.",
                    "# TYPE ai_l10n_audit_chain_events_total gauge",
                    f"ai_l10n_audit_chain_events_total {self._audit_chain_events_total}",
                ]
            )

            lines.extend(
                [
                    "# HELP ai_l10n_worker_runs_total "
                    "Total Celery and scheduled worker task executions.",
                    "# TYPE ai_l10n_worker_runs_total counter",
                ]
            )
            for (task, status, mode), val in sorted(self._worker_runs.items()):
                lines.append(
                    f'ai_l10n_worker_runs_total{{task="{_esc_label(task)}",'
                    f'status="{_esc_label(status)}",mode="{_esc_label(mode)}"}} {val}'
                )

            lines.extend(
                [
                    "# HELP ai_l10n_qa_missing_key_gate_runs_total "
                    "Total CI missing-key release gate evaluations by verdict.",
                    "# TYPE ai_l10n_qa_missing_key_gate_runs_total counter",
                ]
            )
            for verdict in ("passed", "blocked"):
                val = self._qa_gate_runs.get(verdict, 0)
                lines.append(
                    f'ai_l10n_qa_missing_key_gate_runs_total{{verdict="{verdict}"}} {val}'
                )

            lines.extend(
                [
                    "# HELP ai_l10n_qa_missing_key_gate_missing_keys_total "
                    "Cumulative missing keys flagged across CI missing-key gate runs.",
                    "# TYPE ai_l10n_qa_missing_key_gate_missing_keys_total counter",
                    f"ai_l10n_qa_missing_key_gate_missing_keys_total "
                    f"{self._qa_gate_missing_keys_total}",
                    "# HELP ai_l10n_qa_missing_key_gate_missing_keys "
                    "Live count of missing localization keys across active projects.",
                    "# TYPE ai_l10n_qa_missing_key_gate_missing_keys gauge",
                    f"ai_l10n_qa_missing_key_gate_missing_keys "
                    f"{self._qa_gate_missing_keys_gauge}",
                ]
            )
            if self._qa_gate_missing_keys_by_locale:
                lines.extend(
                    [
                        "# HELP ai_l10n_qa_missing_key_gate_missing_keys_by_locale "
                        "Live missing localization keys broken down by locale.",
                        "# TYPE ai_l10n_qa_missing_key_gate_missing_keys_by_locale gauge",
                    ]
                )
                for loc, cnt in sorted(self._qa_gate_missing_keys_by_locale.items()):
                    lines.append(
                        f'ai_l10n_qa_missing_key_gate_missing_keys_by_locale'
                        f'{{locale="{_esc_label(loc)}"}} {cnt}'
                    )

            return "\n".join(lines) + "\n"


metrics_registry = MetricsRegistry()
