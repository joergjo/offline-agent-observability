package main

import (
	"context"
	"errors"
	"io"
	"net/http"
	"strings"
	"testing"

	"google.golang.org/adk/v2/model"
	"google.golang.org/genai"
)

func TestOllamaResponseValidation(t *testing.T) {
	for _, tt := range []struct {
		name   string
		status int
		body   string
		want   string
	}{
		{"missing-model", 404, `{"error":"model not found"}`, "model not found"},
		{"malformed", 200, `{`, "decode Ollama response"},
		{"provider-error", 200, `{"error":"synthetic failure"}`, "synthetic failure"},
		{"not-done", 200, `{"message":{"role":"assistant"},"done":false}`, "incomplete"},
		{"wrong-role", 200, `{"message":{"role":"user"},"done":true}`, "non-assistant"},
		{"missing-finish", 200, `{"message":{"role":"assistant"},"done":true}`, "finish reason"},
		{"missing-usage", 200, `{"message":{"role":"assistant","content":"Fictional brief."},"done":true,"done_reason":"stop"}`, ""},
	} {
		t.Run(tt.name, func(t *testing.T) {
			m := &ollamaModel{name: defaultModelName, client: &http.Client{Transport: roundTripFunc(func(r *http.Request) (*http.Response, error) {
				return &http.Response{StatusCode: tt.status, Body: io.NopCloser(strings.NewReader(tt.body)), Header: http.Header{}, Request: r}, nil
			})}}
			req := &model.LLMRequest{Config: &genai.GenerateContentConfig{MaxOutputTokens: 256}}
			for response, err := range m.GenerateContent(t.Context(), req, false) {
				if tt.want != "" {
					if err == nil || !strings.Contains(err.Error(), tt.want) {
						t.Fatalf("error = %v, want %q", err, tt.want)
					}
				} else if err != nil || response == nil || response.UsageMetadata != nil {
					t.Fatalf("missing usage must remain absent: response=%+v error=%v", response, err)
				}
			}
		})
	}
}

func TestOllamaCancellationAndStreaming(t *testing.T) {
	called := false
	m := &ollamaModel{name: defaultModelName, client: &http.Client{Transport: roundTripFunc(func(r *http.Request) (*http.Response, error) {
		called = true
		return nil, r.Context().Err()
	})}}
	req := &model.LLMRequest{Config: &genai.GenerateContentConfig{MaxOutputTokens: 256}}
	for _, err := range m.GenerateContent(t.Context(), req, true) {
		if err == nil {
			t.Fatal("streaming was accepted")
		}
	}
	if called {
		t.Fatal("unsupported streaming sent an HTTP request")
	}
	ctx, cancel := context.WithCancel(t.Context())
	cancel()
	for _, err := range m.GenerateContent(ctx, req, false) {
		if !errors.Is(err, context.Canceled) {
			t.Fatalf("cancellation lost: %v", err)
		}
	}
}

func TestEndpointURL(t *testing.T) {
	for _, tt := range []struct{ base, specific, suffix, want string }{
		{"localhost:4317", "", "", "http://localhost:4317"},
		{"http://localhost:4318/", "", "/v1/traces", "http://localhost:4318/v1/traces"},
		{"http://unused:4318", "http://localhost:9999/custom", "/v1/traces", "http://localhost:9999/custom"},
	} {
		t.Run(tt.want, func(t *testing.T) {
			t.Setenv("OTEL_EXPORTER_OTLP_ENDPOINT", tt.base)
			t.Setenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", tt.specific)
			if got := endpointURL("http://localhost:4317", tt.suffix); got != tt.want {
				t.Fatalf("endpoint = %q, want %q", got, tt.want)
			}
		})
	}
	t.Setenv("OTEL_EXPORTER_OTLP_TRACES_PROTOCOL", "unsupported")
	if _, err := newTraceProvider(t.Context()); err == nil {
		t.Fatal("unsupported protocol was accepted")
	}
}
