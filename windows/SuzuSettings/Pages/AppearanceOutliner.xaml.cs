using System.Collections.ObjectModel;
using System.ComponentModel;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using SuzuSettings.Models;
using SuzuSettings.Services;
using SuzuSettings.ViewModels;
using SuzuSettings.Views;
using Windows.ApplicationModel.DataTransfer;
using Windows.Foundation;
using Windows.System;
using Windows.UI;

namespace SuzuSettings.Pages;

/// <summary>按行的种类挑样子。</summary>
public sealed class OutlineTemplates : DataTemplateSelector
{
    public DataTemplate? Section { get; set; }
    public DataTemplate? Divider { get; set; }
    public DataTemplate? Hint { get; set; }
    public DataTemplate? Layer { get; set; }
    public DataTemplate? PartGroup { get; set; }

    protected override DataTemplate? SelectTemplateCore(object item) => (item as OutlineRow)?.Kind switch
    {
        OutlineRowKind.Section => Section,
        OutlineRowKind.Divider => Divider,
        OutlineRowKind.Hint => Hint,
        OutlineRowKind.PartGroup => PartGroup,
        _ => Layer,
    };

    protected override DataTemplate? SelectTemplateCore(object item, DependencyObject container) => SelectTemplateCore(item);
}

/// <summary>绘境左侧的场景大纲，由 <see cref="AppearancePage"/> 放置。与 Mac 的 StudioOutliner.swift 对应。</summary>
public sealed partial class AppearanceOutliner : UserControl
{
    // 每次切到绘境都会新建页面，收起了哪几组留到设置程序关闭
    private static readonly HashSet<CanvasElement> Collapsed = new() { CanvasElement.Decor };

    private readonly ObservableCollection<OutlineRow> _rows = new();
    private AppearanceViewModel? _vm;
    private bool _queued, _syncing, _dragging;
    private CanvasTarget? _shown, _pressed;
    private string? _renamingGroup;
    private IReadOnlyList<ScenePartId>? _dragParts;
    private OutlineDrop? _dropTarget;

    public AppearanceOutliner()
    {
        InitializeComponent();
        List.ItemsSource = _rows;
        List.AddHandler(PointerPressedEvent, new PointerEventHandler((_, _) => _pressed = _vm?.Selected), handledEventsToo: true);
        ActualThemeChanged += (_, _) => Queue();
    }

    // ---------------------------------------------------------------- 模板里用的换算

    public static string Chevron(bool expanded) => expanded ? "\uE70D" : "\uE76C";
    public static string FolderGlyph(bool expanded) => expanded ? "\uE838" : "\uE8B7";
    public static double GroupChevronOpacity(int count) => count > 0 ? 1 : 0.35;
    public static string ExpandName(bool expanded) => expanded ? "收起" : "展开";
    public static string Eye(bool shown) => shown ? "\uE7B3" : "\uED1A";
    public static double EyeOpacity(bool shown, bool selected, bool hovered) => !shown ? 0.95 : selected || hovered ? 0.85 : 0.25;
    public static double Dim(bool shown) => shown ? 1 : 0.5;
    public static Visibility HasText(string text) => text.Length > 0 ? Visibility.Visible : Visibility.Collapsed;
    public static Visibility NotVisible(bool flag) => flag ? Visibility.Collapsed : Visibility.Visible;
    public static Thickness IconMargin(double indent, bool hasKids) => new(hasKids ? 2 : 9 + indent, 0, 0, 0);
    public static Thickness LeftIndent(double indent) => new(indent, 0, 0, 0);
    public static Thickness DropLineMargin(double indent) => new(4 + indent, 0, 4, 0);
    public static Windows.UI.Text.FontWeight Weight(bool group, bool selected) =>
        group || selected ? Microsoft.UI.Text.FontWeights.Medium : Microsoft.UI.Text.FontWeights.Normal;

    // ---------------------------------------------------------------- 和视图模型同步

    public void Attach(AppearanceViewModel? vm)
    {
        _vm = vm;
        if (vm != null) vm.PropertyChanged += OnChanged;
        Sync();
    }

    public void Detach()
    {
        if (_vm != null) _vm.PropertyChanged -= OnChanged;
        _vm = null;
    }

    private void OnChanged(object? sender, PropertyChangedEventArgs e) => Queue();

    private void Queue()
    {
        if (_queued) return;
        _queued = DispatcherQueue.TryEnqueue(() =>
        {
            _queued = false;
            Sync();
        });
    }

    private string Query => Search.Text.Trim();

    private bool Matches(StructureItem item) => Query.Length == 0 || item.Name.Contains(Query, StringComparison.CurrentCultureIgnoreCase);

    private void Sync()
    {
        if (_vm is not { } vm || _dragging) return;   // 拖动途中列表归界面管
        CanvasTarget now = vm.Selected;
        if (_shown != now) Reveal(vm, now);
        Arrange(Wanted(vm));
        ElementTheme theme = ThemeBrushes.ThemeOf(this);
        foreach (OutlineRow row in _rows) Refresh(vm, row, now, theme);

        int parts = vm.OutlineRows.Count(r => r.Kind == SceneOutlineRowKind.Part);
        AddButton.IsEnabled = vm.CanChangeTheme;
        bool canDrag = Query.Length == 0 && vm.SceneEditable && parts > 0;
        List.CanDragItems = List.AllowDrop = canDrag;
        FootNote.Text = vm.SceneActive ? "上下拖动可调整前后或归组" : "添加部件后自动创建场景";
        FootCount.Text = parts > 0 ? $"{parts} 个部件" : "";
        ShowSelection();
        if (_shown == now) return;
        _shown = now;
        if (_rows.FirstOrDefault(r => r.Item is { IsDivider: false } i && i.Target == now) is { } at) List.ScrollIntoView(at);
    }

    /// <summary>在画布上选中收起来的图层或组内部件时展开它所在的组。选中组本身不算，不然收不起来。</summary>
    private static void Reveal(AppearanceViewModel vm, CanvasTarget target)
    {
        if (target.Element == CanvasElement.ScenePart)
        {
            string g = vm.GroupOf(target.Part);
            if (g.Length > 0) AppearanceViewModel.OpenPartGroups.Add(g);
            return;
        }
        CanvasElement? group = null;
        foreach (StructureItem item in vm.Structure)
        {
            if (item.IsGroup) group = item.Role;
            else if (item.Target == target && group is { } g) Collapsed.Remove(g);
        }
    }

    private List<OutlineRow> Wanted(AppearanceViewModel vm)
    {
        var rows = new List<OutlineRow>();
        bool searching = Query.Length > 0;
        StructureItem scene = vm.Structure.First(i => i.Role == CanvasElement.Scene);
        if (Matches(scene))
        {
            rows.Add(new(OutlineRowKind.Section, "环境与后期", "全局"));
            rows.Add(new(scene, false));
        }

        Dictionary<ScenePartId, StructureItem> partItems = vm.Structure
            .Where(i => i.Role == CanvasElement.ScenePart)
            .GroupBy(i => i.Part)
            .ToDictionary(g => g.Key, g => g.First());

        var partRows = new List<OutlineRow>();
        bool hasAnyPart = false;
        foreach (SceneOutlineRow r in vm.OutlineRows)
        {
            if (r.Kind == SceneOutlineRowKind.Part) hasAnyPart = true;
            if (searching)
            {
                if (r.Kind == SceneOutlineRowKind.Part && partItems.TryGetValue(r.Part, out StructureItem? item)
                    && (Matches(item) || r.Group.Contains(Query, StringComparison.CurrentCultureIgnoreCase)))
                {
                    partRows.Add(new OutlineRow(item, false) { OutlineId = r.Id, GroupName = r.Group, Indent = 0 });
                }
                continue;
            }
            if (r.Kind == SceneOutlineRowKind.Group)
            {
                bool open = AppearanceViewModel.OpenPartGroups.Contains(r.Group);
                partRows.Add(OutlineRow.ForPartGroup(r.Group, r.Count, open));
                continue;
            }
            if (r.Group.Length > 0 && !AppearanceViewModel.OpenPartGroups.Contains(r.Group)) continue;
            double indent = r.Group.Length > 0 ? 16 : 0;
            if (r.Kind == SceneOutlineRowKind.Box)
            {
                partRows.Add(new OutlineRow(new(CanvasElement.Overall, "候选框", "\uE737") { IsDivider = true }, false)
                {
                    OutlineId = r.Id, GroupName = r.Group, Indent = indent,
                });
            }
            else if (partItems.TryGetValue(r.Part, out StructureItem? item))
            {
                partRows.Add(new OutlineRow(item, false) { OutlineId = r.Id, GroupName = r.Group, Indent = indent });
            }
        }

        if (partRows.Count > 0 || !searching)
        {
            bool showNewGroup = !searching && vm.SceneEditable && hasAnyPart;
            rows.Add(new(OutlineRowKind.Section, "场景部件", showNewGroup ? "" : "前后顺序") { ShowNewGroup = showNewGroup });
        }
        if (partRows.Count == 0 && !searching) rows.Add(new(OutlineRowKind.Hint, "点击右上角「+ 添加」加入灯光、光环、贴图或 3D 模型。"));
        rows.AddRange(partRows);

        var elements = new List<OutlineRow>();
        foreach (StructureItem head in vm.Structure.Where(i => i.IsGroup && i.Role != CanvasElement.Scene))
        {
            List<StructureItem> kids = vm.Structure.SkipWhile(i => i != head).Skip(1).TakeWhile(i => !i.IsGroup).ToList();
            List<StructureItem> found = kids.Where(Matches).ToList();
            if (!Matches(head) && found.Count == 0) continue;
            bool open = searching || !Collapsed.Contains(head.Role);
            elements.Add(new(head, kids.Count > 0) { Expanded = open });
            if (open) elements.AddRange(found.Select(i => new OutlineRow(i, false) { Indent = 25 }));
        }
        if (elements.Count > 0) rows.Add(new(OutlineRowKind.Section, "候选框元素"));
        rows.AddRange(elements);
        return rows;
    }

    /// <summary>只动有变化的行，免得每次改动都重置滚动位置和焦点。</summary>
    private void Arrange(List<OutlineRow> want)
    {
        _syncing = true;
        try
        {
            var keep = want.Select(r => r.Key).ToHashSet();
            for (int i = _rows.Count - 1; i >= 0; i--) if (!keep.Contains(_rows[i].Key)) _rows.RemoveAt(i);
            for (int i = 0; i < want.Count; i++)
            {
                int at = i;
                while (at < _rows.Count && !_rows[at].Key.Equals(want[i].Key)) at++;
                if (at == _rows.Count) _rows.Insert(i, want[i]);
                else
                {
                    if (at != i) _rows.Move(at, i);
                    OutlineRow dst = _rows[i], src = want[i];
                    dst.Item = src.Item;
                    dst.Expanded = src.Expanded;
                    dst.PartCount = src.PartCount;
                    dst.Indent = src.Indent;
                    dst.Trailing = src.Trailing;
                    dst.ShowNewGroup = src.ShowNewGroup;
                }
            }
            while (_rows.Count > want.Count) _rows.RemoveAt(_rows.Count - 1);
        }
        finally { _syncing = false; }
    }

    private void Refresh(AppearanceViewModel vm, OutlineRow row, CanvasTarget now, ElementTheme theme)
    {
        if (row.Kind == OutlineRowKind.PartGroup)
        {
            bool open = AppearanceViewModel.OpenPartGroups.Contains(row.GroupName);
            bool holds = !open && now.Element == CanvasElement.ScenePart && vm.GroupOf(now.Part) == row.GroupName;
            row.Expanded = open;
            row.HoldsSelected = holds;
            row.IsRenaming = _renamingGroup == row.GroupName;
            row.IconBrush = ThemeBrushes.Get(holds ? "StudioAccentBrush" : "TextFillColorSecondaryBrush", theme);
            return;
        }
        if (row.Item is not { IsDivider: false } item) return;
        row.Shown = item.Shown;
        row.EyeName = item.EyeName;
        row.Selected = item.Target == now || (item.Role == CanvasElement.ScenePart && vm.SelectedParts.Contains(item.Part));
        row.Badge = item.Role switch
        {
            CanvasElement.Scene => vm.SceneActive ? "场景" : "未启用",
            CanvasElement.ScenePart => item.Part.Kind == ScenePartKind.Model ? "3D" : SceneDocument.KindName(item.Part.Kind),
            CanvasElement.Base => vm.BorderInUse switch { BorderKind.Line => "线条", BorderKind.Solid => "实体", BorderKind.Image => "贴图", _ => "" },
            _ => item is { IsGroup: true, Shown: false } ? "已隐藏" : "",
        };
        row.IconBrush = row.Selected ? ThemeBrushes.Get("StudioAccentBrush", theme) : Tint(item, theme);
    }

    private static Brush Tint(StructureItem item, ElementTheme theme)
    {
        uint color = item.Role == CanvasElement.Scene ? 0xFF9F0A : item.Part.Kind switch
        {
            ScenePartKind.Light => 0xF5BA63,
            ScenePartKind.Ring => 0xF0BF70,
            ScenePartKind.Halo => 0xC7A6FA,
            ScenePartKind.Sprite => 0x59D1E8,
            ScenePartKind.Particles => 0xFA9EB8,
            _ => 0u,
        };
        if (color != 0) return new SolidColorBrush(Color.FromArgb(0xFF, (byte)(color >> 16), (byte)(color >> 8), (byte)color));
        return ThemeBrushes.Get(item.Part.Kind == ScenePartKind.Model ? "StudioAccentBrush" : "TextFillColorSecondaryBrush", theme);
    }

    // ---------------------------------------------------------------- 选中

    /// <summary>让列表亮着的行和视图模型一致。</summary>
    private void ShowSelection()
    {
        if (_syncing) return;
        List<OutlineRow> want = _rows.Where(r => r is { Kind: OutlineRowKind.Layer, Selected: true }).ToList();
        if (want.Count == List.SelectedItems.Count && want.All(List.SelectedItems.Contains)) return;
        _syncing = true;
        try
        {
            List.SelectedItems.Clear();
            foreach (OutlineRow row in want) List.SelectedItems.Add(row);
        }
        finally { _syncing = false; }
    }

    /// <summary>单击选一个，按住 Shift 选一段，按住 Ctrl 逐个加减。</summary>
    private void List_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_syncing || _dragging || _vm is not { } vm) return;
        List<OutlineRow> rows = List.SelectedItems.OfType<OutlineRow>().Where(r => r.Kind == OutlineRowKind.Layer).ToList();
        if (rows.Count > 0)
        {
            OutlineRow latest = e.AddedItems.OfType<OutlineRow>().LastOrDefault(r => r.Kind == OutlineRowKind.Layer) ?? rows[^1];
            vm.SelectLayers(rows.Select(r => r.Item!.Target), latest.Item!.Target);
        }
        Queue();   // 列表报完这次变化才能再改它
    }

    /// <summary>再点一次已经选中的组，展开或收起。</summary>
    private void List_ItemClick(object sender, ItemClickEventArgs e)
    {
        if (e.ClickedItem is OutlineRow { HasKids: true, Item: { } item } row && _pressed == item.Target) Toggle(row);
        _pressed = null;
    }

    private void List_KeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key is not (VirtualKey.Left or VirtualKey.Right) || (e.OriginalSource as ListViewItem)?.Content is not OutlineRow { HasKids: true } row) return;
        if (row.Expanded == (e.Key == VirtualKey.Left)) Toggle(row);
        e.Handled = true;
    }

    private void Expand_Click(object sender, RoutedEventArgs e)
    {
        if (sender is FrameworkElement { Tag: OutlineRow row }) Toggle(row);
    }

    private void Toggle(OutlineRow row)
    {
        if (Query.Length > 0 || row.Item is not { } item) return;
        if (!Collapsed.Remove(item.Role)) Collapsed.Add(item.Role);
        Queue();
    }

    private void Search_TextChanged(object sender, TextChangedEventArgs e) => Queue();

    private void Eye_Click(object sender, RoutedEventArgs e)
    {
        if (sender is FrameworkElement { Tag: OutlineRow { Item: { } item } } && (item.Role != CanvasElement.ScenePart || _vm?.SceneEditable == true)) item.Toggle();
    }

    private static void Hover(object sender, bool on)
    {
        if (sender is FrameworkElement { Tag: OutlineRow row }) row.Hovered = on;
    }

    private void Row_PointerEntered(object sender, PointerRoutedEventArgs e) => Hover(sender, true);
    private void Row_PointerExited(object sender, PointerRoutedEventArgs e) => Hover(sender, false);
    private void Row_GotFocus(object sender, RoutedEventArgs e) => Hover(sender, true);
    private void Row_LostFocus(object sender, RoutedEventArgs e) => Hover(sender, false);

    /// <summary>右键（或菜单键）先选中这一行，再弹出它的菜单；它在选中的几行里时，菜单对这几行都有效。</summary>
    private void List_ContextRequested(UIElement sender, ContextRequestedEventArgs e)
    {
        object? row = e.OriginalSource is ListViewItem container ? container.Content : (e.OriginalSource as FrameworkElement)?.DataContext;
        if (_vm is not { } vm) return;
        if (row is OutlineRow { Kind: OutlineRowKind.PartGroup } groupRow)
        {
            e.Handled = true;
            if (LayerMenu.CreateGroupMenu(vm, groupRow.GroupName, groupRow.PartCount, () => StartRenameGroup(groupRow.GroupName)) is not { } gmenu) return;
            if (e.TryGetPosition(sender, out Point gat)) gmenu.ShowAt(sender, gat);
            else gmenu.ShowAt((FrameworkElement)e.OriginalSource);
            return;
        }
        if (row is not OutlineRow { Kind: OutlineRowKind.Layer, Item: { } item }) return;
        e.Handled = true;
        if (vm.SelectedParts.Count < 2 || !vm.SelectedParts.Contains(item.Part)) vm.Select(item.Target);
        if (LayerMenu.Create(vm, item.Target, StartNewGroup) is not { } menu) return;
        if (e.TryGetPosition(sender, out Point at)) menu.ShowAt(sender, at);
        else menu.ShowAt((FrameworkElement)e.OriginalSource);
    }

    /// <summary>段标题、提示和分界线不能选，也不响应点击；分组标题行可点击折叠和右键。</summary>
    private void List_ContainerChanging(ListViewBase sender, ContainerContentChangingEventArgs args)
    {
        if (args.Item is OutlineRow row) args.ItemContainer.IsEnabled = row.Kind is OutlineRowKind.Layer or OutlineRowKind.PartGroup;
    }

    // ---------------------------------------------------------------- 分组：新建、折叠、行内重命名

    private void NewGroup_Click(object sender, RoutedEventArgs e)
    {
        if (_vm is not { } vm) return;
        IReadOnlyList<ScenePartId> picked = vm.SelectedParts.Count > 1
            ? vm.OutlineRows.Where(r => r.Kind == SceneOutlineRowKind.Part && vm.SelectedParts.Contains(r.Part)).Select(r => r.Part).ToList()
            : Array.Empty<ScenePartId>();
        StartNewGroup(picked);
    }

    private void StartNewGroup(IReadOnlyList<ScenePartId> parts)
    {
        if (_vm is not { } vm) return;
        if (vm.NewGroup(parts) is { } name) StartRenameGroup(name);
    }

    private void StartRenameGroup(string name)
    {
        _renamingGroup = name;
        Sync();
        DispatcherQueue.TryEnqueue(() =>
        {
            if (_renamingGroup != name) return;
            OutlineRow? row = _rows.FirstOrDefault(r => r.Kind == OutlineRowKind.PartGroup && r.GroupName == name);
            if (row == null || List.ContainerFromItem(row) is not DependencyObject container) return;
            if (FindDescendant<TextBox>(container) is { } box)
            {
                box.Text = name;
                box.Focus(FocusState.Programmatic);
                box.SelectAll();
            }
        });
    }

    private static T? FindDescendant<T>(DependencyObject root) where T : DependencyObject
    {
        for (int i = 0, n = VisualTreeHelper.GetChildrenCount(root); i < n; i++)
        {
            DependencyObject child = VisualTreeHelper.GetChild(root, i);
            if (child is T hit) return hit;
            if (FindDescendant<T>(child) is { } nested) return nested;
        }
        return null;
    }

    private void PartGroup_Tapped(object sender, TappedRoutedEventArgs e)
    {
        if (sender is not FrameworkElement { Tag: OutlineRow { Kind: OutlineRowKind.PartGroup } row } || row.IsRenaming) return;
        if (!AppearanceViewModel.OpenPartGroups.Remove(row.GroupName)) AppearanceViewModel.OpenPartGroups.Add(row.GroupName);
        Queue();
    }

    private void RenameBox_Loaded(object sender, RoutedEventArgs e)
    {
        if (sender is TextBox box && box.Visibility == Visibility.Visible)
        {
            DispatcherQueue.TryEnqueue(() =>
            {
                if (box.Visibility != Visibility.Visible) return;
                box.Focus(FocusState.Programmatic);
                box.SelectAll();
            });
        }
    }

    private void RenameBox_KeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (sender is not TextBox box) return;
        if (e.Key == VirtualKey.Enter)
        {
            CommitRename(box);
            e.Handled = true;
        }
        else if (e.Key == VirtualKey.Escape)
        {
            _renamingGroup = null;
            Queue();
            e.Handled = true;
        }
    }

    private void RenameBox_LostFocus(object sender, RoutedEventArgs e)
    {
        if (sender is TextBox box) CommitRename(box);
    }

    private void CommitRename(TextBox box)
    {
        if (_renamingGroup is not { } oldName) return;
        _renamingGroup = null;
        _vm?.RenameGroup(oldName, box.Text);
        Queue();
    }

    // ---------------------------------------------------------------- 拖放归组与改前后

    private void List_DragStarting(object sender, DragItemsStartingEventArgs e)
    {
        if (_vm is not { } vm || _renamingGroup != null || Query.Length > 0 || !vm.SceneEditable)
        {
            e.Cancel = true;
            return;
        }
        List<ScenePartId> dragged = e.Items.OfType<OutlineRow>()
            .Where(r => r.Kind == OutlineRowKind.Layer && r.Item?.Role == CanvasElement.ScenePart)
            .Select(r => r.Item!.Part)
            .Distinct()
            .ToList();
        if (dragged.Count == 0)
        {
            e.Cancel = true;
            return;
        }
        // 如果拖的是多选中的某一项，按大纲顺序把全部选中的部件一起带着走
        if (dragged.Count == 1 && vm.SelectedParts.Count > 1 && vm.SelectedParts.Contains(dragged[0]))
        {
            dragged = vm.OutlineRows.Where(r => r.Kind == SceneOutlineRowKind.Part && vm.SelectedParts.Contains(r.Part)).Select(r => r.Part).ToList();
        }
        _dragParts = dragged;
        _dragging = true;
        _dropTarget = null;
        e.Data.RequestedOperation = DataPackageOperation.Move;
        e.Data.SetText("suzu-parts");
    }

    private void List_DragOver(object sender, DragEventArgs e)
    {
        if (!_dragging || _dragParts == null || _vm is not { } vm) return;
        Point pt = e.GetPosition(List);
        if (pt.X < -24 || pt.X > List.ActualWidth + 24)
        {
            e.AcceptedOperation = DataPackageOperation.None;
            SetDropVisual(null);
            return;
        }

        // 靠近列表上下边缘时顺带滚动
        if (FindScrollViewer(List) is { } sv)
        {
            if (pt.Y < 24 && sv.VerticalOffset > 0) sv.ChangeView(null, Math.Max(0, sv.VerticalOffset - 24), null, true);
            else if (pt.Y > List.ActualHeight - 24) sv.ChangeView(null, sv.VerticalOffset + 24, null, true);
        }

        var frames = new List<(SceneOutlineRow Row, double Top, double Bottom)>();
        Dictionary<string, SceneOutlineRow> byId = vm.OutlineRows.ToDictionary(r => r.Id, r => r);
        foreach (OutlineRow row in _rows)
        {
            if (row.OutlineId.Length == 0 || !byId.TryGetValue(row.OutlineId, out SceneOutlineRow spec)) continue;
            if (List.ContainerFromItem(row) is not FrameworkElement container || container.ActualHeight <= 0) continue;
            Point topLeft = container.TransformToVisual(List).TransformPoint(new Point(0, 0));
            frames.Add((spec, topLeft.Y, topLeft.Y + container.ActualHeight));
        }

        OutlineDrop? drop = OutlineDrop.At(pt.Y, frames);
        _dropTarget = drop;
        SetDropVisual(drop);
        e.AcceptedOperation = drop.HasValue ? DataPackageOperation.Move : DataPackageOperation.None;
        e.DragUIOverride.IsCaptionVisible = false;
        e.DragUIOverride.IsGlyphVisible = false;
    }

    private void List_DragLeave(object sender, DragEventArgs e)
    {
        _dropTarget = null;
        SetDropVisual(null);
    }

    private void List_Drop(object sender, DragEventArgs e)
    {
        OutlineDrop? drop = _dropTarget;
        IReadOnlyList<ScenePartId>? parts = _dragParts;
        EndDrag();
        if (_vm is { } vm && parts != null && drop is { } target) vm.DropParts(parts, target);
        Sync();
    }

    private void List_DragCompleted(ListViewBase sender, DragItemsCompletedEventArgs e)
    {
        EndDrag();
        Sync();
    }

    private void EndDrag()
    {
        _dragging = false;
        _dragParts = null;
        _dropTarget = null;
        SetDropVisual(null);
    }

    private void SetDropVisual(OutlineDrop? drop)
    {
        OutlineRow? firstPart = null, lastPart = null;
        foreach (OutlineRow row in _rows)
        {
            if (row.OutlineId.Length == 0) continue;
            firstPart ??= row;
            lastPart = row;
        }
        foreach (OutlineRow row in _rows)
        {
            row.IsDropTarget = drop is { Kind: OutlineDropKind.Into } d && row.Kind == OutlineRowKind.PartGroup && row.GroupName == d.Target;
            row.DropLineTop = (drop is { Kind: OutlineDropKind.Beside, Above: true } bt && row.OutlineId == bt.Target)
                || (drop is { Kind: OutlineDropKind.Top } && row == firstPart);
            row.DropLineBottom = (drop is { Kind: OutlineDropKind.Beside, Above: false } bb && row.OutlineId == bb.Target)
                || (drop is { Kind: OutlineDropKind.Bottom } && row == lastPart);
        }
    }

    private static ScrollViewer? FindScrollViewer(DependencyObject root)
    {
        for (int i = 0, n = VisualTreeHelper.GetChildrenCount(root); i < n; i++)
        {
            DependencyObject child = VisualTreeHelper.GetChild(root, i);
            if (child is ScrollViewer sv) return sv;
            if (FindScrollViewer(child) is { } nested) return nested;
        }
        return null;
    }

    // ---------------------------------------------------------------- 添加

    private void AddPart_Click(object sender, RoutedEventArgs e)
    {
        if (sender is FrameworkElement { Tag: string kind }) _vm?.AddPart(Enum.Parse<ScenePartKind>(kind));
    }

    private void AddParticles_Click(object sender, RoutedEventArgs e)
    {
        if (sender is FrameworkElement { Tag: string preset }) _vm?.AddParticles(preset);
    }

    private void AddModel_Click(object sender, RoutedEventArgs e)
    {
        if (sender is MenuFlyoutItem { Tag: string file } item) _vm?.AddModel(file, item.Text);
    }

    private async void ImportSprite_Click(object sender, RoutedEventArgs e) => await RunAsync("贴图没有导入", async vm =>
    {
        if (await AppearanceDecorForm.PickImageAsync() is string path) await vm.ImportSpriteAsync(path);
    });

    private async void ImportModel_Click(object sender, RoutedEventArgs e) => await RunAsync("模型没有导入", async vm =>
    {
        if (WindowPickerService.Shared is { } pickers && await pickers.PickModelAsync() is string path) await vm.ImportModelAsync(path, NativePreviewRenderer.CheckModel);
    });

    private async void Add_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not FrameworkElement { Tag: string tag }) return;
        await RunAsync("添加失败", async vm =>
        {
            if (await AppearanceDecorForm.PickImageAsync() is string path) await vm.AddImageAsync(Enum.Parse<CanvasElement>(tag), path);
        });
    }

    private async Task RunAsync(string failed, Func<AppearanceViewModel, Task> action)
    {
        if (_vm is not { } vm) return;
        try
        {
            await action(vm);
        }
        catch (Exception ex)
        {
            ErrorLog.Write(nameof(AppearanceOutliner), ex);
            vm.ReportError(failed, ex.Message);
        }
    }
}
