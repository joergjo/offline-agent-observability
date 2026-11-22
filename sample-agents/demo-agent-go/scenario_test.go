package main

import (
	"context"
	"fmt"
	"strings"
	"testing"

	"github.com/firebase/genkit/go/ai"
	"github.com/firebase/genkit/go/core/tracing"
	"github.com/firebase/genkit/go/genkit"
	"go.opentelemetry.io/otel/attribute"
	"go.opentelemetry.io/otel/codes"
	sdktrace "go.opentelemetry.io/otel/sdk/trace"
	"go.opentelemetry.io/otel/sdk/trace/tracetest"
)

func TestScenario(t *testing.T) {
	tests := []struct {
		name             string
		healthy          bool
		expired, records int
		tools            []string
	}{
		{"flawed", false, 3, 21, []string{historyTool, historyTool, historyTool, snapshotTool, historyTool, sensorTool}},
		{"healthy", true, 1, 1, []string{historyTool, snapshotTool, historyTool, sensorTool}},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			ctx := t.Context()
			recorder := tracetest.NewSpanRecorder()
			tp := sdktrace.NewTracerProvider(sdktrace.WithSpanProcessor(recorder))
			t.Cleanup(func() { _ = tp.Shutdown(context.WithoutCancel(ctx)) })
			configureGenkitTracing(tp)
			t.Cleanup(func() { tracing.SetInstrumentation(&tracing.OTelInstrumentation{}) })
			g := genkit.Init(ctx)
			s := scenario{healthy: tt.healthy, tracer: tp.Tracer("test")}
			round := 0
			model := genkit.DefineModel(g, "scripted", &ai.ModelOptions{
				Supports: &ai.ModelSupports{Tools: true, Multiturn: true, SystemRole: true},
			}, func(_ context.Context, req *ai.ModelRequest, _ ai.ModelStreamCallback) (*ai.ModelResponse, error) {
				i := round
				round++
				if i == len(tt.tools) && len(req.Tools) == 0 {
					return &ai.ModelResponse{Message: ai.NewModelTextMessage("Synthetic evidence brief."), FinishReason: ai.FinishReasonStop}, nil
				}
				if i >= len(tt.tools) || len(req.Tools) != 1 || req.Tools[0].Name != tt.tools[i] {
					return nil, fmt.Errorf("unexpected tools in round %d: %v", i+1, req.Tools)
				}
				name := tt.tools[i]
				args := map[string]any{}
				if name != snapshotTool {
					args["assetId"], args["shiftCount"] = assetID, 1
				}
				if name == historyTool {
					args["snapshotId"] = currentSnapshot
					if i < tt.expired {
						args["snapshotId"] = expiredSnapshot
					}
				}
				return &ai.ModelResponse{Message: ai.NewMessage(ai.RoleModel, nil,
					ai.NewToolRequestPart(&ai.ToolRequest{Name: name, Input: args}))}, nil
			})
			if brief, err := s.run(ctx, g, model); err != nil || brief != "Synthetic evidence brief." {
				t.Fatalf("run = %q, %v", brief, err)
			}
			if s.expired != tt.expired || s.calls != len(tt.tools) || s.records != tt.records || s.relevant != 1 || s.refreshes != 1 || !s.sensorRead {
				t.Fatalf("unexpected scenario totals: %+v", s)
			}
			spans := recorder.Ended()
			root := spans[len(spans)-1]
			expiredSpans, toolSpans := 0, 0
			var modelContent, genkitToolIO bool
			for _, span := range spans {
				attrs := attribute.NewSet(span.Attributes()...)
				if strings.HasPrefix(span.Name(), "chat ") {
					input, _ := attrs.Value("gen_ai.input.messages")
					output, _ := attrs.Value("gen_ai.output.messages")
					modelContent = modelContent || strings.Contains(input.AsString(), "PUMP-07") &&
						strings.Contains(output.AsString(), "Synthetic evidence brief.")
				}
				if span.Name() == "execute_tool "+historyTool {
					input, _ := attrs.Value("genkit.input")
					output, _ := attrs.Value("genkit.output")
					genkitToolIO = genkitToolIO || strings.Contains(input.AsString(), expiredSnapshot) &&
						strings.Contains(output.AsString(), "snapshot_expired")
				}
				if !strings.HasPrefix(span.Name(), "local_tool.") {
					continue
				}
				toolSpans++
				if span.Parent().TraceID() != root.SpanContext().TraceID() {
					t.Errorf("%s is not attached to the scenario trace", span.Name())
				}
				args, _ := attrs.Value("gen_ai.tool.call.arguments")
				result, _ := attrs.Value("gen_ai.tool.call.result")
				if args.AsString() == "" || result.AsString() == "" {
					t.Errorf("%s missing tool arguments or result", span.Name())
				}
				for _, attr := range span.Attributes() {
					switch attr.Key {
					case "demo.tool.outcome":
						if attr.Value.AsString() == "snapshot_expired" {
							expiredSpans++
							if span.Status().Code == codes.Error {
								t.Error("expired snapshot marked as a span error")
							}
						}
					}
				}
			}
			if !modelContent || !genkitToolIO {
				t.Errorf("Genkit span capture: model content = %t, tool I/O = %t", modelContent, genkitToolIO)
			}
			if expiredSpans != tt.expired || toolSpans != len(tt.tools) {
				t.Errorf("got %d expired spans and %d tool spans", expiredSpans, toolSpans)
			}
		})
	}
}

func TestEndpointURL(t *testing.T) {
	t.Setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "localhost:4317")
	t.Setenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", "")
	if got := endpointURL("http://localhost:4317", ""); got != "http://localhost:4317" {
		t.Fatalf("grpc endpointURL = %q, want http://localhost:4317", got)
	}
	t.Setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "localhost:4318")
	if got := endpointURL("http://localhost:4318", "/v1/traces"); got != "http://localhost:4318/v1/traces" {
		t.Fatalf("http endpointURL = %q, want http://localhost:4318/v1/traces", got)
	}
}
