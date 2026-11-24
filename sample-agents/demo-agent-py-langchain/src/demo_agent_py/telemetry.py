import os
from dataclasses import dataclass

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter as GrpcSpanExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter as HttpSpanExporter
from opentelemetry.instrumentation.genai.langchain import LangChainInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter

SERVICE_NAME = "example.demoagent.py"
SERVICE_VERSION = "1.0.0"
INSTRUMENTATION_SCOPE = "demo-agent-py"


@dataclass
class Telemetry:
    provider: TracerProvider
    langchain: LangChainInstrumentor
    httpx: HTTPXClientInstrumentor

    def shutdown(self) -> bool:
        flushed = self.provider.force_flush(10_000)
        self.langchain.uninstrument()
        self.httpx.uninstrument()
        self.provider.shutdown()
        return flushed


def configure_telemetry() -> Telemetry:
    protocol = os.getenv("OTEL_EXPORTER_OTLP_TRACES_PROTOCOL") or os.getenv(
        "OTEL_EXPORTER_OTLP_PROTOCOL", "grpc"
    )
    exporter = create_exporter(protocol.strip().lower())
    provider = TracerProvider(
        resource=Resource.create(
            {
                "service.name": SERVICE_NAME,
                "service.version": SERVICE_VERSION,
            }
        )
    )
    provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)

    os.environ["OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT"] = "SPAN_ONLY"
    langchain = LangChainInstrumentor()
    langchain.instrument(tracer_provider=provider)
    httpx = HTTPXClientInstrumentor()
    httpx.instrument(tracer_provider=provider)
    return Telemetry(provider=provider, langchain=langchain, httpx=httpx)


def create_exporter(protocol: str) -> SpanExporter:
    if protocol == "grpc":
        return GrpcSpanExporter()
    if protocol == "http/protobuf":
        return HttpSpanExporter()
    raise ValueError(f"unsupported OTLP traces protocol {protocol!r} (use grpc or http/protobuf)")
