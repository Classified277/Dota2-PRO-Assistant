namespace Dota2ProAssistant.Core.GameState;

/// <summary>
/// Normalized, privacy-conscious subset of Dota 2 Game State Integration data.
/// Missing or hidden fields remain null; this model never guesses enemy picks.
/// </summary>
public sealed record GameStateSnapshot(
    DateTimeOffset ReceivedAt,
    string? MapName,
    string? GameState,
    string? PlayerName,
    int? PlayerTeam,
    string? HeroName,
    int? PlayerLevel,
    int? GameTime,
    IReadOnlyList<string> VisibleRadiantHeroes,
    IReadOnlyList<string> VisibleDireHeroes)
{
    public static GameStateSnapshot Empty(DateTimeOffset? receivedAt = null) =>
        new(receivedAt ?? DateTimeOffset.UtcNow, null, null, null, null, null,
            null, null, Array.Empty<string>(), Array.Empty<string>());
}
