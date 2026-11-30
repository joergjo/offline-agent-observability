package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/firebase/genkit/go/ai"
	"github.com/firebase/genkit/go/core/tracing"
	"github.com/firebase/genkit/go/genkit"
	"go.opentelemetry.io/otel/attribute"
	"go.opentelemetry.io/otel/codes"
	sdktrace "go.opentelemetry.io/otel/sdk/trace"
	"go.opentelemetry.io/otel/sdk/trace/tracetest"
	"go.opentelemetry.io/otel/trace"
)

func TestOptions(t *testing.T) {
	t.Setenv("MODEL_NAME", "ignored:latest")
	for _, tt := range []struct {
		args []string
		want demoOptions
	}{
		{nil, demoOptions{runs: 10, modelName: "gemma4:26b"}},
		{[]string{"--model", "gemma4:26b"}, demoOptions{runs: 10, modelName: "gemma4:26b"}},
		{[]string{"--healthy", "--model", "custom:latest", "--runs", "3"}, demoOptions{true, 3, "custom:latest"}},
		{[]string{"--runs", "3", "--model", "custom:latest", "--healthy"}, demoOptions{true, 3, "custom:latest"}},
		{[]string{"--model", "  "}, demoOptions{runs: 10, modelName: "  "}},
		{[]string{"--model", " custom:latest "}, demoOptions{runs: 10, modelName: " custom:latest "}},
	} {
		got, err := parseOptions(tt.args)
		if err != nil || got != tt.want {
			t.Errorf("parseOptions(%q) = %+v, %v; want %+v", tt.args, got, err, tt.want)
		}
	}
	for _, args := range [][]string{{"--model"}, {"--model", ""}, {"--model="}, {"--runs", "0"}, {"--unknown"}} {
		if _, err := parseOptions(args); err == nil {
			t.Errorf("parseOptions(%q) accepted invalid arguments", args)
		}
	}
}

func TestRunBatch(t *testing.T) {
	for _, tt := range []struct {
		name      string
		healthy   bool
		runs      int
		failRun   int
		modelName string
	}{
		{"single-flawed", false, 1, 0, "gemma4:26b"},
		{"repeated-healthy", true, 3, 0, "gemma4:26b"},
		{"ten-flawed", false, 10, 0, "gemma4:26b"},
		{"stop-on-second-run-failure", false, 3, 2, "gemma4:26b"},
		{"custom-model", false, 1, 0, "custom:latest"},
		{"whitespace-model", false, 1, 0, "  "},
		{"padded-model", false, 1, 0, " custom:latest "},
	} {
		t.Run(tt.name, func(t *testing.T) {
			collector := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				_, _ = io.Copy(io.Discard, r.Body)
				w.Header().Set("Content-Type", "application/x-protobuf")
				w.WriteHeader(http.StatusOK)
			}))
			defer collector.Close()
			t.Setenv("OTEL_EXPORTER_OTLP_TRACES_PROTOCOL", "http/protobuf")
			t.Setenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", collector.URL+"/v1/traces")
			t.Setenv("OTEL_EXPORTER_OTLP_HEADERS", "")
			t.Setenv("OTEL_EXPORTER_OTLP_TRACES_HEADERS", "")
			t.Setenv("OLLAMA_API_KEY", "")
			t.Setenv("GENKIT_ENV", "prod")
			originalTransport := http.DefaultTransport
			t.Cleanup(func() {
				http.DefaultTransport = originalTransport
				tracing.SetInstrumentation(&tracing.OTelInstrumentation{})
			})
			tools := []string{historyTool, historyTool, historyTool, snapshotTool, historyTool, sensorTool, ""}
			expired := 3
			if tt.healthy {
				tools = []string{historyTool, snapshotTool, historyTool, sensorTool, ""}
				expired = 1
			}
			calls := 0
			failure := errors.New("scripted model failure")
			http.DefaultTransport = roundTripFunc(func(req *http.Request) (*http.Response, error) {
				if req.URL.Host != "127.0.0.1:11434" {
					return originalTransport.RoundTrip(req)
				}
				round := calls % len(tools)
				run := calls/len(tools) + 1
				calls++
				if run == tt.failRun {
					return nil, failure
				}
				var request struct {
					Model    string
					Messages []struct{ Role, Content string }
					Tools    []struct{ Function struct{ Name string } }
				}
				if err := json.NewDecoder(req.Body).Decode(&request); err != nil {
					return nil, err
				}
				if request.Model != tt.modelName {
					t.Errorf("request model = %q, want %q", request.Model, tt.modelName)
				}
				if round == 0 && len(request.Messages) != 3 {
					t.Errorf("run %d reused conversation: %v", run, request.Messages)
				}
				name := tools[round]
				message := map[string]any{"role": "assistant", "content": "Synthetic evidence brief."}
				if name != "" {
					if len(request.Tools) != 1 || request.Tools[0].Function.Name != name {
						t.Errorf("run %d round %d: unexpected tools %v", run, round, request.Tools)
					}
					args := map[string]any{}
					if name != snapshotTool {
						args["assetId"], args["shiftCount"] = assetID, 1
					}
					if name == historyTool {
						args["snapshotId"] = currentSnapshot
						if round < expired {
							args["snapshotId"] = expiredSnapshot
						}
					}
					message["content"] = ""
					message["tool_calls"] = []any{map[string]any{
						"function": map[string]any{"name": name, "arguments": args},
					}}
				} else if len(request.Tools) != 0 {
					t.Errorf("final round exposed tools: %v", request.Tools)
				}
				body, err := json.Marshal(map[string]any{
					"model": tt.modelName, "message": message, "done": true, "done_reason": "stop",
					"prompt_eval_count": 100, "eval_count": 20,
				})
				if err != nil {
					return nil, err
				}
				return &http.Response{
					StatusCode: http.StatusOK, Header: http.Header{"Content-Type": {"application/json"}},
					Body: io.NopCloser(strings.NewReader(string(body))), Request: req,
				}, nil
			})
			options, err := parseOptions([]string{"--model", tt.modelName})
			if err != nil {
				t.Fatal(err)
			}
			err = run(tt.healthy, tt.runs, options.modelName)
			wantCalls := tt.runs * len(tools)
			if tt.failRun != 0 {
				wantCalls = (tt.failRun-1)*len(tools) + 1
				if !errors.Is(err, failure) {
					t.Fatalf("run error = %v, want scripted failure", err)
				}
			} else if err != nil {
				t.Fatal(err)
			}
			if calls != wantCalls {
				t.Fatalf("model calls = %d, want %d", calls, wantCalls)
			}
		})
	}
}

type roundTripFunc func(*http.Request) (*http.Response, error)

func (f roundTripFunc) RoundTrip(req *http.Request) (*http.Response, error) {
	return f(req)
}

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
			rootAttrs := attribute.NewSet(root.Attributes()...)
			if root.Name() != "invoke_agent MiningMaintenanceAgent-go-genkit-"+tt.name {
				t.Errorf("unexpected invocation span name %q", root.Name())
			}
			if root.SpanKind() != trace.SpanKindInternal || root.Parent().IsValid() {
				t.Errorf("expected INTERNAL root span, got kind %s and parent %v", root.SpanKind(), root.Parent())
			}
			if name, _ := rootAttrs.Value("gen_ai.agent.name"); name.AsString() != "MiningMaintenanceAgent-go-genkit-"+tt.name {
				t.Errorf("unexpected agent name %q", name.AsString())
			}
			if id, _ := rootAttrs.Value("gen_ai.agent.id"); id.AsString() != "urn:demo:agent:mining-maintenance:go:genkit:"+tt.name {
				t.Errorf("unexpected agent ID %q", id.AsString())
			}
			parents := make(map[trace.SpanID]trace.SpanID, len(spans))
			invocations := 0
			for _, span := range spans {
				parents[span.SpanContext().SpanID()] = span.Parent().SpanID()
				attrs := attribute.NewSet(span.Attributes()...)
				if operation, _ := attrs.Value("gen_ai.operation.name"); operation.AsString() == "invoke_agent" {
					invocations++
					if span.SpanContext().SpanID() != root.SpanContext().SpanID() {
						t.Errorf("invoke_agent operation is not on the root span")
					}
				}
			}
			if invocations != 1 {
				t.Errorf("got %d invocation spans, want exactly one", invocations)
			}
			expiredSpans, toolSpans := 0, 0
			var modelContent, genkitToolIO bool
			for _, span := range spans {
				if span.SpanContext().SpanID() != root.SpanContext().SpanID() {
					parent := span.Parent().SpanID()
					for hops := 0; parent.IsValid() && parent != root.SpanContext().SpanID() && hops < len(spans); hops++ {
						parent = parents[parent]
					}
					if span.SpanContext().TraceID() != root.SpanContext().TraceID() || parent != root.SpanContext().SpanID() {
						t.Errorf("%s is not a descendant of the invocation span", span.Name())
					}
				}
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
