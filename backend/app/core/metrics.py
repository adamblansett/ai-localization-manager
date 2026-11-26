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

            return "\n".join(lines) + "\n"


metrics_registry = MetricsRegistry()
