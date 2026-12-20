using SuzuSettings.Services;
using Xunit;

namespace SuzuSettings.Tests;

public sealed class AuditedAccessTests : IDisposable
{
    private readonly string _dir = Directory.CreateTempSubdirectory().FullName;
    public AuditedAccessTests() => AuditedAccess.TestRoot.Value = _dir;
    public void Dispose() => Directory.Delete(_dir, true);

    [Fact]
    public async Task Offline_by_default_including_gallery_and_updates()
    {
        Assert.False(AuditedAccess.Internet);
        Assert.False(AuditedAccess.Gallery);
        Assert.False(AuditedAccess.AllowUnsigned);
        using var web = new HttpClient(new AuditedAccess.Gate());
        using var gallery = OnlineGallery.CreateClient(null);
        var offline = await Assert.ThrowsAsync<HttpRequestException>(() => web.GetAsync("https://example.invalid/"));
        Assert.Contains("互联网访问已关闭", offline.Message);
        AuditedAccess.Set(AuditedAccess.Feature.Internet, true);
        Assert.False(AuditedAccess.Gallery);
        var denied = await Assert.ThrowsAsync<HttpRequestException>(() => gallery.GetAsync("https://example.invalid/"));
        Assert.Contains("在线画廊", denied.Message);
        AuditedAccess.Set(AuditedAccess.Feature.OnlineGallery, true);
        Assert.True(AuditedAccess.Gallery);
        AuditedAccess.Set(AuditedAccess.Feature.Internet, false);
        Assert.False(AuditedAccess.Gallery);
        Assert.False(AuditedAccess.AllowUnsigned);
        await Assert.ThrowsAsync<HttpRequestException>(() => UpdateService.FetchLatestAsync(null, CancellationToken.None));
        await Assert.ThrowsAsync<HttpRequestException>(() =>
            new ModelDownloadService().DownloadGrammarAsync(_dir, null, CancellationToken.None));
        Assert.False(File.Exists(Path.Combine(_dir, ModelDownloadService.GrammarFileName)));
    }

    [Fact]
    public void Only_explicit_opt_in_allows_unsigned_archives_and_never_invalid_signatures()
    {
        string resources = Path.Combine(AppContext.BaseDirectory, "Resources");
        string unsigned = Path.Combine(resources, "WinOctopet.zip");
        Assert.NotNull(AppearanceArchive.ReadForInstall(Path.Combine(resources, "SakuraNap.zip")).Signature);
        Assert.Throws<AppearanceArchive.InvalidArchiveException>(() => AppearanceArchive.ReadForInstall(unsigned));
        AuditedAccess.Set(AuditedAccess.Feature.UnsignedThemes, true);
        var package = AppearanceArchive.ReadForInstall(unsigned);
        string forged = Path.Combine(_dir, "forged.zip");
        AppearanceArchive.WriteZip(package.PackageFiles, "invalid", forged);
        Assert.Throws<AppearanceArchive.InvalidArchiveException>(() => AppearanceArchive.ReadForInstall(forged));
        AuditedAccess.Set(AuditedAccess.Feature.UnsignedThemes, false);
        Assert.Throws<AppearanceArchive.InvalidArchiveException>(() => AppearanceArchive.ReadForInstall(unsigned));
    }

    [Fact]
    public void Dictionary_source_and_grammar_are_pinned()
    {
        Assert.Equal("https://raw.githubusercontent.com/atYuguo/suzu-ime/Audited/dicts.json", DictService.CatalogUrl);
        Assert.Equal(383924268L, ModelDownloadService.GrammarKnownSize);
        Assert.Equal("8faf066988a00fdd31e0d80f231e0b8db8ea78f3412b3214c700fd3ebb53af0e", ModelDownloadService.GrammarSha256);
    }
}
