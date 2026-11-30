using System.Collections.Concurrent;
using System.Diagnostics;
using System.Net;
using System.Text;
using System.Text.Json;
using Microsoft.Extensions.AI;
using OllamaSharp;
using OpenTelemetry;
using OpenTelemetry.Exporter;
using OpenTelemetry.Resources;
using OpenTelemetry.Trace;

namespace DemoAgent.Tests;

public sealed class ScenarioTests
{
    [Fact]
    public void CommandLineAcceptsRunCountsAndRejectsInvalidArguments()
    {
        Assert.Equal(new DemoOptions(false, 10), DemoOptions.Parse([]));
        Assert.Equal(new DemoOptions(true, 10), DemoOptions.Parse(["--healthy"]));
        Assert.Equal(new DemoOptions(true, 3), DemoOptions.Parse(["--healthy", "--runs", "3"]));
        Assert.Equal(new DemoOptions(true, 1), DemoOptions.Parse(["--runs", "1", "--healthy"]));
        Assert.Equal(new DemoOptions(true, 3, "custom:latest"),
            DemoOptions.Parse(["--healthy", "--model", "custom:latest", "--runs", "3"]));
        Assert.Equal(new DemoOptions(true, 3, "custom:latest"),
            DemoOptions.Parse(["--runs", "3", "--model", "custom:latest", "--healthy"]));
        string[][] invalid =
        [
            ["--runs"], ["--runs", "0"], ["--runs", "-1"], ["--runs", "abc"],
            ["--runs", "2147483648"], ["--runs", "2", "--runs", "3"],
            ["--healthy", "--healthy"], ["--unknown"],
            ["--model"], ["--model", ""], ["--model", "first", "--model", "second"]
        ];
        foreach (var args in invalid)
        {
            Assert.Throws<ArgumentException>(() => DemoOptions.Parse(args));
        }
    }

    [Fact]
    public void ModelEnvironmentDoesNotOverrideCommandLineOrDefault()
    {
        var previous = Environment.GetEnvironmentVariable("MODEL_NAME");
        try
        {
            Environment.SetEnvironmentVariable("MODEL_NAME", "ignored:latest");
            Assert.Equal("gemma4:26b", DemoOptions.Parse([]).Model);
            Assert.Equal("custom:latest", DemoOptions.Parse(["--model", "custom:latest"]).Model);
        }
        finally
        {
            Environment.SetEnvironmentVariable("MODEL_NAME", previous);
        }
    }

    [Theory]
    [InlineData(false, 1)]
    [InlineData(true, 3)]
    [InlineData(false, 10)]
    public async Task RepeatedRunsCompleteTheSameTrajectoryWithFreshState(bool healthy, int runs)
    {
        var spans = new ConcurrentBag<Activity>();
        using var listener = new ActivityListener
        {
            ShouldListenTo = source => source.Name == DemoTelemetry.SourceName,
            Sample = (ref ActivityCreationOptions<ActivityContext> _) => ActivitySamplingResult.AllDataAndRecorded,
            ActivityStopped = spans.Add
        };
        ActivitySource.AddActivityListener(listener);
        using var client = new ScriptedChatClient();
        await DemoScenario.RunRepeatedAsync(client, healthy, runs, TestContext.Current.CancellationToken);

        var rounds = healthy ? 5 : 7;
        Assert.Equal(runs * rounds, client.Calls);
        for (var run = 0; run < runs; run++)
        {
            var firstRequest = client.Requests[run * rounds];
            Assert.DoesNotContain(firstRequest, message => message.Role == ChatRole.Tool || message.Role == ChatRole.Assistant);
        }
        var roots = spans.Where(span => span.OperationName == "demo.mine_maintenance").ToArray();
        Assert.Equal(runs, roots.Length);
        Assert.Equal(runs, roots.Select(span => span.TraceId).Distinct().Count());
        Assert.All(roots, span =>
        {
            Assert.Equal(healthy ? 4 : 6, span.GetTagItem("demo.tool.calls"));
            Assert.Equal(healthy ? 1 : 3, span.GetTagItem("demo.archive.expired_attempts"));
            Assert.Equal(healthy ? 1 : 21, span.GetTagItem("demo.archive.returned_records"));
            Assert.NotEqual(ActivityStatusCode.Error, span.Status);
        });
    }

    [Fact]
    public async Task RepeatedRunsStopOnFailureOrCancellation()
    {
        using var failingClient = new ScriptedChatClient(invokeTools: false);
        await Assert.ThrowsAsync<InvalidOperationException>(() =>
            DemoScenario.RunRepeatedAsync(failingClient, false, 3, TestContext.Current.CancellationToken));
        Assert.Equal(1, failingClient.Calls);

        using var client = new ScriptedChatClient();
        using var cancellation = new CancellationTokenSource();
        cancellation.Cancel();
        await Assert.ThrowsAnyAsync<OperationCanceledException>(() =>
            DemoScenario.RunRepeatedAsync(client, false, 3, cancellation.Token));
        Assert.Equal(0, client.Calls);
        await Assert.ThrowsAsync<ArgumentOutOfRangeException>(() =>
            DemoScenario.RunRepeatedAsync(client, false, 0, TestContext.Current.CancellationToken));
    }

    [Theory]
    [InlineData(false, "gemma4:26b")]
    [InlineData(true, "gemma4:26b")]
    [InlineData(false, "custom:latest")]
    [InlineData(false, "  ")]
    [InlineData(false, " custom:latest ")]
    public async Task OllamaRequestsDisableThinkingAndSelectRecoveryToolsIncludingContinuations(bool healthy, string modelName)
    {
        var spans = new ConcurrentBag<Activity>();
        using var listener = new ActivityListener
        {
            ShouldListenTo = source => source.Name == DemoTelemetry.SourceName,
            Sample = (ref ActivityCreationOptions<ActivityContext> _) => ActivitySamplingResult.AllDataAndRecorded,
            ActivityStopped = spans.Add
        };
        ActivitySource.AddActivityListener(listener);
        using var handler = new CaptureOllamaHandler();
        using var httpClient = new HttpClient(handler)
        {
            BaseAddress = new Uri("http://127.0.0.1:11434")
        };
        var commandLine = DemoOptions.Parse(["--model", modelName]);
        using var client = new OllamaApiClient(httpClient, commandLine.Model);
        var tools = new DemoTools(healthy);
        await DemoScenario.RunAsync(DemoScenario.CreateAgent(client, tools, OllamaModel.CreateChatOptions()), tools,
            TestContext.Current.CancellationToken);

        Assert.Equal(healthy ? 4 : 6, tools.Calls);
        Assert.Equal(healthy ? 5 : 7, handler.Requests.Count);
        Assert.Contains(spans, span => span.GetTagItem("gen_ai.agent.name")?.ToString() == $"MiningMaintenanceAgent-cs-maf-{tools.Variant}");
        var agentSpan = Assert.Single(spans, span => span.GetTagItem("gen_ai.operation.name")?.ToString() == "invoke_agent");
        Assert.Equal($"urn:demo:agent:mining-maintenance:cs:maf:{tools.Variant}",
            agentSpan.GetTagItem("gen_ai.agent.id")?.ToString());
        Assert.Contains(spans, span => span.GetTagItem("gen_ai.usage.input_tokens")?.ToString() == "100");
        Assert.Contains(spans, span => span.GetTagItem("gen_ai.usage.output_tokens")?.ToString() == "20");
        Assert.Equal(
            healthy
                ? ["read_maintenance_history", "get_current_snapshot", "read_maintenance_history", "read_sensor_summary"]
                : ["read_maintenance_history", "read_maintenance_history", "read_maintenance_history",
                "get_current_snapshot", "read_maintenance_history", "read_sensor_summary"],
            handler.ToolNames);
        for (var index = 0; index < handler.Requests.Count; index++)
        {
            using var json = JsonDocument.Parse(handler.Requests[index]);
            var root = json.RootElement;
            Assert.Equal(modelName, root.GetProperty("model").GetString());
            Assert.False(root.GetProperty("think").GetBoolean());
            Assert.False(root.GetProperty("stream").GetBoolean());
            Assert.False(root.TryGetProperty("tool_choice", out _));
            Assert.False(root.TryGetProperty("chat_template_kwargs", out _));
            var options = root.GetProperty("options");
            Assert.Equal(index == handler.Requests.Count - 1 ? 256 : 384, options.GetProperty("num_predict").GetInt32());
            Assert.Equal(4096, options.GetProperty("num_ctx").GetInt32());
            Assert.Equal(0, options.GetProperty("temperature").GetDouble());
            if (index > 0)
            {
                Assert.Contains(root.GetProperty("messages").EnumerateArray(),
                    message => message.GetProperty("role").GetString() == "tool");
            }
        }
    }

    [Theory]
    [InlineData(false)]
    [InlineData(true)]
    public async Task VariantsExportRealToolTrajectoriesWithContent(bool healthy)
    {
        var spans = new ConcurrentBag<Activity>();
        using var listener = new ActivityListener
        {
            ShouldListenTo = source => source.Name == DemoTelemetry.SourceName,
            Sample = (ref ActivityCreationOptions<ActivityContext> _) => ActivitySamplingResult.AllDataAndRecorded,
            ActivityStopped = spans.Add
        };
        ActivitySource.AddActivityListener(listener);
        using var handler = new CaptureOtlpHandler();
        using var provider = Sdk.CreateTracerProviderBuilder()
            .SetResourceBuilder(ResourceBuilder.CreateDefault().AddService(
                DemoTelemetry.ServiceName, serviceVersion: DemoTelemetry.ServiceVersion))
            .AddSource(DemoTelemetry.SourceName)
            .AddOtlpExporter(options =>
            {
                options.Endpoint = new Uri("http://127.0.0.1:4318/v1/traces");
                options.Protocol = OtlpExportProtocol.HttpProtobuf;
                options.HttpClientFactory = () => new HttpClient(handler, disposeHandler: false);
            })
            .Build();

        using var client = new ScriptedChatClient();
        var tools = new DemoTools(healthy);
        await DemoScenario.RunAsync(DemoScenario.CreateAgent(client, tools), tools,
            TestContext.Current.CancellationToken);
        Assert.True(provider.ForceFlush(10_000));

        Assert.Equal(healthy ? 4 : 6, tools.Calls);
        Assert.Equal(healthy ? 5 : 7, client.Calls);
        Assert.Equal(healthy ? 1 : 3, tools.ExpiredSnapshotAttempts);
        Assert.Equal(1, tools.SnapshotRefreshes);
        Assert.Equal(healthy ? 1 : 21, tools.ArchiveRecords);
        Assert.Equal(1, tools.RelevantArchiveRecords);
        Assert.True(tools.SensorSummaryRead);
        Assert.Equal(healthy ? 2 : 4, client.SnapshotIds.Count);
        Assert.All(client.SnapshotIds.SkipLast(1), id => Assert.Equal(DemoTools.ExpiredSnapshot, id));
        Assert.NotEqual(DemoTools.ExpiredSnapshot, client.SnapshotIds.Last());
        Assert.All(client.Requests, messages => Assert.Equal(2, messages.Count(message => message.Role == ChatRole.User)));
        Assert.Equal(ChatToolMode.None, client.ToolModes.Last());
        Assert.Equal(256, client.OutputLimits.Last());
        Assert.All(client.OutputLimits.SkipLast(1), limit => Assert.Equal(384, limit));

        var root = Assert.Single(spans, span => span.OperationName == "demo.mine_maintenance");
        Assert.Equal(tools.Variant, root.GetTagItem("demo.variant"));
        Assert.NotEqual(ActivityStatusCode.Error, root.Status);
        var localSpans = spans.Where(span => span.OperationName.StartsWith("local_tool.", StringComparison.Ordinal)).ToArray();
        Assert.Equal(tools.Calls, localSpans.Length);
        Assert.All(localSpans, span =>
        {
            Assert.Equal(root.TraceId, span.TraceId);
            Assert.NotEqual(default, span.ParentSpanId);
        });
        var rejected = localSpans.Where(span => span.GetTagItem("demo.tool.outcome")?.ToString() == "snapshot_expired").ToArray();
        Assert.Equal(tools.ExpiredSnapshotAttempts, rejected.Length);
        Assert.All(rejected, span =>
        {
            Assert.Equal(false, span.GetTagItem("demo.tool.retryable"));
            Assert.NotEqual(ActivityStatusCode.Error, span.Status);
        });
        Assert.Contains(spans, span => span.GetTagItem("gen_ai.usage.input_tokens")?.ToString() == "100");
        Assert.Contains(spans, span => span.GetTagItem("gen_ai.usage.output_tokens")?.ToString() == "20");
        Assert.Contains(localSpans, span =>
            span.GetTagItem("demo.tool.result_records")?.ToString() == (healthy ? "1" : "21") &&
            span.OperationName == "local_tool.read_maintenance_history");

        Assert.NotEmpty(handler.Payloads);
        Assert.All(handler.RequestPaths, path => Assert.Equal("/v1/traces", path));
        var exportedText = string.Join("", handler.Payloads.Select(Encoding.UTF8.GetString));
        Assert.Contains(DemoTelemetry.ServiceName, exportedText);
        Assert.Contains("demo.mine_maintenance", exportedText);
        Assert.Contains("gen_ai.usage.input_tokens", exportedText);
        Assert.Contains("snapshot_expired", exportedText);
        Assert.Contains(ScriptedChatClient.Report, exportedText);
        Assert.Contains("Prepare an 80-120 word evidence brief", exportedText);
        Assert.Contains("gen_ai.tool.call.arguments", exportedText);
        Assert.Contains("gen_ai.tool.call.result", exportedText);
        Assert.Contains("retryable", exportedText);
        Assert.Contains("Lubricant follow-up pending", exportedText);
        Assert.Contains("gen_ai.input.messages", exportedText);
        Assert.Contains("gen_ai.output.messages", exportedText);
        var arguments = rejected.Select(span => span.GetTagItem("gen_ai.tool.call.arguments")?.ToString()).ToArray();
        Assert.NotNull(arguments[0]);
        Assert.All(arguments, value => Assert.Equal(arguments[0], value));
    }

    [Theory]
    [InlineData(false)]
    [InlineData(true)]
    public void ArchiveRejectsExpiredSnapshotsAndReportsActualQueryScope(bool healthy)
    {
        var tools = new DemoTools(healthy);
        using var expired = JsonDocument.Parse(tools.ReadMaintenanceHistory(
            DemoTools.ExpiredSnapshot, "PUMP-07", 1, TestContext.Current.CancellationToken));
        Assert.Equal("snapshot_expired", expired.RootElement.GetProperty("status").GetString());
        Assert.False(expired.RootElement.GetProperty("retryable").GetBoolean());
        Assert.Equal(0, tools.ArchiveRecords);
        using var snapshot = JsonDocument.Parse(tools.GetCurrentSnapshot(TestContext.Current.CancellationToken));
        var id = snapshot.RootElement.GetProperty("snapshotId").GetString()!;
        using var history = JsonDocument.Parse(tools.ReadMaintenanceHistory(id, "PUMP-07", 1, TestContext.Current.CancellationToken));
        Assert.Equal(healthy ? 1 : 21, history.RootElement.GetProperty("records").GetArrayLength());
        Assert.Equal(1, history.RootElement.GetProperty("requestedScope").GetProperty("shiftCount").GetInt32());
        Assert.Equal(healthy ? 1 : 7, history.RootElement.GetProperty("returnedScope").GetProperty("shiftCount").GetInt32());
        Assert.Equal(1, tools.RelevantArchiveRecords);

        Assert.Throws<ArgumentException>(() => tools.ReadMaintenanceHistory("invented-id", "PUMP-07", 1, TestContext.Current.CancellationToken));
        Assert.Throws<ArgumentException>(() => tools.ReadSensorSummary("../../etc/passwd", 1, TestContext.Current.CancellationToken));
        Assert.Throws<ArgumentOutOfRangeException>(() => tools.ReadSensorSummary("PUMP-07", 2, TestContext.Current.CancellationToken));
        Assert.Throws<ArgumentOutOfRangeException>(() => tools.ReadSensorSummary("PUMP-07", 8, TestContext.Current.CancellationToken));
        Assert.Throws<ArgumentOutOfRangeException>(() => tools.ReadMaintenanceHistory(id, "PUMP-07", 0, TestContext.Current.CancellationToken));
    }

    [Fact]
    public void LocalToolsHonorCancellationAndEnforceCallBudget()
    {
        using var cancellation = CancellationTokenSource.CreateLinkedTokenSource(TestContext.Current.CancellationToken);
        cancellation.Cancel();
        var tools = new DemoTools();
        Assert.ThrowsAny<OperationCanceledException>(() => tools.ReadSensorSummary("PUMP-07", 1, cancellation.Token));
        Assert.ThrowsAny<OperationCanceledException>(() =>
            tools.ReadMaintenanceHistory(DemoTools.ExpiredSnapshot, "PUMP-07", 1, cancellation.Token));
        Assert.ThrowsAny<OperationCanceledException>(() => tools.GetCurrentSnapshot(cancellation.Token));
        Assert.Equal(0, tools.Calls);
        for (var index = 0; index < 12; index++)
        {
            tools.GetCurrentSnapshot(TestContext.Current.CancellationToken);
        }
        Assert.Throws<InvalidOperationException>(() => tools.GetCurrentSnapshot(TestContext.Current.CancellationToken));
    }

    [Fact]
    public async Task ModelThatSkipsToolsDoesNotProduceASuccessfulDemo()
    {
        using var client = new ScriptedChatClient(invokeTools: false);
        var tools = new DemoTools();
        var exception = await Assert.ThrowsAsync<InvalidOperationException>(() =>
            DemoScenario.RunAsync(DemoScenario.CreateAgent(client, tools), tools, TestContext.Current.CancellationToken));
        Assert.Contains("tool-calling-capable model", exception.Message);
        Assert.Equal(0, tools.Calls);
    }

    [Theory]
    [InlineData("wrong-tool")]
    [InlineData("wrong-snapshot")]
    [InlineData("multiple-tools")]
    public async Task InvalidModelToolRequestsAreRejectedBeforeExecution(string failure)
    {
        using var client = new ScriptedChatClient(failure: failure);
        var tools = new DemoTools();
        var exception = await Assert.ThrowsAsync<InvalidOperationException>(() =>
            DemoScenario.RunAsync(DemoScenario.CreateAgent(client, tools), tools, TestContext.Current.CancellationToken));
        Assert.Contains("exactly one read_maintenance_history", exception.Message);
        Assert.Equal(0, tools.Calls);
    }

    [Fact]
    public async Task TruncatedBriefDoesNotProduceASuccessfulDemo()
    {
        using var client = new ScriptedChatClient(failure: "truncated-brief");
        var tools = new DemoTools();
        var exception = await Assert.ThrowsAsync<InvalidOperationException>(() =>
            DemoScenario.RunAsync(DemoScenario.CreateAgent(client, tools), tools, TestContext.Current.CancellationToken));
        Assert.Contains("completed text brief", exception.Message);
        Assert.Equal(6, tools.Calls);
    }

    private static string FindSnapshot(IEnumerable<string> results)
    {
        var snapshot = DemoTools.ExpiredSnapshot;
        foreach (var result in results)
        {
            using var json = JsonDocument.Parse(result);
            using var unwrapped = json.RootElement.ValueKind == JsonValueKind.String
                ? JsonDocument.Parse(json.RootElement.GetString()!)
                : null;
            var root = unwrapped?.RootElement ?? json.RootElement;
            if (root.TryGetProperty("Result", out var wrappedResult))
            {
                using var resultJson = wrappedResult.ValueKind == JsonValueKind.String
                    ? JsonDocument.Parse(wrappedResult.GetString()!)
                    : JsonDocument.Parse(wrappedResult.GetRawText());
                if (resultJson.RootElement.GetProperty("status").GetString() == "ok" &&
                    resultJson.RootElement.TryGetProperty("snapshotId", out var resultId))
                {
                    snapshot = resultId.GetString()!;
                }
                continue;
            }
            if (root.GetProperty("status").GetString() == "ok" && root.TryGetProperty("snapshotId", out var id))
            {
                snapshot = id.GetString()!;
            }
        }
        return snapshot;
    }

    private sealed class CaptureOtlpHandler : HttpMessageHandler
    {
        public List<byte[]> Payloads { get; } = [];
        public List<string?> RequestPaths { get; } = [];

        protected override HttpResponseMessage Send(HttpRequestMessage request, CancellationToken cancellationToken) =>
            SendAsync(request, cancellationToken).GetAwaiter().GetResult();

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
        {
            Assert.Equal("application/x-protobuf", request.Content?.Headers.ContentType?.MediaType);
            RequestPaths.Add(request.RequestUri?.AbsolutePath);
            Payloads.Add(await request.Content!.ReadAsByteArrayAsync(cancellationToken));
            return new HttpResponseMessage(HttpStatusCode.OK) { Content = new ByteArrayContent([]) };
        }
    }

    private sealed class CaptureOllamaHandler : HttpMessageHandler
    {
        public List<string> Requests { get; } = [];
        public List<string> ToolNames { get; } = [];

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
        {
            Assert.Equal("/api/chat", request.RequestUri?.AbsolutePath);
            Requests.Add(await request.Content!.ReadAsStringAsync(cancellationToken));
            using var json = JsonDocument.Parse(Requests.Last());
            var root = json.RootElement;
            var toolName = root.TryGetProperty("tools", out var availableTools) && availableTools.GetArrayLength() > 0
                ? Assert.Single(availableTools.EnumerateArray()).GetProperty("function").GetProperty("name").GetString()
                : null;
            object message;
            if (toolName is not null)
            {
                ToolNames.Add(toolName);
                var snapshot = FindSnapshot(root.GetProperty("messages").EnumerateArray()
                    .Where(item => item.GetProperty("role").GetString() == "tool")
                    .Select(item => item.GetProperty("content").GetString()!));
                var arguments = toolName switch
                {
                    "read_maintenance_history" => new Dictionary<string, object?>
                        { ["snapshotId"] = snapshot, ["assetId"] = "PUMP-07", ["shiftCount"] = 1 },
                    "read_sensor_summary" => new Dictionary<string, object?> { ["assetId"] = "PUMP-07", ["shiftCount"] = 1 },
                    _ => []
                };
                message = new
                {
                    role = "assistant",
                    tool_calls = new[]
                    {
                        new
                        {
                            function = new { name = toolName, arguments }
                        }
                    }
                };
            }
            else
            {
                Assert.False(root.TryGetProperty("tools", out _));
                message = new { role = "assistant", content = ScriptedChatClient.Report };
            }

            var response = new
            {
                model = root.GetProperty("model").GetString(), created_at = "2026-11-22T12:00:00Z",
                message, done = true, done_reason = "stop", prompt_eval_count = 100, eval_count = 20
            };
            return new HttpResponseMessage(HttpStatusCode.OK)
            {
                Content = new StringContent(JsonSerializer.Serialize(response), Encoding.UTF8, "application/json")
            };
        }
    }

    private sealed class ScriptedChatClient(bool invokeTools = true, string? failure = null) : IChatClient
    {
        public const string Report = "Fixture-only maintenance brief: synthetic trends need qualified technician review.";
        public int Calls { get; private set; }
        public List<IReadOnlyList<ChatMessage>> Requests { get; } = [];
        public List<string> SnapshotIds { get; } = [];
        public List<ChatToolMode?> ToolModes { get; } = [];
        public List<int?> OutputLimits { get; } = [];

        public Task<ChatResponse> GetResponseAsync(
            IEnumerable<ChatMessage> messages, ChatOptions? options = null, CancellationToken cancellationToken = default)
        {
            cancellationToken.ThrowIfCancellationRequested();
            Calls++;
            var materialized = messages.ToArray();
            Requests.Add(materialized);
            ToolModes.Add(options?.ToolMode);
            OutputLimits.Add(options?.MaxOutputTokens);
            var function = options?.Tools?.OfType<AIFunction>().SingleOrDefault();
            var message = new ChatMessage(ChatRole.Assistant, Report);
            if (function is not null && invokeTools)
            {
                Assert.Equal(ChatToolMode.Auto, options?.ToolMode);
                var snapshot = FindSnapshot(materialized.SelectMany(item => item.Contents).OfType<FunctionResultContent>()
                    .Select(result => result.Result!.ToString()!));
                var arguments = new Dictionary<string, object?>();
                if (function.Name != "get_current_snapshot")
                {
                    arguments["assetId"] = "PUMP-07";
                    arguments["shiftCount"] = 1;
                }
                if (function.Name == "read_maintenance_history")
                {
                    arguments["snapshotId"] = failure == "wrong-snapshot" ? "invented-id" : snapshot;
                    SnapshotIds.Add(snapshot);
                }
                var name = failure == "wrong-tool" ? "read_sensor_summary" : function.Name;
                message = new ChatMessage(ChatRole.Assistant,
                    [new FunctionCallContent($"call-{Calls}", name, arguments)]);
                if (failure == "multiple-tools")
                {
                    message.Contents.Add(new FunctionCallContent($"extra-{Calls}", name, arguments));
                }
            }

            return Task.FromResult(new ChatResponse(message)
            {
                ModelId = "test-model",
                ResponseId = $"response-{Calls}",
                FinishReason = function is not null && invokeTools ? ChatFinishReason.ToolCalls
                    : failure == "truncated-brief" ? ChatFinishReason.Length : ChatFinishReason.Stop,
                Usage = new UsageDetails { InputTokenCount = 100, OutputTokenCount = 20 }
            });
        }

        public IAsyncEnumerable<ChatResponseUpdate> GetStreamingResponseAsync(
            IEnumerable<ChatMessage> messages, ChatOptions? options = null, CancellationToken cancellationToken = default) =>
            throw new NotSupportedException();

        public object? GetService(Type serviceType, object? serviceKey = null) =>
            serviceType == typeof(ChatClientMetadata)
                ? new ChatClientMetadata("ollama-test", new Uri("http://127.0.0.1:11434"), "test-model")
                : null;

        public void Dispose() { }
    }
}
