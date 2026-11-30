package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"log"
	"net/http"
	"os"
	"os/signal"
	"time"

	"go.opentelemetry.io/contrib/instrumentation/net/http/otelhttp"
	"go.opentelemetry.io/otel"
	"go.opentelemetry.io/otel/trace"
	"google.golang.org/adk/v2/model"
)

type demoOptions struct {
	healthy   bool
	runs      int
	modelName string
}

func parseOptions(args []string) (demoOptions, error) {
	var options demoOptions
	flags := flag.NewFlagSet("demo-agent-go-adk", flag.ContinueOnError)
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
	// This sample always captures fictional content, regardless of inherited settings.
	if err := os.Setenv("OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT", "SPAN_ONLY"); err != nil {
		return err
	}
	provider, err := newTraceProvider(ctx)
	if err != nil {
		return err
	}
	otel.SetTracerProvider(provider)
	defer func() {
		flushCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 10*time.Second)
		defer cancel()
		if flushErr := errors.Join(provider.ForceFlush(flushCtx), provider.Shutdown(flushCtx)); flushErr != nil {
			err = errors.Join(err, fmt.Errorf("flush trace exporter: %w", flushErr))
		}
	}()
	client := &http.Client{
		Timeout: 180 * time.Second,
		Transport: otelhttp.NewTransport(&http.Transport{
			// Inference stays on loopback, even when HTTP_PROXY is set.
			Proxy: nil,
		}),
		CheckRedirect: func(*http.Request, []*http.Request) error {
			return errors.New("Ollama redirects are not allowed")
		},
	}
	defer client.CloseIdleConnections()
	return runBatch(ctx, healthy, runs, &ollamaModel{client: client, name: modelName}, provider.Tracer("demo-agent-go-adk"))
}

func runBatch(ctx context.Context, healthy bool, runs int, llm model.LLM, tracer trace.Tracer) error {
	for index := range runs {
		if err := ctx.Err(); err != nil {
			return err
		}
		fmt.Printf("Run %d/%d\n", index+1, runs)
		s := scenario{healthy: healthy, tracer: tracer}
		runCtx, cancel := context.WithTimeout(ctx, 10*time.Minute)
		brief, err := s.run(runCtx, llm)
		cancel()
		if err != nil {
			return fmt.Errorf("run %d/%d: maintenance brief using local Ollama %s (pull it with 'ollama pull' first): %w",
				index+1, runs, llm.Name(), err)
		}
		fmt.Println(brief)
	}
	return nil
}
