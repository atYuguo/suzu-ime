using System.Text.Json;
using SuzuSettings.Models;
using SuzuSettings.Services;
using SuzuSettings.ViewModels;
using Xunit;

namespace SuzuSettings.Tests;

public class UpdateServiceTests
{
    // 与 GitHub Releases 接口返回的结构一致（字段删减）：多平台共用一个 Release，安装包名里带各端版本号
    private const string ReleasesJson = """
    [
      {"tag_name":"Suzu-ime-v1.3.0-rc1","name":"rc","draft":false,"prerelease":true,"html_url":"https://x/rc",
       "assets":[{"name":"suzu-windows-v0.1.30-preview-x64.msi","size":1,"digest":null,"browser_download_url":"https://x/rc.msi"}]},
      {"tag_name":"Suzu-ime-v1.2.2","name":"","draft":true,"prerelease":false,"html_url":"https://x/draft",
       "assets":[{"name":"suzu-windows-v0.1.29-preview-x64.msi","size":1,"browser_download_url":"https://x/d.msi"}]},
      {"tag_name":"Hardened-v1.2.1","name":"Suzu IME v1.2.1","draft":false,"prerelease":false,
       "html_url":"https://github.com/atYuguo/suzu-ime/releases/tag/Hardened-v1.2.1","body":" 说明 ",
       "assets":[
         {"name":"suzu-android-v1.2.1-arm64.apk","size":5,"browser_download_url":"https://x/a.apk"},
         {"name":"suzu-macos-v0.2.1-preview.pkg","size":5,"browser_download_url":"https://x/m.pkg"},
         {"name":"suzu-windows-v1.2.1-x64.exe","size":77247428,
          "digest":"sha256:3a4aaa0b4a12cf73d0dfda07aeb1c739fc1a4f254b9802d8fd2aced2a470f2a1",
          "browser_download_url":"https://github.com/atYuguo/suzu-ime/releases/download/Hardened-v1.2.1/suzu-windows-v1.2.1-x64.exe"},
         {"name":"suzu-windows-v1.2.1-x64.exe.sha256","size":90,"browser_download_url":"https://x/w121.sha"}
       ]},
      {"tag_name":"Suzu-ime-v1.2.0","name":"Suzu IME v1.2.0","draft":false,"prerelease":false,"html_url":"https://x/120",
       "assets":[{"name":"suzu-windows-v0.1.20-preview-x64.msi","size":1,"browser_download_url":"https://x/w120.msi"}]}
    ]
    """;

    [Theory]
    [InlineData("suzu-windows-v0.1.22-preview-x64.msi", "0.1.22")]
    [InlineData("0.1.22.0", "0.1.22")]
    [InlineData("suzu-windows-v2.1.0.1-x64.exe", "2.1.0.1")]
    [InlineData("Suzu-ime-v1.2", "1.2.0")]
    public void SemVer_parses_first_version(string raw, string expected)
    {
        Assert.Equal(expected, SemVer.Parse(raw)?.ToString());
    }

    [Fact]
    public void Compares_hardened_revisions_and_matches_the_full_asset_version()
    {
        Assert.True(new SemVer(2, 1, 0) < new SemVer(2, 1, 0, 1));
        Assert.True(new SemVer(2, 1, 0, 10) < new SemVer(2, 1, 1));
        string r2 = ReleasesJson.Replace("1.2.1", "2.1.0.2");
        string r10 = ReleasesJson.Replace("1.2.1", "2.1.0.10");
        var latest = UpdateService.SelectLatestWindowsRelease(r2[..^1] + "," + r10[1..]);
        Assert.Equal("2.1.0.10", latest?.Version);
        Assert.Equal("suzu-windows-v2.1.0.10-x64.exe", latest?.AssetName);
        Assert.Null(UpdateService.SelectLatestWindowsRelease(r10.Replace("2.1.0.10-x64", "2.1.0.2-x64")));
    }

    [Fact]
    public void Selects_hardened_windows_installer()
    {
        ReleaseInfo? r = UpdateService.SelectLatestWindowsRelease(ReleasesJson);
        Assert.NotNull(r);
        Assert.Equal("1.2.1", r!.Version);
        Assert.Equal("suzu-windows-v1.2.1-x64.exe", r.AssetName);
        Assert.Equal("https://github.com/atYuguo/suzu-ime/releases/download/Hardened-v1.2.1/suzu-windows-v1.2.1-x64.exe", r.AssetUrl);
        Assert.Equal(77247428, r.AssetSize);
        Assert.Equal("3a4aaa0b4a12cf73d0dfda07aeb1c739fc1a4f254b9802d8fd2aced2a470f2a1", r.AssetSha256);
        Assert.Equal("Suzu IME v1.2.1", r.Title);
        Assert.Equal("说明", r.Notes);
    }

    [Theory]
    [InlineData("https://github.com/atYuguo/suzu-ime/releases/tag/Hardened-v1.9.0", "Hardened-v1.9.0")]
    [InlineData("https://github.com/atYuguo/suzu-ime/releases/tag/Hardened-v2.1.0.1", "Hardened-v2.1.0.1")]
    [InlineData("https://github.com/atYuguo/suzu-ime/releases/tag/Hardened-v2.1.0.01", null)]
    [InlineData("https://github.com/atYuguo/suzu-ime/releases/tag/Hardened-v2.1.0.1.2", null)]
    [InlineData("https://github.com/atYuguo/suzu-ime/releases/tag/Suzu-ime-v1.9.0", null)]
    [InlineData("https://github.com/1zumiii/suzu-ime/releases/tag/Hardened-v1.9.0", null)]
    [InlineData("https://github.com/atYuguo/suzu-ime/releases/tag/Hardened-v1.9.0-beta", null)]
    [InlineData("https://github.com/atYuguo/suzu-ime/releases/tag/Hardened-v1.9", null)]
    [InlineData("https://github.com/other/repo/releases/tag/v9.0.0", null)]
    [InlineData("https://github.com/atYuguo/suzu-ime/releases", null)]
    [InlineData("http://github.com/atYuguo/suzu-ime/releases/tag/Hardened-v1.9.0", null)]
    [InlineData(null, null)]
    public void Reads_tag_from_latest_release_redirect(string? url, string? tag)
    {
        Assert.Equal(tag, UpdateService.TagOfReleaseUrl(url));
    }

    [Fact]
    public void Builds_fallback_release_from_tag_and_checksum_file()
    {
        string hex = string.Concat(Enumerable.Repeat("ab", 32));
        const string file = "suzu-windows-v1.9.0-x64.exe";
        Assert.Equal(hex, UpdateService.Sha256FromChecksumFile(hex.ToUpperInvariant() + "  " + file + "\n", file));
        Assert.Null(UpdateService.Sha256FromChecksumFile("not-a-hash  x.exe", file));
        Assert.Null(UpdateService.Sha256FromChecksumFile(hex + "  other.exe", file));
        Assert.Null(UpdateService.Sha256FromChecksumFile("", file));

        ReleaseInfo? r = UpdateService.FallbackRelease(
            "Hardened-v1.9.0", "https://github.com/atYuguo/suzu-ime/releases/tag/Hardened-v1.9.0", hex, 42);
        Assert.NotNull(r);
        Assert.Equal("1.9.0", r!.Version);
        Assert.Equal("suzu-windows-v1.9.0-x64.exe", r.AssetName);
        Assert.Equal("https://github.com/atYuguo/suzu-ime/releases/download/Hardened-v1.9.0/suzu-windows-v1.9.0-x64.exe", r.AssetUrl);
        Assert.Equal(hex, r.AssetSha256);
        Assert.Equal(42, r.AssetSize);
        Assert.Equal("", r.Notes);
    }

    private static ReleaseInfo Rel(string v) =>
        UpdateService.FallbackRelease($"Hardened-v{v}", $"{UpdateService.ReleasesPage}/tag/Hardened-v{v}", new string('a', 64), 42)!;

    [Fact]
    public async Task Installer_is_verified_again_when_reopened()
    {
        var tmp = Directory.CreateTempSubdirectory("suzu-update-check-");
        try
        {
            byte[] bytes = "verified package"u8.ToArray();
            var release = Rel("3.3.0.1") with
            {
                AssetSize = bytes.Length,
                AssetSha256 = Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(bytes)),
            };
            string path = Path.Combine(tmp.FullName, release.AssetName);
            File.WriteAllBytes(path, bytes);
            using (var file = File.OpenRead(path))
            {
                await UpdateService.VerifyInstallerAsync(file, release);
                await Assert.ThrowsAsync<InvalidDataException>(() =>
                    UpdateService.VerifyInstallerAsync(file, release with { AssetSize = bytes.Length + 1 }));
            }
            bytes[0] ^= 1;
            File.WriteAllBytes(path, bytes);
            using var changed = File.OpenRead(path);
            await Assert.ThrowsAsync<InvalidDataException>(() => UpdateService.VerifyInstallerAsync(changed, release));
        }
        finally { tmp.Delete(recursive: true); }
    }

    [Fact]
    public void Only_accepts_matching_hardened_assets()
    {
        Assert.Equal("https://api.github.com/repos/atYuguo/suzu-ime/releases?per_page=20", UpdateService.ReleasesApi);
        foreach (string invalid in new[]
        {
            ReleasesJson.Replace("Hardened-v", "Audited-v"),
            ReleasesJson.Replace("Hardened-v", "Suzu-ime-v"),
            ReleasesJson.Replace("atYuguo", "1zumiii"),
            ReleasesJson.Replace("atYuguo/suzu-ime/releases/download", "1zumiii/suzu-ime/releases/download"),
            ReleasesJson.Replace("suzu-windows-v1.2.1", "suzu-windows-v9.2.1"),
            ReleasesJson.Replace("-x64.exe", "-x64.msi"),
            ReleasesJson.Replace("sha256:", "invalid:"),
            ReleasesJson.Replace("sha256:3", "sha256:g"),
            ReleasesJson.Replace("\"prerelease\":false", "\"prerelease\":true"),
            ReleasesJson.Replace("\"draft\":false", "\"draft\":true"),
        })
            Assert.Null(UpdateService.SelectLatestWindowsRelease(invalid));
        string newer = ReleasesJson.Replace("1.2.1", "9.0.0");
        string mixed = ReleasesJson[..^1] + "," + newer[1..];
        Assert.Equal("9.0.0", UpdateService.SelectLatestWindowsRelease(mixed)?.Version);
        Assert.Equal("1.2.1", UpdateService.SelectLatestWindowsRelease(
            ReleasesJson[..^1] + "," + newer[1..].Replace("Hardened-v", "Suzu-ime-v"))?.Version);
    }

    [Fact]
    public async Task Isolates_cached_installer_and_preserves_opt_out()
    {
        string dir = Directory.CreateTempSubdirectory().FullName;
        try
        {
            Assert.Equal("update_state.hardened.json", Path.GetFileName(UpdateService.DefaultStatePath));
            string path = Path.Combine(dir, "update_state.hardened.json");
            var old = Rel("9.0.0") with { AssetUrl = "https://example.com/other.exe" };
            var state = new UpdateState { AutoCheckEnabled = false, CachedLatest = old, SkippedVersion = "9.0.0" };
            UpdateService.SaveState(Path.Combine(dir, "update_state.json"), state);
            Assert.Equal(new UpdateState { AutoCheckEnabled = false }, UpdateService.LoadState(path));
            UpdateService.SaveState(path, state);
            Assert.Null(UpdateService.LoadState(path).CachedLatest);
            await Assert.ThrowsAsync<InvalidDataException>(() =>
                UpdateService.DownloadAsync(old, null, null, CancellationToken.None));
        }
        finally { Directory.Delete(dir, true); }
    }

    [Fact]
    public void Throttling_rules()
    {
        var now = new DateTimeOffset(2026, 12, 7, 12, 0, 0, TimeSpan.Zero);
        var cur = new SemVer(0, 1, 22);
        Assert.True(UpdateService.ShouldAutoCheck(new UpdateState(), now));
        Assert.False(UpdateService.ShouldAutoCheck(new UpdateState { LastCheckedAt = now.AddHours(-20) }, now));
        Assert.True(UpdateService.ShouldAutoCheck(new UpdateState { LastCheckedAt = now.AddDays(-1) }, now));
        Assert.False(UpdateService.ShouldAutoCheck(new UpdateState { AutoCheckEnabled = false }, now));

        Assert.False(UpdateService.ShouldNotify(Rel("0.1.22"), cur, new UpdateState(), now));
        Assert.True(UpdateService.ShouldNotify(Rel("0.1.23"), cur, new UpdateState(), now));
        Assert.False(UpdateService.ShouldNotify(Rel("0.1.23"), cur, new UpdateState { SkippedVersion = "0.1.23" }, now));
        var notified = new UpdateState { LastNotifiedVersion = "0.1.23", LastNotifiedAt = now.AddDays(-2) };
        Assert.False(UpdateService.ShouldNotify(Rel("0.1.23"), cur, notified, now));
        Assert.True(UpdateService.ShouldNotify(Rel("0.1.24"), cur, notified, now));   // 新版本不受旧版冷却限制
        Assert.True(UpdateService.ShouldNotify(Rel("0.1.23"), cur, notified with { LastNotifiedAt = now.AddDays(-3) }, now));
    }

    [Fact]
    public async Task Background_check_writes_state_and_notifies_once()
    {
        string dir = Path.Combine(Path.GetTempPath(), "suzu-update-test-" + Guid.NewGuid().ToString("N"));
        string path = Path.Combine(dir, "update_state.json");
        try
        {
            var now = new DateTimeOffset(2026, 12, 7, 12, 0, 0, TimeSpan.Zero);
            var cur = new SemVer(0, 1, 22);
            int fetches = 0;
            Func<SemVer?, CancellationToken, Task<ReleaseInfo?>> fetch = (_, _) =>
            {
                fetches++;
                return Task.FromResult<ReleaseInfo?>(Rel("0.1.23"));
            };

            HardenedAccess.TestRoot.Value = dir;
            Assert.Equal(0, await UpdateService.RunBackgroundCheckAsync(path, cur, fetch, now));
            Assert.Equal(0, fetches);
            HardenedAccess.Set(HardenedAccess.Feature.Internet, true);
            Assert.Equal(0, await UpdateService.RunBackgroundCheckAsync(path, null, fetch, now));   // 没安装：不查
            Assert.Equal(0, fetches);
            Assert.Equal(UpdateService.ExitNotify, await UpdateService.RunBackgroundCheckAsync(path, cur, fetch, now));
            UpdateState s = UpdateService.LoadState(path);
            Assert.Equal("0.1.23", s.LastNotifiedVersion);
            Assert.Equal("0.1.23", s.CachedLatest?.Version);
            // 服务进程按这个字段名读版本号（update_check.cpp）
            Assert.Contains("\"lastNotifiedVersion\": \"0.1.23\"", File.ReadAllText(path));

            Assert.Equal(0, await UpdateService.RunBackgroundCheckAsync(path, cur, fetch, now.AddHours(12)));  // 未到 1 天，不联网
            Assert.Equal(1, fetches);
            Assert.Equal(0, await UpdateService.RunBackgroundCheckAsync(path, cur, fetch, now.AddDays(1)));   // 查了，但 3 天内不再通知
            Assert.Equal(2, fetches);
            Assert.Equal(now.AddDays(1), UpdateService.LoadState(path).LastCheckedAt);
            Assert.Equal(UpdateService.ExitNotify, await UpdateService.RunBackgroundCheckAsync(path, cur, fetch, now.AddDays(3)));

            Func<SemVer?, CancellationToken, Task<ReleaseInfo?>> failing = (_, _) => throw new HttpRequestException("offline");
            Assert.Equal(1, await UpdateService.RunBackgroundCheckAsync(path, cur, failing, now.AddDays(30)));
        }
        finally
        {
            try { Directory.Delete(dir, true); } catch (IOException) { }
        }
    }
}

internal sealed class FakeUpdater : IUpdater
{
    public SemVer? InstalledVersion { get; set; } = new SemVer(0, 1, 22);
    public UpdateState State { get; set; } = new();
    public ReleaseInfo? Latest { get; set; }
    public string? Launched { get; private set; }
    public string? Opened { get; private set; }

    public UpdateState LoadState() => State;
    public void SaveState(UpdateState state) => State = state;
    public Task<ReleaseInfo?> FetchLatestAsync(CancellationToken ct) => Task.FromResult(Latest);

    public Task<string> DownloadAsync(ReleaseInfo release, IProgress<double>? progress, CancellationToken ct)
    {
        progress?.Report(1.0);
        return Task.FromResult(@"C:\dl\" + release.AssetName);
    }

    public Task LaunchInstallerAsync(string path, ReleaseInfo release)
    {
        Launched = path;
        return Task.CompletedTask;
    }
    public void OpenUrl(string url) => Opened = url;
}

internal sealed class NullLauncher : IFolderLauncher
{
    public bool TryOpenFolder(string? path) => true;
}

public class AboutUpdateViewModelTests : IDisposable
{
    private readonly string _root = Directory.CreateTempSubdirectory().FullName;

    public AboutUpdateViewModelTests()
    {
        HardenedAccess.TestRoot.Value = _root;
        HardenedAccess.Set(HardenedAccess.Feature.Internet, true);
    }

    public void Dispose() => Directory.Delete(_root, true);

    private readonly RecordingFeedback _feedback = new();
    private readonly FakeUpdater _updater = new();

    private AboutViewModel Create() =>
        new(_feedback, new CountingBusy(), _updater);

    private static ReleaseInfo Rel(string v) =>
        new("t", v, "t", "", "https://x/notes", $"suzu-windows-v{v}-preview-x64.msi", "https://x/a.msi", 1, null);

    [Fact]
    public async Task Check_then_install_downloads_and_launches_msiexec()
    {
        AboutViewModel vm = Create();
        await vm.ActivateAsync(CancellationToken.None);
        Assert.Equal("0.1.22", vm.VersionText);
        Assert.False(vm.HasUpdate);

        _updater.Latest = Rel("0.1.23");
        await vm.CheckUpdateCommand.ExecuteAsync(null);
        Assert.True(vm.HasUpdate);
        Assert.True(vm.CanInstall);
        Assert.NotNull(_updater.State.LastCheckedAt);

        await vm.InstallUpdateCommand.ExecuteAsync(null);
        Assert.Equal(@"C:\dl\suzu-windows-v0.1.23-preview-x64.msi", _updater.Launched);
        Assert.False(vm.IsDownloading);

        vm.OpenReleaseNotesCommand.Execute(null);
        Assert.Equal("https://x/notes", _updater.Opened);
    }

    [Fact]
    public async Task Skip_hides_update_and_manual_check_clears_skip()
    {
        _updater.State = new UpdateState { CachedLatest = Rel("0.1.23") };
        AboutViewModel vm = Create();
        await vm.ActivateAsync(CancellationToken.None);
        Assert.True(vm.HasUpdate);

        vm.SkipUpdateCommand.Execute(null);
        Assert.False(vm.HasUpdate);
        Assert.Equal("0.1.23", _updater.State.SkippedVersion);

        _updater.Latest = Rel("0.1.23");
        await vm.CheckUpdateCommand.ExecuteAsync(null);
        Assert.True(vm.HasUpdate);
        Assert.Null(_updater.State.SkippedVersion);
    }

    [Fact]
    public async Task Up_to_date_and_auto_check_toggle_saved()
    {
        AboutViewModel vm = Create();
        await vm.ActivateAsync(CancellationToken.None);
        _updater.Latest = Rel("0.1.22");
        await vm.CheckUpdateCommand.ExecuteAsync(null);
        Assert.False(vm.HasUpdate);
        Assert.StartsWith("已是最新版本", _feedback.Last.Title);

        vm.AutoCheck = false;
        Assert.False(_updater.State.AutoCheckEnabled);
    }

    [Fact]
    public async Task Cached_update_stays_readable_but_cannot_check_or_download_offline()
    {
        _updater.State = new UpdateState { CachedLatest = Rel("0.1.23") };
        var vm = Create();
        await vm.ActivateAsync(CancellationToken.None);
        Assert.True(vm.CanUpdate);
        HardenedAccess.Set(HardenedAccess.Feature.Internet, false);
        vm.RefreshAccess();
        Assert.True(vm.HasUpdate);
        Assert.False(vm.CanUpdate);
        Assert.False(vm.CanDownloadInDialog);
        await vm.InstallUpdateCommand.ExecuteAsync(null);
        await vm.CheckUpdateCommand.ExecuteAsync(null);
        Assert.Null(_updater.Launched);
        Assert.Null(_updater.State.LastCheckedAt);
    }

    [Fact]
    public async Task Not_installed_disables_updates()
    {
        _updater.InstalledVersion = null;
        _updater.State = new UpdateState { CachedLatest = Rel("0.1.23") };
        AboutViewModel vm = Create();
        await vm.ActivateAsync(CancellationToken.None);
        Assert.False(vm.CanUpdate);
        Assert.False(vm.HasUpdate);
    }
}

public class ShortcutsPageFilterTests
{
    [Fact]
    public async Task Only_and_exclude_group_split_fields_between_pages()
    {
        var service = new FakeSettingsService
        {
            Settings = (new List<SettingFieldMeta>
            {
                new("候选", "a", "bool", 0, 1, 1, "A", "", true),
                new("快捷键", "key_binder/drop_cand", "key", 0, 0, 0, "删词", "", true, DefaultText: "Control+d"),
                new("AI", "c", "int", 0, 5, 1, "C", "", false),
            }, new Dictionary<string, JsonElement>()),
        };
        var feedback = new RecordingFeedback();
        var busy = new CountingBusy();
        var status = new FakeStatusSource();

        var features = new DynamicSettingsViewModel(service, feedback, busy, status, safeOnly: true, excludeGroup: "快捷键");
        await features.ActivateAsync(CancellationToken.None);
        Assert.Equal(new[] { "a" }, features.Fields.Select(f => f.Path));
        Assert.False(features.HasReference);

        var shortcuts = new DynamicSettingsViewModel(service, feedback, busy, status, safeOnly: true, onlyGroup: "快捷键")
        {
            ReferenceGroups = ShortcutReference.Groups,
        };
        await shortcuts.ActivateAsync(CancellationToken.None);
        Assert.IsType<KeyFieldViewModel>(Assert.Single(shortcuts.Fields));
        Assert.True(shortcuts.HasReference);
        Assert.Equal(4, shortcuts.ReferenceGroups.Count);
    }
}

public class ShellUpdateBadgeTests : IDisposable
{
    private readonly string _dir = Directory.CreateTempSubdirectory().FullName;
    public ShellUpdateBadgeTests() => HardenedAccess.TestRoot.Value = _dir;
    public void Dispose() => Directory.Delete(_dir, true);

    [Fact]
    public async Task Badge_follows_state_and_open_check_runs_when_due()
    {
        var updater = new FakeUpdater
        {
            Latest = new ReleaseInfo("t", "0.1.23", "t", "", "h", "suzu-windows-v0.1.23-preview-x64.msi", "u", 1, null),
        };
        var shell = new ShellViewModel(new FakeSettingsService()) { Updater = updater };
        shell.RefreshUpdateBadge();
        Assert.False(shell.HasUpdateBadge);

        await shell.CheckUpdateIfDueAsync();
        Assert.Null(updater.State.LastCheckedAt);
        Assert.False(shell.HasUpdateBadge);
        HardenedAccess.Set(HardenedAccess.Feature.Internet, true);
        await shell.CheckUpdateIfDueAsync();
        Assert.True(shell.HasUpdateBadge);
        Assert.Equal("0.1.23", shell.UpdateBadgeVersion);
        Assert.NotNull(updater.State.LastCheckedAt);

        // 一天内再打开不联网
        updater.Latest = null;
        await shell.CheckUpdateIfDueAsync();
        Assert.Equal("0.1.23", updater.State.CachedLatest?.Version);

        updater.State = updater.State with { SkippedVersion = "0.1.23" };
        shell.RefreshUpdateBadge();
        Assert.False(shell.HasUpdateBadge);
    }
}
