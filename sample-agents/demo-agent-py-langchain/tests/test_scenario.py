import json

import pytest
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import BaseTool
from opentelemetry.instrumentation.genai.langchain import LangChainInstrumentor
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from demo_agent_py.ollama_model import create_model, request_options
from demo_agent_py.options import DemoOptions
from demo_agent_py.scenario import MaintenanceScenario
from demo_agent_py.tools import EXPIRED_SNAPSHOT, DemoTools

BRIEF = (
    "The supplied evidence records a pending lubricant follow-up for PUMP-07 and a small set of fictional "
    "sensor changes. No inspection record, current lubricant analysis, or validated predictive model is "
    "available. The relevant history and sensor summary describe observations from one completed shift only. "
    "They do not establish equipment condition, remaining useful life, or an operating decision. The other "
    "returned archive records are unrelated and were excluded."
)


class ScriptedChatModel(BaseChatModel):
    demo_tools: DemoTools
    refuse_tool: bool = False
    calls: int = 0
    tool_names: list[str] = []
    limits: list[int] = []
    snapshot_ids: list[str] = []

    @property
    def _llm_type(self) -> str:
        return "scripted-ollama"

    def bind_tools(
        self,
        tools: list[dict | type | BaseTool],
        *,
        tool_choice: str | None = None,
        **kwargs: object,
    ):
        return self.bind(tools=tools, tool_choice=tool_choice, **kwargs)

    def _generate(
        self,
        messages,
        stop=None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: object,
    ) -> ChatResult:
        del messages, stop, run_manager
        options = kwargs["options"]
        assert isinstance(options, dict)
        assert "num_predict" not in kwargs
        self.limits.append(int(options["num_predict"]))
        assert options["num_ctx"] == 4096
        assert options["temperature"] == 0
        self.calls += 1

        bound_tools = kwargs.get("tools") or []
        if not bound_tools:
            return ChatResult(
                generations=[
                    ChatGeneration(
                        message=AIMessage(
                            BRIEF,
                            usage_metadata={
                                "input_tokens": 100,
                                "output_tokens": 20,
                                "total_tokens": 120,
                            },
                            response_metadata={"done_reason": "stop"},
                        )
                    )
                ]
            )
        if self.refuse_tool:
            return ChatResult(generations=[ChatGeneration(message=AIMessage("not calling a tool"))])

        required_tool = bound_tools[0]
        name = required_tool.name if isinstance(required_tool, BaseTool) else str(required_tool["name"])
        self.tool_names.append(name)
        arguments: dict[str, object] = {}
        if name == "read_maintenance_history":
            snapshot = (
                EXPIRED_SNAPSHOT
                if self.demo_tools.snapshot_refreshes == 0
                else self.demo_tools.current_snapshot
            )
            self.snapshot_ids.append(snapshot)
            arguments = {
                "snapshotId": snapshot,
                "assetId": "PUMP-07",
                "shiftCount": 1,
            }
        elif name == "read_sensor_summary":
            arguments = {"assetId": "PUMP-07", "shiftCount": 1}
        return ChatResult(
            generations=[
                ChatGeneration(
                    message=AIMessage(
                        "",
                        tool_calls=[
                            {
                                "name": name,
                                "args": arguments,
                                "id": f"call-{self.calls}",
                                "type": "tool_call",
                            }
                        ],
                        usage_metadata={
                            "input_tokens": 100,
                            "output_tokens": 20,
                            "total_tokens": 120,
                        },
                    )
                )
            ]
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
    model = ScriptedChatModel(demo_tools=tools)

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
    model = ScriptedChatModel(demo_tools=tools, refuse_tool=True)

    with pytest.raises(RuntimeError, match="exactly one"):
        MaintenanceScenario(tools).run(model)

    assert model.calls == 1
    assert tools.calls == 0


@pytest.mark.parametrize("model_name", [None, "gemma4:26b", "custom:latest", "  ", " custom:latest "])
def test_ollama_output_limit_and_selected_model_are_sent(model_name: str | None) -> None:
    captured: dict[str, object] = {}

    class RecordingClient:
        def chat(self, **kwargs: object):
            captured.update(kwargs)
            raise RuntimeError("request captured")

    options = DemoOptions.parse([] if model_name is None else ["--model", model_name])
    model = create_model(options.model)
    model._client = RecordingClient()

    with pytest.raises(RuntimeError, match="request captured"):
        model.bind(options=request_options(256)).invoke([HumanMessage("test")])

    assert "num_predict" not in captured
    assert captured["model"] == ("gemma4:26b" if model_name is None else model_name)
    assert captured["options"] == {
        "num_ctx": 4096,
        "num_predict": 256,
        "temperature": 0,
    }


@pytest.mark.parametrize("healthy", [False, True])
def test_langchain_agent_emits_invoke_agent_span(healthy: bool) -> None:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    instrumentor = LangChainInstrumentor()
    instrumentor.instrument(tracer_provider=provider)
    tools = DemoTools(healthy=healthy, tracer=provider.get_tracer("test"))

    try:
        model = ScriptedChatModel(demo_tools=tools)
        MaintenanceScenario(tools, provider.get_tracer("test")).run(model)
    finally:
        instrumentor.uninstrument()

    spans = exporter.get_finished_spans()
    root = next(span for span in spans if span.name == "demo.mine_maintenance")
    agent = next(span for span in spans if span.name.startswith("invoke_agent"))
    assert agent.parent.span_id == root.context.span_id
    assert agent.attributes["gen_ai.operation.name"] == "invoke_agent"
    expected_name = f"MiningMaintenanceAgent-py-langchain-{'healthy' if healthy else 'flawed'}"
    assert agent.attributes["gen_ai.agent.name"] == expected_name
    assert root.attributes["gen_ai.agent.name"] == expected_name
    assert root.attributes["demo.variant"] == ("healthy" if healthy else "flawed")
    assert root.attributes["gen_ai.agent.id"] == (
        f"urn:demo:agent:mining-maintenance:py:langchain:{'healthy' if healthy else 'flawed'}"
    )
    tool_spans = [
        span
        for span in spans
        if span.attributes.get("gen_ai.operation.name") == "execute_tool"
    ]
    assert len(tool_spans) == tools.calls
    assert all(span.parent.span_id == agent.context.span_id for span in tool_spans)
    provider.shutdown()
