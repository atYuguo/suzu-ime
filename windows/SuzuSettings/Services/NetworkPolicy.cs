using System.Net;
using System.Text.RegularExpressions;
using System.Threading;

namespace SuzuSettings.Services;

// Separate from imported/synchronized preferences. SuzuServer reads exactly the
// same single-byte grants in network_policy.h. An absent or invalid grant denies.
internal enum NetworkAccess { Internet, Bluetooth, WebDav }
internal enum DownloadKind { Resource, Model, Update }

internal static class NetworkPolicy
{
#if SUZU_UNIT_TESTS || SUZU_SETTINGS_TEST_CLI
    internal static readonly AsyncLocal<string?> TestState = new();
#endif
#if SUZU_UNIT_TESTS
    internal static readonly AsyncLocal<int> LoopbackModelPort = new();
    private static readonly string Isolated = Path.Combine(Path.GetTempPath(), "suzu-policy-" + Guid.NewGuid().ToString("N"));
#endif
    private static string StateDirectory =>
#if SUZU_UNIT_TESTS
        TestState.Value ?? Isolated;
#else
#if SUZU_SETTINGS_TEST_CLI
        TestState.Value ??
#endif
        Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Suzu", "state");
#endif

    private static string GrantPath(NetworkAccess access) => Path.Combine(StateDirectory,
        access switch {
            NetworkAccess.Internet => "allow-internet.v1",
            NetworkAccess.Bluetooth => "allow-bluetooth.v1",
            NetworkAccess.WebDav => "allow-webdav.v1",
            _ => throw new ArgumentOutOfRangeException(nameof(access)),
        });

    public static bool Allowed(NetworkAccess access)
    {
        try
        {
            using var f = new FileStream(GrantPath(access), FileMode.Open, FileAccess.Read, FileShare.Read | FileShare.Delete);
            return f.Length == 1 && f.ReadByte() == '1';
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { return false; }
    }

    public static bool Internet => Allowed(NetworkAccess.Internet);
    public static bool WebDav => Allowed(NetworkAccess.WebDav);
    public static bool Bluetooth => Allowed(NetworkAccess.Bluetooth);

    public static void Set(NetworkAccess access, bool enabled)
    {
        string path = GrantPath(access);
        if (enabled)
        {
            Directory.CreateDirectory(Path.GetDirectoryName(path)!);
            File.WriteAllBytes(path, [(byte)'1']);
        }
        else File.Delete(path);
    }

    // Shell and image APIs can otherwise resolve UNC paths or a mapped share
    // before the ordinary HTTPS policy sees a request.
    public static bool LocalPath(string? path)
    {
        if (string.IsNullOrWhiteSpace(path) || !Path.IsPathFullyQualified(path) ||
            path.Length < 3 || !char.IsAsciiLetter(path[0]) || path[1] != ':' ||
            !Uri.TryCreate(path, UriKind.Absolute, out Uri? uri) || !uri.IsFile || uri.IsUnc ||
            uri.Host.Length != 0) return false;
        try
        {
            return new DriveInfo(path[..3]).DriveType is DriveType.Fixed or DriveType.Removable or DriveType.Ram;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or ArgumentException) { return false; }
    }

    public static bool LocalInstallerProgress(string path)
    {
        if (!LocalPath(path) ||
            !string.Equals(Path.GetFileName(path), "SuzuSetup-download.txt", StringComparison.OrdinalIgnoreCase))
            return false;
        try
        {
            var parent = new FileInfo(path).Directory;
            if (parent == null) return false;
            for (; parent != null; parent = parent.Parent)
                if ((parent.Attributes & FileAttributes.ReparsePoint) != 0) return false;
            return true;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or ArgumentException)
        {
            return false;
        }
    }

    public static bool MayOpen(Uri uri)
    {
        if (!Internet || !Secure(uri) || uri.Query.Length != 0) return false;
        return uri.AbsoluteUri is "https://suzu-ime.com/" or "https://github.com/1zumiii" or
            "https://github.com/1zumiii/suzu-gallery/blob/main/CONTRIBUTING.md" or
            UpdateService.RepoWeb or UpdateService.ReleasesPage ||
            uri.AbsoluteUri == UpdateService.RepoWeb + "/issues" ||
            uri.AbsoluteUri == UpdateService.RepoWeb + "/blob/main/LICENSE" ||
            uri.AbsoluteUri == UpdateService.RepoWeb + "/blob/main/NOTICE.md" ||
            UpdateService.TagOfReleaseUrl(uri.AbsoluteUri) != null;
    }

    private static bool Secure(Uri uri) => uri.IsAbsoluteUri && uri.Scheme == Uri.UriSchemeHttps &&
        uri.UserInfo.Length == 0 && uri.Host.Length != 0 && !uri.IsUnc && uri.IsDefaultPort && uri.Fragment.Length == 0;

    // An explicit setup download grants only the async operation and its child
    // range requests. Disposal revokes even copies of this ExecutionContext.
    private static readonly AsyncLocal<ModelConsent?> Setup = new();
    private sealed class ModelConsent : IDisposable
    {
        public volatile bool Active = true;
        public void Dispose() { Active = false; Setup.Value = null; }
    }

    public static async Task DownloadSetupModelsAsync(Func<Task> download)
    {
        using var consent = new ModelConsent();
        Setup.Value = consent;
        await download();
    }

    private static bool IsMirror(Uri uri) => uri.IdnHost is "download.suzu-ime.com" or "mirror.suzu-ime.com";

    private static bool Blob(Uri uri) => IsMirror(uri) && uri.Query.Length == 0 &&
        Regex.IsMatch(uri.AbsolutePath, @"^/blob/[a-f0-9]{64}$");

    private static bool ModelSource(Uri uri, bool redirect)
    {
        if (Blob(uri)) return true;
        if (uri.IdnHost is "huggingface.co" or "hf-mirror.com")
        {
            if (redirect && uri.AbsolutePath.StartsWith("/api/resolve-cache/", StringComparison.Ordinal)) return true;
            return uri.Query.Length == 0 && Regex.IsMatch(uri.AbsolutePath,
                @"^/(?:IzumiThe3rd/Suzu-[A-Za-z0-9-]+/resolve/[a-f0-9]{40}/|TelegramMessenger/TinyASR/resolve/[a-f0-9]{40}/models/)[A-Za-z0-9_.-]+$");
        }
        // Signed storage URLs occur only after a redirect from an approved source.
        return redirect && uri.IdnHost is "cas-bridge.xethub.hf.co" or "cdn-lfs.huggingface.co"
            or "cdn-lfs.hf.co" or "cdn-lfs-us-1.hf.co" or "cdn-lfs-eu-1.hf.co";
    }

    internal static bool GalleryCatalog(Uri uri) => Secure(uri) && uri.Query.Length == 0 &&
        (uri.AbsoluteUri == "https://raw.githubusercontent.com/1zumiii/suzu-gallery/main/catalog.json" ||
         uri.AbsoluteUri == "https://raw.githubusercontent.com/atYuguo/suzu-gallery/main/catalog.json" ||
         (IsMirror(uri) && uri.AbsolutePath == "/gallery/catalog.json"));

    private static bool ResourceSource(Uri uri, bool redirect, HttpMethod method)
    {
        if (redirect && uri.IdnHost is "release-assets.githubusercontent.com" or "objects.githubusercontent.com") return true;
        if (uri.IdnHost == "api.github.com")
            return uri.AbsolutePath is "/repos/iDvel/rime-ice/commits" or "/repos/gaboolic/rime-frost/commits" &&
                Regex.IsMatch(uri.Query, @"^\?sha=[a-fA-F0-9]{40}&per_page=1$");
        if (uri.Query.Length != 0) return false;
        if (method == HttpMethod.Head && uri.AbsoluteUri is "https://huggingface.co/" or "https://hf-mirror.com/" or
            "https://github.com/atYuguo/suzu-ime/releases/latest") return true;
        if (uri.IdnHost == "github.com")
            return uri.AbsolutePath.StartsWith("/1zumiii/rime-suzu/releases/download/dict-packs/", StringComparison.Ordinal) ||
                uri.AbsolutePath.StartsWith("/outloudvi/mw2fcitx/releases/download/", StringComparison.Ordinal);
        if (uri.IdnHost == "raw.githubusercontent.com")
            return uri.AbsolutePath == "/1zumiii/suzu-ime/main/dicts.json" ||
                uri.AbsolutePath.StartsWith("/1zumiii/suzu-gallery/main/", StringComparison.Ordinal) ||
                uri.AbsolutePath.StartsWith("/atYuguo/suzu-gallery/main/", StringComparison.Ordinal);
        return IsMirror(uri) && (Blob(uri) || uri.AbsolutePath is "/catalog/commits.json" or "/catalog/dicts.json" ||
            uri.AbsolutePath.StartsWith("/gallery/", StringComparison.Ordinal));
    }

    private static bool SafeHeaders(HttpRequestMessage request, DownloadKind kind)
    {
        foreach (var header in request.Headers)
        {
            string value = string.Join(",", header.Value);
            bool valid = header.Key.ToLowerInvariant() switch
            {
                "user-agent" => value is "Suzu-Windows/1.0" or "SuzuSettings/0.1",
                "cache-control" => value == "no-cache",
                "accept" => value == "application/vnd.github+json",
                "range" => kind == DownloadKind.Model && Regex.IsMatch(value, @"^bytes=[0-9]{1,19}-[0-9]{1,19}$"),
                _ => false,
            };
            if (!valid) return false;
        }
        return true;
    }

    internal static bool ModelSetupActive => Setup.Value?.Active == true;

    // A headers-only completion option hands the stream to its consumer before
    // the body is read. Cover that lifetime too, including stalled reads.
    internal sealed class Transfer : IDisposable
    {
        private readonly CancellationTokenSource _stop;
        private readonly System.Threading.Timer _watch;
        public CancellationToken Token => _stop.Token;

        public Transfer(CancellationToken token, DownloadKind kind)
        {
            _stop = CancellationTokenSource.CreateLinkedTokenSource(token);
            _watch = new System.Threading.Timer(_ =>
            {
                if (Internet || (kind == DownloadKind.Model && ModelSetupActive)) return;
#if SUZU_UNIT_TESTS
                if (kind == DownloadKind.Model && LoopbackModelPort.Value != 0) return;
#endif
                try { _stop.Cancel(); }
                catch (ObjectDisposedException) { }
            }, null, 250, 250);
        }
        public void Dispose()
        {
            _watch.Dispose();
            _stop.Dispose();
        }
    }

    internal static bool Permitted(HttpRequestMessage request, DownloadKind kind, bool redirect, bool general, bool setup)
    {
        if (request.RequestUri is not { } uri || request.Content != null ||
            (request.Method != HttpMethod.Get && request.Method != HttpMethod.Head) ||
            !SafeHeaders(request, kind)) return false;
#if SUZU_UNIT_TESTS
        // Only the linked test assembly has a loopback HTTP fixture.
        if (kind == DownloadKind.Model && uri.Host == "127.0.0.1" && LoopbackModelPort.Value != 0 &&
            uri.Port == LoopbackModelPort.Value && uri.Scheme == Uri.UriSchemeHttp) return true;
#endif
        if (!Secure(uri)) return false;
        if (kind == DownloadKind.Update)
            return general && uri.IsDefaultPort && (redirect
                ? uri.IdnHost is "release-assets.githubusercontent.com" or "objects.githubusercontent.com"
                : UpdateService.IsRepositoryUrl(uri));
        if (kind == DownloadKind.Model) return (general || setup) && ModelSource(uri, redirect);
        return kind == DownloadKind.Resource && general && ResourceSource(uri, redirect, request.Method);
    }

    public static HttpClient Client(TimeSpan timeout, DownloadKind kind = DownloadKind.Resource, bool redirects = true) =>
        new(new ReadOnlyHandler(kind, redirects)) { Timeout = timeout };

    private sealed class ReadOnlyHandler(DownloadKind kind, bool redirects) : DelegatingHandler(
        new SocketsHttpHandler { AllowAutoRedirect = false, UseCookies = false, UseProxy = false, ActivityHeadersPropagator = null })
    {
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            using var transfer = new Transfer(token, kind);
            HttpRequestMessage current = request;
            for (int hop = 0; ; hop++)
            {
                if (hop > 8 || !Permitted(current, kind, hop > 0, Internet, ModelSetupActive))
                    throw new HttpRequestException("网络请求未获允许。请检查「高级与诊断」中的网络权限。");
                HttpResponseMessage response = await base.SendAsync(current, transfer.Token).ConfigureAwait(false);
                if (!redirects || response.StatusCode is not (HttpStatusCode.MovedPermanently or HttpStatusCode.Redirect or
                    HttpStatusCode.SeeOther or HttpStatusCode.TemporaryRedirect or HttpStatusCode.PermanentRedirect)) return response;
                using (response)
                {
                    if (response.Headers.Location is not { } location ||
                        !Uri.TryCreate(current.RequestUri, location, out Uri? next))
                        throw new HttpRequestException("下载地址无效");
                    // Never forward arbitrary headers (especially credentials) across origins.
                    current = new HttpRequestMessage(request.Method, next);
                    current.Headers.Range = request.Headers.Range;
                    foreach (var item in request.Headers.UserAgent) current.Headers.UserAgent.Add(item);
                }
            }
        }
    }
}
