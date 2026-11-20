using System.Text.Json;
using System.Text.Json.Nodes;

namespace DemoAgent;

public static class FoundryModelPreparation
{
    public static async Task EnsureQwenToolTokensAsync(
        string modelPath, bool prepare, CancellationToken cancellationToken)
    {
        var configPath = Path.Combine(modelPath, "genai_config.json");
        var original = await File.ReadAllTextAsync(configPath, cancellationToken);
        var config = JsonNode.Parse(original)
            ?? throw new InvalidDataException("Foundry model configuration is empty.");
        var model = config["model"] as JsonObject
            ?? throw new InvalidDataException("Foundry model configuration has no model object.");
        if (model["type"]?.GetValue<string>() is not ("qwen3_5" or "qwen3_5_text"))
        {
            throw new InvalidDataException("The selected Qwen3.5 package has an unexpected model type.");
        }

        using var tokenizer = JsonDocument.Parse(
            await File.ReadAllTextAsync(Path.Combine(modelPath, "tokenizer.json"), cancellationToken));
        var boundaries = new Dictionary<string, string>
        {
            ["bot_token_id"] = "<tool_call>",
            ["eot_token_id"] = "</tool_call>",
            ["bor_token_id"] = "<think>",
            ["eor_token_id"] = "</think>"
        };
        var changed = false;
        foreach (var (key, marker) in boundaries)
        {
            var matches = tokenizer.RootElement.GetProperty("added_tokens").EnumerateArray()
                .Where(token => token.GetProperty("content").GetString() == marker).ToArray();
            if (matches.Length != 1 || !matches[0].GetProperty("id").TryGetInt32(out var id) || id < 0)
            {
                throw new InvalidDataException($"The model tokenizer does not publish a unique token ID for {marker}.");
            }
            if (model[key] is { } existing)
            {
                if (existing.GetValue<int>() != id)
                {
                    throw new InvalidDataException($"Model configuration {key} disagrees with its tokenizer.");
                }
                continue;
            }
            model[key] = id;
            changed = true;
        }

        using var tokenizerConfig = JsonDocument.Parse(
            await File.ReadAllTextAsync(Path.Combine(modelPath, "tokenizer_config.json"), cancellationToken));
        var eosMarker = tokenizerConfig.RootElement.GetProperty("eos_token").GetString();
        var eosMatches = tokenizer.RootElement.GetProperty("added_tokens").EnumerateArray()
            .Where(token => token.GetProperty("content").GetString() == eosMarker).ToArray();
        if (string.IsNullOrEmpty(eosMarker) || eosMatches.Length != 1 ||
            !eosMatches[0].GetProperty("id").TryGetInt32(out var eosId) || eosId < 0)
        {
            throw new InvalidDataException("The tokenizer does not publish a unique chat end-of-sequence token.");
        }
        var eosIds = model["eos_token_id"] is JsonArray array
            ? array.Select(token => token?.GetValue<int>()
                ?? throw new InvalidDataException("Model configuration has a null end-of-sequence token.")).ToList()
            : [model["eos_token_id"]?.GetValue<int>()
                ?? throw new InvalidDataException("Model configuration has no end-of-sequence token.")];
        if (!eosIds.Contains(eosId))
        {
            eosIds.Add(eosId);
            model["eos_token_id"] = new JsonArray(eosIds.Select(id => JsonValue.Create(id)).ToArray());
            changed = true;
        }

        if (!changed)
        {
            return;
        }
        if (!prepare)
        {
            throw new InvalidOperationException(
                "The Qwen3.5 package omits tool/reasoning or chat-end token metadata. Run with --prepare to repair " +
                "genai_config.json from the package's own tokenizer before running the demo.");
        }

        var backupPath = Path.Combine(modelPath, "genai_config.demoagent.original.json");
        if (!File.Exists(backupPath))
        {
            File.Copy(configPath, backupPath);
        }
        var temporaryPath = configPath + $".{Guid.NewGuid():N}.tmp";
        try
        {
            await File.WriteAllTextAsync(temporaryPath,
                config.ToJsonString(new JsonSerializerOptions { WriteIndented = true }), cancellationToken);
            if (await File.ReadAllTextAsync(configPath, cancellationToken) != original)
            {
                throw new IOException("Model configuration changed during preparation; refusing to overwrite it.");
            }
            File.Move(temporaryPath, configPath, overwrite: true);
        }
        finally
        {
            File.Delete(temporaryPath);
        }
        Console.WriteLine($"Restored Qwen tool/reasoning and chat-end token metadata; original saved as {backupPath}.");
    }
}
