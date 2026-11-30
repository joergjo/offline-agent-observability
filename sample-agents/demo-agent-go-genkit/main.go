package main

import (
	"cmp"
	"context"
	"errors"
	"flag"
	"fmt"
	"log"
	"os"
	"os/signal"
	"strings"
	"time"

	"github.com/firebase/genkit/go/ai"
	"github.com/firebase/genkit/go/core/tracing"
	"github.com/firebase/genkit/go/genkit"
	"github.com/firebase/genkit/go/plugins/ollama"
	"github.com/firebase/genkit/go/plugins/otelgenai"
	"go.opentelemetry.io/otel"
	"go.opentelemetry.io/otel/attribute"
	"go.opentelemetry.io/otel/exporters/otlp/otlptrace/otlptracegrpc"
	"go.opentelemetry.io/otel/exporters/otlp/otlptrace/otlptracehttp"
	"go.opentelemetry.io/otel/sdk/resource"
	sdktrace "go.opentelemetry.io/otel/sdk/trace"
)

const defaultModelName = "gemma4:26b"

type demoOptions struct {
	healthy   bool
	runs      int
	modelName string
}

func parseOptions(args []string) (demoOptions, error) {
	var options demoOptions
	flags := flag.NewFlagSet("demo-agent-go-genkit", flag.ContinueOnError)
	flags.BoolVar(&options.healthy, "healthy", false, "refresh immediately and honor archive filters")
	flags.IntVar(&options.runs, "runs", 10, "number of sequential runs (positive integer)")
	flags.StringVar(&options.modelName, "model", defaultModelName, "Ollama model (non-empty name)")
	if err := flags.Parse(args); err != nil {
		return options, err
	}
	if flags.NArg() != 0 || options.runs < 1 || options.modelName == "" {
		flags.Usage()
		return options, errors.New("expected no positional arguments, a positive --runs value, and a non-empty --model name")
	}
	return options, nil
}

func main() {
	options, err := parseOptions(os.Args[1:])
	if errors.Is(err, flag.ErrHelp) {
		return
	}
	if err != nil {
		log.Print(err)
		os.Exit(2)
	}
	if err := run(options.healthy, options.runs, options.modelName); err != nil {
		log.Print(err)
		os.Exit(1)
	}
}

func run(healthy bool, runs int, modelName string) (err error) {
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt)
	defer stop()
	provider, err := newTraceProvider(ctx)
	if err != nil {
		return err
	}
	defer func() {
		flushCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 10*time.Second)
		defer cancel()
		if flushErr := errors.Join(provider.ForceFlush(flushCtx), provider.Shutdown(flushCtx)); flushErr != nil {
			err = errors.Join(err, fmt.Errorf("flush trace exporter: %w", flushErr))
		}
	}()
	configureGenkitTracing(provider)

	local := &ollama.Ollama{ServerAddress: "http://127.0.0.1:11434", Timeout: 180}
	g := genkit.Init(ctx, genkit.WithPlugins(local))
	// Explicit registration uses Genkit's static capability list unless overridden.
	model := local.DefineModel(g, ollama.ModelDefinition{Name: modelName, Type: "chat"}, &ai.ModelOptions{
		Supports: &ai.ModelSupports{Tools: true, Multiturn: true, SystemRole: true},
	})
	s := scenario{healthy: healthy, tracer: provider.Tracer("demo-agent-go")}
	tools := s.registerTools(g)
	for index := range runs {
		if err := ctx.Err(); err != nil {
			return err
		}
		fmt.Printf("Run %d/%d\n", index+1, runs)
		// Registered tools retain this scenario's address; reset its state in place.
		s = scenario{healthy: healthy, tracer: s.tracer}
		runCtx, cancel := context.WithTimeout(ctx, 10*time.Minute)
		brief, err := s.runWithTools(runCtx, g, model, tools)
		cancel()
		if err != nil {
			return fmt.Errorf("run %d/%d: maintenance brief using local Ollama %s (pull it with 'ollama pull' first): %w",
				index+1, runs, modelName, err)
		}
		fmt.Println(brief)
	}
	return nil
}

func configureGenkitTracing(provider *sdktrace.TracerProvider) {
	otel.SetTracerProvider(provider)
	tracing.SetInstrumentation(otelgenai.New(&otelgenai.Options{
		TracerProvider:       provider,
		ContentCapturingMode: otelgenai.SpanOnly,
		CaptureActionIO:      true,
		EmitToolSpans:        true,
		DisableMetrics:       true,
	}))
}

func newTraceProvider(ctx context.Context) (*sdktrace.TracerProvider, error) {
	protocol := cmp.Or(os.Getenv("OTEL_EXPORTER_OTLP_TRACES_PROTOCOL"), os.Getenv("OTEL_EXPORTER_OTLP_PROTOCOL"), "grpc")
	res, err := resource.Merge(resource.NewSchemaless(
		attribute.String("service.name", "example.demoagent.go"),
		attribute.String("service.version", "1.0.0"),
	), resource.Environment())
	if err != nil {
		return nil, fmt.Errorf("configure trace resource: %w", err)
	}
	var exporter sdktrace.SpanExporter
	switch protocol {
	case "grpc":
		endpoint := endpointURL("http://localhost:4317", "")
		exporter, err = otlptracegrpc.New(ctx, otlptracegrpc.WithEndpointURL(endpoint))
	case "http/protobuf":
		endpoint := endpointURL("http://localhost:4318", "/v1/traces")
		exporter, err = otlptracehttp.New(ctx, otlptracehttp.WithEndpointURL(endpoint))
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
