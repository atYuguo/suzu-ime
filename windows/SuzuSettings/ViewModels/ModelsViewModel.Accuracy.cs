using System.Text.Json;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using SuzuSettings.Models;
using SuzuSettings.Services;

namespace SuzuSettings.ViewModels;

public sealed partial class ModelsViewModel
{
    public bool AccuracyEnabled => _selection?.AccuracyEnabled == true;
    internal IReadOnlyDictionary<string, JsonElement>? AccuracyValues => _selection?.AccuracyValues;
    internal event Action? AccuracyChanged;

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(CanToggleAccuracy))]
    [NotifyPropertyChangedFor(nameof(ManualModelsEnabled))]
    [NotifyCanExecuteChangedFor(nameof(DownloadGrammarCommand))]
    [NotifyCanExecuteChangedFor(nameof(ImportGrammarCommand))]
    private bool _accuracyBusy;

    [ObservableProperty]
    private bool _accuracyDownloading;

    [ObservableProperty]
    private double _accuracyPercent;

    public bool ManualModelsEnabled => !AccuracyEnabled && !AccuracyBusy;
    public bool CanToggleAccuracy => !AccuracyBusy && _selection != null && !IsLibraryDownloading && !IsGrammarDownloading
        && !Items.Any(c => c.IsDownloading);
    public bool MissingAccuracyFiles => AccuracyEnabled && (!GrammarInstalled || !IsAvailable("pg100"));
    private CancellationTokenSource? _accuracyCts;

    [RelayCommand]
    private void CancelAccuracy() => _accuracyCts?.Cancel();

    private bool ProtectedModel(string id) => AccuracyEnabled &&
        (id.Equals("pg100", StringComparison.OrdinalIgnoreCase) ||
         _selection!.RestoreIds.Contains(id, StringComparer.OrdinalIgnoreCase));

    // 下载和校验阶段只准备资源。最后由共享核心一次写入本机预设，普通选择和参数始终保留。
    public Task SetAccuracyAsync(bool enabled, Func<string, Task<bool>> confirmDownload) =>
        GuardedAsync(async () =>
        {
            if (_pleroma == null || !CanToggleAccuracy || enabled == AccuracyEnabled) return;
            AccuracyBusy = true;
            using var busy = Busy.Begin();
            using var cts = new CancellationTokenSource();
            _accuracyCts = cts;
            AccuracyPercent = 0;
            PleromaError = "";
            try
            {
                if (enabled && !await PrepareAccuracyAsync(confirmDownload, cts.Token)) return;
                await _selectionWriter.WaitAsync(cts.Token);
                try
                {
                    cts.Token.ThrowIfCancellationRequested();
                    AccuracyDownloading = false;
                    var result = await _pleroma.WriteAsync(new Dictionary<string, object>
                    {
                        ["accuracy_preset"] = enabled ? "qa5" : ""
                    });
                    if (!result.Ok)
                    {
                        PleromaError = result.Errors.Count > 0 ? string.Join("，", result.Errors.Values)
                            : result.Message ?? "无法保存中文优先设置。";
                        Feedback.Show(FeedbackSeverity.Error, "未能切换中文优先", PleromaError);
                        return;
                    }
                    SetFusionIntent(null);
                    var (started, error) = await DeployAccuracyAsync();
                    if (!started)
                    {
                        Feedback.Show(FeedbackSeverity.Warning, "设置已保存，请重新部署输入法", error ?? "");
                        return;
                    }
                    Feedback.Show(FeedbackSeverity.Success, enabled ? "已开启中文优先" : "已恢复原模型和排序设置", "输入法正在重新部署。");
                }
                finally { _selectionWriter.Release(); }
            }
            catch (OperationCanceledException) when (cts.IsCancellationRequested)
            {
                Feedback.Show(FeedbackSeverity.Informational, "已取消开启中文优先", "原有设置保持不变。");
            }
            catch (Exception ex) when (ex is IOException or InvalidDataException or UnauthorizedAccessException or HttpRequestException or InvalidOperationException)
            {
                PleromaError = ex.Message;
                Feedback.Show(FeedbackSeverity.Error, "未能切换中文优先", ex.Message);
            }
            finally
            {
                _accuracyCts = null;
                AccuracyDownloading = false;
                try { await ReloadAsync(CancellationToken.None); }
                finally { AccuracyBusy = false; }
            }
        });

    // 短时间内连续切换或上一次部署仍在进行时，等服务空闲后再提交最后一次部署。
    private async Task<(bool Ok, string? Error)> DeployAccuracyAsync()
    {
        var result = await _service.TriggerDeployAsync();
        if (result.Ok) return result;
        for (int i = 0; i < 30; ++i)
        {
            var (status, info) = await _service.GetStatusAsync();
            if (status != ControlStatus.Ok || info == null) break;
            if (info.DeployState != 1) return i == 0 ? result : await _service.TriggerDeployAsync();
            await Task.Delay(500);
        }
        return result;
    }

    private async Task<bool> PrepareAccuracyAsync(Func<string, Task<bool>> confirm, CancellationToken token)
    {
        if (_downloader == null) throw new InvalidOperationException("无法检查模型文件。");
        var library = await _pleroma!.LibraryAsync();
        var pg = library?.Models.FirstOrDefault(m => m.Id == "pg100");
        var catalog = (await _service.ListModelsAsync())?.FirstOrDefault(m => m.Id == "PG100");
        if (library == null || pg == null || catalog == null || pg.Sha256.Length != 64 || pg.VocabSha256.Length != 64 ||
            !pg.Sha256.Equals(catalog.Sha256, StringComparison.OrdinalIgnoreCase) ||
            !pg.VocabSha256.Equals(catalog.VocabSha256, StringComparison.OrdinalIgnoreCase) ||
            (!pg.Available && (!pg.CanDownload || library.Dir.Length == 0)))
            throw new InvalidDataException("无法从模型名录确认 PG100 和词表版本，请刷新后重试。");

        string userDir = ResolveUserDir();
        bool needGrammar = !_downloader.GetGrammarStatus(userDir).Installed;
        long modelBytes = pg.Available ? 0 : pg.SizeBytes + pg.VocabSizeBytes;
        long bytes = modelBytes + (needGrammar ? ModelDownloadService.GrammarKnownSize : 0);
        if (!pg.Available || needGrammar)
        {
            string names = pg.Available ? "万象 LTS" : needGrammar ? "PG100、万象 LTS" : "PG100";
            if (!await confirm($"需要下载 {names}（约 {bytes / 1_000_000.0:F0} MB）。校验通过后会自动启用并重新部署。") ||
                !HardenedAccess.RequestModelDownload(_confirmInternet)) return false;
            AccuracyDownloading = true;
        }

        IProgress<double> Progress(long start, long length) => new ThrottledProgress(value =>
        {
            if (_accuracyCts?.Token == token)
                AccuracyPercent = 100.0 * (start + value * length) / Math.Max(bytes, 1);
        });
        var modelProgress = Progress(0, modelBytes);
        var grammarProgress = Progress(modelBytes, bytes - modelBytes);
        await Task.Run(async () =>
        {
            if (!needGrammar) await _downloader.PrepareAccuracyGrammarAsync(userDir, false, null, token);
            token.ThrowIfCancellationRequested();
            if (!pg.Available) await PleromaDownloads.InstallAsync(_downloader, pg, library.Dir, modelProgress, token);
            token.ThrowIfCancellationRequested();
            if (needGrammar) await _downloader.PrepareAccuracyGrammarAsync(userDir, true, grammarProgress, token);
        }, token);
        return true;
    }
}
