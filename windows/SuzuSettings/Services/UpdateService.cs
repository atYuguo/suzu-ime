using Microsoft.Win32;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;

namespace SuzuSettings.Services;

/// <summary>上游版本号与可选的 Hardened 修订号。</summary>
public readonly record struct SemVer(int Major, int Minor, int Patch, int Revision = 0) : IComparable<SemVer>
{
    private static readonly Regex Pattern = new(@"(?:^|[^0-9])v?(\d+)\.(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:$|[^0-9])");

    /// <summary>从版本串、tag 或安装包名里取第一组版本号，例如 suzu-windows-v0.1.22-preview-x64.msi 取 0.1.22。</summary>
    public static SemVer? Parse(string? raw)
    {
        if (string.IsNullOrEmpty(raw)) return null;
        Match m = Pattern.Match(raw);
        if (!m.Success) return null;
        int patch = 0, revision = 0;
        if (!int.TryParse(m.Groups[1].Value, out int major) || !int.TryParse(m.Groups[2].Value, out int minor) ||
            (m.Groups[3].Success && !int.TryParse(m.Groups[3].Value, out patch)) ||
            (m.Groups[4].Success && !int.TryParse(m.Groups[4].Value, out revision))) return null;
        return new SemVer(major, minor, patch, revision);
    }

    public int CompareTo(SemVer other) =>
        Major != other.Major ? Major.CompareTo(other.Major)
        : Minor != other.Minor ? Minor.CompareTo(other.Minor)
        : Patch != other.Patch ? Patch.CompareTo(other.Patch)
        : Revision.CompareTo(other.Revision);

    public static bool operator >(SemVer a, SemVer b) => a.CompareTo(b) > 0;
    public static bool operator <(SemVer a, SemVer b) => a.CompareTo(b) < 0;

    public override string ToString() =>
        Revision == 0 ? $"{Major}.{Minor}.{Patch}" : $"{Major}.{Minor}.{Patch}.{Revision}";
}

/// <summary>GitHub Release 里的一个 Windows 安装包。</summary>
public sealed record ReleaseInfo(
    string TagName,
    string Version,
    string Title,
    string Notes,
    string HtmlUrl,
    string AssetName,
    string AssetUrl,
    long AssetSize,
    string? AssetSha256);

/// <summary>
/// 更新状态，存在 %LOCALAPPDATA%\Suzu\state\update_state.hardened.json。设置应用与 SuzuServer 的后台检查共用；
/// SuzuServer 只读 lastNotifiedVersion。
/// </summary>
public sealed record UpdateState
{
    public bool AutoCheckEnabled { get; init; } = true;
    public DateTimeOffset? LastCheckedAt { get; init; }
    public string? LastNotifiedVersion { get; init; }
    public DateTimeOffset? LastNotifiedAt { get; init; }
    public string? SkippedVersion { get; init; }
    public ReleaseInfo? CachedLatest { get; init; }
}

/// <summary>
/// 低频更新检查：自动检查每天最多一次，查到新版本就在设置应用里标出来；同一版本的系统通知每 3 天最多一次；
/// 用户可以跳过某个版本或关掉自动检查。下载后按 GitHub 给出的 SHA-256 摘要校验，再打开安装程序。
/// </summary>
public static class UpdateService
{
    private const long MaxInstallerBytes = 1024L * 1024 * 1024;
    private const string Repository = "atYuguo/suzu-ime";
    public const string RepoWeb = "https://github.com/" + Repository;
    public const string ReleasesApi = "https://api.github.com/repos/" + Repository + "/releases?per_page=20";
    public const string ReleasesPage = RepoWeb + "/releases";
    public static readonly TimeSpan CheckInterval = TimeSpan.FromDays(1);
    public static readonly TimeSpan NotifyInterval = TimeSpan.FromDays(3);

    /// <summary>后台检查要提醒时的退出码（SuzuServer 据此弹托盘通知）。</summary>
    public const int ExitNotify = 10;

    // 0.1.28 及以前的 MSI 版的 UpgradeCode
    private const string UpgradeCode = "{8E4A6D53-9F72-4C6B-9E8F-3C2A1B5E7D99}";

    // 0.1.29 起的安装程序（NSIS）写的“应用和功能”注册项，见 windows/Installer/suzu.nsi
    private const string UninstallKey = @"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Suzu";

    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.CamelCase,
        DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull,
        WriteIndented = true,
        // 状态文件只在本机读写，中文直接写出，便于排查
        Encoder = System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping,
    };

    /// <summary>
    /// 实际查询的发布列表地址。正式构建固定为 GitHub。Debug 与测试命令行构建可用环境变量 SUZU_DEV_RELEASES_API
    /// （只认本机地址，例如 http://127.0.0.1:8766/releases）换成本机的假发布服务，用于走一遍“检查更新 → 弹窗 → 下载安装”。
    /// 这时更新状态写到 update_state.dev.json，不动真实的状态文件（SuzuServer 只读真实的那份）。
    /// </summary>
    public static string ReleasesApiUrl => DevReleasesApi() ?? ReleasesApi;

    private static string? DevReleasesApi()
    {
#if DEBUG || SUZU_SETTINGS_TEST_CLI
        string? dev = Environment.GetEnvironmentVariable("SUZU_DEV_RELEASES_API");
        if (!string.IsNullOrWhiteSpace(dev) && Uri.TryCreate(dev, UriKind.Absolute, out Uri? u) &&
            (u.Scheme == Uri.UriSchemeHttp || u.Scheme == Uri.UriSchemeHttps) && u.IsLoopback)
        {
            return dev;
        }
#endif
        return null;
    }

    public static string DefaultStatePath => Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Suzu", "state",
        DevReleasesApi() != null ? "update_state.dev.json" : "update_state.hardened.json");

    public static string DownloadDir => Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Suzu", "staging", "updates");

    // ---------------------------------------------------------------- 规则

    public static bool ShouldAutoCheck(UpdateState state, DateTimeOffset now) =>
        state.AutoCheckEnabled && (state.LastCheckedAt is not { } last || now - last >= CheckInterval);

    public static bool ShouldNotify(ReleaseInfo release, SemVer current, UpdateState state, DateTimeOffset now)
    {
        if (SemVer.Parse(release.Version) is not { } v || !(v > current)) return false;
        if (state.SkippedVersion == release.Version) return false;
        // 同一新版本 3 天内不重复系统通知；发布更高的新版本（例如热修）时不受旧版冷却限制
        if (state.LastNotifiedVersion == release.Version && state.LastNotifiedAt is { } at)
            return now - at >= NotifyInterval;
        return true;
    }

    public static ReleaseInfo? AvailableUpdate(UpdateState state, SemVer? current)
    {
        if (current is not { } cur || state.CachedLatest is not { } latest) return null;
        if (SemVer.Parse(latest.Version) is not { } v || !(v > cur)) return null;
        return state.SkippedVersion == latest.Version ? null : latest;
    }

    /// <summary>
    /// 从 GitHub Releases 列表里选出版本号最高的 Windows x64 安装包（跳过草稿与预发布）。
    /// 0.1.29 起是 .exe 安装程序，之前是 .msi；同一版本两种都有时取 .exe。
    /// </summary>
    public static ReleaseInfo? SelectLatestWindowsRelease(string json)
    {
        using JsonDocument doc = JsonDocument.Parse(json);
        if (doc.RootElement.ValueKind != JsonValueKind.Array) return null;
        ReleaseInfo? best = null;
        SemVer bestVer = default;
        foreach (JsonElement rel in doc.RootElement.EnumerateArray())
        {
            if (Bool(rel, "draft") || Bool(rel, "prerelease")) continue;
            if (!rel.TryGetProperty("assets", out JsonElement assets) || assets.ValueKind != JsonValueKind.Array) continue;
            string tag = Str(rel, "tag_name");
            foreach (JsonElement a in assets.EnumerateArray())
            {
                string name = Str(a, "name");
                string lower = name.ToLowerInvariant();
                bool isExe = lower.EndsWith(".exe");
                if (!(isExe || lower.EndsWith(".msi")) || !lower.Contains("windows") || lower.Contains("arm64")) continue;
                if (SemVer.Parse(name) is not { } ver) continue;
                bool sameAsBest = best != null && !(ver > bestVer) && !(bestVer > ver);
                bool upgradesToExe = sameAsBest && isExe && !best!.AssetName.EndsWith(".exe", StringComparison.OrdinalIgnoreCase);
                if (best != null && !(ver > bestVer) && !upgradesToExe) continue;
                string digest = Str(a, "digest");
                string? sha = digest.StartsWith("sha256:", StringComparison.OrdinalIgnoreCase) && digest.Length == 7 + 64
                    ? digest[7..].ToLowerInvariant()
                    : null;
                string title = Str(rel, "name");
                var candidate = new ReleaseInfo(
                    tag,
                    ver.ToString(),
                    title.Length > 0 ? title : tag,
                    Str(rel, "body").Trim(),
                    Str(rel, "html_url"),
                    name,
                    Str(a, "browser_download_url"),
                    a.TryGetProperty("size", out JsonElement sz) && sz.ValueKind == JsonValueKind.Number ? sz.GetInt64() : 0,
                    sha);
                if (!Accepts(candidate)) continue;
                best = candidate;
                bestVer = ver;
            }
        }
        return best;
    }

    private static string Str(JsonElement e, string name) =>
        e.TryGetProperty(name, out JsonElement v) && v.ValueKind == JsonValueKind.String ? v.GetString() ?? "" : "";

    private static bool Bool(JsonElement e, string name) =>
        e.TryGetProperty(name, out JsonElement v) && v.ValueKind == JsonValueKind.True;

    // ---------------------------------------------------------------- 状态文件

    public static UpdateState LoadState(string path)
    {
        try
        {
            if (File.Exists(path))
            {
                var state = JsonSerializer.Deserialize<UpdateState>(File.ReadAllText(path), JsonOptions) ?? new UpdateState();
                return state.CachedLatest is { } cached && !Accepts(cached) ? state with { CachedLatest = null } : state;
            }
            // 首次使用 Hardened 只继承原版的自动检查偏好，忽略原版已有的下载地址。
            if (Path.GetFileName(path) == "update_state.hardened.json")
            {
                string legacy = Path.Combine(Path.GetDirectoryName(path) ?? "", "update_state.json");
                if (File.Exists(legacy))
                {
                    using var doc = JsonDocument.Parse(File.ReadAllText(legacy));
                    if (doc.RootElement.ValueKind == JsonValueKind.Object &&
                        doc.RootElement.TryGetProperty("autoCheckEnabled", out var enabled) && enabled.ValueKind == JsonValueKind.False)
                        return new UpdateState { AutoCheckEnabled = false };
                }
            }
        }
        catch (Exception ex) when (ex is IOException or JsonException or UnauthorizedAccessException)
        {
        }
        return new UpdateState();
    }

    public static void SaveState(string path, UpdateState state)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        string tmp = path + ".tmp";
        File.WriteAllText(tmp, JsonSerializer.Serialize(state, JsonOptions), new UTF8Encoding(false));
        File.Move(tmp, path, overwrite: true);
    }

    // ---------------------------------------------------------------- 网络

    private static HttpClient CreateClient(SemVer? current, bool redirect = true)
    {
        var http = new HttpClient(new HardenedAccess.Gate(redirect: redirect)) { Timeout = TimeSpan.FromSeconds(30), MaxResponseContentBufferSize = 8 * 1024 * 1024 };
        http.DefaultRequestHeaders.UserAgent.ParseAdd($"Suzu-Windows/{current?.ToString() ?? "0.0.0"}");
        return http;
    }

    /// <summary>
    /// 先读公开发布页 releases/latest 的跳转得到最新正式版的 tag，本地比较版本号；只有发现新版本才调用 API 取更新说明与附件。
    /// 未登录的 API 每个地址每小时 60 次，共用出口的用户很快用完：API 返回 403、429 时按命名规则拼出安装包地址，哈希读同名 .sha256。
    /// 发布页读不到时退回只用 API。
    /// </summary>
    public static async Task<ReleaseInfo?> FetchLatestAsync(SemVer? current, CancellationToken ct)
    {
        (string Tag, string Url)? page = null;
        if (DevReleasesApi() == null)
        {
            try
            {
                page = await LatestTagFromReleasePageAsync(current, ct);
            }
            catch (HttpRequestException)
            {
            }
            catch (TaskCanceledException) when (!ct.IsCancellationRequested)
            {
            }
        }
        if (page is { } p && current is { } cur && FallbackRelease(p.Tag, p.Url, null, 0) is { } probe &&
            !(SemVer.Parse(probe.Version)!.Value > cur))
        {
            return probe;
        }

        using HttpClient http = CreateClient(current, redirect: false);
        using var req = new HttpRequestMessage(HttpMethod.Get, ReleasesApiUrl);
        req.Headers.Accept.ParseAdd("application/vnd.github+json");
        using HttpResponseMessage resp = await http.SendAsync(req, ct);
        if (!resp.IsSuccessStatusCode)
        {
            int code = (int)resp.StatusCode;
            if ((code == 403 || code == 429) && page is { } lp)
            {
                try
                {
                    if (await ReleaseFromAssetNamesAsync(lp.Tag, lp.Url, current, ct) is { } fb) return fb;
                }
                catch (HttpRequestException)
                {
                }
                catch (TaskCanceledException) when (!ct.IsCancellationRequested)
                {
                }
            }
            throw new HttpRequestException($"GitHub 返回 HTTP {code}，请稍后重试。");
        }
        return SelectLatestWindowsRelease(await resp.Content.ReadAsStringAsync(ct));
    }

    // ---------------------------------------------------------------- API 限流时的备用路径

    /// <summary>发布页 releases/latest 跳转地址里的 tag；不是本仓库的发布页时返回 null。</summary>
    public static string? TagOfReleaseUrl(string? url)
    {
        const string prefix = ReleasesPage + "/tag/";
        if (url == null || !url.StartsWith(prefix, StringComparison.Ordinal)) return null;
        string tag = url[prefix.Length..];
        return SemVer.Parse(tag) is { } version && tag == $"Hardened-v{version}" ? tag : null;
    }

    /// <summary>.sha256 文件（“哈希  文件名”）里的哈希。</summary>
    public static string? Sha256FromChecksumFile(string? text, string assetName)
    {
        string[] fields = (text ?? "").Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries);
        return fields.Length == 2 && fields[1] == assetName && fields[0].Length == 64 && fields[0].All(Uri.IsHexDigit)
            ? fields[0].ToLowerInvariant() : null;
    }

    // API、缓存和下载入口共用同一套标签、附件和摘要规则。
    private static bool Accepts(ReleaseInfo release)
    {
        if (DevReleasesApi() != null) return true;
        if (release.AssetSize is < 0 or > MaxInstallerBytes ||
            release.AssetSha256 is not { Length: 64 } hash || !hash.All(Uri.IsHexDigit) ||
            FallbackRelease(release.TagName, release.HtmlUrl, hash, release.AssetSize) is not { } expected) return false;
        return release.Version == expected.Version && release.AssetName == expected.AssetName && release.AssetUrl == expected.AssetUrl;
    }

    public static ReleaseInfo? FallbackRelease(string tag, string pageUrl, string? sha256, long size)
    {
        if (TagOfReleaseUrl(pageUrl) != tag || SemVer.Parse(tag) is not { } ver) return null;
        string name = $"suzu-windows-v{ver}-x64.exe";
        return new ReleaseInfo(tag, ver.ToString(), tag, "", pageUrl, name, $"{RepoWeb}/releases/download/{tag}/{name}", size, sha256);
    }

    /// <summary>releases/latest 跳转（不跟过去）里的 tag。发布页本身跳过草稿与预发布，也不计入 API 次数。</summary>
    public static async Task<(string Tag, string Url)?> LatestTagFromReleasePageAsync(SemVer? current, CancellationToken ct)
    {
        using var noRedirect = new HttpClient(new HardenedAccess.Gate(redirect: false)) { Timeout = TimeSpan.FromSeconds(30) };
        noRedirect.DefaultRequestHeaders.UserAgent.ParseAdd($"Suzu-Windows/{current?.ToString() ?? "0.0.0"}");
        using var head = new HttpRequestMessage(HttpMethod.Head, $"{RepoWeb}/releases/latest");
        using HttpResponseMessage resp = await noRedirect.SendAsync(head, ct);
        int code = (int)resp.StatusCode;
        string? loc = resp.Headers.Location?.ToString();
        if (code < 300 || code > 399 || TagOfReleaseUrl(loc) is not { } tag) return null;
        return (tag, loc!);
    }

    /// <summary>API 限流时：取同名 .sha256 与安装包大小，下载地址走 github.com。没有 .sha256 就当作这一版没有 Windows 包。</summary>
    public static async Task<ReleaseInfo?> ReleaseFromAssetNamesAsync(string tag, string pageUrl, SemVer? current, CancellationToken ct)
    {
        if (FallbackRelease(tag, pageUrl, null, 0) is not { } probe) return null;
        using HttpClient http = CreateClient(current);
        http.MaxResponseContentBufferSize = 4096;
        using HttpResponseMessage shaResp = await http.GetAsync(probe.AssetUrl + ".sha256", ct);
        if (!shaResp.IsSuccessStatusCode || Sha256FromChecksumFile(await shaResp.Content.ReadAsStringAsync(ct), probe.AssetName) is not { } sha) return null;
        long size = 0;
        try
        {
            using var sizeReq = new HttpRequestMessage(HttpMethod.Head, probe.AssetUrl);
            using HttpResponseMessage sizeResp = await http.SendAsync(sizeReq, ct);
            size = sizeResp.IsSuccessStatusCode ? sizeResp.Content.Headers.ContentLength ?? 0 : 0;
        }
        catch (HttpRequestException)
        {
        }
        return FallbackRelease(tag, pageUrl, sha, size);
    }

    /// <summary>下载安装包到 %LOCALAPPDATA%\Suzu\staging\updates，核对大小和 SHA-256。</summary>
    public static async Task<string> DownloadAsync(
        ReleaseInfo release, SemVer? current, IProgress<double>? progress, CancellationToken ct)
    {
        if (!Accepts(release)) throw new InvalidDataException("更新来源或安装包摘要无效。");
        Directory.CreateDirectory(DownloadDir);
        string dest = Path.Combine(DownloadDir, Path.GetFileName(release.AssetName));
        string part = dest + "." + Guid.NewGuid().ToString("N") + ".part";
        using HttpClient http = CreateClient(current);
        http.Timeout = Timeout.InfiniteTimeSpan;
        using HttpResponseMessage resp = await http.GetAsync(release.AssetUrl, HttpCompletionOption.ResponseHeadersRead, ct);
        if (!resp.IsSuccessStatusCode)
        {
            throw new HttpRequestException($"GitHub 返回 HTTP {(int)resp.StatusCode}，请稍后重试。");
        }
        long total = release.AssetSize > 0 ? release.AssetSize : resp.Content.Headers.ContentLength ?? 0;
        if (total > MaxInstallerBytes || (resp.Content.Headers.ContentLength is long size && size != total))
            throw new InvalidDataException("安装包大小与发布信息不符。");
        using var sha = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
        long received = 0;
        try
        {
            await using (Stream src = await resp.Content.ReadAsStreamAsync(ct))
            await using (var dst = new FileStream(part, FileMode.Create, FileAccess.Write, FileShare.None))
            {
                byte[] buf = new byte[128 * 1024];
                int n;
                while ((n = await src.ReadAsync(buf, ct)) > 0)
                {
                    HardenedAccess.RequireInternet();
                    if (received + n > (total > 0 ? total : MaxInstallerBytes))
                        throw new InvalidDataException("安装包超出预期大小。");
                    await dst.WriteAsync(buf.AsMemory(0, n), ct);
                    sha.AppendData(buf, 0, n);
                    received += n;
                    if (total > 0) progress?.Report((double)received / total);
                }
            }
            if (received == 0 || (total > 0 && received != total)) throw new InvalidDataException("下载的安装包不完整，请重试。");
            if (release.AssetSha256 is { } expected &&
                !string.Equals(Convert.ToHexString(sha.GetHashAndReset()), expected, StringComparison.OrdinalIgnoreCase))
            {
                throw new InvalidDataException("安装包校验失败，请重新下载。");
            }
            ct.ThrowIfCancellationRequested();
            File.Move(part, dest, overwrite: true);
            return dest;
        }
        catch
        {
            try { File.Delete(part); } catch (IOException) { }
            throw;
        }
    }

    // 首次打开和手动重试都重新核对缓存文件。校验到启动期间只允许其他进程读取。
    internal static async Task VerifyInstallerAsync(FileStream file, ReleaseInfo release)
    {
        if (!Accepts(release) || Path.GetFileName(file.Name) != release.AssetName ||
            file.Length is <= 0 or > MaxInstallerBytes || (release.AssetSize > 0 && file.Length != release.AssetSize))
            throw new InvalidDataException("安装包与发布信息不符，请重新下载。");
        file.Position = 0;
        byte[] digest = await SHA256.HashDataAsync(file).ConfigureAwait(false);
        if (!string.Equals(Convert.ToHexString(digest), release.AssetSha256, StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("安装包校验失败，请重新下载。");
    }

    public static async Task LaunchInstallerAsync(string installerPath, ReleaseInfo release)
    {
        await using var file = new FileStream(installerPath, FileMode.Open, FileAccess.Read, FileShare.Read,
            128 * 1024, FileOptions.Asynchronous | FileOptions.SequentialScan);
        await VerifyInstallerAsync(file, release);
        Process.Start(new ProcessStartInfo { FileName = file.Name, UseShellExecute = true });
    }

    // ---------------------------------------------------------------- 本机版本

    /// <summary>
    /// 已安装的 Suzu 版本：先看安装程序写的“应用和功能”注册项，再按 MSI 版的 UpgradeCode 查。
    /// 没装（例如开发时直接运行）返回 null。
    /// </summary>
    public static SemVer? InstalledVersion()
    {
        if (!OperatingSystem.IsWindows()) return null;
        try
        {
            using RegistryKey hklm = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, RegistryView.Registry64);
            using RegistryKey? key = hklm.OpenSubKey(UninstallKey);
            if (key?.GetValue("DisplayVersion") is string v && SemVer.Parse(v) is { } installed) return installed;
        }
        catch (Exception ex) when (ex is System.Security.SecurityException or UnauthorizedAccessException or IOException)
        {
        }
        try
        {
            var product = new StringBuilder(39);
            if (MsiEnumRelatedProducts(UpgradeCode, 0, 0, product) != 0) return null;
            var buf = new StringBuilder(64);
            int len = buf.Capacity;
            if (MsiGetProductInfo(product.ToString(), "VersionString", buf, ref len) != 0) return null;
            return SemVer.Parse(buf.ToString());
        }
        catch (Exception ex) when (ex is DllNotFoundException or EntryPointNotFoundException)
        {
            return null;
        }
    }

    [DllImport("msi.dll", CharSet = CharSet.Unicode, EntryPoint = "MsiEnumRelatedProductsW")]
    private static extern uint MsiEnumRelatedProducts(string upgradeCode, int reserved, int index, StringBuilder productCode);

    [DllImport("msi.dll", CharSet = CharSet.Unicode, EntryPoint = "MsiGetProductInfoW")]
    private static extern uint MsiGetProductInfo(string product, string property, StringBuilder value, ref int len);

    // ---------------------------------------------------------------- 后台检查

    /// <summary>
    /// SuzuServer 定时调起的无界面检查（SuzuSettings.exe --background-update-check）。到检查时间才联网；
    /// 要提醒时记下提醒时间并返回 <see cref="ExitNotify"/>，否则返回 0。联网失败静默返回 1。
    /// </summary>
    public static async Task<int> RunBackgroundCheckAsync(string statePath, SemVer? current, Func<SemVer?, CancellationToken, Task<ReleaseInfo?>> fetch, DateTimeOffset now)
    {
        if (current is not { } cur) return 0;
        UpdateState state = LoadState(statePath);
        if (!HardenedAccess.Internet || !ShouldAutoCheck(state, now)) return 0;
        ReleaseInfo? latest;
        try
        {
            using var cts = new CancellationTokenSource(TimeSpan.FromSeconds(60));
            latest = await fetch(cur, cts.Token);
        }
        catch (Exception ex) when (ex is HttpRequestException or TaskCanceledException or JsonException)
        {
            return 1;
        }
        state = state with { LastCheckedAt = now, CachedLatest = latest };
        bool notify = latest != null && ShouldNotify(latest, cur, state, now);
        if (notify) state = state with { LastNotifiedVersion = latest!.Version, LastNotifiedAt = now };
        SaveState(statePath, state);
        return notify ? ExitNotify : 0;
    }
}

/// <summary>“关于”页用到的更新操作。默认实现见 <see cref="GitHubUpdater"/>，单测用假实现。</summary>
public interface IUpdater
{
    SemVer? InstalledVersion { get; }
    UpdateState LoadState();
    void SaveState(UpdateState state);
    Task<ReleaseInfo?> FetchLatestAsync(CancellationToken ct);
    Task<string> DownloadAsync(ReleaseInfo release, IProgress<double>? progress, CancellationToken ct);
    Task LaunchInstallerAsync(string installerPath, ReleaseInfo release);
    void OpenUrl(string url);
}

public sealed class GitHubUpdater : IUpdater
{
    private readonly Lazy<SemVer?> _installed = new(UpdateService.InstalledVersion);

    public SemVer? InstalledVersion => _installed.Value;
    public UpdateState LoadState() => UpdateService.LoadState(UpdateService.DefaultStatePath);
    public void SaveState(UpdateState state) => UpdateService.SaveState(UpdateService.DefaultStatePath, state);
    public Task<ReleaseInfo?> FetchLatestAsync(CancellationToken ct) => UpdateService.FetchLatestAsync(InstalledVersion, ct);
    public Task<string> DownloadAsync(ReleaseInfo release, IProgress<double>? progress, CancellationToken ct) =>
        UpdateService.DownloadAsync(release, InstalledVersion, progress, ct);
    public Task LaunchInstallerAsync(string installerPath, ReleaseInfo release) => UpdateService.LaunchInstallerAsync(installerPath, release);
    public void OpenUrl(string url) => Process.Start(new ProcessStartInfo { FileName = url, UseShellExecute = true });
}
