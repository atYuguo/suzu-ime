using Microsoft.UI.Input;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using SuzuSettings.Models;
using SuzuSettings.Services;
using SuzuSettings.ViewModels;
using Windows.Foundation;
using Windows.System;
using Windows.UI.Core;

namespace SuzuSettings.Views;

/// <summary>
/// 一格数值：凹下去的输入框，单位写在框里；多轴数值行里左边还有分色的轴名，按住左右拖动可以微调。
/// 在数字框上按住上下拖动也可以调值（按住 Shift 快 10 倍）；单击和横向划选照旧。
/// 回车或离开时生效，Esc 还原，上下方向键一次加减一步。
/// </summary>
public sealed class NumberCell : UserControl
{
    private readonly Border _box = new() { CornerRadius = new CornerRadius(5), BorderThickness = new Thickness(1), Height = 24 };
    private readonly TextBox _text = new() { TextAlignment = TextAlignment.Right, Padding = new Thickness(4, 0, 4, 0) };
    private readonly TextBlock _unit = new() { FontSize = 10, VerticalAlignment = VerticalAlignment.Center, Margin = new Thickness(0, 0, 5, 0) };
    private readonly Grid _scrubArea = new() { Background = new SolidColorBrush(Microsoft.UI.Colors.Transparent) };
    private readonly AxisGrip? _grip;
    private double _value, _dragFrom;
    private string _shown = "", _name = "";
    private bool _focused, _following;
    private bool _scrubPending, _scrubbing;
    private Point _scrubStart;
    private double _scrubLastY, _scrubRaw;
    private uint _scrubPointerId;

    public NumberCell(FieldAxis? axis = null)
    {
        _text.Style = (Style)Application.Current.Resources["StudioFieldTextStyle"];
        var grid = new Grid();
        foreach (GridLength w in new[] { GridLength.Auto, new GridLength(1, GridUnitType.Star) }) grid.ColumnDefinitions.Add(new ColumnDefinition { Width = w });
        if (axis != null)
        {
            _grip = new AxisGrip(axis);
            _grip.Started += () => _dragFrom = _value;
            // 每像素走一步，范围大的走得快些
            _grip.Moved += by => Push(Snap(_dragFrom + by * Math.Max(Step, (Maximum - Minimum) / 220)));
            _grip.Ended += () => DragEnded?.Invoke();
            grid.Children.Add(_grip);
        }
        _scrubArea.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        _scrubArea.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        Grid.SetColumn(_text, 0);
        Grid.SetColumn(_unit, 1);
        _scrubArea.Children.Add(_text);
        _scrubArea.Children.Add(_unit);
        Grid.SetColumn(_scrubArea, 1);
        grid.Children.Add(_scrubArea);
        _box.Child = grid;
        Content = _box;

        _scrubArea.AddHandler(PointerPressedEvent, new PointerEventHandler(OnScrubPressed), handledEventsToo: true);
        _scrubArea.AddHandler(PointerMovedEvent, new PointerEventHandler(OnScrubMoved), handledEventsToo: true);
        _scrubArea.AddHandler(PointerReleasedEvent, new PointerEventHandler(OnScrubReleased), handledEventsToo: true);
        _scrubArea.PointerCaptureLost += OnScrubCaptureLost;

        _text.GotFocus += (_, _) =>
        {
            _focused = true;
            ApplyBrushes();
            if (!_scrubbing) _text.SelectAll();
        };
        // 焦点离开的当下就生效，等 LostFocus 时可能已经选中了别的元素
        _text.LosingFocus += (_, _) =>
        {
            Commit();
            _focused = false;
            ApplyBrushes();
        };
        _text.PreviewKeyDown += OnKey;
        ApplyBrushes();
        ActualThemeChanged += (_, _) => ApplyBrushes();
        IsEnabledChanged += (_, _) => _unit.Opacity = IsEnabled ? 1 : 0.4;
    }

    public double Minimum { get; set; }
    public double Maximum { get; set; } = 100;
    public double Step { get; set; } = 1;
    public bool Dragging => _grip?.Dragging == true || _scrubbing;

    /// <summary>往上拖 up 像素后的连续数值（不取整），用于增量累加，途中按松 Shift 不跳变。</summary>
    public static double ScrubAdvance(double current, double deltaUp, bool fast, double min, double max, double step)
    {
        double hi = Math.Max(min, max);
        double perPoint = Math.Max(step / 2, (hi - min) / 600) * (fast ? 10 : 1);
        return Math.Clamp(current + deltaUp * perPoint, min, hi);
    }

    /// <summary>将连续数值按步长取整并夹紧到区间内。</summary>
    public static double ScrubSnap(double raw, double min, double max, double step)
    {
        double hi = Math.Max(min, max);
        double clamped = Math.Clamp(raw, min, hi);
        if (step <= 0) return clamped;
        return Math.Clamp(Math.Round(min + Math.Round((clamped - min) / step) * step, 4), min, hi);
    }

    /// <summary>往上拖 up 像素后的数值，按步长取整；按住 Shift 快 10 倍。与 Mac NumberScrub.value 一致。</summary>
    public static double ScrubValue(double from, double up, bool fast, double min, double max, double step) =>
        ScrubSnap(ScrubAdvance(from, up, fast, min, max, step), min, max, step);

    private void OnScrubPressed(object sender, PointerRoutedEventArgs e)
    {
        if (!IsEnabled) return;
        PointerPoint pt = e.GetCurrentPoint(null);
        if (!pt.Properties.IsLeftButtonPressed) return;
        _scrubPending = true;
        _scrubbing = false;
        _scrubStart = pt.Position;
        _scrubLastY = pt.Position.Y;
        _scrubPointerId = e.Pointer.PointerId;
    }

    private void OnScrubMoved(object sender, PointerRoutedEventArgs e)
    {
        if (!_scrubPending && !_scrubbing) return;
        if (e.Pointer.PointerId != _scrubPointerId) return;
        PointerPoint pt = e.GetCurrentPoint(null);
        if (!pt.Properties.IsLeftButtonPressed)
        {
            EndScrub();
            return;
        }
        double deltaUp;
        if (!_scrubbing)
        {
            double dx = pt.Position.X - _scrubStart.X, dy = pt.Position.Y - _scrubStart.Y;
            if (Math.Max(Math.Abs(dx), Math.Abs(dy)) < 3) return;
            if (Math.Abs(dy) < Math.Abs(dx))
            {
                // 横着划选：交还给输入框
                _scrubPending = false;
                return;
            }
            _scrubPending = false;
            if (!_scrubArea.CapturePointer(e.Pointer)) return;
            Commit();
            _scrubbing = true;
            _scrubRaw = _value;
            deltaUp = _scrubStart.Y - pt.Position.Y;
            _scrubLastY = pt.Position.Y;
            ProtectedCursor = InputSystemCursor.Create(InputSystemCursorShape.SizeNorthSouth);
        }
        else
        {
            deltaUp = _scrubLastY - pt.Position.Y;
            _scrubLastY = pt.Position.Y;
        }
        bool fast = InputKeyboardSource.GetKeyStateForCurrentThread(VirtualKey.Shift).HasFlag(CoreVirtualKeyStates.Down);
        _scrubRaw = ScrubAdvance(_scrubRaw, deltaUp, fast, Minimum, Maximum, Step);
        Push(ScrubSnap(_scrubRaw, Minimum, Maximum, Step));
        e.Handled = true;
    }

    private void OnScrubReleased(object sender, PointerRoutedEventArgs e)
    {
        if (e.Pointer.PointerId != _scrubPointerId) return;
        _scrubPending = false;
        if (_scrubbing)
        {
            _scrubArea.ReleasePointerCapture(e.Pointer);
            EndScrub();
            e.Handled = true;
        }
    }

    private void OnScrubCaptureLost(object sender, PointerRoutedEventArgs e) => EndScrub();

    private void EndScrub()
    {
        _scrubPending = false;
        if (!_scrubbing) return;
        _scrubbing = false;
        ProtectedCursor = null;
        if (_focused) _text.SelectAll();
        DragEnded?.Invoke();
    }

    /// <summary>用户改了数值。</summary>
    public event Action<double>? Changed;
    public event Action? DragEnded;

    public string Unit
    {
        set
        {
            if (_unit.Text == value) return;
            _unit.Text = value;
            _unit.Visibility = value.Length > 0 ? Visibility.Visible : Visibility.Collapsed;
        }
    }

    /// <summary>读屏软件念的名字。</summary>
    public string Label
    {
        set
        {
            if (_name == value) return;
            _name = value;
            AutomationProperties.SetName(_text, value);
        }
    }

    /// <summary>没有单独设，用的是别处的值：颜色淡一些。</summary>
    public bool Following
    {
        set
        {
            if (_following == value) return;
            _following = value;
            ToolTipService.SetToolTip(_text, value ? "跟随" : null);
            AutomationProperties.SetHelpText(_text, value ? "跟随" : "");
            ApplyBrushes();
        }
    }

    /// <summary>正在输入时不改框里的字。</summary>
    public void Show(double value)
    {
        _value = value;
        string now = SliderValueFormat.FormatNumber(value, Step);
        if (_focused && _text.Text != _shown) return;
        _shown = now;
        if (_text.Text != now) _text.Text = now;
    }

    private double Snap(double v)
    {
        v = Math.Clamp(v, Minimum, Math.Max(Minimum, Maximum));
        return Step > 0 ? Math.Clamp(Math.Round(Minimum + Math.Round((v - Minimum) / Step) * Step, 4), Minimum, Math.Max(Minimum, Maximum)) : v;
    }

    private void Push(double v)
    {
        if (Math.Abs(v - _value) < 1e-9) return;
        _value = v;
        _shown = _text.Text = SliderValueFormat.FormatNumber(v, Step);
        Changed?.Invoke(v);
    }

    /// <summary>只是点进来看了一眼，不能因为取整改掉原来的值。</summary>
    private void Commit()
    {
        if (_text.Text == _shown) return;
        if (SliderValueFormat.TryParse(_text.Text.Replace('，', '.').Replace('。', '.'), Minimum, Maximum, out double v)) Push(_grip != null ? Snap(v) : v);
        _text.Text = _shown = SliderValueFormat.FormatNumber(_value, Step);
    }

    private void OnKey(object sender, KeyRoutedEventArgs e)
    {
        switch (e.Key)
        {
            case VirtualKey.Enter:
                Commit();
                break;
            case VirtualKey.Escape:
                _text.Text = _shown;
                break;
            case VirtualKey.Up or VirtualKey.Down:
                Commit();
                Push(Snap(_value + (e.Key == VirtualKey.Up ? Step : -Step)));
                break;
            default:
                return;
        }
        _text.SelectAll();
        e.Handled = true;
    }

    private void ApplyBrushes()
    {
        ElementTheme theme = ThemeBrushes.ThemeOf(this);
        _box.Background = ThemeBrushes.Get("StudioFieldBrush", theme);
        _box.BorderBrush = ThemeBrushes.Get(_focused ? "StudioAccentBrush" : "StudioDividerBrush", theme);
        _text.Foreground = ThemeBrushes.Get(_following ? "TextFillColorTertiaryBrush" : "TextFillColorPrimaryBrush", theme);
        _unit.Foreground = ThemeBrushes.Get("TextFillColorTertiaryBrush", theme);
    }

    /// <summary>格子左边的轴名，按住左右拖动。</summary>
    private sealed class AxisGrip : UserControl
    {
        private readonly TextBlock _label = new()
        {
            FontSize = 10.5, FontWeight = Microsoft.UI.Text.FontWeights.Bold, HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center,
        };
        private readonly Border _fill = new() { CornerRadius = new CornerRadius(4, 0, 0, 4), BorderThickness = new Thickness(0, 0, 1, 0) };
        private readonly Border _under = new() { Height = 1.5, VerticalAlignment = VerticalAlignment.Bottom, Opacity = 0.65 };
        private readonly AxisTone _tone;
        private double _from;

        public AxisGrip(FieldAxis axis)
        {
            _tone = axis.Tone;
            _label.Text = axis.Label;
            Width = 17;
            IsTabStop = false;
            _fill.Child = new Grid { Children = { _label, _under } };
            Content = _fill;
            ProtectedCursor = InputSystemCursor.Create(InputSystemCursorShape.SizeWestEast);
            ToolTipService.SetToolTip(this, $"左右拖动微调 {axis.Label}");
            AutomationProperties.SetAccessibilityView(this, Microsoft.UI.Xaml.Automation.Peers.AccessibilityView.Raw);
            PointerPressed += (_, e) =>
            {
                if (!e.GetCurrentPoint(null).Properties.IsLeftButtonPressed) return;
                _from = e.GetCurrentPoint(null).Position.X;
                if (!CapturePointer(e.Pointer)) return;
                Dragging = true;
                Started?.Invoke();
            };
            PointerMoved += (_, e) =>
            {
                if (Dragging) Moved?.Invoke(Math.Round(e.GetCurrentPoint(null).Position.X - _from));
            };
            PointerReleased += (_, e) => ReleasePointerCapture(e.Pointer);
            PointerCaptureLost += (_, _) =>
            {
                if (!Dragging) return;
                Dragging = false;
                Ended?.Invoke();
            };
            ApplyBrushes();
            ActualThemeChanged += (_, _) => ApplyBrushes();
        }

        public bool Dragging { get; private set; }
        public event Action? Started;
        public event Action<double>? Moved;
        public event Action? Ended;

        private void ApplyBrushes()
        {
            ElementTheme theme = ThemeBrushes.ThemeOf(this);
            _label.Foreground = _under.Background = ThemeBrushes.Get(_tone switch { AxisTone.X => "StudioAxisXBrush", AxisTone.Y => "StudioAxisYBrush", _ => "StudioAxisZBrush" }, theme);
            _fill.Background = ThemeBrushes.Get("StudioControlBrush", theme);
            _fill.BorderBrush = ThemeBrushes.Get("StudioDividerBrush", theme);
        }
    }
}

/// <summary>多轴数值行：标题加两三格，用不上的格子让出地方。</summary>
public sealed class VectorRow : UserControl
{
    private readonly TextBlock _title = RowLook.Label();
    private readonly Grid _cells = new() { ColumnSpacing = 5 };
    private readonly IReadOnlyList<(ElementField Field, NumberCell Cell)> _all;
    private List<NumberCell> _seen = new();

    public VectorRow(IReadOnlyList<ElementField> fields)
    {
        _title.Text = fields[0].Axis!.Row;
        _all = fields.Select(f => (f, new NumberCell(f.Axis) { Minimum = f.Minimum, Maximum = f.Maximum, Step = f.Step, Label = f.Title })).ToList();
        foreach (var (field, cell) in _all)
        {
            cell.Changed += v => field.Set(v);
            cell.DragEnded += Sync;
        }
        Content = RowLook.Line(_title, _cells);
    }

    public void Sync()
    {
        // 拖着的时候单位可能变（比例和距离是两格），等松手再换
        if (!_all.Any(a => a.Cell.Dragging))
        {
            var seen = _all.Where(a => a.Field.Available?.Invoke() != false).ToList();
            Visibility = seen.Count > 0 ? Visibility.Visible : Visibility.Collapsed;
            if (!seen.Select(a => a.Cell).SequenceEqual(_seen))
            {
                _seen = seen.Select(a => a.Cell).ToList();
                _cells.Children.Clear();
                _cells.ColumnDefinitions.Clear();
                foreach (NumberCell cell in _seen)
                {
                    Grid.SetColumn(cell, _cells.ColumnDefinitions.Count);
                    _cells.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
                    _cells.Children.Add(cell);
                }
            }
            foreach (var (field, cell) in seen) cell.Unit = seen.Count < 3 || field.Unit.Length < 2 ? field.Unit : "";   // 三格并排时放不下 px
        }
        foreach (var (field, cell) in _all)
        {
            if (!_seen.Contains(cell)) continue;
            cell.IsEnabled = field.Enabled?.Invoke() != false;
            cell.Following = field.Following;
            cell.Show((double)field.Get());
        }
    }
}
