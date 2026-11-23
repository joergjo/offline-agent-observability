import json

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import BaseTool
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from demo_agent_py.ollama_model import create_model, request_options
from demo_agent_py.scenario import MaintenanceScenario
from demo_agent_py.tools import EXPIRED_SNAPSHOT, DemoTools

BRIEF = (
    "The supplied evidence records a pending lubricant follow-up for PUMP-07 and a small set of fictional "
    "sensor changes. No inspection record, current lubricant analysis, or validated predictive model is "
    "available. The relevant history and sensor summary describe observations from one completed shift only. "
    "They do not establish equipment condition, remaining useful life, or an operating decision. The other "
    "returned archive records are unrelated and were excluded."
)


class ScriptedModel:
    def __init__(self) -> None:
        self.calls = 0
        self.tool_names: list[str] = []
        self.limits: list[int] = []
        self.pending_limit = 384
        self.required_tool: BaseTool | None = None

    def bind(self, **kwargs: object) -> ScriptedModel:
        if "num_predict" in kwargs:
            raise TypeError("Client.chat() got an unexpected keyword argument 'num_predict'")
        if "options" in kwargs:
            options = kwargs["options"]
            assert isinstance(options, dict)
            self.pending_limit = int(options["num_predict"])
            assert options["num_ctx"] == 4096
            assert options["temperature"] == 0
        return self

    def bind_tools(self, tools: list[BaseTool]) -> ScriptedModel:
        assert len(tools) == 1
        self.required_tool = tools[0]
        return self

    def invoke(self, input) -> AIMessage:
        del input
        self.calls += 1
        self.limits.append(self.pending_limit)
        if self.required_tool is None:
            return AIMessage(
                BRIEF,
                usage_metadata={"input_tokens": 100, "output_tokens": 20, "total_tokens": 120},
                response_metadata={"done_reason": "stop"},
            )

        name = self.required_tool.name
        self.tool_names.append(name)
        arguments: dict[str, object] = {}
        if name == "read_maintenance_history":
            arguments = {
                "snapshotId": EXPIRED_SNAPSHOT,
                "assetId": "PUMP-07",
                "shiftCount": 1,
            }
        elif name == "read_sensor_summary":
            arguments = {"assetId": "PUMP-07", "shiftCount": 1}
        self.required_tool = None
        return AIMessage(
            "",
            tool_calls=[
                {
                    "name": name,
                    "args": arguments,
                    "id": f"call-{self.calls}",
                    "type": "tool_call",
                }
            ],
            usage_metadata={"input_tokens": 100, "output_tokens": 20, "total_tokens": 120},
        )


@pytest.mark.parametrize(
    ("healthy", "expected_calls", "expected_expired", "expected_records"),
    [(False, 6, 3, 21), (True, 4, 1, 1)],
)
def test_complete_trajectory(healthy: bool, expected_calls: int, expected_expired: int, expected_records: int) -> None:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = provider.get_tracer("test")
    tools = DemoTools(healthy, tracer)
    model = SnapshotAwareScriptedModel(tools)

    result = MaintenanceScenario(tools, tracer).run(model)

    assert result == BRIEF
    assert tools.calls == expected_calls
    assert tools.expired_snapshot_attempts == expected_expired
    assert tools.snapshot_refreshes == 1
    assert tools.archive_records == expected_records
    assert tools.relevant_archive_records == 1
    assert tools.sensor_summary_read
    assert model.calls == expected_calls + 1
    assert model.limits == [384] * expected_calls + [256]
    assert model.snapshot_ids == [
        *([EXPIRED_SNAPSHOT] * expected_expired),
        tools.current_snapshot,
    ]

    spans = exporter.get_finished_spans()
    root = next(span for span in spans if span.name == "demo.mine_maintenance")
    assert root.attributes["demo.tool.calls"] == expected_calls
    assert root.attributes["demo.archive.returned_records"] == expected_records
    expired_spans = [
        span for span in spans if span.attributes.get("demo.tool.outcome") == "snapshot_expired"
    ]
    assert len(expired_spans) == expected_expired
    assert all(span.attributes["demo.tool.retryable"] is False for span in expired_spans)
    assert all(span.status.status_code.name != "ERROR" for span in expired_spans)
    local_spans = [span for span in spans if span.name.startswith("local_tool.")]
    assert len(local_spans) == expected_calls
    assert all(span.context.trace_id == root.context.trace_id for span in local_spans)
    assert all("gen_ai.tool.call.arguments" in span.attributes for span in local_spans)
    assert all("gen_ai.tool.call.result" in span.attributes for span in local_spans)
    provider.shutdown()


class SnapshotAwareScriptedModel(ScriptedModel):
    def __init__(self, tools: DemoTools) -> None:
        super().__init__()
        self.tools = tools
        self.snapshot_ids: list[str] = []

    def invoke(self, input) -> AIMessage:
        if self.required_tool is not None and self.required_tool.name == "read_maintenance_history":
            snapshot = EXPIRED_SNAPSHOT if self.tools.snapshot_refreshes == 0 else self.tools.current_snapshot
            self.snapshot_ids.append(snapshot)
        response = super().invoke(input)
        if response.tool_calls and response.tool_calls[0]["name"] == "read_maintenance_history":
            response.tool_calls[0]["args"]["snapshotId"] = self.snapshot_ids[-1]
        return response


@pytest.mark.parametrize("healthy", [False, True])
def test_archive_reports_actual_scope(healthy: bool) -> None:
    tools = DemoTools(healthy)
    registered = tools.create_tools()
    expired = json.loads(
        registered["read_maintenance_history"].invoke(
            {"snapshotId": EXPIRED_SNAPSHOT, "assetId": "PUMP-07", "shiftCount": 1}
        )
    )
    assert expired["status"] == "snapshot_expired"
    assert expired["retryable"] is False

    snapshot = json.loads(registered["get_current_snapshot"].invoke({}))["snapshotId"]
    history = json.loads(
        registered["read_maintenance_history"].invoke(
            {"snapshotId": snapshot, "assetId": "PUMP-07", "shiftCount": 1}
        )
    )
    assert len(history["records"]) == (1 if healthy else 21)
    assert history["requestedScope"] == {"assetId": "PUMP-07", "shiftCount": 1}
    assert history["returnedScope"]["shiftCount"] == (1 if healthy else 7)
    assert tools.relevant_archive_records == 1

    with pytest.raises(ValueError, match="PUMP-07"):
        registered["read_sensor_summary"].invoke({"assetId": "../../etc/passwd", "shiftCount": 1})
    with pytest.raises(ValueError, match="last completed shift"):
        registered["read_sensor_summary"].invoke({"assetId": "PUMP-07", "shiftCount": 2})


def test_run_rejects_missing_required_tool() -> None:
    tools = DemoTools()
    model = RefusingModel()

    with pytest.raises(RuntimeError, match="exactly one"):
        MaintenanceScenario(tools).run(model)

    assert model.calls == 1
    assert tools.calls == 0


class RefusingModel(ScriptedModel):
    def bind_tools(self, tools: list[BaseTool]) -> RefusingModel:
        self.required_tool = tools[0]
        return self

    def invoke(self, input) -> AIMessage:
        del input
        self.calls += 1
        return AIMessage("not calling a tool")


def test_ollama_output_limit_is_sent_inside_request_options() -> None:
    captured: dict[str, object] = {}

    class RecordingClient:
        def chat(self, **kwargs: object):
            captured.update(kwargs)
            raise RuntimeError("request captured")

    model = create_model()
    model._client = RecordingClient()

    with pytest.raises(RuntimeError, match="request captured"):
        model.bind(options=request_options(256)).invoke([HumanMessage("test")])

    assert "num_predict" not in captured
    assert captured["options"] == {
        "num_ctx": 4096,
        "num_predict": 256,
        "temperature": 0,
    }
