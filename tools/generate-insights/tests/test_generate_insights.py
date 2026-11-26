import json
import time
import uuid
from unittest.mock import Mock
from urllib.parse import parse_qs, urlparse

import pytest
from azure.ai.projects import AIProjectClient
from azure.ai.projects.models import AgentInsightMonitor, AgentInsightRun, AgentInsightRunResult
from azure.core.credentials import AccessToken
from azure.core.exceptions import HttpResponseError, ServiceRequestError
from azure.core.pipeline.transport import HttpResponse, HttpTransport

import generate_insights

ENDPOINT = "https://example.services.ai.azure.com/api/projects/test-project"
AGENT = "MiningMaintenanceAgent-cs-maf-flawed"
MONITOR = "monitor-1"
RUN = "run-1"
RESULT = {
    "traces_in_window": 8,
    "traces_analyzed": 6,
    "insights_created": 1,
    "insights_updated": 2,
    "insights_reopened": 0,
    "token_usage": {"input_tokens": 120, "output_tokens": 30, "total_tokens": 150},
}


def monitor(**overrides):
    return {
        "id": MONITOR,
        "agent_name": AGENT,
        "enabled": False,
        "run_interval_hours": 6,
        "model_deployment_name": "gpt-5",
        "suspension": None,
        "updated_at": 1,
        **overrides,
    }


def run(status="succeeded", **overrides):
    return {
        "id": RUN,
        "monitor_id": MONITOR,
        "agent_name": AGENT,
        "status": status,
        "trigger": "on_demand",
        "created_at": 1,
        "updated_at": 2,
        "window_start": 1,
        "window_end": 2,
        "model_deployment_name": "gpt-5",
        "result": RESULT,
        **overrides,
    }


class MemoryResponse(HttpResponse):
    def __init__(self, request, status, payload):
        super().__init__(request, None)
        self.status_code = status
        self.headers = {"content-type": "application/json"}
        if status == 201:
            self.headers["operation-location"] = f"{ENDPOINT}/operations/{RUN}"
            self.headers["location"] = f"{ENDPOINT}/agent_insight_monitors/{MONITOR}/runs/{RUN}"
        self.reason = str(status)
        self._body = json.dumps(payload).encode()

    def body(self):
        return self._body

    def read(self):
        return self._body

    def iter_bytes(self):
        yield self._body

    def text(self, encoding=None):
        return self._body.decode(encoding or "utf-8")

    def json(self):
        return json.loads(self._body)


class MemoryTransport(HttpTransport):
    def __init__(self):
        self.responses = []
        self.requests = []
        self.closed = False

    def open(self):
        pass

    def close(self):
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def send(self, request, **kwargs):
        self.requests.append(request)
        assert self.responses, f"Unexpected request: {request.method} {request.url}"
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return MemoryResponse(request, *response)


class MemoryCredential:
    closed = False

    def get_token(self, *scopes, **kwargs):
        return AccessToken("test-token", int(time.time()) + 3600)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.closed = True


@pytest.fixture
def sdk(monkeypatch):
    transport = MemoryTransport()
    credential = MemoryCredential()
    monkeypatch.setenv("FOUNDRY_PROJECT_ENDPOINT", ENDPOINT)
    monkeypatch.setenv("FOUNDRY_MODEL_NAME", "gpt-5")
    monkeypatch.setattr(generate_insights, "DefaultAzureCredential", lambda: credential)
    monkeypatch.setattr(
        generate_insights,
        "AIProjectClient",
        lambda **kwargs: AIProjectClient(**kwargs, transport=transport, retry_total=0, polling_interval=0),
    )
    yield transport
    assert not transport.responses
    if transport.requests:
        assert transport.closed and credential.closed


def completion(transport, *, result=None, insights=None):
    payload = run(result=RESULT if result is None else result)
    transport.responses.extend(
        [
            (201, run("in_progress")),
            (200, payload),
            (200, payload),
            (200, payload),
            (200, {"data": insights or []}),
        ]
    )


def test_create_disabled_monitor_then_wait_and_report_actual_statistics(sdk, capsys):
    sdk.responses.extend([(200, {"data": []}), (200, {"name": AGENT}), (201, monitor())])
    completion(sdk)

    result = generate_insights.generate_insights(AGENT)

    assert result.traces_analyzed == 6
    assert [request.method for request in sdk.requests] == ["GET", "GET", "POST", "POST", "GET", "GET", "GET", "GET"]
    creation = sdk.requests[2]
    assert json.loads(creation.body) == {"agent_name": AGENT, "model_deployment_name": "gpt-5", "enabled": False}
    start = sdk.requests[3]
    assert json.loads(start.body) == {"lookback_hours": 3}
    operation_id = start.headers["Operation-Id"]
    assert str(uuid.UUID(operation_id)) == operation_id
    output = capsys.readouterr().out
    assert f"Run: {RUN}" in output
    assert "Traces in window: 8" in output and "Traces analyzed: 6" in output
    assert "Insights created: 1; updated: 2; reopened: 0" in output
    assert "input=120; output=30; total=150" in output
    assert "Active insights in retained monitor: 0" in output


def test_reuse_leaves_settings_unchanged_and_does_not_require_model(sdk, monkeypatch, capsys):
    monkeypatch.delenv("FOUNDRY_MODEL_NAME")
    sdk.responses.extend(
        [(200, {"data": [monitor()], "last_id": MONITOR}), (200, {"data": []}), (200, monitor(enabled=True))]
    )
    completion(sdk)

    generate_insights.generate_insights(AGENT, lookback_hours=0.5)

    assert sum(request.method == "POST" for request in sdk.requests) == 1
    assert "after=monitor-1" in sdk.requests[1].url
    assert json.loads(sdk.requests[3].body) == {"lookback_hours": 0.5}
    assert "scheduled analysis enabled: True" in capsys.readouterr().out


def insight(insight_id, **overrides):
    return {
        "id": insight_id,
        "monitor_id": MONITOR,
        "agent_name": AGENT,
        "agent_version": "1",
        "title": "Repeated expired snapshot",
        "severity": "high",
        "category": "tool_call_failures",
        "status": "active",
        "trace_count": 3,
        "description": "A nonretryable tool result was retried.",
        "created_at": 1,
        "updated_at": 2,
        **overrides,
    }


def test_explicit_monitor_and_all_insight_pages_include_details(sdk, capsys):
    first = insight("insight-1", details={"recommended_actions": {"proposed_fix": {"text": "Do not retry."}}})
    sdk.responses.append((200, monitor()))
    completion(sdk)
    sdk.responses[-1] = (200, {"data": [first], "last_id": "insight-1"})
    sdk.responses.append((200, {"data": [insight("insight-2")]}))

    generate_insights.generate_insights(AGENT, monitor_id=MONITOR, lookback_hours=2160)

    assert json.loads(sdk.requests[1].body) == {"lookback_hours": 2160}
    for request in sdk.requests[-2:]:
        query = parse_qs(urlparse(request.url).query)
        assert query["include_details"] == ["true"]
        assert query["statuses"] == ["active"]
    assert "after=insight-1" in sdk.requests[-1].url
    output = capsys.readouterr().out
    assert "Active insights in retained monitor: 2" in output
    assert "Do not retry." in output and '"id": "insight-2"' in output
    assert '"trace_count": 3' in output


def test_ambiguous_monitors_across_pages_fail_without_mutation(sdk):
    sdk.responses.extend([(200, {"data": [monitor()], "last_id": MONITOR}), (200, {"data": [monitor(id="monitor-2")]})])
    with pytest.raises(ValueError, match="monitor-1, monitor-2"):
        generate_insights.generate_insights(AGENT)
    assert all(request.method == "GET" for request in sdk.requests)


def test_wrong_agent_monitor_never_starts_a_run(sdk):
    sdk.responses.append((200, monitor(agent_name="different")))
    with pytest.raises(ValueError, match="belongs to"):
        generate_insights.generate_insights(AGENT, monitor_id=MONITOR)
    assert len(sdk.requests) == 1


@pytest.mark.parametrize("hours", [0, -1, 2160.1, float("inf"), float("nan")])
def test_invalid_lookback_rejected_before_authentication(monkeypatch, hours):
    credential = Mock()
    monkeypatch.setattr(generate_insights, "DefaultAzureCredential", credential)
    with pytest.raises(ValueError, match="Lookback"):
        generate_insights.generate_insights(AGENT, project_endpoint=ENDPOINT, lookback_hours=hours)
    credential.assert_not_called()


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"project_endpoint": ""}, "FOUNDRY_PROJECT_ENDPOINT"),
        ({"agent_name": " "}, "Agent name"),
        ({"monitor_id": " "}, "Monitor ID"),
    ],
)
def test_invalid_configuration(arguments, message):
    with pytest.raises(ValueError, match=message):
        generate_insights.generate_insights(**{"agent_name": AGENT, "project_endpoint": ENDPOINT, **arguments})


def test_missing_creation_model_never_creates_monitor(sdk, monkeypatch):
    monkeypatch.delenv("FOUNDRY_MODEL_NAME")
    sdk.responses.append((200, {"data": []}))
    with pytest.raises(ValueError, match="FOUNDRY_MODEL_NAME"):
        generate_insights.generate_insights(AGENT)
    assert len(sdk.requests) == 1


def test_zero_traces_is_reported_without_inventing_findings(sdk, capsys):
    sdk.responses.append((200, monitor()))
    empty = {**RESULT, "traces_in_window": 0, "traces_analyzed": 0, "insights_created": 0, "insights_updated": 0}
    completion(sdk, result=empty)
    generate_insights.generate_insights(AGENT, monitor_id=MONITOR)
    output = capsys.readouterr().out
    assert "Traces in window: 0" in output and "Active insights in retained monitor: 0" in output


@pytest.mark.parametrize("status", ["failed", "cancelled", "skipped"])
def test_unsuccessful_run_propagates_without_reading_findings(monkeypatch, status):
    client = Mock()
    client.__enter__ = Mock(return_value=client)
    client.__exit__ = Mock(return_value=False)
    credential = Mock()
    credential.__enter__ = Mock(return_value=credential)
    credential.__exit__ = Mock(return_value=False)
    monkeypatch.setattr(generate_insights, "AIProjectClient", lambda **kwargs: client)
    monkeypatch.setattr(generate_insights, "DefaultAzureCredential", lambda: credential)
    operations = client.agent_insight_monitors
    operations.get.return_value = AgentInsightMonitor(monitor())
    operations.begin_create_run.return_value.details = {"run_id": RUN}
    operations.begin_create_run.return_value.result.return_value = AgentInsightRunResult(RESULT)
    operations.get_run.return_value = AgentInsightRun(run(status))

    with pytest.raises(ValueError, match=status):
        generate_insights.generate_insights(AGENT, monitor_id=MONITOR, project_endpoint=ENDPOINT)
    operations.begin_create_run.return_value.result.assert_called_once_with()
    operations.list_insights.assert_not_called()
    assert client.__exit__.called and credential.__exit__.called


@pytest.mark.parametrize("error", [HttpResponseError("permission denied"), ServiceRequestError("connection failed")])
def test_cli_errors_exit_nonzero(monkeypatch, error, capsys):
    monkeypatch.setattr(generate_insights, "generate_insights", Mock(side_effect=error))
    monkeypatch.setattr("sys.argv", ["generate_insights.py", AGENT])
    with pytest.raises(SystemExit) as failure:
        generate_insights.main()
    assert failure.value.code == 1
    assert str(error) in capsys.readouterr().err


def test_service_failure_does_not_trigger_creation(sdk):
    sdk.responses.append((403, {"error": {"code": "Forbidden", "message": "Missing Foundry User role"}}))
    with pytest.raises(HttpResponseError, match="Missing Foundry User"):
        generate_insights.generate_insights(AGENT)
    assert len(sdk.requests) == 1


def test_agent_must_exist_before_creating_monitor(sdk):
    sdk.responses.extend(
        [(200, {"data": []}), (404, {"error": {"code": "NotFound", "message": "Agent not registered"}})]
    )
    with pytest.raises(HttpResponseError, match="Agent not registered"):
        generate_insights.generate_insights(AGENT)
    assert all(request.method == "GET" for request in sdk.requests)


def test_failed_polling_preserves_run_id_and_propagates_error(sdk, capsys):
    sdk.responses.extend(
        [
            (200, monitor()),
            (201, run("in_progress", result=None)),
            (200, run("failed", result=None, error={"code": "Forbidden", "message": "Model access denied"})),
        ]
    )
    with pytest.raises(HttpResponseError, match="Model access denied"):
        generate_insights.generate_insights(AGENT, monitor_id=MONITOR)
    assert f"Run: {RUN}" in capsys.readouterr().out
    assert [request.method for request in sdk.requests] == ["GET", "POST", "GET"]


def test_missing_required_usage_is_not_reported_as_success(sdk, capsys):
    sdk.responses.append((200, monitor()))
    incomplete = {**RESULT, "token_usage": None}
    completion(sdk, result=incomplete)
    sdk.responses.pop()
    with pytest.raises(ValueError, match="required result/token usage"):
        generate_insights.generate_insights(AGENT, monitor_id=MONITOR)
    assert "Traces analyzed:" not in capsys.readouterr().out
