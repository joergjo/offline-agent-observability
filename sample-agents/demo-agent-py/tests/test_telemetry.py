import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from demo_agent_py import telemetry


def test_telemetry_uses_otlp_configuration_and_captures_synthetic_content(monkeypatch: pytest.MonkeyPatch) -> None:
    exporter = InMemorySpanExporter()
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_TRACES_PROTOCOL", raising=False)
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_PROTOCOL", "grpc")
    monkeypatch.setattr(telemetry, "create_exporter", lambda protocol: exporter if protocol == "grpc" else None)

    configured = telemetry.configure_telemetry()
    with configured.provider.get_tracer("test").start_as_current_span("telemetry-smoke"):
        pass

    assert telemetry.os.environ["OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT"] == "SPAN_ONLY"
    assert configured.shutdown()
    exported = exporter.get_finished_spans()
    assert [span.name for span in exported] == ["telemetry-smoke"]
    assert exported[0].resource.attributes["service.name"] == telemetry.SERVICE_NAME


def test_telemetry_rejects_unsupported_protocol(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_TRACES_PROTOCOL", "https")
    with pytest.raises(ValueError, match="unsupported OTLP"):
        telemetry.create_exporter("https")
