using Microsoft.Win32;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;

namespace SuzuSettings.Services;

/// <summary>外观等资源可用三段版本号。NV-Hardened 安装包必须还有第四段修订号。</summary>
public readonly record struct SemVer(int Major, int Minor, int Patch, int? Revision = null) : IComparable<SemVer>
{
    private static readonly Regex Pattern = new(@"(?:^|[^0-9])v?([0-9]+\.[0-9]+(?:\.[0-9]+){0,2})(?:$|[^0-9])");

    public static SemVer? Parse(string? raw)
    {
        if (string.IsNullOrEmpty(raw)) return null;
        Match m = Pattern.Match(raw);
        if (!m.Success || !Version.TryParse(m.Groups[1].Value, out var v)) return null;
        return new SemVer(v.Major, v.Minor, Math.Max(0, v.Build), v.Revision >= 0 ? v.Revision : null);
    }

    public int CompareTo(SemVer other) =>
        Major != other.Major ? Major.CompareTo(other.Major)
        : Minor != other.Minor ? Minor.CompareTo(other.Minor)
        : Patch != other.Patch ? Patch.CompareTo(other.Patch)
        : Revision.GetValueOrDefault().CompareTo(other.Revision.GetValueOrDefault());

    public static bool operator >(SemVer a, SemVer b) => a.CompareTo(b) > 0;
    public static bool operator <(SemVer a, SemVer b) => a.CompareTo(b) < 0;

    public override string ToString() => Revision is { } n ? $"{Major}.{Minor}.{Patch}.{n}" : $"{Major}.{Minor}.{Patch}";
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
/// 更新状态，存在 %LOCALAPPDATA%\Suzu\state\update_state.nv.json。设置应用与 SuzuServer 的后台检查共用；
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
/// 低频更新检查：自动检查每天最多一次，查到新版本就在设置应用里标出来；系统通知每 3 天最多一次（不论哪个版本）；
/// 用户可以跳过某个版本或关掉自动检查。macOS 的 AppUpdater 是 3 天查一次、同一版本 7 天提醒一次。下载后按 GitHub 给出的 SHA-256 摘要校验，再打开安装程序。
/// </summary>
public static class UpdateService
{
    public const string RepoWeb = "https://github.com/atYuguo/suzu-ime";
    public const string ChannelPrefix = "NV-Hardened-v";
    public const string ReleasesApi = "https://api.github.com/repos/atYuguo/suzu-ime/releases?per_page=100";
    public const string ReleasesPage = "https://github.com/atYuguo/suzu-ime/releases";
    public static readonly TimeSpan CheckInterval = TimeSpan.FromHours(6);
    public static readonly TimeSpan SettingsLaunchCheckInterval = TimeSpan.FromHours(1);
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

    private static SemVer? ChannelVersion(string? tag)
    {
        if (tag == null || !tag.StartsWith(ChannelPrefix, StringComparison.Ordinal) ||
            !Version.TryParse(tag.AsSpan(ChannelPrefix.Length), out var v) ||
            v.Revision < 0 || v.Major > ushort.MaxValue || v.Minor > ushort.MaxValue ||
            v.Build > ushort.MaxValue || v.Revision > ushort.MaxValue || tag != ChannelPrefix + v) return null;
        return new SemVer(v.Major, v.Minor, v.Build, v.Revision);
    }

    public static string? TagOfReleaseUrl(string? url)
    {
        const string prefix = ReleasesPage + "/tag/";
        if (url == null || !url.StartsWith(prefix, StringComparison.Ordinal)) return null;
        string tag = url[prefix.Length..];
        return ChannelVersion(tag) == null ? null : tag;
    }

    private static string InstallerName(SemVer version) => $"suzu-windows-v{version}-x64.exe";

    internal static bool IsRepositoryUrl(Uri uri)
    {
        if (uri.AbsoluteUri == ReleasesApi) return true;
        const string prefix = ReleasesPage + "/download/";
        if (!uri.AbsoluteUri.StartsWith(prefix, StringComparison.Ordinal)) return false;
        string[] parts = uri.AbsoluteUri[prefix.Length..].Split('/');
        return parts.Length == 2 && ChannelVersion(parts[0]) is { } version && parts[1] == InstallerName(version);
    }

    internal static bool IsTrustedAsset(ReleaseInfo release) =>
        ChannelVersion(release.TagName) is { } version && release.Version == version.ToString() &&
        release.AssetSize > 0 && release.AssetSha256 is { Length: 64 } hash && hash.All(Uri.IsHexDigit) &&
        release.HtmlUrl == $"{ReleasesPage}/tag/{release.TagName}" &&
        release.AssetName == InstallerName(version) &&
        release.AssetUrl == $"{ReleasesPage}/download/{release.TagName}/{release.AssetName}";

    public static string DefaultStatePath => Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Suzu", "state",
        "update_state.nv.json");

    public static string DownloadDir => Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Suzu", "staging", "updates");

    // ---------------------------------------------------------------- 规则

    public static bool ShouldAutoCheck(UpdateState state, DateTimeOffset now, TimeSpan? interval = null) =>
        state.AutoCheckEnabled && (state.LastCheckedAt is not { } last || now - last >= (interval ?? CheckInterval));

    public static bool ShouldNotify(ReleaseInfo release, SemVer current, UpdateState state, DateTimeOffset now)
    {
        if (!IsTrustedAsset(release) || ChannelVersion(release.TagName) is not { } v || !(v > current)) return false;
        if (state.SkippedVersion == release.Version) return false;
        // 同一新版本 3 天内不重复系统通知；发布更高的新版本（例如热修）时不受旧版冷却限制
        if (state.LastNotifiedVersion == release.Version && state.LastNotifiedAt is { } at)
            return now - at >= NotifyInterval;
        return true;
    }

    public static ReleaseInfo? AvailableUpdate(UpdateState state, SemVer? current)
    {
        if (current is not { } cur || state.CachedLatest is not { } latest) return null;
        if (!IsTrustedAsset(latest) || ChannelVersion(latest.TagName) is not { } v || !(v > cur)) return null;
        return state.SkippedVersion == latest.Version ? null : latest;
    }

    // Tags in the same GitHub repository belong to several channels. Only a
    // published NV-Hardened release with a complete Windows asset is eligible.
    public static ReleaseInfo? SelectLatestWindowsRelease(string json)
    {
        using JsonDocument doc = JsonDocument.Parse(json);
        if (doc.RootElement.ValueKind != JsonValueKind.Array) return null;
        ReleaseInfo? best = null;
        SemVer bestVersion = default;
        foreach (JsonElement rel in doc.RootElement.EnumerateArray())
        {
            if (rel.ValueKind != JsonValueKind.Object || !ExplicitlyFalse(rel, "draft") || !ExplicitlyFalse(rel, "prerelease") ||
                !rel.TryGetProperty("assets", out JsonElement assets) || assets.ValueKind != JsonValueKind.Array) continue;
            string tag = Str(rel, "tag_name");
            if (ChannelVersion(tag) is not { } version || (best != null && !(version > bestVersion))) continue;
            foreach (JsonElement asset in assets.EnumerateArray())
            {
                if (asset.ValueKind != JsonValueKind.Object || Str(asset, "name") != InstallerName(version) ||
                    !asset.TryGetProperty("size", out JsonElement size) || size.ValueKind != JsonValueKind.Number ||
                    !size.TryGetInt64(out long bytes)) continue;
                string digest = Str(asset, "digest");
                if (!digest.StartsWith("sha256:", StringComparison.Ordinal)) continue;
                string title = Str(rel, "name");
                var candidate = new ReleaseInfo(tag, version.ToString(), title.Length > 0 ? title : tag,
                    Str(rel, "body").Trim(), Str(rel, "html_url"), Str(asset, "name"),
                    Str(asset, "browser_download_url"), bytes, digest[7..].ToLowerInvariant());
                if (!IsTrustedAsset(candidate)) continue;
                best = candidate;
                bestVersion = version;
                break;
            }
        }
        return best;
    }

    private static string Str(JsonElement e, string name) =>
        e.TryGetProperty(name, out JsonElement v) && v.ValueKind == JsonValueKind.String ? v.GetString() ?? "" : "";

    private static bool ExplicitlyFalse(JsonElement e, string name) =>
        e.TryGetProperty(name, out JsonElement v) && v.ValueKind == JsonValueKind.False;

    // ---------------------------------------------------------------- 状态文件

    public static UpdateState LoadState(string path)
    {
        try
        {
            if (File.Exists(path))
            {
                var state = JsonSerializer.Deserialize<UpdateState>(File.ReadAllText(path), JsonOptions) ?? new UpdateState();
                return state.CachedLatest is { } cached && !IsTrustedAsset(cached)
                    ? state with { CachedLatest = null } : state;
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

    private static HttpClient CreateClient(SemVer? current)
    {
        var http = NetworkPolicy.Client(TimeSpan.FromSeconds(30), DownloadKind.Update);
        http.DefaultRequestHeaders.UserAgent.ParseAdd("Suzu-Windows/1.0");
        return http;
    }

    // GitHub's repository-wide latest release may belong to another channel
    // or contain only another platform. Fail closed if the release list is unavailable.
    public static async Task<ReleaseInfo?> FetchLatestAsync(SemVer? current, CancellationToken ct)
    {
        using HttpClient http = CreateClient(current);
        using var req = new HttpRequestMessage(HttpMethod.Get, ReleasesApi);
        req.Headers.Accept.ParseAdd("application/vnd.github+json");
        using HttpResponseMessage resp = await http.SendAsync(req, ct);
        if (!resp.IsSuccessStatusCode)
            throw new HttpRequestException($"GitHub 返回 HTTP {(int)resp.StatusCode}，请稍后重试。");
        return SelectLatestWindowsRelease(await resp.Content.ReadAsStringAsync(ct));
    }

    public static Task<string> DownloadAsync(
        ReleaseInfo release, SemVer? current, IProgress<double>? progress, CancellationToken ct)
    {
        if (!IsTrustedAsset(release))
            throw new InvalidDataException("只允许从 atYuguo/suzu-ime 下载具有有效 SHA-256 的安装包");
        return DownloadFromAsync(release, release.AssetUrl, release.AssetSha256!, current, progress, ct);
    }

    private static async Task<string> DownloadFromAsync(
        ReleaseInfo release, string url, string expectedSha256, SemVer? current, IProgress<double>? progress, CancellationToken ct)
    {
        using var transfer = new NetworkPolicy.Transfer(ct, DownloadKind.Update);
        ct = transfer.Token;
        Directory.CreateDirectory(DownloadDir);
        string dest = Path.Combine(DownloadDir, Path.GetFileName(release.AssetName));
        string part = dest + ".part";
        using HttpClient http = CreateClient(current);
        http.Timeout = Timeout.InfiniteTimeSpan;
        using HttpResponseMessage resp = await http.GetAsync(url, HttpCompletionOption.ResponseHeadersRead, ct);
        if (!resp.IsSuccessStatusCode)
        {
            throw new HttpRequestException($"GitHub 返回 HTTP {(int)resp.StatusCode}，请稍后重试。");
        }
        long total = release.AssetSize > 0 ? release.AssetSize : resp.Content.Headers.ContentLength ?? 0;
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
                    if (!NetworkPolicy.Internet) throw new HttpRequestException("联网权限已关闭");
                    await dst.WriteAsync(buf.AsMemory(0, n), ct);
                    sha.AppendData(buf, 0, n);
                    received += n;
                    if (total > 0) progress?.Report((double)received / total);
                }
            }
            if (received != release.AssetSize) throw new InvalidDataException("下载的安装包不完整，请重试。");
            if (!string.Equals(Convert.ToHexString(sha.GetHashAndReset()), expectedSha256, StringComparison.OrdinalIgnoreCase))
            {
                throw new InvalidDataException("安装包校验失败，请重新下载。");
            }
            File.Move(part, dest, overwrite: true);
            return dest;
        }
        catch
        {
            try { File.Delete(part); } catch (IOException) { }
            throw;
        }
    }

    // Recheck the bytes at launch, including retry after the UAC dialog.
    internal static void LaunchInstaller(string installerPath, ReleaseInfo release)
    {
        if (!IsTrustedAsset(release) || installerPath != Path.Combine(DownloadDir, release.AssetName))
            throw new InvalidDataException("安装程序来源无效。");
        using var input = new FileStream(installerPath, FileMode.Open, FileAccess.Read, FileShare.Read);
        string actual = Convert.ToHexString(SHA256.HashData(input));
        if (!string.Equals(actual, release.AssetSha256, StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("安装包校验失败，请重新下载。");
        Process.Start(new ProcessStartInfo { FileName = installerPath, UseShellExecute = true });
    }

    // ---------------------------------------------------------------- 本机版本

    /// <summary>
    /// 已安装的 Suzu 版本：先看安装程序写的“应用和功能”注册项，再按 MSI 版的 UpgradeCode 查。
    /// 没装（例如开发时直接运行）返回 null。
    /// </summary>
    public static SemVer? InstalledVersion()
    {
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
        if (!ShouldAutoCheck(state, now)) return 0;
        ReleaseInfo? latest;
        try
        {
            using var cts = new CancellationTokenSource(TimeSpan.FromSeconds(90));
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

/// <summary>状态页用到的更新操作。默认实现见 <see cref="GitHubUpdater"/>，单测用假实现。</summary>
public interface IUpdater
{
    SemVer? InstalledVersion { get; }
    UpdateState LoadState();
    void SaveState(UpdateState state);
    Task<ReleaseInfo?> FetchLatestAsync(CancellationToken ct);
    Task<string> DownloadAsync(ReleaseInfo release, IProgress<double>? progress, CancellationToken ct);
    void LaunchInstaller(string installerPath);
    void OpenUrl(string url);
}

public sealed class GitHubUpdater : IUpdater
{
    private readonly Lazy<SemVer?> _installed = new(UpdateService.InstalledVersion);

    public SemVer? InstalledVersion => _installed.Value;
    public UpdateState LoadState() => UpdateService.LoadState(UpdateService.DefaultStatePath);
    public void SaveState(UpdateState state) => UpdateService.SaveState(UpdateService.DefaultStatePath, state);
    public Task<ReleaseInfo?> FetchLatestAsync(CancellationToken ct) => UpdateService.FetchLatestAsync(InstalledVersion, ct);
    private (string Path, ReleaseInfo Release)? _download;
    public async Task<string> DownloadAsync(ReleaseInfo release, IProgress<double>? progress, CancellationToken ct)
    {
        string path = await UpdateService.DownloadAsync(release, InstalledVersion, progress, ct);
        _download = (path, release);
        return path;
    }
    public void LaunchInstaller(string installerPath)
    {
        if (_download is not { } package || installerPath != package.Path)
            throw new InvalidDataException("请先下载并校验此版本。");
        UpdateService.LaunchInstaller(installerPath, package.Release);
    }
    public void OpenUrl(string url)
    {
        if (Uri.TryCreate(url, UriKind.Absolute, out Uri? uri) && NetworkPolicy.MayOpen(uri))
            Process.Start(new ProcessStartInfo { FileName = url, UseShellExecute = true });
    }
}
