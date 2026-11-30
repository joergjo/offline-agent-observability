package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"slices"
	"strings"
	"sync"
	"testing"

	"go.opentelemetry.io/contrib/instrumentation/net/http/otelhttp"
	"go.opentelemetry.io/otel"
	"go.opentelemetry.io/otel/attribute"
	"go.opentelemetry.io/otel/codes"
	sdktrace "go.opentelemetry.io/otel/sdk/trace"
	"go.opentelemetry.io/otel/sdk/trace/tracetest"
	collectortrace "go.opentelemetry.io/proto/otlp/collector/trace/v1"
	"google.golang.org/protobuf/encoding/protojson"
	"google.golang.org/protobuf/proto"
)

type roundTripFunc func(*http.Request) (*http.Response, error)

func (f roundTripFunc) RoundTrip(req *http.Request) (*http.Response, error) { return f(req) }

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

func TestADKWithOllamaAndOTLP(t *testing.T) {
	var mu sync.Mutex
	var exports []*collectortrace.ExportTraceServiceRequest
	collector := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/v1/traces" || r.Header.Get("Demo-Collector") != "synthetic" {
			t.Errorf("unexpected OTLP request: %s %v", r.URL, r.Header)
		}
		data, err := io.ReadAll(r.Body)
		if err != nil {
			t.Error(err)
			w.WriteHeader(http.StatusBadRequest)
			return
		}
		message := &collectortrace.ExportTraceServiceRequest{}
		if err := proto.Unmarshal(data, message); err != nil {
			t.Error(err)
			w.WriteHeader(http.StatusBadRequest)
			return
		}
		mu.Lock()
		exports = append(exports, message)
		mu.Unlock()
		w.Header().Set("Content-Type", "application/x-protobuf")
	}))
	defer collector.Close()
	t.Setenv("OTEL_EXPORTER_OTLP_PROTOCOL", "grpc")
	t.Setenv("OTEL_EXPORTER_OTLP_TRACES_PROTOCOL", "http/protobuf")
	t.Setenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", collector.URL+"/v1/traces")
	t.Setenv("OTEL_EXPORTER_OTLP_TRACES_HEADERS", "demo-collector=synthetic")
	t.Setenv("OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT", "SPAN_ONLY")
	t.Setenv("ADK_TELEMETRY_SCHEMA_VERSION_OPT_IN", "otel_semconv_1_44")
	provider, err := newTraceProvider(t.Context())
	if err != nil {
		t.Fatal(err)
	}
	defer func() {
		if err := provider.Shutdown(context.Background()); err != nil {
			t.Error(err)
		}
	}()
	recorder := tracetest.NewSpanRecorder()
	provider.RegisterSpanProcessor(recorder)
	// ADK retains the global proxy provider initialized at package load.
	otel.SetTracerProvider(provider)

	for _, tt := range []struct {
		name      string
		healthy   bool
		runs      int
		fault     string
		modelName string
	}{
		{name: "flawed", runs: 1},
		{name: "healthy", healthy: true, runs: 1},
		{name: "custom-model", runs: 1, modelName: "custom:latest"},
		{name: "whitespace-model", runs: 1, modelName: "  "},
		{name: "padded-model", runs: 1, modelName: " custom:latest "},
		{name: "fresh-state-ten-flawed", runs: 10},
		{name: "fresh-state-three-healthy", healthy: true, runs: 3},
		{name: "stop-batch-on-second-failure", runs: 3, fault: "http"},
		{name: "premature-brief", runs: 1, fault: "premature"},
		{name: "wrong-tool", runs: 1, fault: "tool"},
		{name: "wrong-snapshot", runs: 1, fault: "snapshot"},
		{name: "wrong-scope", runs: 1, fault: "scope"},
		{name: "multiple-calls", runs: 1, fault: "multiple"},
		{name: "empty-final", runs: 1, fault: "empty"},
		{name: "truncated-final", runs: 1, fault: "truncated"},
		{name: "canceled-inference", runs: 1, fault: "cancel"},
	} {
		t.Run(tt.name, func(t *testing.T) {
			var args []string
			if tt.modelName != "" {
				args = []string{"--model", tt.modelName}
			}
			options, err := parseOptions(args)
			if err != nil {
				t.Fatal(err)
			}
			modelName := options.modelName
			ctx, cancel := context.WithCancel(t.Context())
			defer cancel()
			start := len(recorder.Ended())
			sequence := []string{historyTool, historyTool, historyTool, snapshotTool, historyTool, sensorTool, ""}
			expired, records := 3, 21
			if tt.healthy {
				sequence = []string{historyTool, snapshotTool, historyTool, sensorTool, ""}
				expired, records = 1, 1
			}
			modelCalls := 0
			transport := roundTripFunc(func(r *http.Request) (*http.Response, error) {
				if r.Method != http.MethodPost || r.URL.String() != "http://127.0.0.1:11434/api/chat" {
					return nil, fmt.Errorf("unexpected inference endpoint: %s %s", r.Method, r.URL)
				}
				run, round := modelCalls/len(sequence)+1, modelCalls%len(sequence)
				modelCalls++
				if tt.fault == "cancel" {
					cancel()
					return nil, r.Context().Err()
				}
				if tt.fault == "http" && run == 2 {
					return jsonResponse(r, http.StatusServiceUnavailable, map[string]string{"error": "scripted unavailable"})
				}
				var request ollamaRequest
				if err := json.NewDecoder(r.Body).Decode(&request); err != nil {
					return nil, err
				}
				if request.Model != modelName || request.Stream || request.Think ||
					request.Options.NumCtx != 4096 || request.Options.Temperature != 0 {
					t.Errorf("unexpected Ollama provider settings: %+v", request)
				}
				if round == 0 && (len(request.Messages) != 3 || !strings.Contains(request.Messages[1].Content, expiredSnapshot)) {
					t.Errorf("run %d did not start a fresh conversation: %+v", run, request.Messages)
				}
				name := sequence[round]
				outputLimit := int32(384)
				if name == "" {
					outputLimit = 256
					if len(request.Tools) != 0 {
						t.Errorf("final completion exposed tools: %+v", request.Tools)
					}
				} else if len(request.Tools) != 1 || request.Tools[0].Function.Name != name {
					t.Errorf("run %d round %d exposed wrong tools: %+v", run, round, request.Tools)
				} else if name == historyTool {
					schema, ok := request.Tools[0].Function.Parameters.(map[string]any)
					if !ok || schema["type"] != "object" {
						t.Errorf("invalid serialized parameter schema: %v", request.Tools[0].Function.Parameters)
					}
					properties, _ := schema["properties"].(map[string]any)
					for _, key := range []string{"assetId", "shiftCount", "snapshotId"} {
						if properties[key] == nil {
							t.Errorf("history schema missing %s: %v", key, schema)
						}
					}
				}
				if request.Options.NumPredict != outputLimit {
					t.Errorf("output limit = %d, want %d", request.Options.NumPredict, outputLimit)
				}
				if name == "" {
					assertHistoryInConversation(t, request.Messages, records)
				}
				message := ollamaMessage{Role: "assistant", Content: "Synthetic evidence brief."}
				if name != "" {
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
					message.Content = ""
					message.ToolCalls = []ollamaToolCall{{Function: ollamaFunction{Name: name, Arguments: args}}}
				}
				finish := "stop"
				if round == 0 {
					switch tt.fault {
					case "premature":
						message.ToolCalls = nil
						message.Content = "An ungrounded premature brief."
					case "tool":
						message.ToolCalls[0].Function.Name = snapshotTool
					case "snapshot":
						message.ToolCalls[0].Function.Arguments["snapshotId"] = currentSnapshot
					case "scope":
						message.ToolCalls[0].Function.Arguments["assetId"] = "PUMP-08"
					case "multiple":
						message.ToolCalls = append(message.ToolCalls, message.ToolCalls[0])
					}
				}
				if name == "" {
					switch tt.fault {
					case "empty":
						message.Content = ""
					case "truncated":
						finish = "length"
					}
				}
				return jsonResponse(r, http.StatusOK, ollamaResponse{
					Message: message, Done: true, DoneReason: finish,
					PromptEvalCount: new(int32(100)), EvalCount: new(int32(20)),
				})
			})
			client := &http.Client{Transport: otelhttp.NewTransport(transport)}
			llm := &ollamaModel{client: client, name: modelName}
			if llm.Name() != modelName {
				t.Fatalf("model identity = %q, want %q", llm.Name(), modelName)
			}
			err = runBatch(ctx, tt.healthy, tt.runs, llm, provider.Tracer("test"))
			spans := recorder.Ended()[start:]
			if tt.fault != "" {
				if err == nil {
					t.Fatal("invalid/incomplete run was accepted")
				}
				wantCalls := 1
				if slices.Contains([]string{"empty", "truncated"}, tt.fault) {
					wantCalls = len(sequence)
				} else if tt.fault == "http" {
					wantCalls = len(sequence) + 1
				}
				if modelCalls != wantCalls {
					t.Errorf("model calls = %d, want %d; error = %v", modelCalls, wantCalls, err)
				}
				if tt.fault == "cancel" && !errors.Is(err, context.Canceled) {
					t.Errorf("cancellation lost: %v", err)
				}
				if root := spans[len(spans)-1]; root.Name() != "demo.mine_maintenance" || root.Status().Code != codes.Error {
					t.Error("failed scenario root was not marked Error")
				}
				return
			}
			if err != nil {
				t.Fatal(err)
			}
			if modelCalls != tt.runs*len(sequence) {
				t.Fatalf("model calls = %d, want %d", modelCalls, tt.runs*len(sequence))
			}
			assertTraceEvidence(t, spans, tt.runs, len(sequence)-1, expired, records, tt.healthy)
		})
	}
	if err := provider.ForceFlush(t.Context()); err != nil {
		t.Fatal(err)
	}
	mu.Lock()
	defer mu.Unlock()
	var gotModel, gotAgent, gotTool, gotContent, gotUsage bool
	for _, export := range exports {
		for _, rs := range export.ResourceSpans {
			var service string
			for _, attr := range rs.Resource.Attributes {
				if attr.Key == "service.name" {
					service = attr.Value.GetStringValue()
				}
			}
			if service != "example.demoagent.go.adk" {
				t.Errorf("OTLP service.name = %q", service)
			}
			for _, scope := range rs.ScopeSpans {
				for _, span := range scope.Spans {
					gotAgent = gotAgent || strings.HasPrefix(span.Name, "invoke_agent")
					gotModel = gotModel || strings.HasPrefix(span.Name, "generate_content")
					gotTool = gotTool || strings.HasPrefix(span.Name, "execute_tool")
					for _, attr := range span.Attributes {
						if attr.Key == "gen_ai.input.messages" {
							content, err := protojson.Marshal(attr.Value)
							if err != nil {
								t.Fatal(err)
							}
							gotContent = gotContent || strings.Contains(string(content), assetID)
						}
						gotUsage = gotUsage || attr.Key == "gen_ai.usage.input_tokens" && attr.Value.GetIntValue() == 100
					}
				}
			}
		}
	}
	if !gotModel || !gotAgent || !gotTool || !gotContent || !gotUsage {
		t.Fatalf("OTLP capture: model=%t agent=%t tool=%t content=%t usage=%t", gotModel, gotAgent, gotTool, gotContent, gotUsage)
	}
}

func jsonResponse(req *http.Request, status int, value any) (*http.Response, error) {
	data, err := json.Marshal(value)
	if err != nil {
		return nil, err
	}
	return &http.Response{
		StatusCode: status, Request: req, Header: http.Header{"Content-Type": {"application/json"}},
		Body: io.NopCloser(strings.NewReader(string(data))),
	}, nil
}

func assertHistoryInConversation(t *testing.T, messages []ollamaMessage, records int) {
	t.Helper()
	for _, message := range messages {
		if message.Role != "tool" || message.ToolName != historyTool {
			continue
		}
		var result struct {
			Status         string          `json:"status"`
			RequestedScope scope           `json:"requestedScope"`
			Records        []archiveRecord `json:"records"`
		}
		if err := json.Unmarshal([]byte(message.Content), &result); err != nil {
			t.Fatal(err)
		}
		if result.Status == "ok" {
			if len(result.Records) != records || result.RequestedScope.AssetID != assetID || result.RequestedScope.ShiftCount != 1 {
				t.Errorf("wrong archive evidence sent to model: %+v", result)
			}
			return
		}
	}
	t.Error("successful archive result missing from completion request")
}

func assertTraceEvidence(t *testing.T, spans []sdktrace.ReadOnlySpan, runs, calls, expired, records int, healthy bool) {
	t.Helper()
	rootIDs := map[string]bool{}
	models, agents, tools, localTools, expiredSpans, httpSpans := 0, 0, 0, 0, 0, 0
	variant := "flawed"
	if healthy {
		variant = "healthy"
	}
	for _, span := range spans {
		attrs := attribute.NewSet(span.Attributes()...)
		if span.Status().Code == codes.Error {
			t.Errorf("unexpected failed span: %s %s", span.Name(), span.Status().Description)
		}
		switch {
		case span.Name() == "demo.mine_maintenance":
			if name, _ := attrs.Value("gen_ai.agent.name"); name.AsString() != "MiningMaintenanceAgent-go-adk-"+variant {
				t.Errorf("unexpected scenario agent name %q", name.AsString())
			}
			rootIDs[span.SpanContext().TraceID().String()] = true
			for key, expected := range map[attribute.Key]int{
				"demo.tool.calls": calls, "demo.archive.expired_attempts": expired,
				"demo.archive.returned_records": records, "demo.archive.relevant_records": 1,
			} {
				if actual, ok := attrs.Value(key); !ok || actual.AsInt64() != int64(expected) {
					t.Errorf("%s = %v, want %d", key, actual, expected)
				}
			}
			if id, _ := attrs.Value("gen_ai.agent.id"); id.AsString() != "urn:demo:agent:mining-maintenance:go:adk:"+variant {
				t.Errorf("unexpected agent ID %q", id.AsString())
			}
		case strings.HasPrefix(span.Name(), "invoke_agent"):
			agents++
			if name, _ := attrs.Value("gen_ai.agent.name"); name.AsString() != "MiningMaintenanceAgent-go-adk-"+variant {
				t.Errorf("unexpected ADK agent name %q", name.AsString())
			}
		case strings.HasPrefix(span.Name(), "generate_content"):
			models++
			for key, expected := range map[attribute.Key]int64{"gen_ai.usage.input_tokens": 100, "gen_ai.usage.output_tokens": 20} {
				if value, ok := attrs.Value(key); !ok || value.AsInt64() != expected {
					t.Errorf("missing/incorrect provider count %s = %v", key, value)
				}
			}
		case strings.HasPrefix(span.Name(), "execute_tool"):
			tools++
		case strings.HasPrefix(span.Name(), "local_tool."):
			localTools++
			args, _ := attrs.Value("gen_ai.tool.call.arguments")
			result, _ := attrs.Value("gen_ai.tool.call.result")
			if args.AsString() == "" || result.AsString() == "" {
				t.Errorf("%s is missing synthetic arguments/result", span.Name())
			}
			if outcome, _ := attrs.Value("demo.tool.outcome"); outcome.AsString() == "snapshot_expired" {
				expiredSpans++
				if retryable, _ := attrs.Value("demo.tool.retryable"); retryable.AsBool() {
					t.Error("expired snapshot incorrectly marked retryable")
				}
			}
		}
		if _, ok := attrs.Value("http.request.method"); ok {
			httpSpans++
		}
	}
	if len(rootIDs) != runs || agents != runs || models != runs*(calls+1) || tools != runs*calls ||
		localTools != runs*calls || expiredSpans != runs*expired || httpSpans != models {
		t.Errorf("trace counts: roots=%d agents=%d models=%d tools=%d local=%d expired=%d http=%d",
			len(rootIDs), agents, models, tools, localTools, expiredSpans, httpSpans)
	}
	for _, span := range spans {
		if !rootIDs[span.SpanContext().TraceID().String()] {
			t.Errorf("%s is not attached to a scenario trace", span.Name())
		}
	}
}
