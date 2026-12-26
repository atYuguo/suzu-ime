using SuzuSettings.Services;
using SuzuSettings.ViewModels;
using Xunit;

namespace SuzuSettings.Tests;

// 设备同步（ime-201）：服务端状态解析与“同步与迁移”页的视图模型
public sealed class SyncTests
{
    private const string StateJson = """
        {"id":"sz01","name":"ORION-PC","peers":[
          {"id":"sz02","name":"Mac","platform":"macos","userdb":true,"cold":false,"recent":true,"role":"host","config":true,
           "paired_ms":1,"last_ms":0,"last_ok":false,"last_error":""}],
         "nearby":[{"id":"sz03","name":"Pixel","platform":"android"},{"id":"sz02","name":"Mac","platform":"macos"}],
         "busy":["sz02"],"pairing":false,"searching":true,"bluetooth":"off","visible":false,"nearby_on":true,
         "notices":[{"seq":1,"peer":"sz02","ok":true,"text":"","pair":false}],
         "prompt":{"peer":"sz03","name":"Pixel","platform":"android","code":"042137","incoming":true,"role":"client"}}
        """;

    [Fact]
    public void ParsesServerState()
    {
        SyncState? s = SyncJson.Parse(StateJson);
        Assert.NotNull(s);
        Assert.Equal("ORION-PC", s!.Name);
        SyncPeer p = Assert.Single(s.Peers);
        Assert.True(p.Host);
        Assert.False(p.Cold);
        Assert.False(p.Mapping);
        Assert.DoesNotContain("候选映射", SyncViewModel.OptionsSummary(p));
        SyncPeer enabled = Assert.Single(SyncJson.Parse(StateJson.Replace("\"recent\":true", "\"recent\":true,\"mapping\":true"))!.Peers);
        Assert.True(enabled.Mapping);
        Assert.Contains("候选映射", SyncViewModel.OptionsSummary(enabled));
        Assert.False(SyncJson.Parse("{}")!.NearbyOn);
        Assert.Equal(new[] { "Mac", "Pixel" }, s.Nearby.Select(n => n.Name));   // 按名称排序
        Assert.Contains("sz02", s.Busy);
        Assert.True(s.Searching && s.NearbyOn && !s.Pairing);
        Assert.True(s.BluetoothOff && !s.BluetoothOn);
        Assert.True(!s.Visible && !s.HiddenFromWindows);   // 蓝牙关着时只提示打开
        Assert.True((s with { Bluetooth = "on" }).HiddenFromWindows);
        Assert.NotNull(s.Prompt);
        Assert.False(s.Prompt!.Host);
        Assert.Equal("042137", s.Prompt.Code);
        Assert.Null(SyncJson.Parse("not json"));
        Assert.Null(SyncJson.Parse("[]"));
        Assert.Equal("对方不在附近", SyncJson.Error("{\"error\":\"对方不在附近\"}"));
    }

    [Fact]
    public async Task LanIsIndependentAndDiscoveryRequiresItsOwnConsent()
    {
        Assert.False(SyncJson.Parse(StateJson)!.Lan.On);
        Assert.Empty(SyncJson.Parse("""{"lan":{"discover":true,"found":["192.168.1.10"]}}""")!.Lan.Found);
        Assert.Empty(SyncJson.Parse("""{"lan":{"on":true,"found":["192.168.1.10"]}}""")!.Lan.Found);
        const string state = """
            {"lan":{"on":true,"discover":true,"addresses":["192.168.1.11"],"found":["192.168.1.10"]},
             "nearby":[{"id":"sz02","name":"Mac","platform":"macos","lan":true}]}
            """;
        var fake = new FakeSync { Reply = _ => new(true, SyncJson.Parse(state), "", false) };
        var vm = new SyncViewModel(fake);
        int changes = 0;
        vm.StateChanged += (_, _) => changes++;
        await vm.AppearAsync();
        Assert.False(vm.State.NearbyOn);
        Assert.True(vm.State.Lan.On && vm.State.Lan.Discover);
        Assert.True(Assert.Single(vm.State.Nearby).Lan);
        Assert.Equal("192.168.1.11", Assert.Single(vm.State.Lan.Addresses));
        Assert.Equal("192.168.1.10", Assert.Single(vm.State.Lan.Found));
        await vm.SetLanAsync(true);
        Assert.Equal(("sync.lan", (string?)null, (bool?)true, (string?)null), fake.Calls[^1]);
        await vm.DiscoverLanAsync(false);
        Assert.Equal(("sync.lan_discover", (string?)null, (bool?)false, (string?)null), fake.Calls[^1]);
        await vm.ConnectLanAsync(" 192.168.1.10 ");
        Assert.Equal(("sync.lan_connect", "192.168.1.10", (bool?)null, (string?)null), fake.Calls[^1]);
        Assert.Equal(1, changes);
        fake.Reply = _ => new(true, SyncJson.Parse(state.Replace("1.10", "1.12")), "", false);
        await vm.RefreshAsync();
        Assert.Equal(2, changes);
        await vm.LeaveAsync();
        await vm.SetLanAsync(true);
        Assert.Equal("sync.leave", fake.Calls[^1].Action);
        Assert.False(vm.State.Lan.On);
        Assert.Empty(vm.State.Lan.Found);
    }

    [Fact]
    public async Task LeavingCancelsQueuedLanAuthorization()
    {
        var fake = new FakeSync { Pending = new(TaskCreationOptions.RunContinuationsAsynchronously) };
        var vm = new SyncViewModel(fake);
        Task opening = vm.AppearAsync();
        Task enable = vm.SetLanAsync(true);
        Task leaving = vm.LeaveAsync();
        fake.Pending.SetResult(fake.Reply("sync.state"));
        await Task.WhenAll(opening, enable, leaving);
        Assert.Equal(new[] { "sync.state", "sync.leave" }, fake.Calls.Select(c => c.Action));
        Assert.False(vm.State.Lan.On);
    }

    [Fact]
    public void TextHelpers()
    {
        var p = new SyncPeer("sz02", "Mac", "macos", true, true, false, false, false, true, 0, false, "");
        DateTimeOffset now = DateTimeOffset.FromUnixTimeMilliseconds(10_000_000);
        Assert.Equal("还没有同步过 · 不在附近", SyncViewModel.StatusText(p, isLinked: false, now));
        Assert.Equal("还没有同步过 · 已连接", SyncViewModel.StatusText(p, isLinked: true, now));
        var ok = p with { LastMs = 10_000_000 - 5 * 60_000, LastOk = true };
        Assert.Equal("上次同步：5 分钟前 · 不在附近", SyncViewModel.StatusText(ok, false, now));
        var bad = p with { LastMs = 10_000_000 - 1000, LastOk = false, LastError = "连不上对方" };
        Assert.Equal("上次同步失败：连不上对方 · 已连接", SyncViewModel.StatusText(bad, true, now));
        // 连接方不显示“配置”
        Assert.Equal("词频、小黑屋", SyncViewModel.OptionsSummary(p));
        Assert.Equal("词频、小黑屋、配置", SyncViewModel.OptionsSummary(p with { Host = true }));
        Assert.Equal("未开启同步项", SyncViewModel.OptionsSummary(p with { Userdb = false, Cold = false }));
        Assert.Equal("042 137", SyncViewModel.FormatCode("042137"));
        Assert.Equal("同步失败：x", SyncViewModel.NoticeText(new SyncNotice(1, "", false, "x", false)));
        Assert.Equal("配对没有完成：x", SyncViewModel.NoticeText(new SyncNotice(1, "", false, "x", true)));
    }

    private sealed class FakeSync : ISyncService
    {
        public readonly List<(string Action, string? Peer, bool? Accept, string? Prefs)> Calls = new();
        public TaskCompletionSource<SyncReply>? Pending;
        public Func<string, SyncReply> Reply = _ => new SyncReply(true, SyncJson.Parse(StateJson), "", false);

        public Task<SyncReply> InvokeAsync(string action, string? peer = null, bool? accept = null, string? prefs = null)
        {
            Calls.Add((action, peer, accept, prefs));
            return Pending?.Task ?? Task.FromResult(Reply(action));
        }
    }

    [Fact]
    public async Task Leaving_waits_for_an_in_flight_poll_and_stops_future_polls()
    {
        var fake = new FakeSync { Pending = new(TaskCreationOptions.RunContinuationsAsynchronously) };
        var vm = new SyncViewModel(fake);
        Task opening = vm.AppearAsync();
        Task leaving = vm.LeaveAsync();
        await vm.RefreshAsync();
        Assert.Single(fake.Calls);
        fake.Pending.SetResult(fake.Reply("sync.state"));
        await Task.WhenAll(opening, leaving);
        await vm.RefreshAsync();
        Assert.Equal(new[] { "sync.state", "sync.leave" }, fake.Calls.Select(call => call.Action));
        await vm.AppearAsync();
        Assert.Equal("sync.state", fake.Calls[^1].Action);
    }

    [Fact]
    public async Task Reopening_ignores_the_previous_visit_and_fetches_fresh_state()
    {
        var fake = new FakeSync();
        var vm = new SyncViewModel(fake);
        await vm.AppearAsync();
        Assert.NotNull(vm.State.Prompt);
        var pending = new TaskCompletionSource<SyncReply>(TaskCreationOptions.RunContinuationsAsynchronously);
        fake.Pending = pending;
        Task poll = vm.RefreshAsync();
        Task leave = vm.LeaveAsync();
        bool cleared = vm.State.Prompt == null && vm.State.Nearby.Count == 0;
        Task lateClick = vm.SetNearbyAsync(true);
        Task reopened = vm.AppearAsync();
        fake.Pending = null;
        fake.Reply = _ => new SyncReply(true, SyncState.Empty, "", false);
        pending.SetResult(new SyncReply(true, SyncJson.Parse(StateJson), "", false));
        await Task.WhenAll(poll, leave, lateClick, reopened);
        Assert.True(cleared);
        Assert.Equal(new[] { "sync.state", "sync.state", "sync.leave", "sync.state" }, fake.Calls.Select(x => x.Action));
        Assert.Null(vm.State.Prompt);
        Assert.Empty(vm.State.Nearby);
    }

    [Fact]
    public async Task ViewModelSendsActionsAndTracksNotices()
    {
        var fake = new FakeSync();
        var vm = new SyncViewModel(fake);
        int changes = 0;
        vm.StateChanged += (_, _) => changes++;

        await vm.AppearAsync();
        Assert.Equal("sync.state", fake.Calls[^1].Action);
        Assert.Equal(1, changes);
        Assert.Equal("", vm.Notice);   // 打开页面前的结果不提示

        await vm.RefreshAsync();
        Assert.Equal(1, changes);      // 状态没变不重画

        fake.Reply = _ => new SyncReply(true, SyncJson.Parse(StateJson.Replace("\"busy\":", "\"progress\":{\"sz02\":\"merge\"},\"busy\":")), "", false);
        await vm.RefreshAsync();
        Assert.Equal("merge", vm.State.Progress["sz02"]);
        Assert.Equal(2, changes);

        await vm.SetColdAsync("sz02", true);
        Assert.Equal(("sync.set_peer", "sz02", (bool?)null, "{\"cold\":true}"), fake.Calls[^1]);
        await vm.PairAsync("sz03", asHost: false);
        Assert.Equal(("sync.pair", "sz03", (bool?)false, (string?)null), fake.Calls[^1]);
        await vm.SetNearbyAsync(false);
        Assert.Equal(("sync.nearby", (string?)null, (bool?)false, (string?)null), fake.Calls[^1]);
        await vm.ConfirmAsync(true);
        Assert.Equal(("sync.confirm", "sz03", (bool?)true, (string?)null), fake.Calls[^1]);

        // 新的结果提示
        fake.Reply = _ => new SyncReply(true, SyncJson.Parse(StateJson.Replace("\"seq\":1,\"peer\":\"sz02\",\"ok\":true,\"text\":\"\"",
            "\"seq\":2,\"peer\":\"sz02\",\"ok\":false,\"text\":\"连不上对方\"")), "", false);
        await vm.RefreshAsync();
        Assert.Equal("同步失败：连不上对方", vm.Notice);

        // 操作失败只提示，服务连不上才标不可用
        fake.Reply = _ => new SyncReply(false, null, "对方不在附近", false);
        await vm.PairAsync("sz09", true);
        Assert.True(vm.Available);
        Assert.Equal("对方不在附近", vm.Notice);
        fake.Reply = _ => new SyncReply(false, null, "未连接", true);
        await vm.RefreshAsync();
        Assert.False(vm.Available);
        Assert.Equal("未连接", vm.Error);
    }
}
