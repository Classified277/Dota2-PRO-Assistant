using System.Net;

namespace Dota2ProAssistant.Core.GameState;

/// <summary>
/// Local-only GSI receiver. It binds exclusively to loopback and accepts
/// bounded POST JSON payloads; it never exposes a LAN listener.
/// </summary>
public sealed class GsiHttpServer : IAsyncDisposable
{
    private readonly HttpListener _listener = new();
    private readonly CancellationTokenSource _stop = new();
    private Task? _loop;

    public event EventHandler<GameStateSnapshot>? SnapshotReceived;
    public bool IsRunning => _listener.IsListening;

    public void Start(int port = 3000)
    {
        if (port is < 1024 or > 65535)
            throw new ArgumentOutOfRangeException(nameof(port));

        if (_listener.IsListening)
            return;

        _listener.Prefixes.Clear();
        _listener.Prefixes.Add($"http://127.0.0.1:{port}/");
        _listener.Start();
        _loop = RunAsync(_stop.Token);
    }

    private async Task RunAsync(CancellationToken cancellationToken)
    {
        while (!cancellationToken.IsCancellationRequested && _listener.IsListening)
        {
            HttpListenerContext context;
            try
            {
                context = await _listener.GetContextAsync().WaitAsync(cancellationToken);
            }
            catch (OperationCanceledException) { break; }
            catch (HttpListenerException) when (cancellationToken.IsCancellationRequested) { break; }

            _ = ProcessRequestAsync(context, cancellationToken);
        }
    }

    private async Task ProcessRequestAsync(HttpListenerContext context, CancellationToken cancellationToken)
    {
        try
        {
            if (!string.Equals(context.Request.HttpMethod, "POST", StringComparison.OrdinalIgnoreCase) ||
                context.Request.Url?.AbsolutePath != "/" ||
                context.Request.ContentLength64 is < 0 or > GsiPayloadNormalizer.MaxPayloadBytes)
            {
                context.Response.StatusCode = (int)HttpStatusCode.BadRequest;
                return;
            }

            await using var buffer = new MemoryStream();
            var chunk = new byte[8192];
            int read;
            while ((read = await context.Request.InputStream.ReadAsync(chunk, cancellationToken)) > 0)
            {
                if (buffer.Length + read > GsiPayloadNormalizer.MaxPayloadBytes)
                {
                    context.Response.StatusCode = (int)HttpStatusCode.RequestEntityTooLarge;
                    return;
                }
                await buffer.WriteAsync(chunk.AsMemory(0, read), cancellationToken);
            }

            if (!GsiPayloadNormalizer.TryNormalize(buffer.ToArray(), out var snapshot))
            {
                context.Response.StatusCode = (int)HttpStatusCode.BadRequest;
                return;
            }

            SnapshotReceived?.Invoke(this, snapshot);
            context.Response.StatusCode = (int)HttpStatusCode.OK;
        }
        catch (OperationCanceledException) { }
        catch (IOException) { }
        finally
        {
            context.Response.Close();
        }
    }

    public async ValueTask DisposeAsync()
    {
        _stop.Cancel();
        if (_listener.IsListening)
            _listener.Stop();
        if (_loop is not null)
        {
            try { await _loop; } catch (HttpListenerException) { }
        }
        _listener.Close();
        _stop.Dispose();
    }
}
