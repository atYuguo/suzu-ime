using CommunityToolkit.Mvvm.ComponentModel;
using Microsoft.UI.Xaml.Media;
using SuzuSettings.Services;
using SuzuSettings.ViewModels;

namespace SuzuSettings.Views;

public enum OutlineRowKind { Section, Layer, PartGroup, Divider, Hint }

/// <summary>场景大纲里的一行：段标题、图层、部件分组、候选框分界线，或者一句提示。</summary>
public sealed partial class OutlineRow : ObservableObject
{
    public OutlineRow(OutlineRowKind kind, string name, string trailing = "")
    {
        Kind = kind;
        Name = name;
        Trailing = trailing;
    }

    public OutlineRow(StructureItem item, bool hasKids)
    {
        Kind = item.IsDivider ? OutlineRowKind.Divider : OutlineRowKind.Layer;
        Item = item;
        Name = item.Name;
        HasKids = hasKids;
    }

    public static OutlineRow ForPartGroup(string groupName, int count, bool expanded) =>
        new(OutlineRowKind.PartGroup, groupName)
        {
            GroupName = groupName,
            PartCount = count,
            Expanded = expanded,
            OutlineId = "group:" + groupName,
        };

    public OutlineRowKind Kind { get; }
    public string Name { get; }

    /// <summary>段标题右边的小字。</summary>
    [ObservableProperty]
    private string _trailing = "";

    /// <summary>段标题是否显示“新建分组”按钮。</summary>
    [ObservableProperty]
    private bool _showNewGroup;

    /// <summary>图层才有。部件变了会换成新的一份，行还是这一行。</summary>
    public StructureItem? Item { get; set; }

    /// <summary>场景部件段里的行编号（对应 SceneOutlineRow.Id），拖放时用来判断落点。</summary>
    public string OutlineId { get; init; } = "";

    /// <summary>部件所在的组名，或分组标题行自己的组名。</summary>
    public string GroupName { get; init; } = "";

    /// <summary>分组里的部件数量。</summary>
    [ObservableProperty]
    private int _partCount;

    /// <summary>候选框、候选词这样能展开的。场景在大纲里单独成段，不算。</summary>
    public bool HasKids { get; }

    /// <summary>认出两次列出来的是不是同一行。</summary>
    public object Key => Kind == OutlineRowKind.PartGroup
        ? (Kind, GroupName)
        : (Kind, Name, Item?.Role, Item?.Part, Item?.IsGroup, OutlineId);

    public string Glyph => Item?.Glyph ?? "";
    public bool CanHide => Item?.CanHide == true;
    public bool IsGroup => Item?.IsGroup == true;

    /// <summary>候选框的子元素或组内部件往里缩。</summary>
    [ObservableProperty]
    private double _indent;

    [ObservableProperty]
    private bool _expanded;

    [ObservableProperty]
    private string _badge = "";

    [ObservableProperty]
    private bool _shown = true;

    [ObservableProperty]
    private string _eyeName = "";

    /// <summary>选中，或鼠标、键盘焦点在这一行：眼睛显示得清楚些。</summary>
    [ObservableProperty]
    private bool _selected;

    [ObservableProperty]
    private bool _hovered;

    /// <summary>收起的分组里包含当前选中的部件。</summary>
    [ObservableProperty]
    private bool _holdsSelected;

    /// <summary>拖放悬停在这个分组标题行上。</summary>
    [ObservableProperty]
    private bool _isDropTarget;

    /// <summary>拖放落点在这行上方或下方。</summary>
    [ObservableProperty]
    private bool _dropLineTop;

    [ObservableProperty]
    private bool _dropLineBottom;

    /// <summary>正在行内重命名这个分组。</summary>
    [ObservableProperty]
    private bool _isRenaming;

    [ObservableProperty]
    private Brush? _iconBrush;

    public override string ToString() => Name;
}
