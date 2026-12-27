using System.Security.Cryptography;
using System.Text.Json;
using SuzuSettings.Models;
using SuzuSettings.Services;
using SuzuSettings.ViewModels;
using Xunit;

namespace SuzuSettings.Tests;

public sealed class AccuracyPresetTests : IDisposable
{
    private readonly string _root = Directory.CreateTempSubdirectory("suzu-qa5-").FullName;
    private readonly FakeSettingsService _service = new();
    private readonly FakeModelDownloadService _downloads = new();
    private readonly FakePleromaService _pleroma = new() { Enabled = true, Mode = "fused", IdA = "pg200", IdB = "sophia" };
    private readonly FakeStatusSource _status = new();
    private readonly CountingBusy _busy = new();
    private readonly RecordingFeedback _feedback = new();
    private const string Gate = "llm_rerank/unified/top_gate", Typo = "llm_rerank/typo";

    public AccuracyPresetTests()
    {
        _status.CurrentStatus = FakeSettingsService.Info("writer") with { UserDir = _root };
        _downloads.GrammarStatus = new(true, ModelDownloadService.GrammarKnownSize, Path.Combine(_root, ModelDownloadService.GrammarFileName));
        _pleroma.Library = new() { Dir = Path.Combine(_root, "pleroma"), Models = new()
        {
            Pg(true), new() { Id = "pg200", Available = true }, new() { Id = "sophia", Available = true }
        }};
        _service.Models = new()
        {
            PleromaDownloads.ToCatalogItem(Pg(true)) with { Id = "PG100", Installed = true },
            new("PG200", "PG200", "other.gguf", 1, true, false)
        };
    }

    private static PleromaModel Pg(bool available) => new()
    {
        Id = "pg100", File = "pg.gguf", Vocab = "vocab.txt", Repo = "test/pg100", Revision = "test",
        Available = available, Sha256 = Convert.ToHexString(SHA256.HashData("model"u8)), SizeBytes = 5,
        VocabSha256 = Convert.ToHexString(SHA256.HashData("vocab"u8)), VocabSizeBytes = 5
    };

    private ModelsViewModel Models(bool internet = false) =>
        new(_service, _feedback, _busy, new FakePickers(), _status, _downloads, _pleroma, confirmInternet: () => internet);

    private static Task<bool> NoDownload(string _) => throw new InvalidOperationException("不应提示下载");

    public void Dispose()
    {
        HardenedAccess.TestRoot.Value = null;
        Directory.Delete(_root, true);
    }

    [Fact]
    public async Task Offline_enable_protects_both_models_and_restores_after_reopening()
    {
        var models = Models();
        await models.ActivateAsync(CancellationToken.None);
        Assert.True(models.IsSyzygy);
        await models.SetAccuracyAsync(true, NoDownload);
        Assert.True(models.AccuracyEnabled);
        Assert.False(models.ManualModelsEnabled);
        Assert.False(models.IsSyzygy);
        Assert.Equal("qa5", Assert.Single(Assert.Single(_pleroma.Writes)).Value);
        Assert.Equal(0, _downloads.DownloadGrammarCalls + _downloads.DownloadModelCalls);
        Assert.All(models.Items, c => Assert.False(c.ShowDeleteButton));
        var sophia = Assert.Single(models.ManagerLibraryRows);
        Assert.True(sophia.Reserved);
        Assert.False(sophia.DeleteCommand.CanExecute(null));
        await models.RemoveLibraryModelAsync(sophia.Model);
        await models.RemoveCatalogModelAsync(models.Items[1].Item);
        await models.ActivateAsync(models.Items[0].Item);
        Assert.Empty(_pleroma.Removed);
        Assert.Equal(new[] { "deploy" }, _service.Calls);
        var reopened = Models();
        _downloads.GrammarStatus = new(false, 0, "");
        await reopened.ActivateAsync(CancellationToken.None);
        Assert.True(reopened.MissingAccuracyFiles);
        var guide = new SetupGuideViewModel(reopened, () => true);
        Assert.False(guide.ModelReady);
        Assert.Contains("中文优先", guide.Message);
        await reopened.SetAccuracyAsync(false, NoDownload);
        Assert.False(reopened.AccuracyEnabled);
        Assert.True(reopened.IsSyzygy);
        Assert.True(guide.ModelReady);
        guide.Detach();
        Assert.Equal("", Assert.Single(_pleroma.Writes[1]).Value);
        Assert.Equal(new[] { "deploy", "deploy" }, _service.Calls);
        Assert.Equal(0, _busy.Active);
    }

    [Fact]
    public async Task Controlled_values_never_leak_into_autosave_or_reset_and_keep_local_edits()
    {
        _service.Settings = (new()
        {
            new("AI", Gate, "float", 0, 10, 0.1, "门控", "", false, 1.5),
            new("输入", Typo, "bool", 0, 1, 1, "误触", "说明", true, 1),
            new("输入", "other", "bool", 0, 1, 1, "其他", "", true)
        }, new()
        {
            [Gate] = JsonSerializer.SerializeToElement(3.2),
            [Typo] = JsonSerializer.SerializeToElement(true)
        });
        var models = Models();
        await models.ActivateAsync(CancellationToken.None);
        var ai = new DynamicSettingsViewModel(_service, _feedback, _busy, _status, false, models: models);
        var input = new DynamicSettingsViewModel(_service, _feedback, _busy, _status, true, models: models);
        await ai.ActivateAsync(CancellationToken.None);
        await input.ActivateAsync(CancellationToken.None);
        var number = Assert.IsType<NumberFieldViewModel>(Assert.Single(ai.Fields));
        var typo = Assert.IsType<BoolFieldViewModel>(input.Fields[0]);
        number.Number = double.NaN;
        await models.SetAccuracyAsync(true, NoDownload);
        Assert.Equal(0.3, number.ShownNumber);
        Assert.True(double.IsNaN(number.Number));
        Assert.False(typo.ShownOn);
        Assert.True(typo.IsOn);
        Assert.False(typo.CanEdit);
        Assert.Contains("中文优先", typo.Help);
        Assert.False(ai.CanResetDefaults);
        Assert.False(ai.CanChangeAi);
        number.ShownNumber = 9;
        typo.ShownOn = false;
        await ai.ResetDefaultsCommand.ExecuteAsync(null);
        Assert.Null(_service.SavedChanges);
        var other = Assert.IsType<BoolFieldViewModel>(input.Fields[1]);
        other.ShownOn = true;
        await input.PendingSave;
        Assert.Equal("other", Assert.Single(_service.SavedChanges!).Key);
        await input.ResetDefaultsCommand.ExecuteAsync(null);
        Assert.Equal("other", Assert.Single(_service.SavedChanges!).Key);
        await models.SetAccuracyAsync(false, NoDownload);
        Assert.True(typo.CanEdit && typo.ShownOn);
        Assert.Equal("说明", typo.Help);
        Assert.True(double.IsNaN(number.ShownNumber));
    }

    [Theory]
    [InlineData(false, true)]
    [InlineData(true, false)]
    public async Task Rejecting_download_or_internet_keeps_the_old_selection(bool accept, bool internet)
    {
        HardenedAccess.TestRoot.Value = _root;
        _downloads.GrammarStatus = new(false, 0, "");
        var models = Models(internet);
        await models.ActivateAsync(CancellationToken.None);
        string? prompt = null;
        await models.SetAccuracyAsync(true, s => { prompt = s; return Task.FromResult(accept); });
        Assert.Contains("万象 LTS", prompt);
        Assert.DoesNotContain("PG100", prompt);
        Assert.False(HardenedAccess.Internet);
        Assert.Empty(_pleroma.Writes);
        Assert.Empty(_service.Calls);
        Assert.Equal(0, _downloads.DownloadGrammarCalls);
    }

    [Fact]
    public async Task Missing_assets_are_confirmed_once_and_selected_only_after_both_downloads()
    {
        HardenedAccess.TestRoot.Value = _root;
        _downloads.GrammarStatus = new(false, 0, "");
        _pleroma.Library.Models[0] = Pg(false);
        var temp = Directory.CreateDirectory(Path.Combine(_root, "staging")).FullName;
        string model = Path.Combine(temp, "model"), vocab = Path.Combine(temp, "vocab");
        File.WriteAllBytes(model, "model"u8.ToArray());
        File.WriteAllBytes(vocab, "vocab"u8.ToArray());
        _downloads.DownloadedModel = (model, vocab);
        var models = Models(true);
        await models.ActivateAsync(CancellationToken.None);
        var prompts = new List<string>();
        await models.SetAccuracyAsync(true, text => { prompts.Add(text); return Task.FromResult(true); });
        Assert.Contains("PG100、万象 LTS", Assert.Single(prompts));
        Assert.True(File.Exists(Path.Combine(_pleroma.Library.Dir, "pg.gguf")));
        Assert.Equal(1, _downloads.DownloadModelCalls);
        Assert.Equal(1, _downloads.DownloadGrammarCalls);
        Assert.Single(_pleroma.Writes);
        Assert.Equal("deploy", Assert.Single(_service.Calls));
        Assert.True(models.AccuracyEnabled);
    }

    [Fact]
    public async Task Cancellation_and_duplicate_click_never_commit_the_preset()
    {
        HardenedAccess.TestRoot.Value = _root;
        var started = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        _pleroma.Library.Models[0] = Pg(false);
        _downloads.ModelDownloadBlocker = token => { started.SetResult(); return Task.Delay(Timeout.Infinite, token); };
        var models = Models(true);
        await models.ActivateAsync(CancellationToken.None);
        Task pending = models.SetAccuracyAsync(true, _ => Task.FromResult(true));
        await started.Task.WaitAsync(TimeSpan.FromSeconds(5));
        Assert.False(models.CanToggleAccuracy);
        await models.SetAccuracyAsync(true, NoDownload);
        models.CancelAccuracyCommand.Execute(null);
        await pending;
        Assert.False(models.AccuracyBusy);
        Assert.True(models.IsSyzygy);
        Assert.Empty(_pleroma.Writes);
        Assert.Equal(1, _downloads.DownloadModelCalls);
    }

    [Fact]
    public async Task Mismatched_catalog_or_grammar_prevents_any_write()
    {
        var models = Models();
        await models.ActivateAsync(CancellationToken.None);
        _pleroma.Library.Models[0] = Pg(false);
        _downloads.VerifyGrammar = _ => throw new InvalidDataException("校验失败");
        _service.Models![0] = _service.Models[0] with { VocabSha256 = "" };
        await models.SetAccuracyAsync(true, NoDownload);
        Assert.Contains("名录", _feedback.Last.Message);
        _pleroma.Library.Models[0] = Pg(true);
        _service.Models[0] = PleromaDownloads.ToCatalogItem(Pg(true)) with { Id = "PG100" };
        await models.SetAccuracyAsync(true, NoDownload);
        Assert.Contains("校验失败", _feedback.Last.Message);
        Assert.Empty(_pleroma.Writes);
        Assert.Empty(_service.Calls);
    }

    [Fact]
    public void First_grammar_download_preserves_the_original_switch_and_existing_files()
    {
        string patch = Path.Combine(_root, GrammarSwitch.PatchFileName);
        string verified = Path.Combine(_root, "download");
        string target = Path.Combine(_root, ModelDownloadService.GrammarFileName);
        File.WriteAllText(patch, GrammarSwitch.AutoMarker + "\npatch:\n");
        File.WriteAllText(verified, "first");
        ModelDownloadService.InstallAccuracyGrammar(verified, _root);
        Assert.False(GrammarSwitch.IsEnabled(_root));
        File.WriteAllText(verified, "second");
        Assert.Throws<IOException>(() => ModelDownloadService.InstallAccuracyGrammar(verified, _root));
        Assert.Equal("first", File.ReadAllText(target));
        File.Delete(target);
        File.WriteAllText(patch, "# custom\npatch:\n");
        ModelDownloadService.InstallAccuracyGrammar(verified, _root);
        Assert.Equal("# custom\npatch:\n", File.ReadAllText(patch));
    }

    [Fact]
    public async Task Existing_unrecognized_grammar_is_preserved()
    {
        var files = new ModelDownloadService(_root, null);
        string path = Path.Combine(_root, ModelDownloadService.GrammarFileName);
        File.WriteAllText(path, "custom");
        await Assert.ThrowsAsync<InvalidDataException>(() => files.PrepareAccuracyGrammarAsync(_root, true, null, default));
        Assert.Equal("custom", File.ReadAllText(path));
        Assert.False(File.Exists(Path.Combine(_root, GrammarSwitch.PatchFileName)));
    }

    [Fact]
    public async Task Core_rejection_never_deploys_and_failed_deployment_is_reported()
    {
        var models = Models();
        await models.ActivateAsync(CancellationToken.None);
        _pleroma.RejectAccuracy = true;
        await models.SetAccuracyAsync(true, NoDownload);
        Assert.False(models.AccuracyEnabled);
        Assert.Empty(_service.Calls);
        Assert.Contains("校验失败", _feedback.Last.Message);
        _pleroma.RejectAccuracy = false;
        _service.DeployResult = (false, "busy");
        await models.SetAccuracyAsync(true, NoDownload);
        Assert.True(models.AccuracyEnabled);
        Assert.Equal(FeedbackSeverity.Warning, _feedback.Last.Severity);
        Assert.Contains("重新部署", _feedback.Last.Title);
    }
}
