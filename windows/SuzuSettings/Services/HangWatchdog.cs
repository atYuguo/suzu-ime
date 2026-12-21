using Microsoft.UI.Dispatching;
using SuzuSettings.Models;

namespace SuzuSettings.Services;

/// <summary>用户开启设置程序性能日志后，只记录卡顿时间和请求状态，不写进程转储。</summary>
public static class HangWatchdog
{
    private const long ThresholdMs = 5000;
    private const int ProbeIntervalMs = 500;
    private static CancellationTokenSource? s_monitor;

    // 由设置界面线程启动或停止。
    public static void SetEnabled(DispatcherQueue ui, bool enabled)
    {
        if (!enabled)
        {
            s_monitor?.Cancel();
            s_monitor?.Dispose();
            s_monitor = null;
            RequestLog.Clear();
            return;
        }
        if (s_monitor != null) return;
        s_monitor = new CancellationTokenSource();
        var token = s_monitor.Token;
        var detector = new HangDetector(ThresholdMs, RequestLog.NowMs);
        var thread = new Thread(() => Run(ui, detector, token))
        {
            IsBackground = true,
            Name = "SuzuSettings.HangWatchdog",
            Priority = ThreadPriority.AboveNormal,
        };
        thread.Start();
    }

    private static void Run(DispatcherQueue ui, HangDetector detector, CancellationToken token)
    {
        int probePending = 0;
        while (!token.IsCancellationRequested)
        {
            Thread.Sleep(ProbeIntervalMs);
            if (token.IsCancellationRequested) return;
            if (Interlocked.CompareExchange(ref probePending, 1, 0) == 0)
            {
                bool queued = ui.TryEnqueue(DispatcherQueuePriority.Normal, () =>
                {
                    if (token.IsCancellationRequested) return;
                    Interlocked.Exchange(ref probePending, 0);
                    long? stalled = detector.Alive(RequestLog.NowMs);
                    if (stalled is long ms)
                    {
                        DiagnosticsLog.Write("hang-end", $"界面恢复响应，共卡 {ms} ms");
                    }
                });
                // 队列已关闭：窗口正在退出，不再监视。
                if (!queued) return;
            }

            if (detector.Check(RequestLog.NowMs) is long hungMs)
            {
                DiagnosticsLog.Write("hang", $"界面线程 {hungMs} ms 未响应{Environment.NewLine}{RequestLog.Snapshot()}");
            }
        }
    }
}
