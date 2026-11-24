using DemoAgent;
using OllamaSharp;
using OpenTelemetry;
using OpenTelemetry.Resources;
using OpenTelemetry.Trace;

if (args is ["--help"] or ["-h"])
{
    Console.WriteLine("""
        DemoAgent - offline mining-site maintenance observability demo (.NET 10)

        Commands:
          (no arguments)                Run the flawed agent using Ollama and gemma4:26b
          --healthy                     Run the healthy control on the same fictional task
          --runs <count>                Number of sequential runs (positive integer; default: 10)
          --help                        Show usage

        Before disconnecting: ollama pull gemma4:26b
        Keep Ollama running at http://127.0.0.1:11434.
        Set OLLAMA_NO_CLOUD=1 when starting Ollama for offline-only operation.
        The demo never downloads models or starts/stops the Ollama server.

        Optional OTLP environment (standard exporter settings):
          OTEL_EXPORTER_OTLP_ENDPOINT    Default: http://localhost:4317
          OTEL_EXPORTER_OTLP_PROTOCOL    grpc (default) or http/protobuf
          OTEL_EXPORTER_OTLP_HEADERS     Collector authentication, if required

        Point OTLP at a local/site collector. Ctrl+C cancels; each run times out after 10 minutes.
        WARNING: the default variant intentionally wastes local inference time, tokens and compute.
        Telemetry always includes prompts, responses and tool payloads. Use only synthetic inputs.
        Synthetic read-only data only; not a validated predictor or operational guidance.
        """);
    return 0;
}

DemoOptions options;
try
{
    options = DemoOptions.Parse(args);
}
catch (ArgumentException exception)
{
    Console.Error.WriteLine($"{exception.Message} Use --help for usage.");
    return 2;
}
var healthy = options.Healthy;

using var sdk = OpenTelemetrySdk.Create(builder => builder
    .ConfigureResource(resource => resource.AddService(DemoTelemetry.ServiceName, serviceVersion: DemoTelemetry.ServiceVersion))
    .WithTracing(tracing =>
        tracing
            .AddHttpClientInstrumentation()
            .AddSource(DemoTelemetry.SourceName)
            .AddOtlpExporter()));

using var diagnostics = new ExporterDiagnostics();
using var cancellation = new CancellationTokenSource();
ConsoleCancelEventHandler cancelHandler = (_, eventArgs) =>
{
    eventArgs.Cancel = true;
    cancellation.Cancel();
};
Console.CancelKeyPress += cancelHandler;

try
{
    using var httpClient = new HttpClient
    {
        BaseAddress = new Uri("http://127.0.0.1:11434"),
        Timeout = TimeSpan.FromSeconds(180)
    };
    using var client = new OllamaApiClient(httpClient, OllamaModel.Name);
    Console.WriteLine($"Local Ollama model: {OllamaModel.Name}");
    Console.WriteLine($"Synthetic evidence brief: {(healthy ? "healthy control" : "flawed recovery and archive overfetch")}.");
    Console.WriteLine("Synthetic-content trace capture: ENABLED.");
    await DemoScenario.RunRepeatedAsync(client, healthy, options.Runs, cancellation.Token, OllamaModel.CreateChatOptions());
    return 0;
}
catch (OperationCanceledException)
{
    Console.Error.WriteLine("Demo cancelled or exceeded its time limit.");
    return 130;
}
catch (Exception exception) when (exception is not OutOfMemoryException)
{
    Console.Error.WriteLine(
        $"Demo failed ({exception.GetType().Name}): {exception.Message}. " +
        "Ensure Ollama is running locally and run 'ollama pull gemma4:26b' before disconnecting.");
    return 1;
}
finally
{
    Console.CancelKeyPress -= cancelHandler;
    if (!sdk.TracerProvider.ForceFlush(10_000))
    {
        Console.Error.WriteLine("Timed out flushing telemetry. Some spans may not have been exported.");
    }
}
