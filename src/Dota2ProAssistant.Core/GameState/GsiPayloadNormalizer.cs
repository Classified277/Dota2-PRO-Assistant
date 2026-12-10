using System.Text.Json;

namespace Dota2ProAssistant.Core.GameState;

/// <summary>Converts untrusted GSI JSON into a bounded normalized snapshot.</summary>
public static class GsiPayloadNormalizer
{
    public const int MaxPayloadBytes = 256 * 1024;
    private const int MaxHeroNames = 10;
    private const int MaxNameLength = 64;

    public static bool TryNormalize(ReadOnlySpan<byte> payload, out GameStateSnapshot snapshot)
    {
        snapshot = GameStateSnapshot.Empty();
        if (payload.IsEmpty || payload.Length > MaxPayloadBytes)
            return false;

        try
        {
            using var document = JsonDocument.Parse(payload);
            if (document.RootElement.ValueKind != JsonValueKind.Object)
                return false;

            var root = document.RootElement;
            var map = GetObject(root, "map");
            var player = GetObject(root, "player");
            var hero = GetObject(root, "hero");
            var draft = GetObject(root, "draft");

            var radiant = ReadDraftTeam(draft, "team2");
            var dire = ReadDraftTeam(draft, "team3");

            snapshot = new GameStateSnapshot(
                DateTimeOffset.UtcNow,
                ReadString(map, "name"),
                ReadString(map, "game_state"),
                ReadString(player, "name"),
                ReadInt(player, "team"),
                ReadString(hero, "name"),
                ReadInt(hero, "level"),
                ReadInt(map, "clock_time"),
                radiant,
                dire);
            return true;
        }
        catch (JsonException)
        {
            return false;
        }
    }

    private static JsonElement GetObject(JsonElement parent, string property) =>
        parent.ValueKind == JsonValueKind.Object &&
        parent.TryGetProperty(property, out var value) &&
        value.ValueKind == JsonValueKind.Object
            ? value
            : default;

    private static string? ReadString(JsonElement parent, string property)
    {
        if (parent.ValueKind != JsonValueKind.Object ||
            !parent.TryGetProperty(property, out var value) ||
            value.ValueKind != JsonValueKind.String)
            return null;

        var text = value.GetString()?.Trim();
        return string.IsNullOrEmpty(text) ? null : text[..Math.Min(text.Length, MaxNameLength)];
    }

    private static int? ReadInt(JsonElement parent, string property)
    {
        if (parent.ValueKind != JsonValueKind.Object ||
            !parent.TryGetProperty(property, out var value) ||
            !value.TryGetInt32(out var number) ||
            number < -100_000 || number > 100_000)
            return null;
        return number;
    }

    private static IReadOnlyList<string> ReadDraftTeam(JsonElement draft, string property)
    {
        if (draft.ValueKind != JsonValueKind.Object ||
            !draft.TryGetProperty(property, out var team) ||
            team.ValueKind != JsonValueKind.Array)
            return Array.Empty<string>();

        var heroes = new List<string>(5);
        foreach (var pick in team.EnumerateArray())
        {
            if (heroes.Count >= 5)
                break;
            if (pick.ValueKind != JsonValueKind.Object)
                continue;
            var name = ReadString(pick, "hero");
            if (!string.IsNullOrWhiteSpace(name) &&
                !heroes.Contains(name, StringComparer.OrdinalIgnoreCase))
                heroes.Add(name);
        }
        return heroes;
    }
}
