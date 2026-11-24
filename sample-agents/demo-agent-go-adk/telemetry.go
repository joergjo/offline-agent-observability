package main

import (
	"cmp"
	"context"
	"fmt"
	"os"
	"strings"

	"go.opentelemetry.io/otel/attribute"
	"go.opentelemetry.io/otel/exporters/otlp/otlptrace/otlptracegrpc"
	"go.opentelemetry.io/otel/exporters/otlp/otlptrace/otlptracehttp"
	"go.opentelemetry.io/otel/sdk/resource"
	sdktrace "go.opentelemetry.io/otel/sdk/trace"
)

func newTraceProvider(ctx context.Context) (*sdktrace.TracerProvider, error) {
	protocol := cmp.Or(os.Getenv("OTEL_EXPORTER_OTLP_TRACES_PROTOCOL"), os.Getenv("OTEL_EXPORTER_OTLP_PROTOCOL"), "grpc")
	res, err := resource.Merge(resource.NewSchemaless(
		attribute.String("service.name", "example.demoagent.go.adk"),
		attribute.String("service.version", "1.0.0"),
	), resource.Environment())
	if err != nil {
		return nil, fmt.Errorf("configure trace resource: %w", err)
	}
	var exporter sdktrace.SpanExporter
	switch protocol {
	case "grpc":
		exporter, err = otlptracegrpc.New(ctx, otlptracegrpc.WithEndpointURL(endpointURL("http://localhost:4317", "")))
	case "http/protobuf":
		exporter, err = otlptracehttp.New(ctx, otlptracehttp.WithEndpointURL(endpointURL("http://localhost:4318", "/v1/traces")))
	default:
		return nil, fmt.Errorf("unsupported OTLP traces protocol %q (use grpc or http/protobuf)", protocol)
	}
	if err != nil {
		return nil, fmt.Errorf("initialize OTLP trace exporter: %w", err)
	}
	return sdktrace.NewTracerProvider(sdktrace.WithResource(res), sdktrace.WithBatcher(exporter)), nil
}

func endpointURL(defaultBase, suffix string) string {
	if raw := strings.TrimSpace(os.Getenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT")); raw != "" {
		return ensureScheme(raw)
	}
	base := ensureScheme(cmp.Or(strings.TrimSpace(os.Getenv("OTEL_EXPORTER_OTLP_ENDPOINT")), defaultBase))
	if suffix == "" || strings.HasSuffix(base, suffix) {
		return base
	}
	return strings.TrimRight(base, "/") + suffix
}

func ensureScheme(endpoint string) string {
	if strings.Contains(endpoint, "://") {
		return endpoint
	}
	return "http://" + endpoint
}
