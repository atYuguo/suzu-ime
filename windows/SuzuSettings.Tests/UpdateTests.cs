using System.Text.Json;
using SuzuSettings.Models;
using SuzuSettings.Services;
using SuzuSettings.ViewModels;
using Xunit;

namespace SuzuSettings.Tests;

public class UpdateServiceTests
{
    internal static ReleaseInfo Rel(string version)
    {
        string tag = "NV-Hardened-v" + version;
        string name = "suzu-windows-v" + version + "-x64.exe";
        return new ReleaseInfo(tag, version, tag, "说明", UpdateService.ReleasesPage + "/tag/" + tag, name,
            UpdateService.ReleasesPage + "/download/" + tag + "/" + name, 123, new string('a', 64));
    }

    private static object Entry(ReleaseInfo r, bool draft = false, bool prerelease = false, bool macOnly = false) => new
    {
        tag_name = r.TagName, draft, prerelease, html_url = r.HtmlUrl, name = r.Title, body = " 说明 ",
        assets = new[]
        {
            new { name = macOnly ? "suzu-macos-v" + r.Version + ".pkg" : r.AssetName, size = r.AssetSize,
                digest = r.AssetSha256 == null ? null : "sha256:" + r.AssetSha256, browser_download_url = r.AssetUrl }
        }
    };

    [Fact]
    public void IgnoresOtherChannelsAndDoesNotRequireAMacPackage()
    {
        ReleaseInfo first = Rel("4.2.0.2"), next = Rel("4.2.0.10"), other = Rel("9.1.0.8");
        string json = JsonSerializer.Serialize(new[]
        {
            Entry(other with { TagName = "Hardened-v9.1.0.8" }),
            Entry(other with { TagName = "Suzu-ime-v9.1.0" }),
            Entry(other, draft: true), Entry(other, prerelease: true), Entry(other, macOnly: true),
            Entry(other with { AssetSha256 = null }), Entry(other with { AssetUrl = ReleaseMirror.Base + other.AssetName }),
            Entry(next), Entry(first)
        });
        Assert.Equal(next, UpdateService.SelectLatestWindowsRelease(json));
        Assert.True(SemVer.Parse(next.Version)!.Value > SemVer.Parse(first.Version)!.Value);
        Assert.True(SemVer.Parse("4.2.0.1")!.Value > SemVer.Parse("4.2.0")!.Value);
        Assert.Equal("4.2.0.0", SemVer.Parse("4.2.0.0")?.ToString());
    }

    [Theory]
    [InlineData("Hardened-v4.2.0.1")]
    [InlineData("Suzu-ime-v4.2.0")]
    [InlineData("NV-Hardened-v4.2.0")]
    [InlineData("NV-Hardened-v4.2.0.1-rc1")]
    [InlineData("NV-Hardened-v4.2.0.1.0")]
    [InlineData("NV-Hardened-v4.2.0.01")]
    [InlineData("NV-Hardened-v4.2.0.65536")]
    [InlineData("NV-Hardened-v4.2.0.999999999999999999999")]
    public void RejectsForeignOrMalformedTags(string tag)
    {
        string url = UpdateService.ReleasesPage + "/tag/" + tag;
        Assert.Null(UpdateService.TagOfReleaseUrl(url));
        Assert.Null(UpdateService.SelectLatestWindowsRelease(JsonSerializer.Serialize(new[]
        {
            Entry(Rel("4.2.0.1") with { TagName = tag, HtmlUrl = url })
        })));
    }

    [Fact]
    public void IgnoresMalformedAssetsAndCachedEntries()
    {
        ReleaseInfo valid = Rel("4.2.0.1");
        Assert.Equal(valid.TagName, UpdateService.TagOfReleaseUrl(valid.HtmlUrl));
        foreach (ReleaseInfo invalid in new[]
        {
            valid with { AssetName = "suzu-windows-v4.2.0.2-x64.exe" },
            valid with { HtmlUrl = valid.HtmlUrl + "?tag=1" },
            valid with { AssetUrl = valid.AssetUrl.Replace("atYuguo", "1zumiii") },
            valid with { AssetUrl = valid.AssetUrl.Replace("NV-Hardened", "Hardened") },
            valid with { AssetUrl = valid.AssetUrl.Replace("https:", "http:") },
            valid with { AssetSha256 = null }, valid with { AssetSha256 = new string('x', 64) },
            valid with { AssetSha256 = "123" }, valid with { AssetSize = 0 }
        })
        {
            Assert.Null(UpdateService.SelectLatestWindowsRelease(JsonSerializer.Serialize(new[] { Entry(invalid) })));
            Assert.Null(UpdateService.AvailableUpdate(new UpdateState { CachedLatest = invalid }, new SemVer(4, 2, 0)));
        }
    }

    [Fact]
    public void Throttling_rules()
    {
        var now = new DateTimeOffset(2026, 12, 7, 12, 0, 0, TimeSpan.Zero);
        var cur = new SemVer(4, 2, 0, 1);
        Assert.True(UpdateService.ShouldAutoCheck(new UpdateState(), now));
        Assert.False(UpdateService.ShouldAutoCheck(new UpdateState { LastCheckedAt = now.AddHours(-5) }, now));
        Assert.True(UpdateService.ShouldAutoCheck(new UpdateState { LastCheckedAt = now.AddHours(-6) }, now));
        Assert.False(UpdateService.ShouldAutoCheck(new UpdateState { LastCheckedAt = now.AddMinutes(-30) }, now, UpdateService.SettingsLaunchCheckInterval));
        Assert.True(UpdateService.ShouldAutoCheck(new UpdateState { LastCheckedAt = now.AddHours(-1) }, now, UpdateService.SettingsLaunchCheckInterval));
        Assert.False(UpdateService.ShouldAutoCheck(new UpdateState { AutoCheckEnabled = false }, now));

        Assert.False(UpdateService.ShouldNotify(Rel("4.2.0.1"), cur, new UpdateState(), now));
        Assert.True(UpdateService.ShouldNotify(Rel("4.2.0.2"), cur, new UpdateState(), now));
        Assert.False(UpdateService.ShouldNotify(Rel("4.2.0.2"), cur, new UpdateState { SkippedVersion = "4.2.0.2" }, now));
        var notified = new UpdateState { LastNotifiedVersion = "4.2.0.2", LastNotifiedAt = now.AddDays(-2) };
        Assert.False(UpdateService.ShouldNotify(Rel("4.2.0.2"), cur, notified, now));
        Assert.True(UpdateService.ShouldNotify(Rel("4.2.0.3"), cur, notified, now));   // 新版本号不受旧版冷却限制
        Assert.True(UpdateService.ShouldNotify(Rel("4.2.0.2"), cur, notified with { LastNotifiedAt = now.AddDays(-3) }, now));
    }

    [Fact]
    public async Task Background_check_writes_state_and_notifies_once()
    {
        string dir = Path.Combine(Path.GetTempPath(), "suzu-update-test-" + Guid.NewGuid().ToString("N"));
        string path = Path.Combine(dir, "update_state.json");
        try
        {
            var now = new DateTimeOffset(2026, 12, 7, 12, 0, 0, TimeSpan.Zero);
            var cur = new SemVer(4, 2, 0, 1);
            int fetches = 0;
            Func<SemVer?, CancellationToken, Task<ReleaseInfo?>> fetch = (_, _) =>
            {
                fetches++;
                return Task.FromResult<ReleaseInfo?>(Rel("4.2.0.2"));
            };

            Assert.Equal(0, await UpdateService.RunBackgroundCheckAsync(path, null, fetch, now));   // 没安装：不查
            Assert.Equal(0, fetches);
            Assert.Equal(UpdateService.ExitNotify, await UpdateService.RunBackgroundCheckAsync(path, cur, fetch, now));
            UpdateState s = UpdateService.LoadState(path);
            Assert.Equal("4.2.0.2", s.LastNotifiedVersion);
            Assert.Equal("4.2.0.2", s.CachedLatest?.Version);
            // 服务进程按这个字段名读版本号（update_check.cpp）
            Assert.Contains("\"lastNotifiedVersion\": \"4.2.0.2\"", File.ReadAllText(path));

            Assert.Equal(0, await UpdateService.RunBackgroundCheckAsync(path, cur, fetch, now.AddHours(4)));   // 未到 6 小时，不联网
            Assert.Equal(1, fetches);
            Assert.Equal(0, await UpdateService.RunBackgroundCheckAsync(path, cur, fetch, now.AddHours(6)));   // 查了，但 3 天内不再通知
            Assert.Equal(2, fetches);
            Assert.Equal(now.AddHours(6), UpdateService.LoadState(path).LastCheckedAt);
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
    public SemVer? InstalledVersion { get; set; } = new SemVer(4, 2, 0, 1);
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

    public void LaunchInstaller(string msiPath) => Launched = msiPath;
    public void OpenUrl(string url) => Opened = url;
}

internal sealed class NullLauncher : IFolderLauncher
{
    public bool TryOpenFolder(string? path) => true;
}

public class StatusUpdateViewModelTests
{
    private readonly RecordingFeedback _feedback = new();
    private readonly FakeUpdater _updater = new();

    private AboutViewModel Create() =>
        new(_feedback, new CountingBusy(), _updater);

    private static ReleaseInfo Rel(string v) => UpdateServiceTests.Rel(v);

    [Fact]
    public async Task Check_then_install_downloads_and_launches_the_installer()
    {
        AboutViewModel vm = Create();
        await vm.ActivateAsync(CancellationToken.None);
        Assert.Equal("4.2.0.1", vm.VersionText);
        Assert.False(vm.HasUpdate);

        _updater.Latest = Rel("4.2.0.2");
        await vm.CheckUpdateCommand.ExecuteAsync(null);
        Assert.True(vm.HasUpdate);
        Assert.True(vm.CanInstall);
        Assert.NotNull(_updater.State.LastCheckedAt);

        await vm.InstallUpdateCommand.ExecuteAsync(null);
        Assert.Equal(@"C:\dl\suzu-windows-v4.2.0.2-x64.exe", _updater.Launched);
        Assert.False(vm.IsDownloading);

        vm.OpenReleaseNotesCommand.Execute(null);
        Assert.Null(_updater.Opened);  // URL navigation needs the independent network grant.
    }

    [Fact]
    public async Task Skip_hides_update_and_manual_check_clears_skip()
    {
        _updater.State = new UpdateState { CachedLatest = Rel("4.2.0.2") };
        AboutViewModel vm = Create();
        await vm.ActivateAsync(CancellationToken.None);
        Assert.True(vm.HasUpdate);

        vm.SkipUpdateCommand.Execute(null);
        Assert.False(vm.HasUpdate);
        Assert.Equal("4.2.0.2", _updater.State.SkippedVersion);

        _updater.Latest = Rel("4.2.0.2");
        await vm.CheckUpdateCommand.ExecuteAsync(null);
        Assert.True(vm.HasUpdate);
        Assert.Null(_updater.State.SkippedVersion);
    }

    [Fact]
    public async Task Up_to_date_and_auto_check_toggle_saved()
    {
        AboutViewModel vm = Create();
        await vm.ActivateAsync(CancellationToken.None);
        _updater.Latest = Rel("4.2.0.1");
        await vm.CheckUpdateCommand.ExecuteAsync(null);
        Assert.False(vm.HasUpdate);
        Assert.StartsWith("已是最新版本", _feedback.Last.Title);

        vm.AutoCheck = false;
        Assert.False(_updater.State.AutoCheckEnabled);
    }

    [Fact]
    public async Task Not_installed_disables_updates()
    {
        _updater.InstalledVersion = null;
        _updater.State = new UpdateState { CachedLatest = Rel("4.2.0.2") };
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
                new("输入工具", "suzu_tools/date", "bool", 0, 1, 1, "日期与时间", "", true, Default: 1, Keys: new[] { "rq", "sj" }),
                new("AI", "c", "int", 0, 5, 1, "C", "", false),
            }, new Dictionary<string, JsonElement>()),
        };
        var feedback = new RecordingFeedback();
        var busy = new CountingBusy();
        var status = new FakeStatusSource();

        var features = new DynamicSettingsViewModel(service, feedback, busy, status, safeOnly: true, excludeGroups: new[] { "快捷键", "输入工具" });
        await features.ActivateAsync(CancellationToken.None);
        Assert.Equal(new[] { "a" }, features.Fields.Select(f => f.Path));
        Assert.False(features.HasReference);

        var shortcuts = new DynamicSettingsViewModel(service, feedback, busy, status, safeOnly: true, onlyGroups: new[] { "快捷键", "输入工具" })
        {
            ReferenceGroups = ShortcutReference.Groups,
        };
        await shortcuts.ActivateAsync(CancellationToken.None);
        Assert.Equal(2, shortcuts.Fields.Count);
        Assert.IsType<KeyFieldViewModel>(shortcuts.Fields[0]);
        Assert.Equal("rq  sj", Assert.IsType<BoolFieldViewModel>(shortcuts.Fields[1]).Keys);
        Assert.False(shortcuts.Fields[0].HasKeys);
        Assert.True(shortcuts.HasReference);
        Assert.Equal(2, shortcuts.ReferenceGroups.Count);
    }
}

public class ShellUpdateBadgeTests
{
    [Fact]
    public async Task Badge_follows_state_and_open_check_runs_when_due()
    {
        var updater = new FakeUpdater
        {
            Latest = UpdateServiceTests.Rel("4.2.0.2"),
        };
        var shell = new ShellViewModel(new FakeSettingsService()) { Updater = updater };
        shell.RefreshUpdateBadge();
        Assert.False(shell.HasUpdateBadge);

        await shell.CheckUpdateIfDueAsync();
        Assert.True(shell.HasUpdateBadge);
        Assert.Equal("4.2.0.2", shell.UpdateBadgeVersion);
        Assert.NotNull(updater.State.LastCheckedAt);

        // 一天内再打开不联网
        updater.Latest = null;
        await shell.CheckUpdateIfDueAsync();
        Assert.Equal("4.2.0.2", updater.State.CachedLatest?.Version);

        updater.State = updater.State with { SkippedVersion = "4.2.0.2" };
        shell.RefreshUpdateBadge();
        Assert.False(shell.HasUpdateBadge);
    }
}
