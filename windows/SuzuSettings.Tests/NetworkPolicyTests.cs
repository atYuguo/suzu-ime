using SuzuSettings.Services;
using Xunit;

namespace SuzuSettings.Tests;

public sealed class NetworkPolicyTests : IDisposable
{
    private readonly string _state = Directory.CreateTempSubdirectory("suzu-permissions-").FullName;
    public NetworkPolicyTests() => NetworkPolicy.TestState.Value = _state;

    public void Dispose()
    {
        NetworkPolicy.TestState.Value = null;
        Directory.Delete(_state, recursive: true);
    }

    [Fact]
    public void InstallerProgressIsLocalOnly()
    {
        Assert.False(NetworkPolicy.LocalInstallerProgress(@"\\host\share\SuzuSetup-download.txt"));
        Assert.False(NetworkPolicy.LocalInstallerProgress("https://example.invalid/SuzuSetup-download.txt"));
        Assert.False(NetworkPolicy.LocalInstallerProgress(Path.Combine(_state, "unexpected.txt")));
        Assert.True(NetworkPolicy.LocalInstallerProgress(Path.Combine(_state, "SuzuSetup-download.txt")));
    }

    [Fact]
    public void GrantsAreIndependentAndOldSettingsAreNotConsent()
    {
        File.WriteAllText(Path.Combine(_state, "update_state.json"), """{"autoCheckEnabled":true}""");
        File.WriteAllText(Path.Combine(_state, "allow-internet.v1"), "1\n");
        Assert.False(NetworkPolicy.Internet || NetworkPolicy.Bluetooth || NetworkPolicy.WebDav);
        NetworkPolicy.Set(NetworkAccess.Bluetooth, true);
        Assert.True(NetworkPolicy.Bluetooth && !NetworkPolicy.WebDav && !NetworkPolicy.Internet);
        NetworkPolicy.Set(NetworkAccess.WebDav, true);
        NetworkPolicy.Set(NetworkAccess.Bluetooth, false);
        Assert.True(!NetworkPolicy.Bluetooth && NetworkPolicy.WebDav && !NetworkPolicy.Internet);
        NetworkPolicy.Set(NetworkAccess.Internet, true);
        NetworkPolicy.Set(NetworkAccess.Internet, false);
        Assert.True(NetworkPolicy.WebDav && !NetworkPolicy.Internet);
        Assert.False(NetworkPolicy.MayOpen(new Uri(UpdateService.ReleasesPage)));
    }

    private static bool Allowed(string url, DownloadKind kind, bool redirect = false) =>
        NetworkPolicy.Permitted(new HttpRequestMessage(HttpMethod.Get, url), kind, redirect,
            NetworkPolicy.Internet, NetworkPolicy.ModelSetupActive);

    [Fact]
    public void ReadsOnlyAndOnlyViaHttps()
    {
        const string url = "https://download.suzu-ime.com/gallery/catalog.json";
        Assert.False(Allowed(url, DownloadKind.Resource));
        NetworkPolicy.Set(NetworkAccess.Internet, true);
        Assert.True(Allowed(url, DownloadKind.Resource));
        Assert.False(Allowed("http://example.org", DownloadKind.Resource));
        Assert.False(Allowed("https://other.example/assets", DownloadKind.Resource));
        Assert.False(Allowed("https://other.example/assets", DownloadKind.Resource, true));
        Assert.False(Allowed("https://download.suzu-ime.com:8080/gallery/catalog.json", DownloadKind.Resource));
        Assert.False(Allowed("https://download.suzu-ime.com/gallery/catalog.json?user=1", DownloadKind.Resource));
        Assert.False(Allowed("https://alice:password@example.org", DownloadKind.Resource));
        foreach (var method in new[] { HttpMethod.Post, HttpMethod.Delete, HttpMethod.Patch, HttpMethod.Put })
            Assert.False(NetworkPolicy.Permitted(new HttpRequestMessage(method, url), DownloadKind.Resource, false, true, true));
        using var message = new HttpRequestMessage(HttpMethod.Get, url) { Content = new StringContent("body") };
        Assert.False(NetworkPolicy.Permitted(message, DownloadKind.Resource, false, true, true));
        message.Content = null;
        message.Headers.TryAddWithoutValidation("Cookie", "session=1");
        Assert.False(NetworkPolicy.Permitted(message, DownloadKind.Resource, false, true, true));
    }

    [Fact]
    public async Task ModelConsentIsScopedAndRevokedEvenForTasksThatOutliveTheDownload()
    {
        const string model = "https://huggingface.co/IzumiThe3rd/Suzu-Pleroma/resolve/10092aab9bcac06b18c75ea3437f903c41a701f6/model.gguf";
        var wait = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        Task<bool>? child = null;
        await Assert.ThrowsAsync<InvalidDataException>(() => NetworkPolicy.DownloadSetupModelsAsync(() =>
        {
            Assert.True(Allowed(model, DownloadKind.Model));
            Assert.False(NetworkPolicy.Internet);
            Assert.False(Allowed(model, DownloadKind.Resource));
            Assert.False(Allowed("https://example.org/resolve/model", DownloadKind.Model));
            Assert.False(Allowed(UpdateService.ReleasesApi, DownloadKind.Update));
            child = Task.Run(async () =>
            {
                await wait.Task;
                return Allowed(model, DownloadKind.Model);
            });
            throw new InvalidDataException();
        }));
        wait.SetResult();
        Assert.False(await child!);
        Assert.False(Allowed(model, DownloadKind.Model));
    }

    [Fact]
    public async Task RevocationCancelsAnOpenStream()
    {
        NetworkPolicy.Set(NetworkAccess.Internet, true);
        using var transfer = new NetworkPolicy.Transfer(CancellationToken.None, DownloadKind.Resource);
        NetworkPolicy.Set(NetworkAccess.Internet, false);
        await Assert.ThrowsAnyAsync<OperationCanceledException>(() =>
            Task.Delay(Timeout.Infinite, transfer.Token).WaitAsync(TimeSpan.FromSeconds(5)));
    }

    [Fact]
    public void UpdatesArePinnedToTheForkAndRequireADigest()
    {
        ReleaseInfo release = UpdateServiceTests.Rel("4.2.0.1");
        Assert.True(UpdateService.IsTrustedAsset(release));
        Assert.False(UpdateService.IsTrustedAsset(release with { AssetSha256 = null }));
        Assert.False(UpdateService.IsTrustedAsset(release with { AssetSha256 = new string('z', 64) }));
        Assert.False(UpdateService.IsTrustedAsset(release with { AssetUrl = ReleaseMirror.Base + release.AssetName }));
        Assert.False(Allowed(release.AssetUrl, DownloadKind.Update));
        NetworkPolicy.Set(NetworkAccess.Internet, true);
        Assert.True(Allowed(release.AssetUrl, DownloadKind.Update));
        Assert.True(Allowed(UpdateService.ReleasesApi, DownloadKind.Update));
        Assert.False(Allowed(UpdateService.ReleasesPage + "/latest", DownloadKind.Update));
        Assert.False(Allowed(release.AssetUrl.Replace("NV-Hardened", "Hardened"), DownloadKind.Update));
        Assert.False(Allowed(release.AssetUrl.Replace("NV-Hardened", "Suzu-ime"), DownloadKind.Update));
        Assert.False(Allowed(release.AssetUrl.Replace("atYuguo", "other"), DownloadKind.Update));
        Assert.False(Allowed(ReleaseMirror.Base + release.AssetName, DownloadKind.Update));
        Assert.False(Allowed("https://github.com/example/other", DownloadKind.Update, true));
        Assert.True(Allowed("https://release-assets.githubusercontent.com/file", DownloadKind.Update, true));
    }
}
