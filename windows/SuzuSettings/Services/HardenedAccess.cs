using System.Net.Http;

namespace SuzuSettings.Services;

// 设置窗口、后台检查和命令行共用。本机的显式授权不通过配置备份或设备同步传播。
internal static class HardenedAccess
{
    internal enum Feature { Internet, OnlineGallery, UnsignedThemes, SettingsDiagnostics }

#if SUZU_TESTS
    internal static readonly AsyncLocal<string?> TestRoot = new();
    private static string StateDir => TestRoot.Value ?? throw new InvalidOperationException("Test state directory missing");
#else
    private static string StateDir => Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Suzu", "state");
#endif
    private static string FileFor(Feature feature) => Path.Combine(StateDir, $"hardened.{feature}.enabled");
    internal static event Action<bool>? InternetChanged;
    internal static event Action<bool>? DiagnosticsChanged;

    public static bool Enabled(Feature feature)
    {
#if SUZU_TESTS
        if (TestRoot.Value == null) return false;
#endif
        return File.Exists(FileFor(feature));
    }

    public static void Set(Feature feature, bool enabled)
    {
        string path = FileFor(feature);
        if (enabled)
        {
            Directory.CreateDirectory(Path.GetDirectoryName(path)!);
            File.WriteAllText(path, "1");
        }
        else if (File.Exists(path)) File.Delete(path);
        if (feature == Feature.Internet) InternetChanged?.Invoke(enabled);
        if (feature == Feature.SettingsDiagnostics) DiagnosticsChanged?.Invoke(enabled);
    }

    public static bool Internet => Enabled(Feature.Internet);
    internal static bool RequestModelDownload(Func<bool>? confirm)
    {
        if (Internet) return true;
        if (confirm?.Invoke() != true) return false;
        Set(Feature.Internet, true);
        return Internet;
    }

    public static bool Gallery => Internet && Enabled(Feature.OnlineGallery);
    public static bool AllowUnsigned => Enabled(Feature.UnsignedThemes);
    public const string UnsignedMessage = "外观包未签名。如信任来源，请在“方寸画廊”中允许安装未签名外观。";

    public static void RequireInternet()
    {
        if (!Internet) throw new HttpRequestException("互联网访问已关闭。请在“高级与诊断”中开启。");
    }

    // HttpClient 自动跳转不会再次经过权限检查。只跟随下载所需的 HTTPS 跳转，
    // 保留分段请求，不把 Cookie、凭证或其他来源的请求头转发给文件服务器。
    internal sealed class Gate(bool gallery = false, bool redirect = true, bool installer = false, HttpMessageHandler? transport = null) :
        DelegatingHandler(transport ?? new HttpClientHandler { AllowAutoRedirect = false, UseCookies = false })
    {
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken ct) =>
            SendCheckedAsync(request, 0, ct);

        private async Task<HttpResponseMessage> SendCheckedAsync(HttpRequestMessage request, int hops, CancellationToken ct)
        {
            if (!installer) RequireInternet();
            if (gallery && !Gallery) throw new HttpRequestException("请先开启在线画廊。");
            Uri url = request.RequestUri!;
            bool secure = url.Scheme == Uri.UriSchemeHttps;
#if DEBUG || SUZU_SETTINGS_TEST_CLI || SUZU_TESTS
            secure |= hops == 0 && url.IsLoopback && url.Scheme == Uri.UriSchemeHttp;
#endif
            if (!secure || url.UserInfo.Length != 0) throw new HttpRequestException("下载地址必须使用 HTTPS 且不能包含凭证。");
            HttpResponseMessage response = await base.SendAsync(request, ct).ConfigureAwait(false);
            if (!redirect || gallery || (int)response.StatusCode is not (301 or 302 or 303 or 307 or 308)) return response;
            using (response)
            {
                if (hops >= 5 || response.Headers.Location is not { } location ||
                    !Uri.TryCreate(url, location, out Uri? target))
                    throw new HttpRequestException("下载地址跳转无效。");
                using var next = new HttpRequestMessage(request.Method, target);
                next.Headers.Range = request.Headers.Range;
                foreach (var agent in request.Headers.UserAgent) next.Headers.UserAgent.Add(agent);
                return await SendCheckedAsync(next, hops + 1, ct).ConfigureAwait(false);
            }
        }
    }
}
