using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using System.Text;
using Microsoft.UI.Dispatching;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using SuzuSettings.Models;
using SuzuSettings.Views;
using Windows.Foundation;

namespace SuzuSettings.Services;

/// <summary>
/// 点击监视：查“动画在动、但哪里都点不动”。后台线程看鼠标左键，在窗口内容上按下后 1 秒界面还没收到，
/// 就往诊断日志记一行现场：鼠标下是哪个窗口和控件、谁占着鼠标、开着哪些弹出层、消息队列里积着什么。
/// 界面收到了、却送给了别处的控件，也记一行。只记类型和状态，不记文字内容；只看不改，不影响点击。
/// 只在本机开启性能日志时运行，只在设置窗口位于前台时检查点击，不收集其他应用的名称。
/// </summary>
public sealed class ClickWatch : IDisposable
{
    private const int PollMs = 20, IdleMs = 200, TimeoutMs = 1000, SlackMs = 250, QuietMs = 3000, MaxLines = 60, PopupMs = 200;
    private const double TitleBarHeight = 40;

    private readonly ClickTracker _tracker = new(TimeoutMs, SlackMs);
    private readonly ConditionalWeakTable<UIElement, PointerEventHandler> _attached = new();
    private readonly Dictionary<string, long> _lastWritten = new();
    private readonly Window _window;
    private readonly DispatcherQueueTimer _popups;
    private volatile bool _closed;
    private int _lines, _swallowed;
    private static volatile string s_page = "";

    public static string Page { set => s_page = value; }

    // 在 UI 线程上创建和释放。每次授权使用全新的计数器，旧线程的排队回调只会看到已关闭的实例。
    public ClickWatch(Window window, IntPtr hwnd)
    {
        _window = window;
        Attach(window.Content, (_, e) => OnContentPressed(window, e));
        _popups = window.DispatcherQueue.CreateTimer();
        _popups.Interval = TimeSpan.FromMilliseconds(PopupMs);
        _popups.Tick += (_, _) => { if (!_closed && HasPopup(window)) _tracker.PopupSeen(RequestLog.NowMs); };
        _popups.Start();
        window.Activated += OnActivated;
        var ui = window.DispatcherQueue;
        new Thread(() => Run(window, ui, hwnd))
        {
            IsBackground = true,
            Name = "SuzuSettings.ClickWatch",
        }.Start();
    }

    private void OnActivated(object sender, WindowActivatedEventArgs e)
    {
        if (_closed || e.WindowActivationState == WindowActivationState.Deactivated) _popups.Stop();
        else _popups.Start();
    }

    private void Attach(UIElement element, PointerEventHandler handler)
    {
        _attached.Add(element, handler);
        element.AddHandler(UIElement.PointerPressedEvent, handler, true);
    }

    public void Dispose()
    {
        if (_closed) return;
        _closed = true;
        _popups.Stop();
        _window.Activated -= OnActivated;
        foreach (var (element, handler) in _attached)
            element.RemoveHandler(UIElement.PointerPressedEvent, handler);
        _attached.Clear();
    }

    // ---------------------------------------------------------------- 后台线程

    private void Run(Window window, DispatcherQueue ui, IntPtr hwnd)
    {
        int button = GetSystemMetrics(23) != 0 ? 2 : 1;   // SM_SWAPBUTTON：左右键互换时看另一个键
        bool wasDown = true;
        NativePoint at = default;
        (string What, long At)? blocked = null;
        IntPtr front = hwnd;
        while (!_closed && IsWindow(hwnd))
        {
            Thread.Sleep(front == hwnd ? PollMs : IdleMs);
            try
            {
                if (_closed) return;
                IntPtr top = GetForegroundWindow();
                if (top != front)
                {
                    front = top;
                    wasDown = true;   // 不统计把设置窗口切到前台的那一次
                    blocked = null;
                }
                if (front != hwnd) continue;
                short s = GetAsyncKeyState(button);
                bool down = s < 0;
                long now = RequestLog.NowMs;
                bool pressed = !wasDown && (down || (s & 1) != 0);
                wasDown = down;
                if (pressed && GetCursorPos(out NativePoint p))
                {
                    switch (Locate(hwnd, p, out string what))
                    {
                        case Spot.Content:
                            at = p;
                            _tracker.Down(now);
                            break;
                        case Spot.Blocked:
                            blocked = (what, now);
                            break;
                    }
                }
                // 点了挡在前面的窗口，1 秒后前台仍是设置窗口，说明那个窗口没有接手
                if (blocked is { } b && now - b.At >= TimeoutMs)
                {
                    if (GetForegroundWindow() == hwnd) Write("click-blocked", $"{b.What}｜页 {s_page}");
                    blocked = null;
                }
                if (_tracker.Check(now) is int lost)
                {
                    string native = DescribeNative(hwnd);
                    NativePoint point = at;
                    long pressedMs = now - TimeoutMs;
                    if (!ui.TryEnqueue(DispatcherQueuePriority.High, () => OnLost(window, hwnd, point, pressedMs, lost, native))) return;
                }
            }
            catch (Exception ex)
            {
                Write("click-watch", ErrorLog.FirstLine(ex.Message));
            }
        }
    }

    private enum Spot { Elsewhere, Content, Blocked }

    private static Spot Locate(IntPtr hwnd, NativePoint p, out string what)
    {
        what = "";
        NativePoint c = p;
        if (!IsWindowVisible(hwnd) || IsIconic(hwnd) || !ScreenToClient(hwnd, ref c) || !GetClientRect(hwnd, out NativeRect r)) return Spot.Elsewhere;
        double scale = Math.Max(96, GetDpiForWindow(hwnd)) / 96.0;
        // 标题栏和窗口边缘归系统处理，界面本来就收不到
        if (c.X < 8 || c.X >= r.Right - 8 || c.Y < TitleBarHeight * scale || c.Y >= r.Bottom - 8) return Spot.Elsewhere;
        bool front = GetForegroundWindow() == hwnd;
        if (!IsWindowEnabled(hwnd))
        {
            IntPtr dialog = GetWindow(hwnd, 6);   // GW_ENABLEDPOPUP：文件选择器等开着时，禁用是正常的
            if (!front || (dialog != IntPtr.Zero && dialog != hwnd)) return Spot.Elsewhere;
            what = "窗口被禁用";
            return Spot.Blocked;
        }
        IntPtr hit = WindowFromPoint(p);
        if (GetAncestor(hit, 2) == hwnd) return Spot.Content;
        GetWindowThreadProcessId(hit, out uint pid);
        if (!front || pid == Environment.ProcessId) return Spot.Elsewhere;   // 自己的下拉框、菜单是独立窗口
        what = "被其他应用的窗口挡住";
        return Spot.Blocked;
    }

    private static string DescribeNative(IntPtr hwnd)
    {
        var g = new GuiThreadInfo { Size = Marshal.SizeOf<GuiThreadInfo>() };
        GetGUIThreadInfo(GetWindowThreadProcessId(hwnd, out _), ref g);
        return $"占用鼠标 {ClassOf(g.Capture)}，焦点 {ClassOf(g.Focus)}，菜单标志 {g.Flags:X}";
    }

    // ---------------------------------------------------------------- 界面线程

    private void OnLost(Window window, IntPtr hwnd, NativePoint p, long pressedMs, int lost, string native)
    {
        if (_closed) return;
        try
        {
            // 弹出层不在窗口内容里，第一次点到时才接上监听；接上之后再丢才算
            if (AttachPopups(window) || _tracker.ClosedPopup(pressedMs, HasPopup(window)))
            {
                _tracker.Forgive();
                return;
            }
            uint queue = GetQueueStatus(0x04FF) >> 16;
            ScreenToClient(hwnd, ref p);
            double scale = window.Content.XamlRoot?.RasterizationScale ?? 1.0;
            var hits = VisualTreeHelper.FindElementsInHostCoordinates(new Point(p.X / scale, p.Y / scale), window.Content).Take(4).ToList();
            object? focus = window.Content.XamlRoot is { } root ? FocusManager.GetFocusedElement(root) : null;
            Write("click-lost", $"连续 {lost} 次｜页 {s_page}｜{native}｜队列 {queue:X}｜" +
                $"控件 {(hits.Count > 0 ? string.Join(" < ", hits.Select(NameOf)) : "空白")}｜" +
                $"焦点控件 {(focus as UIElement is { } f ? NameOf(f) : "无")}｜{PopupGuard.Describe(window)}");
        }
        catch (Exception ex)
        {
            Write("click-lost", $"连续 {lost} 次｜页 {s_page}｜{native}｜{ErrorLog.FirstLine(ex.Message)}");
        }
    }

    private void OnContentPressed(Window window, PointerRoutedEventArgs e)
    {
        _swallowed = 0;
        Received();
        try
        {
            if (e.OriginalSource is not UIElement source || VisualTreeHelper.GetParent(source) is null) return;
            UIElement? top = VisualTreeHelper.FindElementsInHostCoordinates(e.GetCurrentPoint(null).Position, window.Content).FirstOrDefault();
            // 别的控件占着鼠标时，按下会送给它，而不是鼠标下面的控件
            if (top is null || IsWithin(top, source) || IsWithin(source, top)) return;
            Write("click-astray", $"鼠标下是 {NameOf(top)}，送给了 {NameOf(source)}｜页 {s_page}｜{PopupGuard.Describe(window)}");
        }
        catch (Exception ex)
        {
            Write("click-watch", ErrorLog.FirstLine(ex.Message));
        }
    }

    private void Received()
    {
        if (_tracker.Received(RequestLog.NowMs) is { } back)
            Write("click-back", $"恢复，丢了 {back.Lost} 次，距第一次 {back.Ms} ms");
    }

    /// <summary>有没有菜单、浮出层开着；悬停提示不算，它不接点击。</summary>
    private static bool HasPopup(Window window) =>
        window.Content?.XamlRoot is { } root &&
        VisualTreeHelper.GetOpenPopupsForXamlRoot(root).Any(p => p.Child is not (null or ToolTip));

    private bool AttachPopups(Window window)
    {
        bool added = false;
        if (window.Content.XamlRoot is not { } root) return false;
        foreach (var popup in VisualTreeHelper.GetOpenPopupsForXamlRoot(root))
        {
            if (popup.Child is not { } child || _attached.TryGetValue(child, out _)) continue;
            Attach(child, (_, e) => OnPopupPressed(window, child, e));
            added = true;
        }
        return added;
    }

    /// <summary>没有对话框，却连着两次点在弹出层的底子上：多半有一层看不见的东西盖着。</summary>
    private void OnPopupPressed(Window window, UIElement child, PointerRoutedEventArgs e)
    {
        Received();
        if (AppDialog.Current is not null || !ReferenceEquals(e.OriginalSource, child))
        {
            _swallowed = 0;
            return;
        }
        if (++_swallowed >= 2) Write("click-swallowed", $"连续 {_swallowed} 次被弹出层 {NameOf(child)} 接走｜页 {s_page}｜{PopupGuard.Describe(window)}");
    }

    private static bool IsWithin(DependencyObject node, DependencyObject ancestor)
    {
        for (DependencyObject? n = node; n != null; n = VisualTreeHelper.GetParent(n))
        {
            if (ReferenceEquals(n, ancestor) || n.Equals(ancestor)) return true;
        }
        return false;
    }

    private static string NameOf(UIElement e)
    {
        string name = (e as FrameworkElement)?.Name ?? "";
        bool off = e is Microsoft.UI.Xaml.Controls.Control { IsEnabled: false };
        return e.GetType().Name + (name.Length > 0 ? "#" + name : "") + (off ? "（禁用）" : "");
    }

    // ---------------------------------------------------------------- 日志

    private void Write(string kind, string message)
    {
        if (_closed) return;
        lock (_lastWritten)
        {
            long now = RequestLog.NowMs;
            if (_lastWritten.TryGetValue(kind, out long last) && now - last < QuietMs) return;
            if (_lines >= MaxLines) return;
            _lines++;
            _lastWritten[kind] = now;
        }
        DiagnosticsLog.Write(kind, message);
    }

    private static string ClassOf(IntPtr h)
    {
        if (h == IntPtr.Zero) return "无";
        var name = new StringBuilder(128);
        return GetClassName(h, name, name.Capacity) > 0 ? name.ToString() : h.ToString("X");
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct NativePoint { public int X, Y; }

    [StructLayout(LayoutKind.Sequential)]
    private struct NativeRect { public int Left, Top, Right, Bottom; }

    [StructLayout(LayoutKind.Sequential)]
    private struct GuiThreadInfo
    {
        public int Size;
        public uint Flags;
        public IntPtr Active, Focus, Capture, MenuOwner, MoveSize, Caret;
        public NativeRect CaretRect;
    }

    [DllImport("user32.dll")] private static extern short GetAsyncKeyState(int key);
    [DllImport("user32.dll")] private static extern int GetSystemMetrics(int index);
    [DllImport("user32.dll")] private static extern bool GetCursorPos(out NativePoint p);
    [DllImport("user32.dll")] private static extern IntPtr WindowFromPoint(NativePoint p);
    [DllImport("user32.dll")] private static extern IntPtr GetAncestor(IntPtr h, uint flags);
    [DllImport("user32.dll")] private static extern IntPtr GetWindow(IntPtr h, uint command);
    [DllImport("user32.dll")] private static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] private static extern bool ScreenToClient(IntPtr h, ref NativePoint p);
    [DllImport("user32.dll")] private static extern bool GetClientRect(IntPtr h, out NativeRect r);
    [DllImport("user32.dll")] private static extern bool IsWindow(IntPtr h);
    [DllImport("user32.dll")] private static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")] private static extern bool IsWindowEnabled(IntPtr h);
    [DllImport("user32.dll")] private static extern bool IsIconic(IntPtr h);
    [DllImport("user32.dll")] private static extern uint GetDpiForWindow(IntPtr h);
    [DllImport("user32.dll")] private static extern uint GetQueueStatus(uint flags);
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
    [DllImport("user32.dll")] private static extern bool GetGUIThreadInfo(uint thread, ref GuiThreadInfo info);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] private static extern int GetClassName(IntPtr h, StringBuilder name, int size);
}
