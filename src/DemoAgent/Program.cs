using System.ClientModel;
using System.ClientModel.Primitives;
using DemoAgent;
using Microsoft.AI.Foundry.Local;
using Microsoft.Extensions.AI;
using Microsoft.Extensions.Logging.Abstractions;
using OpenAI;
using OpenTelemetry;
using OpenTelemetry.Resources;
using OpenTelemetry.Trace;

if (args is ["--help"] or ["-h"])
{
    Console.WriteLine("""
        DemoAgent - offline mining-site maintenance observability demo (.NET 10)

        Commands:
          --prepare                     Download the model while online, then load it once
          (no arguments)                Run the flawed agent using a cached model; never download
          --healthy                     Run the healthy control on the same fictional task
          --capture-content             Export synthetic prompts, responses and tool payloads
          --help                        Show usage

        Optional environment:
          FOUNDRY_LOCAL_MODEL           Tool-capable model alias (default: qwen3.5-9b)
          FOUNDRY_LOCAL_CACHE           Existing model cache directory

        Optional OTLP environment (standard exporter settings):
          OTEL_EXPORTER_OTLP_ENDPOINT    Default: http://localhost:4317
          OTEL_EXPORTER_OTLP_PROTOCOL    grpc (default) or http/protobuf
          OTEL_EXPORTER_OTLP_HEADERS     Collector authentication, if required

        No Azure credentials or Internet connection needed after preparation.
        Point OTLP at a local/site collector. Ctrl+C cancels; demo timeout is 10 minutes.
        WARNING: the default variant intentionally wastes local inference time, tokens and compute.
        Content capture is opt-in. Use only synthetic inputs with --capture-content.
        Synthetic read-only data only; not a validated predictor or operational guidance.
        """);
    return 0;
}

var prepare = args is ["--prepare"];
if (!prepare && (args.Any(arg => arg is not ("--healthy" or "--capture-content")) ||
    args.Distinct().Count() != args.Length))
{
    Console.Error.WriteLine("Unknown arguments. Use --help for usage.");
    return 2;
}
var healthy = args.Contains("--healthy");
var captureContent = args.Contains("--capture-content");

using var sdk = OpenTelemetrySdk.Create(builder => builder
    .ConfigureResource(resource => resource.AddService(DemoTelemetry.ServiceName, serviceVersion: DemoTelemetry.ServiceVersion))
    .WithTracing(tracing =>
        tracing
            .AddHttpClientInstrumentation()
            .AddSource(DemoTelemetry.SourceName)
            .AddOtlpExporter()));


using var diagnostics = new ExporterDiagnostics();
using var cancellation = new CancellationTokenSource(prepare ? TimeSpan.FromHours(1) : TimeSpan.FromMinutes(10));
ConsoleCancelEventHandler cancelHandler = (_, eventArgs) =>
{
    eventArgs.Cancel = true;
    cancellation.Cancel();
};
Console.CancelKeyPress += cancelHandler;

try
{
    using var startup = DemoTelemetry.Source.StartActivity("foundry_local.startup");
    var configuration = new Configuration
    {
        AppName = "DemoAgent",
        ModelCacheDir = Environment.GetEnvironmentVariable("FOUNDRY_LOCAL_CACHE"),
        Web = new Configuration.WebService { Urls = "http://127.0.0.1:0" }
    };

    await FoundryLocalManager.CreateAsync(configuration, NullLogger.Instance, cancellation.Token);
    using var manager = FoundryLocalManager.Instance;
    var catalog = await manager.GetCatalogAsync(cancellation.Token);
    var alias = Environment.GetEnvironmentVariable("FOUNDRY_LOCAL_MODEL") ?? "qwen3.5-9b";
    var model = await catalog.GetModelAsync(alias, cancellation.Token)
        ?? throw new InvalidOperationException($"Model '{alias}' was not found in the local catalog.");

    if (!await model.IsCachedAsync(cancellation.Token))
    {
        if (!prepare)
        {
            throw new InvalidOperationException(
                $"Model '{alias}' is not cached. Run with --prepare while online before disconnecting the site.");
        }

        Console.WriteLine($"Downloading {alias} for subsequent offline use...");
        await model.DownloadAsync(null, cancellation.Token);
    }

    if (model.Alias == "qwen3.5-9b")
    {
        await FoundryModelPreparation.EnsureQwenToolTokensAsync(
            await model.GetPathAsync(cancellation.Token), prepare, cancellation.Token);
    }

    Console.WriteLine($"Loading Foundry Local model: {model.Id}");
    await model.LoadAsync(cancellation.Token);
    var serviceStarted = false;
    try
    {
        if (prepare)
        {
            Console.WriteLine("Model cached and loaded successfully. Preparation does not validate inference or tool calling.");
            return 0;
        }

        await manager.StartWebServiceAsync(cancellation.Token);
        serviceStarted = true;
        startup?.Stop();
        Console.WriteLine($"Synthetic evidence brief: {(healthy ? "healthy control" : "flawed recovery and archive overfetch")}.");
        Console.WriteLine($"Synthetic-content trace capture: {(captureContent ? "ENABLED" : "disabled")}.");
        var localEndpoint = manager.Urls?.FirstOrDefault()
            ?? throw new InvalidOperationException("Foundry Local did not expose a loopback endpoint.");
        var client = new OpenAIClient(new ApiKeyCredential("foundry-local"), new OpenAIClientOptions
        {
            Endpoint = new Uri(localEndpoint.TrimEnd('/') + "/v1"),
            RetryPolicy = new ClientRetryPolicy(0)
        }).GetChatClient(model.Id).AsIChatClient();
        using (client)
        {
            var tools = new DemoTools(healthy, captureContent);
            var agent = DemoScenario.CreateAgent(client, tools);
            await DemoScenario.RunAsync(agent, tools, cancellation.Token);
        }
    }
    finally
    {
        if (serviceStarted)
        {
            await manager.StopWebServiceAsync(CancellationToken.None);
        }
        await model.UnloadAsync(CancellationToken.None);
    }
    return 0;
}
catch (OperationCanceledException) when (cancellation.IsCancellationRequested)
{
    Console.Error.WriteLine("Demo cancelled or exceeded its time limit.");
    return 130;
}
catch (Exception exception) when (exception is not OutOfMemoryException)
{
    Console.Error.WriteLine($"Demo failed ({exception.GetType().Name}): {exception.Message}");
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
