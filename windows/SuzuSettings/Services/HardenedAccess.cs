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
        if (!Internet) throw new HttpRequestException("互联网访问已关闭。请在“状态与诊断”中开启。");
    }

    // 在每次实际请求发出前读取开关，包括后台更新、测速、重试和分段下载。
    internal sealed class Gate(bool gallery = false, bool redirect = true) :
        DelegatingHandler(new HttpClientHandler { AllowAutoRedirect = redirect })
    {
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken ct)
        {
            RequireInternet();
            if (gallery && !Gallery) throw new HttpRequestException("请先开启在线画廊。");
            return base.SendAsync(request, ct);
        }
    }
}
