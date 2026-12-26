using SuzuSettings.Models;
using SuzuSettings.Services;
using SuzuSettings.ViewModels;
using Xunit;

namespace SuzuSettings.Tests;

public sealed class HardenedAccessTests : IDisposable
{
    private readonly string _dir = Directory.CreateTempSubdirectory().FullName;
    public HardenedAccessTests() => HardenedAccess.TestRoot.Value = _dir;
    public void Dispose() => Directory.Delete(_dir, true);

    [Fact]
    public async Task Guide_and_settings_ask_before_downloading_and_keep_the_choice()
    {
        var service = new FakeSettingsService
        {
            Models = new() { new("PG200", "PG200", "pg.gguf", 42, false, false, "org/model", "rev", 2) },
        };
        var downloader = new FakeModelDownloadService();
        int prompts = 0;
        bool consent = false;
        var models = new ModelsViewModel(service, new RecordingFeedback(), new CountingBusy(), new FakePickers(),
            new FakeStatusSource { CurrentStatus = FakeSettingsService.Info("writer") }, downloader,
            confirmInternet: () => { prompts++; return consent; });
        await models.ActivateAsync(CancellationToken.None);
        var guide = new SetupGuideViewModel(models, () => true, () => true);
        try
        {
            Assert.Equal(0, prompts);
            await guide.FeaturedModel!.DownloadCommand.ExecuteAsync(null);
            Assert.Equal(1, prompts);
            Assert.False(HardenedAccess.Internet);
            Assert.False(guide.FeaturedModel.IsDownloading);
            Assert.Equal(0, downloader.DownloadModelCalls);

            consent = true;
            await guide.FeaturedModel.DownloadCommand.ExecuteAsync(null);
            Assert.True(HardenedAccess.Internet);
            Assert.False(HardenedAccess.Gallery);
            Assert.Equal(1, downloader.DownloadModelCalls);
            Assert.Equal(2, prompts);

            HardenedAccess.Set(HardenedAccess.Feature.Internet, false);
            consent = false;
            await models.Items.Single().DownloadCommand.ExecuteAsync(null);
            Assert.Equal(3, prompts);
            Assert.Equal(1, downloader.DownloadModelCalls);
            Assert.False(HardenedAccess.Internet);
        }
        finally { guide.Detach(); }
    }

    [Fact]
    public async Task Declining_a_preset_or_library_download_never_changes_selection_or_starts_a_transfer()
    {
        var library = new FakePleromaService
        {
            Library = new()
            {
                Dir = _dir,
                Models = new()
                {
                    new() { Id = "a", Title = "A", Available = true },
                    new() { Id = "b", Title = "B", Repo = "org/model", Revision = "rev", File = "b.gguf", Vocab = "v" },
                },
                Presets = new() { new() { Id = "preset", DisplayName = "组合", A = "a", B = "b", WeightA = 0.5 } },
            },
        };
        var downloader = new FakeModelDownloadService();
        int prompts = 0;
        var models = new ModelsViewModel(new FakeSettingsService(), new RecordingFeedback(), new CountingBusy(), new FakePickers(),
            new FakeStatusSource { CurrentStatus = FakeSettingsService.Info("writer") }, downloader, library,
            confirmInternet: () => { prompts++; return false; });
        await models.ActivateAsync(CancellationToken.None);
        var guide = new SetupGuideViewModel(models, () => true, () => true);
        try
        {
            Assert.True(guide.ShowPresetDownload);
            await guide.UsePresetCommand.ExecuteAsync(null);
            await models.DownloadLibraryModelAsync(library.Library.Models[1]);
            Assert.Equal(2, prompts);
            Assert.False(HardenedAccess.Internet);
            Assert.Equal(0, downloader.DownloadModelCalls);
            Assert.False(models.IsLibraryDownloading);
            Assert.Empty(library.Writes);
        }
        finally { guide.Detach(); }
    }

    private sealed class RedirectHandler(string location, Action? afterFirst) : HttpMessageHandler
    {
        internal int Requests;
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken ct)
        {
            if (++Requests > 1)
            {
                Assert.Equal("bytes=0-29", request.Headers.Range?.ToString());
                Assert.Null(request.Headers.Authorization);
                return Task.FromResult(new HttpResponseMessage(System.Net.HttpStatusCode.OK));
            }
            afterFirst?.Invoke();
            var r = new HttpResponseMessage(System.Net.HttpStatusCode.Redirect);
            r.Headers.Location = new Uri(location);
            return Task.FromResult(r);
        }
    }

    [Theory]
    [InlineData("https://download.example.test/file", false, true)]
    [InlineData("https://download.example.test/file", true, false)]
    [InlineData("http://download.example.test/file", false, false)]
    [InlineData("https://name@download.example.test/file", false, false)]
    public async Task Downloads_recheck_permissions_and_target_on_redirect(string location, bool revoke, bool allowed)
    {
        HardenedAccess.Set(HardenedAccess.Feature.Internet, true);
        var server = new RedirectHandler(location, revoke ? () => HardenedAccess.Set(HardenedAccess.Feature.Internet, false) : null);
        using var client = new HttpClient(new HardenedAccess.Gate(transport: server));
        client.DefaultRequestHeaders.Range = new(0, 29);
        client.DefaultRequestHeaders.Authorization = new("Bearer", "test");
        if (allowed) using (var response = await client.GetAsync("https://source.example.test/")) Assert.True(response.IsSuccessStatusCode);
        else await Assert.ThrowsAsync<HttpRequestException>(() => client.GetAsync("https://source.example.test/"));
        Assert.Equal(allowed ? 2 : 1, server.Requests);
    }

    [Fact]
    public async Task Offline_by_default_including_gallery_and_updates()
    {
        Assert.False(HardenedAccess.Internet);
        Assert.False(HardenedAccess.Gallery);
        Assert.False(HardenedAccess.AllowUnsigned);
        using var web = new HttpClient(new HardenedAccess.Gate());
        using var gallery = OnlineGallery.CreateClient(null);
        var offline = await Assert.ThrowsAsync<HttpRequestException>(() => web.GetAsync("https://example.invalid/"));
        Assert.Contains("互联网访问已关闭", offline.Message);
        HardenedAccess.Set(HardenedAccess.Feature.Internet, true);
        Assert.False(HardenedAccess.Gallery);
        var denied = await Assert.ThrowsAsync<HttpRequestException>(() => gallery.GetAsync("https://example.invalid/"));
        Assert.Contains("在线画廊", denied.Message);
        HardenedAccess.Set(HardenedAccess.Feature.OnlineGallery, true);
        Assert.True(HardenedAccess.Gallery);
        HardenedAccess.Set(HardenedAccess.Feature.Internet, false);
        Assert.False(HardenedAccess.Gallery);
        Assert.False(HardenedAccess.AllowUnsigned);
        await Assert.ThrowsAsync<HttpRequestException>(() => UpdateService.FetchLatestAsync(null, CancellationToken.None));
        await Assert.ThrowsAsync<HttpRequestException>(() =>
            new ModelDownloadService().DownloadAiModelAsync(
                new("demo", "Test", "demo.gguf", 3, false, false, "IzumiThe3rd/model", new string('c', 40),
                    VocabSizeBytes: 2, Sha256: new string('a', 64), VocabSha256: new string('b', 64)),
                null, CancellationToken.None));
    }

    [Fact]
    public void Only_explicit_opt_in_allows_unsigned_archives_and_never_invalid_signatures()
    {
        string resources = Path.Combine(AppContext.BaseDirectory, "Resources");
        string unsigned = Path.Combine(resources, "WinOctopet.zip");
        Assert.NotNull(AppearanceArchive.ReadForInstall(Path.Combine(resources, "SakuraNap.zip")).Signature);
        Assert.Throws<AppearanceArchive.InvalidArchiveException>(() => AppearanceArchive.ReadForInstall(unsigned));
        HardenedAccess.Set(HardenedAccess.Feature.UnsignedThemes, true);
        var package = AppearanceArchive.ReadForInstall(unsigned);
        string forged = Path.Combine(_dir, "forged.zip");
        AppearanceArchive.WriteZip(package.PackageFiles, "invalid", forged);
        Assert.Throws<AppearanceArchive.InvalidArchiveException>(() => AppearanceArchive.ReadForInstall(forged));
        HardenedAccess.Set(HardenedAccess.Feature.UnsignedThemes, false);
        Assert.Throws<AppearanceArchive.InvalidArchiveException>(() => AppearanceArchive.ReadForInstall(unsigned));
    }

    [Fact]
    public async Task Offline_probes_do_nothing_and_preferences_only_reorder_trusted_sources()
    {
        var routes = new NetworkRoutes();
        string path = Path.Combine(_dir, "routes.json");
        routes.Bind(path);
        routes.SetResourceRoute(ResourceRoutePreference.EdgeOne);
        routes.SetModelRoute(ModelRoutePreference.HfMirror);
        var saved = new NetworkRoutes();
        saved.Bind(path);
        Assert.Equal(routes.Snapshot.Config, saved.Snapshot.Config);
        Assert.Equal(new[] { RouteEndpoint.EdgeOne, RouteEndpoint.Cloudflare }, saved.Snapshot.OrderedMirrorEndpoints());
        Assert.Equal(new[] { "https://hf-mirror.com", "https://huggingface.co" }, saved.Snapshot.ModelOrigins());
        int changes = 0;
        saved.Changed += () => changes++;
        await saved.ProbeAllAsync();
        Assert.Equal(0, changes);
        Assert.Null(saved.Snapshot.LastProbedAt);
        Assert.False(HardenedAccess.Internet);
        foreach (RouteEndpoint endpoint in NetworkRouteSnapshot.AllEndpoints)
        {
            Uri probe = new(NetworkRoutes.ProbeUrl(endpoint));
            Assert.Equal("https", probe.Scheme);
            Assert.Equal(NetworkRoutes.Host(endpoint), probe.Host);
            Assert.Equal(ReleaseMirror.IsMirror(probe) ? "/blob/" + NetworkRoutes.ProbeSha256 : "/", probe.AbsolutePath);
        }
        var automatic = NetworkRouteSnapshot.Initial() with
        {
            Statuses = new Dictionary<RouteEndpoint, RouteProbeStatus>
            {
                [RouteEndpoint.Cloudflare] = RouteProbeStatus.Unreachable,
                [RouteEndpoint.EdgeOne] = RouteProbeStatus.Reachable(70),
                [RouteEndpoint.HuggingFace] = RouteProbeStatus.Unreachable,
                [RouteEndpoint.HfMirror] = RouteProbeStatus.Reachable(80),
            }
        };
        Assert.Equal(RouteEndpoint.EdgeOne, automatic.OrderedMirrorEndpoints()[0]);
        Assert.Equal("https://hf-mirror.com", automatic.ModelOrigins()[0]);
    }

    [Fact]
    public void Dictionary_source_and_probe_are_pinned()
    {
        Assert.Equal("https://raw.githubusercontent.com/atYuguo/suzu-ime/Hardened/dicts.json", DictService.CatalogUrl);
        Assert.Equal("16a9b481d23159418c6455d76f36569a9d97d6ce1d5303f5431ce0c621e4fc7c", NetworkRoutes.ProbeSha256);
    }
}
