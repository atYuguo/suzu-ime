using Microsoft.UI.Xaml.Controls;
using SuzuSettings.Services;
using SuzuSettings.ViewModels;

namespace SuzuSettings.Views;

/// <summary>一个图层的右键菜单，图层列表和画布共用。没有能做的事时为空。</summary>
public static class LayerMenu
{
    private const string DeleteKey = "Backspace";

    public static MenuFlyout? Create(AppearanceViewModel vm, CanvasTarget target, Action<IReadOnlyList<ScenePartId>>? onNewGroup = null)
    {
        if (!vm.CanChangeTheme || vm.Structure.FirstOrDefault(i => i.Target == target) is not { } item) return null;
        var menu = new MenuFlyout();
        void Add(string text, string glyph, Action run, string keys = "", bool enabled = true)
        {
            var entry = new MenuFlyoutItem { Text = text, Icon = new FontIcon { Glyph = glyph }, KeyboardAcceleratorTextOverride = keys, IsEnabled = enabled };
            entry.Click += (_, _) => run();
            menu.Items.Add(entry);
        }

        void AddGroupActions(IReadOnlyList<ScenePartId> groupParts)
        {
            if (!vm.SceneEditable) return;
            menu.Items.Add(new MenuFlyoutSeparator());
            string newText = groupParts.Count > 1 ? $"用 {groupParts.Count} 个部件新建分组" : "新建分组";
            Add(newText, "\uE8F4", () =>
            {
                if (onNewGroup != null) onNewGroup(groupParts);
                else vm.NewGroup(groupParts);
            });
            if (vm.PartGroups.Count > 0)
            {
                var sub = new MenuFlyoutSubItem { Text = "移入分组", Icon = new FontIcon { Glyph = "\uE8B7" } };
                foreach (string g in vm.PartGroups)
                {
                    string targetGroup = g;
                    var gi = new MenuFlyoutItem
                    {
                        Text = targetGroup,
                        IsEnabled = !groupParts.All(p => vm.GroupOf(p) == targetGroup),
                    };
                    gi.Click += (_, _) => vm.MovePartsToGroup(groupParts, targetGroup);
                    sub.Items.Add(gi);
                }
                menu.Items.Add(sub);
            }
            if (groupParts.Any(p => vm.GroupOf(p).Length > 0))
            {
                Add("移出分组", "\uE838", () => vm.MovePartsToGroup(groupParts, ""));
            }
        }

        if (vm.SelectedParts is { Count: > 1 } parts && parts.Contains(target.Part))
        {
            bool hidden = vm.Structure.Where(i => parts.Contains(i.Part)).All(i => !i.Shown);
            Add(hidden ? "显示" : "隐藏", hidden ? "\uE7B3" : "\uED1A", () => vm.ShowSelectedParts(hidden));
            AddGroupActions(parts);
            menu.Items.Add(new MenuFlyoutSeparator());
            Add($"删除 {parts.Count} 个图层", "\uE74D", vm.DeletePart, DeleteKey);
            return menu;
        }
        if (item.CanHide) Add(item.Shown ? "隐藏" : "显示", item.Shown ? "\uED1A" : "\uE7B3", item.Toggle);
        if (target.Element == CanvasElement.ScenePart)
        {
            if (item.CanDrag)
            {
                void Move(string text, string glyph, LayerMove to) =>
                    Add(text, glyph, () => vm.MoveLayer(target.Part, to), enabled: vm.CanMoveLayer(target.Part, to));
                menu.Items.Add(new MenuFlyoutSeparator());
                Move("置于顶层", "\uE898", LayerMove.Front);
                Move("上移一层", "\uE70E", LayerMove.Forward);
                Move("下移一层", "\uE70D", LayerMove.Backward);
                Move("置于底层", "\uE896", LayerMove.Back);
                menu.Items.Add(new MenuFlyoutSeparator());
            }
            Add("复制", "\uE8C8", vm.DuplicatePart, "Ctrl+D");
            AddGroupActions(new[] { target.Part });
            menu.Items.Add(new MenuFlyoutSeparator());
            Add("删除", "\uE74D", vm.DeletePart, DeleteKey);
        }
        return menu.Items.Count > 0 ? menu : null;
    }

    /// <summary>部件分组标题行的右键菜单。</summary>
    public static MenuFlyout? CreateGroupMenu(AppearanceViewModel vm, string groupName, int count, Action onRename)
    {
        if (!vm.SceneEditable) return null;
        var menu = new MenuFlyout();
        void Add(string text, string glyph, Action run, bool enabled = true)
        {
            var entry = new MenuFlyoutItem { Text = text, Icon = new FontIcon { Glyph = glyph }, IsEnabled = enabled };
            entry.Click += (_, _) => run();
            menu.Items.Add(entry);
        }
        Add("重命名", "\uE8AC", onRename);
        Add("解散分组", "\uE838", () => vm.RemoveGroup(groupName, parts: false));
        menu.Items.Add(new MenuFlyoutSeparator());
        Add("删除分组和部件", "\uE74D", () => vm.RemoveGroup(groupName, parts: true), enabled: count > 0);
        return menu;
    }
}
