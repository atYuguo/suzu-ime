using SuzuSettings.Services;
using SuzuSettings.ViewModels;
using Xunit;

namespace SuzuSettings.Tests;

public class SceneGroupTests
{
    private static SceneDocument MakeScene()
    {
        SceneDocument doc = SceneDocument.Blank(new("horizontal", 15, 5, true, ""), "测试");
        doc.Add(ScenePartKind.Ring);
        doc.Add(ScenePartKind.Halo);
        doc.Add(ScenePartKind.Light);
        return doc;
    }

    [Fact]
    public void Document_group_operations_update_groups_and_outline()
    {
        SceneDocument doc = MakeScene();
        ScenePartId ring = doc.Parts.First(p => p.Kind == ScenePartKind.Ring);
        ScenePartId halo = doc.Parts.First(p => p.Kind == ScenePartKind.Halo);

        doc.AddGroup("光效");
        Assert.Contains("光效", doc.Groups);
        Assert.Contains(doc.OutlineRows, r => r.Kind == SceneOutlineRowKind.Group && r.Group == "光效" && r.Count == 0);

        doc.SetGroup(ring, "光效");
        doc.SetGroup(halo, "光效");
        Assert.Contains(doc.OutlineRows, r => r.Kind == SceneOutlineRowKind.Group && r.Group == "光效" && r.Count == 2);
        Assert.Contains(doc.OutlineRows, r => r.Kind == SceneOutlineRowKind.Part && r.Part == ring && r.Group == "光效");

        doc.RenameGroup("光效", "主光效");
        Assert.DoesNotContain("光效", doc.Groups);
        Assert.Contains("主光效", doc.Groups);
        Assert.Contains(doc.OutlineRows, r => r.Kind == SceneOutlineRowKind.Part && r.Part == ring && r.Group == "主光效");

        // 解散保留部件
        int partsBefore = doc.Parts.Count;
        doc.RemoveGroup("主光效", parts: false);
        Assert.Empty(doc.Groups);
        Assert.Equal(partsBefore, doc.Parts.Count);

        // 整组删除连部件一起删
        doc.AddGroup("待删");
        doc.SetGroup(ring, "待删");
        doc.RemoveGroup("待删", parts: true);
        Assert.Empty(doc.Groups);
        Assert.Equal(partsBefore - 1, doc.Parts.Count);
    }

    [Fact]
    public void OutlineDrop_resolves_group_into_and_row_halves()
    {
        var g = new SceneOutlineRow(SceneOutlineRowKind.Group, "光效", Count: 1);
        var p = new SceneOutlineRow(SceneOutlineRowKind.Part, "光效", new ScenePartId(ScenePartKind.Ring, 0));
        var box = new SceneOutlineRow(SceneOutlineRowKind.Box, "");
        var rows = new (SceneOutlineRow, double, double)[]
        {
            (g, 0, 26),
            (p, 26, 52),
            (box, 52, 72),
        };

        Assert.Equal(OutlineDrop.Top, OutlineDrop.At(-5, rows));
        Assert.Equal(OutlineDrop.Into("光效"), OutlineDrop.At(12, rows));
        Assert.Equal(OutlineDrop.Beside(p.Id, above: true), OutlineDrop.At(30, rows));
        Assert.Equal(OutlineDrop.Beside(p.Id, above: false), OutlineDrop.At(45, rows));
        Assert.Equal(OutlineDrop.Beside(box.Id, above: true), OutlineDrop.At(55, rows));
        Assert.Equal(OutlineDrop.Bottom, OutlineDrop.At(80, rows));
    }
}
