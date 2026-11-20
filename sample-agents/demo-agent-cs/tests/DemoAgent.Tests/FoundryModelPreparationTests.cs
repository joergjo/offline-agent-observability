namespace DemoAgent.Tests;

public sealed class FoundryModelPreparationTests : IDisposable
{
    private readonly string _directory = Directory.CreateTempSubdirectory("demoagent-model-").FullName;

    [Fact]
    public async Task PreparationRestoresPublishedIdsPreservesOtherSettingsAndIsIdempotent()
    {
        await WriteModelAsync();
        var path = Path.Combine(_directory, "genai_config.json");
        var original = await File.ReadAllTextAsync(path, TestContext.Current.CancellationToken);

        await FoundryModelPreparation.EnsureQwenToolTokensAsync(_directory, true, TestContext.Current.CancellationToken);

        var repaired = await File.ReadAllTextAsync(path, TestContext.Current.CancellationToken);
        using var config = System.Text.Json.JsonDocument.Parse(repaired);
        var model = config.RootElement.GetProperty("model");
        Assert.Equal(248058, model.GetProperty("bot_token_id").GetInt32());
        Assert.Equal(248059, model.GetProperty("eot_token_id").GetInt32());
        Assert.Equal(248068, model.GetProperty("bor_token_id").GetInt32());
        Assert.Equal(248069, model.GetProperty("eor_token_id").GetInt32());
        Assert.Equal([248044, 248046], model.GetProperty("eos_token_id").EnumerateArray()
            .Select(token => token.GetInt32()).ToArray());
        Assert.Equal("text.onnx", model.GetProperty("decoder").GetProperty("filename").GetString());
        Assert.Equal(original, await File.ReadAllTextAsync(
            Path.Combine(_directory, "genai_config.demoagent.original.json"), TestContext.Current.CancellationToken));

        await FoundryModelPreparation.EnsureQwenToolTokensAsync(_directory, true, TestContext.Current.CancellationToken);
        await FoundryModelPreparation.EnsureQwenToolTokensAsync(_directory, false, TestContext.Current.CancellationToken);
        Assert.Equal(repaired, await File.ReadAllTextAsync(path, TestContext.Current.CancellationToken));
        Assert.Equal(4, Directory.GetFiles(_directory).Length);
    }

    [Fact]
    public async Task NormalRunDoesNotMutateUnpreparedModel()
    {
        await WriteModelAsync();
        var path = Path.Combine(_directory, "genai_config.json");
        var original = await File.ReadAllTextAsync(path, TestContext.Current.CancellationToken);

        var exception = await Assert.ThrowsAsync<InvalidOperationException>(() =>
            FoundryModelPreparation.EnsureQwenToolTokensAsync(_directory, false, TestContext.Current.CancellationToken));

        Assert.Contains("--prepare", exception.Message);
        Assert.Equal(original, await File.ReadAllTextAsync(path, TestContext.Current.CancellationToken));
        Assert.Equal(3, Directory.GetFiles(_directory).Length);
    }

    [Theory]
    [InlineData(true)]
    [InlineData(false)]
    public async Task InvalidMetadataIsRejectedWithoutWriting(bool conflictingId)
    {
        await WriteModelAsync(conflictingId);
        if (!conflictingId)
        {
            await File.WriteAllTextAsync(Path.Combine(_directory, "tokenizer.json"), """{"added_tokens":[]}""",
                TestContext.Current.CancellationToken);
        }
        var path = Path.Combine(_directory, "genai_config.json");
        var original = await File.ReadAllTextAsync(path, TestContext.Current.CancellationToken);

        await Assert.ThrowsAsync<InvalidDataException>(() =>
            FoundryModelPreparation.EnsureQwenToolTokensAsync(_directory, true, TestContext.Current.CancellationToken));

        Assert.Equal(original, await File.ReadAllTextAsync(path, TestContext.Current.CancellationToken));
        Assert.Equal(3, Directory.GetFiles(_directory).Length);
    }

    private async Task WriteModelAsync(bool conflictingId = false)
    {
        await File.WriteAllTextAsync(Path.Combine(_directory, "genai_config.json"),
            conflictingId
                ? """{"model":{"type":"qwen3_5","bot_token_id":99,"eos_token_id":[248044],"decoder":{"filename":"text.onnx"}}}"""
                : """{"model":{"type":"qwen3_5","eos_token_id":[248044],"decoder":{"filename":"text.onnx"}}}""",
            TestContext.Current.CancellationToken);
        await File.WriteAllTextAsync(Path.Combine(_directory, "tokenizer_config.json"), """{"eos_token":"<|im_end|>"}""",
            TestContext.Current.CancellationToken);
        await File.WriteAllTextAsync(Path.Combine(_directory, "tokenizer.json"), """
            {"added_tokens":[
              {"id":248058,"content":"<tool_call>"},
              {"id":248059,"content":"</tool_call>"},
              {"id":248068,"content":"<think>"},
              {"id":248069,"content":"</think>"},
              {"id":248046,"content":"<|im_end|>"}
            ]}
            """, TestContext.Current.CancellationToken);
    }

    public void Dispose() => Directory.Delete(_directory, recursive: true);
}
