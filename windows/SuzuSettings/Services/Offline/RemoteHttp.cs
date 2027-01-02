using System.Net;
using System.Net.Security;
using System.Net.Sockets;
using System.Text;

namespace SuzuSettings.Services.Offline;

public sealed record RemoteRequest(string Method, IReadOnlyList<string> Path, bool Directory = false,
    IReadOnlyList<(string Name, string Value)>? Headers = null, byte[]? Body = null);

/// <summary>Error 为 remote::Error 的代号，收到响应时为空。</summary>
public sealed record RemoteResponse(int Status, string Error, IReadOnlyList<(string Name, string Value)> Headers, byte[] Body)
{
    public static RemoteResponse Fail(string error) => new(0, error, [], []);
    public string? Header(string name) => Headers.Where(h => h.Name.Equals(name, StringComparison.OrdinalIgnoreCase)).Select(h => h.Value).FirstOrDefault();
}

public sealed record RemoteHttpOptions
{
    /// <summary>多久没有收发就算断开。</summary>
    public TimeSpan IdleTimeout { get; init; } = TimeSpan.FromSeconds(30);
    public TimeSpan TotalTimeout { get; init; } = TimeSpan.FromSeconds(600);
    public int FileLimit { get; init; } = 64 << 20;
    public int ListLimit { get; init; } = 8 << 20;
#if SUZU_UNIT_TESTS || SUZU_SETTINGS_TEST_CLI
    // Test-only TLS fixture. No certificate exception in release builds.
    public string? LoopbackCertificate { get; init; }
#endif
}

/// <summary>
/// 搬运用的 HTTP（ime-303），照 macOS 的 RemoteHTTP.swift。适配器只给出方法和路径，网址、账号和跳转都由这里处理，
/// 规则见 docs/design/webdav-sync.md 第 4 节。不写缓存和 Cookie，不自动重试，也不记日志。
/// Send 会阻塞，在后台线程调用，一次只发一个请求。
/// </summary>
public sealed class RemoteHttp : IDisposable
{

    private readonly Uri _root;
    private readonly string? _login;
    private readonly RemoteHttpOptions _options;
    private readonly HttpMessageInvoker _secure;
    private readonly CancellationTokenSource _stop = new();
    private volatile bool _badCertificate;

    private sealed class UntrustedException : Exception;

    /// <param name="root">同步目录。</param>
    /// <param name="account">为 null 时不登录。</param>
    /// <param name="allowsHttp">仅兼容旧配置。传入何值都只允许 HTTPS。</param>
    public RemoteHttp(Uri root, string? account, string password, bool allowsHttp, RemoteHttpOptions? options = null)
    {
        _root = root;
        _options = options ?? new RemoteHttpOptions();
        _login = account == null ? null : "Basic " + Convert.ToBase64String(Encoding.UTF8.GetBytes($"{account}:{password}"));
        SocketsHttpHandler secure = Handler();
        // 证书按系统是否信任处理，这里只记下是不是因为它没连上
        secure.SslOptions.RemoteCertificateValidationCallback = (_, certificate, _, errors) =>
        {
#if SUZU_UNIT_TESTS || SUZU_SETTINGS_TEST_CLI
            if (root.Host == "127.0.0.1" && certificate != null && _options.LoopbackCertificate is { } der)
                return Convert.ToBase64String(certificate.GetRawCertData()) == der;
#endif
            if (errors != SslPolicyErrors.None) _badCertificate = true;
            return errors == SslPolicyErrors.None;
        };
        _secure = new HttpMessageInvoker(secure);
    }

    private static SocketsHttpHandler Handler() => new()
    {
        AllowAutoRedirect = false,
        UseCookies = false,
        UseProxy = false,
        ActivityHeadersPropagator = null,
        AutomaticDecompression = DecompressionMethods.None,
        ResponseHeaderEncodingSelector = (_, _) => Encoding.UTF8,
    };

    public bool IsCancelled => _stop.IsCancellationRequested;

    /// <summary>正在发的请求立刻结束，之后的也不再发。</summary>
    public void Cancel() => _stop.Cancel();

    public void Dispose()
    {
        _secure.Dispose();
        _stop.Dispose();
    }

    public RemoteResponse Send(RemoteRequest r)
    {
        if (!NetworkPolicy.WebDav || _root.Scheme != Uri.UriSchemeHttps || _root.UserInfo.Length > 0 ||
            _root.Query.Length > 0 || _root.Fragment.Length > 0 ||
            (r.Body is { Length: > 0 } && r.Method is not ("PROPFIND" or "PUT")) ||
            r.Method is not ("PROPFIND" or "GET" or "PUT" or "MKCOL" or "DELETE"))
            return RemoteResponse.Fail("untrusted");
        if (RemoteAddress.Url(_root, r.Path, r.Directory) is not { } url || !RemoteAddress.IsInside(url, _root))
            return RemoteResponse.Fail("bad_address");
        // Never replay an authenticated request, even on a same-host redirect.
        return Task.Run(() => FetchAsync(url, r)).GetAwaiter().GetResult();
    }

    private async Task<RemoteResponse> FetchAsync(Uri url, RemoteRequest r)
    {
        if (IsCancelled) return RemoteResponse.Fail("cancelled");
        using var total = new CancellationTokenSource(_options.TotalTimeout);
        using var idle = CancellationTokenSource.CreateLinkedTokenSource(_stop.Token, total.Token);
        void Alive() => idle.CancelAfter(_options.IdleTimeout);
        Alive();
        _badCertificate = false;
        try
        {
            using var q = new HttpRequestMessage(new HttpMethod(r.Method), url);
            if (r.Body is { Length: > 0 } || r.Method == "PUT") q.Content = new WatchedContent(r.Body ?? [], Alive);
            foreach ((string name, string value) in r.Headers ?? [])
            {
                if (name.Equals("Depth", StringComparison.OrdinalIgnoreCase) && value is "0" or "1")
                    q.Headers.TryAddWithoutValidation("Depth", value);
                else if (name.Equals("Content-Type", StringComparison.OrdinalIgnoreCase) && value == "application/xml")
                    q.Content?.Headers.TryAddWithoutValidation("Content-Type", value);
            }
            q.Headers.TryAddWithoutValidation("User-Agent", "Suzu");
            if (_login != null) q.Headers.TryAddWithoutValidation("Authorization", _login);

            if (!NetworkPolicy.WebDav) return RemoteResponse.Fail("untrusted");
            using var revoke = new System.Threading.Timer(_ => {
                if (!NetworkPolicy.WebDav) { try { idle.Cancel(); } catch (ObjectDisposedException) { } }
            }, null, 200, 200);
            using HttpResponseMessage a = await _secure.SendAsync(q, idle.Token);
            if ((int)a.StatusCode is >= 300 and < 400) return RemoteResponse.Fail("untrusted");
            Alive();
            int limit = r.Method == "GET" ? _options.FileLimit : _options.ListLimit;
            if (a.Content.Headers.ContentLength > limit) return RemoteResponse.Fail("other");
            var body = new MemoryStream();
            await using (Stream s = await a.Content.ReadAsStreamAsync(idle.Token))
            {
                var chunk = new byte[65536];
                int n;
                while ((n = await s.ReadAsync(chunk, idle.Token)) > 0)
                {
                    Alive();
                    if (body.Length + n > limit) return RemoteResponse.Fail("other");
                    body.Write(chunk, 0, n);
                }
            }
            var headers = a.Headers.NonValidated.Concat(a.Content.Headers.NonValidated).Select(h => (h.Key, h.Value.ToString())).ToList();
            return IsCancelled ? RemoteResponse.Fail("cancelled") : new RemoteResponse((int)a.StatusCode, "", headers, body.ToArray());
        }
        catch (Exception e) when (e is OperationCanceledException or HttpRequestException or IOException or SocketException or UntrustedException)
        {
            if (IsCancelled) return RemoteResponse.Fail("cancelled");
            for (Exception? x = e; x != null; x = x.InnerException)
                if (x is UntrustedException) return RemoteResponse.Fail("untrusted");
            return RemoteResponse.Fail(_badCertificate ? "untrusted" : "network");
        }
    }

    /// <summary>分段发出，每段都算有动静：上传大文件时不会因为等答复太久而算断开。</summary>
    private sealed class WatchedContent(byte[] data, Action alive) : HttpContent
    {
        protected override Task SerializeToStreamAsync(Stream stream, TransportContext? context) => SerializeToStreamAsync(stream, context, default);

        protected override async Task SerializeToStreamAsync(Stream stream, TransportContext? context, CancellationToken cancel)
        {
            for (int at = 0; at < data.Length; at += 65536)
            {
                if (!NetworkPolicy.WebDav) throw new UntrustedException();
                await stream.WriteAsync(data.AsMemory(at, Math.Min(65536, data.Length - at)), cancel);
                alive();
            }
        }

        protected override bool TryComputeLength(out long length)
        {
            length = data.Length;
            return true;
        }
    }
}

/// <summary>用户只写了主机时，不带账号试几个常见的位置。</summary>
public static class RemoteFinder
{
    private static readonly RemoteHttpOptions Quick = new() { IdleTimeout = TimeSpan.FromSeconds(8) };

    public static bool Needed(string text) => RemoteAddress.Normalize(text) is { } url && RemoteAddress.IsBare(url);

    public static (Uri? Url, string Error) Find(string text, RemoteHttpOptions? options = null)
    {
        if (!NetworkPolicy.WebDav) return (null, "untrusted");
        if (RemoteAddress.Normalize(text) is not { } url) return (null, "bad_address");
        using var http = new RemoteHttp(url, null, "", allowsHttp: false, options ?? Quick);
        string[][] places = RemoteAddress.IsBare(url) ? [[], ["dav"], ["webdav"], ["remote.php", "webdav"]] : [[]];
        foreach (string[] path in places)
        {
            RemoteResponse r = http.Send(new RemoteRequest("PROPFIND", path, true, [("Depth", "0")]));
            if (r.Status == 0) return (null, r.Error);
            if (r.Status is 207 or 401) return (RemoteAddress.Url(url, path, true), "");
        }
        return (null, "bad_address");
    }
}
