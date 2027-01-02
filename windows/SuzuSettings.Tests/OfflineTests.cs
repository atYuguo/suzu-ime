using SuzuSettings.Services;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Text;
using System.Text.Json;
using SuzuSettings.Services.Offline;
using Xunit;

namespace SuzuSettings.Tests;

// WebDAV 同步（ime-303），用例照 macos/Tests/RemoteChecks.swift 和 OfflineChecks.swift。只连 127.0.0.1，密码存在内存里
public sealed class OfflineRuleTests
{
    [Theory]
    [InlineData("dav.example.com", "https://dav.example.com/")]
    [InlineData(" HTTPS://Dav.Example.com/dav ", "https://dav.example.com/dav/")]
    [InlineData("nas:5006/a b", "https://nas:5006/a%20b/")]
    [InlineData("https://dav.example.com:443/", "https://dav.example.com/")]
    [InlineData("http://192.168.1.2:5244/dav", null)]
    [InlineData("[fd00::1]:80", "https://[fd00::1]:80/")]
    [InlineData("", null)]
    [InlineData("https://", null)]
    [InlineData("ftp://example.com/", null)]
    [InlineData("https://alice:secret@example.com/", null)]
    [InlineData("https://example.com/?a=1", null)]
    [InlineData("https://example.com/a/../b", null)]
    [InlineData("https://example.com/a/%2e%2e/b", null)]
    [InlineData("https://example.com/a%2fb/", null)]
    [InlineData("https://exa mple.com/", null)]
    [InlineData("dav,example.com", null)]
    [InlineData("dav.example，com", null)]
    [InlineData("dav..example.com", null)]
    [InlineData("dav.example.com/a,b", "https://dav.example.com/a,b/")]
    [InlineData("nas_1.local", "https://nas_1.local/")]
    public void Normalizes(string typed, string? want) => Assert.Equal(want, RemoteAddress.Normalize(typed)?.AbsoluteUri);

    [Theory]
    [InlineData("nas:5006/dav", "nas/dav", "5006")]
    [InlineData("http://192.168.1.2:5244", "http://192.168.1.2", "5244")]
    [InlineData("https://[fd00::1]:80/", "https://[fd00::1]/", "80")]
    [InlineData("https://[fd00::1]/", "https://[fd00::1]/", "")]
    [InlineData("https://dav.example.com/a:1/", "https://dav.example.com/a:1/", "")]
    [InlineData("", "", "")]
    public void SplitsPort(string full, string address, string port)
    {
        Assert.Equal((address, port), RemoteAddress.SplitPort(full));
        Assert.Equal(full, RemoteAddress.JoinPort(address, port));
    }

    [Fact]
    public void ChecksWhileTyping()
    {
        foreach (string ok in new[] { "", "h", "https:/", "https://", "dav.", "nas:", "[fd00::1]", "dav.example.com/我的,a b", "例子.com" }) Assert.Null(RemoteAddress.BadCharacter(ok));
        foreach (var (text, bad) in new[] { ("a,b", ','), ("https://a，b/x", '，'), ("a b", ' '), ("me@a.com", '@'), ("a.com/?x", '?'), ("a。com", '。') }) Assert.Equal(bad, RemoteAddress.BadCharacter(text));
        Assert.Equal("nas:1", RemoteAddress.JoinPort("nas:1", "2"));   // 地址里写了端口时以地址为准
        Assert.Equal("", RemoteAddress.JoinPort("", "2"));
        Assert.True(RemoteAddress.IsPort("65535") && !RemoteAddress.IsPort("65536") && !RemoteAddress.IsPort("0"));
    }

    [Fact]
    public void BuildsUrls()
    {
        Uri root = RemoteAddress.Root(RemoteAddress.Normalize("https://dav.example.com/我的/")!);
        Assert.Equal("https://dav.example.com/%E6%88%91%E7%9A%84/Suzu/", root.AbsoluteUri);
        Assert.Equal(root, RemoteAddress.Root(root));
        Assert.Equal(root.AbsoluteUri + "a%20b%23%3F%25.bin", RemoteAddress.Url(root, ["a b#?%.bin"], false)!.AbsoluteUri);
        Assert.Equal(root, RemoteAddress.Url(root, [], true));
        foreach (string[] path in new string[][] { [".."], ["."], [""], ["a/b"], ["ok", ".."] }) Assert.Null(RemoteAddress.Url(root, path, false));
        foreach (var (u, inside) in new[]
        {
            ("https://dav.example.com/%e6%88%91%E7%9A%84/Suzu/x", true), ("https://dav.example.com:443/我的/Suzu", true),
            ("https://dav.example.com/%E6%88%91%E7%9A%84/Suzu2/x", false), ("https://dav.example.com/%E6%88%91%E7%9A%84/Suzu/%2e%2e/x", false),
            ("https://dav.example.com/%E6%88%91%E7%9A%84/Suzu/a%2fb", false), ("http://dav.example.com/%E6%88%91%E7%9A%84/Suzu/x", false),
            ("https://dav.example.com:8443/%E6%88%91%E7%9A%84/Suzu/x", false), ("https://example.com/%E6%88%91%E7%9A%84/Suzu/x", false),
        }) Assert.True(inside == RemoteAddress.IsInside(new Uri(u), root), u);
    }

    [Fact]
    public void FindsOnlyWhenNeeded()
    {
        foreach (var (typed, needed) in new[]
        {
            ("dav.example.com", true), ("https://dav.example.com:5244", true), ("192.168.1.2:5244/dav", false), ("https://dav.example.com/dav/", false),
            ("dav.example.com/dav", false), ("http://192.168.1.2/dav", false),
        }) Assert.True(needed == RemoteFinder.Needed(typed), typed);
    }

    [Fact]
    public void AdaptersAndInvitesComeFromSharedCode()
    {
        Assert.Equal("webdav", Assert.Single(RemoteAdapter.All).Id);
        foreach (string bad in new[] { "", "hello", "K7M2Q-9XPTD-4HWRA-B6N3E" }) Assert.Null(OfflineInvite.Parse(bad));
    }

    [Fact]
    public void DraftRules()
    {
        var one = new RemoteService("webdav", "https://dav.example.com/dav/", "alice");
        var other = one with { Address = "https://dav.example.com/files/" };
        Assert.True(other.SecretKey == one.SecretKey && other.Identity != one.Identity);   // 同一来源换目录：密码照用，下载记录作废
        Assert.NotEqual(one.SecretKey, (one with { Address = "https://dav.example.com:8443/dav/" }).SecretKey);
        Assert.NotEqual(one.SecretKey, (one with { Account = "bob" }).SecretKey);

        var d = new OfflineDraft("webdav", " dav.example.com/dav ", " alice ", "x", true);
        Assert.Null(d.Problem(false));
        Assert.Equal(one, d.Remote);   // https 不记 http 开关
        d = d with { Password = "" };
        Assert.True(d.Problem(false) != null && d.Problem(true) == null);
        d = d with { Address = "http://192.168.1.2/dav" };
        Assert.NotNull(d.Problem(true));
        Assert.NotNull((d with { AllowsHttp = false }).Problem(true, beforeFinding: true));
    }

    [Fact]
    public void Texts()
    {
        DateTimeOffset now = DateTimeOffset.FromUnixTimeSeconds(2_000_000);
        OfflineState ok = OfflineState.Parse("""{"joined":true,"state":"ok","last_check_ms":1999970000,"userdb":true,"cold":false}""");
        Assert.Equal(("同步正常", "上次检查：刚刚"), (OfflineText.Title(ok), OfflineText.Detail(ok, true, now)));
        Assert.Equal(["userdb"], ok.On);
        Assert.Contains("密码", OfflineText.Detail(OfflineState.Parse("""{"joined":true,"state":"waiting","error":"auth"}"""), true, now));
        foreach (string code in "auth forbidden unsupported not_found bad_address untrusted network full busy cancelled interrupted other".Split(' '))
            Assert.NotEqual(code, OfflineText.Reason(code));
        OfflineState partial = OfflineState.Parse("""
            {"joined":true,"state":"partial","devices":[{"slot":"a","name":"旧电脑","trouble":"damaged","old":true},
             {"slot":"b","name":"公司电脑","trouble":"newer","unmerged":["cold"]},{"slot":"c","name":"手机","trouble":"","unmerged":["cold","recent"]}]}
            """);
        Assert.StartsWith("“公司电脑”", OfflineText.Detail(partial, true, now));
        Assert.Equal(2, partial.Current.Count());
        Assert.Equal("“公司电脑”：全部内容\n“手机”：小黑屋、最近用词", OfflineText.Loss(partial.Current));
        Assert.Contains("手机", OfflineText.Detail(OfflineState.Parse("""{"joined":true,"state":"moved","moved_by":"手机"}"""), true, now));
    }

    [Fact]
    public void CredentialManagerRoundTrip()
    {
        var s = new CredentialSecrets();
        string key = "test " + Guid.NewGuid();
        try
        {
            Assert.Null(s.Read(key));
            Assert.True(s.Write(key, "p@ss 密码") && s.Read(key) == "p@ss 密码");
            Assert.True(s.Write(key, "2") && s.Read(key) == "2");
        }
        finally
        {
            s.Remove(key);
        }
        Assert.Null(s.Read(key));
    }
}

internal static class DavFixture
{
    private static readonly X509Certificate2 Certificate = CreateCertificate();
    public static string Pin => Convert.ToBase64String(Certificate.RawData);
    public static TestServer Serve(Func<TestServer.Request, TestServer.Reply> answer) => new(answer, Certificate);

    private static X509Certificate2 CreateCertificate()
    {
        using RSA key = RSA.Create(2048);
        var ask = new CertificateRequest("CN=127.0.0.1", key, HashAlgorithmName.SHA256, RSASignaturePadding.Pkcs1);
        using X509Certificate2 made = ask.CreateSelfSigned(DateTimeOffset.Now.AddDays(-1), DateTimeOffset.Now.AddDays(1));
        return X509CertificateLoader.LoadPkcs12(made.Export(X509ContentType.Pfx), null);
    }
}

public sealed class OfflineHttpTests : IDisposable
{
    private readonly string _dir = Path.Combine(Path.GetTempPath(), Guid.NewGuid().ToString("N"));
    public OfflineHttpTests()
    {
        NetworkPolicy.TestState.Value = _dir;
        NetworkPolicy.Set(NetworkAccess.WebDav, true);
    }
    public void Dispose()
    {
        NetworkPolicy.TestState.Value = null;
        Directory.Delete(_dir, recursive: true);
    }

    private const string Login = "Basic YWxpY2U6cEBzcyDlr4bnoIE=";   // alice:p@ss 密码
    private static readonly byte[] X = "x"u8.ToArray();

    private static readonly RemoteHttpOptions Options = new()
    {
        IdleTimeout = TimeSpan.FromSeconds(1),
        FileLimit = 100_000,
        ListLimit = 1000,
        LoopbackCertificate = DavFixture.Pin,
    };

    private static RemoteHttp Make(Uri root, bool allows = true, RemoteHttpOptions? options = null) => new(root, "alice", "p@ss 密码", allows, options ?? Options);
    private static RemoteRequest Get(string name = "a") => new("GET", [name]);

    [Fact]
    public void SendsAsGivenAndAddsLogin()
    {
        using var server = DavFixture.Serve(r => new(200, r.Body) { Headers = [("Set-Cookie", "sid=1; Path=/"), ("ETag", "\"v1\"")] });
        using RemoteHttp http = Make(server.Url("/dav/Suzu/"));
        byte[] bytes = Enumerable.Range(0, 256).Select(i => (byte)i).Concat("\r\n\0"u8.ToArray()).ToArray();
        RemoteResponse r = http.Send(new("PUT", ["a b.bin"], Headers: [("Depth", "1"), ("Authorization", "Bearer x"), ("Cookie", "c=1")], Body: bytes));
        http.Send(new("MKCOL", [], true));
        var seen = server.Requests;
        Assert.True(r.Status == 200 && r.Body.SequenceEqual(bytes) && r.Header("etag") == "\"v1\"");
        Assert.Equal(("PUT", "/dav/Suzu/a%20b.bin", "1"), (seen[0].Method, seen[0].Target, seen[0].Header("depth")));
        Assert.True(seen[0].Body.SequenceEqual(bytes));
        Assert.Equal(("MKCOL", "/dav/Suzu/"), (seen[1].Method, seen[1].Target));
        Assert.All(seen, q => Assert.True(q.Header("authorization") == Login && q.Header("cookie") == null));
    }

    [Fact]
    public void AsksOnlyOnceWhenRefused()
    {
        using var server = DavFixture.Serve(_ => new());
        using RemoteHttp http = Make(server.Url("/dav/Suzu/"));
        foreach (string way in new[] { "Basic realm=\"x\"", "Digest realm=\"x\", nonce=\"y\"", "Negotiate", "" })
        {
            server.Reset(_ => way.Length == 0 ? new(401) : TestServer.Reply.With(401, ("WWW-Authenticate", way)));
            Assert.Equal(401, http.Send(new("PROPFIND", [], true)).Status);
            Assert.Single(server.Requests);
        }
        server.Reset(_ => TestServer.Reply.With(429, ("Retry-After", "120")));
        RemoteResponse r = http.Send(Get());
        Assert.True(r.Status == 429 && r.Header("retry-after") == "120" && server.Requests.Length == 1);
    }

    [Fact]
    public void DoesNotReplayRedirectsOrSendWithoutPermission()
    {
        using var server = DavFixture.Serve(_ => new());
        using var other = DavFixture.Serve(_ => new());
        using RemoteHttp http = Make(server.Url("/dav/Suzu/"));
        foreach (int status in new[] { 301, 302, 303, 307, 308 })
        foreach (string target in new[] { "/dav/Suzu/b", other.Url("/dav/Suzu/b").AbsoluteUri })
        foreach (RemoteRequest request in new[] { Get(), new RemoteRequest("PUT", ["a"], Body: X) })
        {
            server.Reset(_ => TestServer.Reply.With(status, ("Location", target)));
            Assert.Equal("untrusted", http.Send(request).Error);
            Assert.Single(server.Requests);
            Assert.Empty(other.Requests);
        }
        server.Reset(_ => new());
        using RemoteHttp plain = Make(new Uri($"http://127.0.0.1:{server.Port}/dav/Suzu/"));
        Assert.Equal("untrusted", plain.Send(Get()).Error);
        Assert.Equal("untrusted", http.Send(new RemoteRequest("POST", ["a"])).Error);
        NetworkPolicy.Set(NetworkAccess.WebDav, false);
        Assert.Equal("untrusted", http.Send(Get()).Error);
        Assert.Empty(server.Requests);
    }

    [Fact]
    public void LimitsTimeoutsAndCancel()
    {
        using var server = DavFixture.Serve(_ => new());
        Uri root = server.Url("/dav/Suzu/");
        using RemoteHttp http = Make(root);
        foreach (bool noLength in new[] { false, true })
        {
            server.Reset(_ => new(200, new byte[100_001]) { NoLength = noLength });
            Assert.Equal("other", http.Send(Get()).Error);
        }
        server.Reset(_ => new(200, new byte[100_000]));
        Assert.Equal(100_000, http.Send(Get()).Body.Length);
        server.Reset(_ => new(207, new byte[1001]));
        Assert.Equal("other", http.Send(new("PROPFIND", [], true)).Error);
        server.Reset(_ => new(200, new byte[10]) { Length = 1000 });
        RemoteResponse cut = http.Send(Get());
        Assert.True(cut.Status == 0 && cut.Error == "network" && cut.Body.Length == 0);
        server.Reset(_ => new() { HangUp = true });
        Assert.Equal("network", http.Send(new("PUT", ["a"], Body: X)).Error);
        server.Reset(_ => new() { Stall = true });
        Assert.Equal("network", http.Send(Get()).Error);

        using RemoteHttp slow = Make(root, options: Options with { IdleTimeout = TimeSpan.FromSeconds(30) });
        var watch = System.Diagnostics.Stopwatch.StartNew();
        _ = Task.Delay(300).ContinueWith(_ => slow.Cancel());
        Assert.Equal("cancelled", slow.Send(Get()).Error);
        Assert.True(watch.Elapsed.TotalSeconds < 5);
        server.Reset(_ => new());
        Assert.Equal("cancelled", slow.Send(Get()).Error);
        Assert.Empty(server.Requests);

        server.Dispose();
        Assert.Equal("network", http.Send(Get()).Error);
    }

    [Fact]
    public void SelfSignedCertificateIsUntrusted()
    {
        using RSA key = RSA.Create(2048);
        var ask = new CertificateRequest("CN=127.0.0.1", key, HashAlgorithmName.SHA256, RSASignaturePadding.Pkcs1);
        using X509Certificate2 made = ask.CreateSelfSigned(DateTimeOffset.Now.AddDays(-1), DateTimeOffset.Now.AddDays(1));
        using X509Certificate2 usable = X509CertificateLoader.LoadPkcs12(made.Export(X509ContentType.Pfx), null);
        using var server = new TestServer(_ => new(), usable);
        using RemoteHttp http = Make(server.Url("/"), options: Options with { LoopbackCertificate = null, IdleTimeout = TimeSpan.FromSeconds(10) });
        Assert.Equal("untrusted", http.Send(Get()).Error);
        Assert.Empty(server.Requests);
    }

    [Fact]
    public void FindsTheAddress()
    {
        using var server = DavFixture.Serve(r => new(r.Target == "/dav/" ? 401 : 200));
        string host = $"127.0.0.1:{server.Port}";
        Assert.Equal("bad_address", RemoteFinder.Find("http://" + host, Options).Error);
        Assert.Empty(server.Requests);
        Assert.Equal($"https://{host}/dav/", RemoteFinder.Find(host, Options).Url?.AbsoluteUri);
        Assert.All(server.Requests, q => Assert.True(q.Method == "PROPFIND" && q.Header("authorization") == null));
        server.Reset(_ => new(404));
        Assert.Equal("bad_address", RemoteFinder.Find("https://" + host, Options).Error);
    }
}

/// <summary>核心用假的：不传文件，只看设置、锁和自动同步的记录。真核心的两台设备见 tests/integration/offline_sync_test.py。</summary>
public sealed class OfflineActionTests : IDisposable
{
    private sealed class MemorySecrets : ISecretStore
    {
        public readonly Dictionary<string, string> Values = [];
        public bool Refuses;
        public string? Read(string key) { lock (Values) return Values.GetValueOrDefault(key); }
        public bool Write(string key, string value) { lock (Values) { if (!Refuses) Values[key] = value; return !Refuses; } }
        public void Remove(string key) { lock (Values) Values.Remove(key); }
    }

    private readonly string _dir = Path.Combine(AppContext.BaseDirectory, "offline-test", Guid.NewGuid().ToString("N"));
    private readonly MemorySecrets _secrets = new();
    private readonly DavFolder _dav = new("alice", "pw");
    private readonly TestServer _server;
    private readonly OfflineActions _actions;
    private readonly OfflineDraft _draft;
    private bool _joined, _moved;
    private OfflineStatus _join = OfflineStatus.Ok;

    public OfflineActionTests()
    {
        Directory.CreateDirectory(_dir);
        NetworkPolicy.TestState.Value = Path.Combine(_dir, "state");
        NetworkPolicy.Set(NetworkAccess.WebDav, true);
        _server = DavFixture.Serve(_dav.Answer);
        _actions = new OfflineActions(_dir, new OfflineCore(Core), _secrets, new RemoteHttpOptions { LoopbackCertificate = DavFixture.Pin, IdleTimeout = TimeSpan.FromSeconds(5) });
        _draft = new("webdav", $"https://127.0.0.1:{_server.Port}/dav/", "alice", "pw", false);
    }

    public void Dispose()
    {
        NetworkPolicy.TestState.Value = null;
        _server.Dispose();
        Directory.Delete(_dir, recursive: true);
    }

    private (OfflineStatus, string) Core(string action, string payload)
    {
        switch (action)
        {
            case "offline.state": return (OfflineStatus.Ok, _moved ? """{"joined":true,"state":"moved"}""" : _joined ? """{"joined":true,"state":"ok"}""" : """{"joined":false}""");
            case "offline.code": return (OfflineStatus.Ok, """{"code":"AAAAA"}""");
            case "offline.create": _joined = true; return (OfflineStatus.Ok, "{}");
            case "offline.join": _joined |= _join == OfflineStatus.Ok; return (_join, "{}");
            case "offline.leave": _joined = false; return (OfflineStatus.Ok, "{}");
            case "offline.begin":
                string dir = JsonSerializer.Serialize(Path.Combine(_dir, "suzu_sync", "offline"));
                return (OfflineStatus.Ok, $$"""{"run":1,"dir":{{dir}},"moved":"0123456789abcdef.moved","own":"0123456789abcdef-0000000000000001.szsync","known":"","spaces":"0123456789abcdef"}""");
            case "offline.step": return (OfflineStatus.Ok, """{"run":1,"error":"","busy":false,"moved":false,"refetch":"","upload":"","erase":"","blocked":""}""");
            default: return (OfflineStatus.Ok, "{}");
        }
    }

    private OfflineAuto Auto => OfflineAuto.Load(_dir);
    private void SetUp() => Assert.Equal(new OfflineSetupResult(), _actions.SetUp(_draft, OfflineSetupKind.Create));

    [Fact]
    public void SavedEndpointDoesNotAuthorizeManualOrAutomaticSync()
    {
        SetUp();
        _server.Reset(_dav.Answer);
        NetworkPolicy.Set(NetworkAccess.WebDav, false);
        Assert.NotNull(_actions.Test(_draft));
        Assert.Null(_actions.Perform(new OfflineTask(OfflineKind.Sync)));
        Assert.Equal(OfflineBackground.Skipped, _actions.Background());
        Assert.Empty(_server.Requests);
    }

    [Fact]
    public void SavesOnlyAfterTheCheckPasses()
    {
        bool Nothing() => !_joined && _secrets.Values.Count == 0 && RemoteService.Load(_dir) == null;
        Assert.Equal("账号或密码不对", _actions.SetUp(_draft with { Password = "wrong" }, OfflineSetupKind.Create).Problem);
        Assert.Single(_server.Requests);
        Assert.True(Nothing());
        Assert.Null(_actions.Test(_draft));
        Assert.All(_server.Requests, q => Assert.True(q.Method is "GET" or "PROPFIND"));
        Assert.Equal("账号或密码不对", _actions.Test(_draft with { Password = "wrong" }));
        Assert.True(Nothing() && _dav.Names.Length == 0);
        _secrets.Refuses = true;
        Assert.NotNull(_actions.SetUp(_draft, OfflineSetupKind.Create).Problem);
        _secrets.Refuses = false;
        _join = OfflineStatus.Invalid;
        Assert.Equal("同步码不对或已经更换，请核对后再试", _actions.SetUp(_draft, OfflineSetupKind.Join, "x").Problem);
        Assert.True(Nothing());

        SetUp();
        Assert.True(_joined && _secrets.Values.Count == 1 && _dav.Names.Length == 0);
        Assert.DoesNotContain("pw", File.ReadAllText(Path.Combine(_dir, "suzu_sync", RemoteService.FileName)));
        Assert.Equal(_draft.Remote, RemoteService.Load(_dir));
        Assert.Null(_actions.SetUp(_draft with { Password = "" }, OfflineSetupKind.Edit).Problem);   // 密码沿用
        _actions.Leave();
        Assert.True(Nothing());
    }

    [Fact]
    public void AsksWhenAnotherSyncIsThere()
    {
        string login = "Basic " + Convert.ToBase64String("alice:pw"u8);
        var auth = new Dictionary<string, string> { ["authorization"] = login };
        _dav.Answer(new("MKCOL", "/dav/Suzu/", auth, []));
        _dav.Answer(new("PUT", "/dav/Suzu/0123456789abcdef-0123456789abcdef.szsync", auth, X));
        Assert.True(_actions.SetUp(_draft, OfflineSetupKind.Create).Found && !_joined);
        Assert.Equal(new OfflineSetupResult(), _actions.SetUp(_draft, OfflineSetupKind.CreateAnyway));
    }

    private static readonly byte[] X = "x"u8.ToArray();

    [Fact]
    public async Task BackgroundStepsAsideForTheUser()
    {
        Assert.Equal(OfflineBackground.Skipped, _actions.Background());
        Assert.Empty(_server.Requests);
        SetUp();
        Assert.True(_actions.Background() == OfflineBackground.Done, Auto.ToString() + string.Join(' ', _server.Requests.Select(q => q.Method + q.Target)));
        Assert.NotNull(Auto.Last);
        _actions.Change(s => s with { On = false });
        _server.Reset(_dav.Answer);
        Assert.Equal(OfflineBackground.Skipped, _actions.Background());
        Assert.Empty(_server.Requests);
        _actions.Change(s => s with { On = true });
        using (OfflineLock.Take(_dir)) Assert.Equal(OfflineBackground.Skipped, _actions.Background());

        using var entered = new ManualResetEventSlim();
        _server.Reset(_ => { entered.Set(); return new() { Stall = true }; });
        Task<OfflineBackground> background = Task.Run(() => _actions.Background());
        Assert.True(entered.Wait(5000));
        _server.Reset(_dav.Answer);
        Assert.True(_actions.Perform(OfflineTask.Sync)?.Ok);
        Assert.Equal(OfflineBackground.Skipped, await background);
        Assert.True(Auto is { Failure: "", NeedsUser: false } && !OfflineLock.IsAsked(_dir));
        Assert.Equal(OfflineBackground.Done, _actions.Background());

        _server.Reset(_ => new() { Stall = true });
        Assert.Equal(OfflineBackground.Failed, _actions.Background(limitSeconds: 0.3));
        Assert.True(Auto is { Failure: "network", NotBefore: not null });
    }

    [Fact]
    public void ThrottledAndRefused()
    {
        SetUp();
        _server.Reset(_ => TestServer.Reply.With(429, ("Retry-After", "120")));
        Assert.Equal(OfflineBackground.Failed, _actions.Background());
        _server.Reset(_dav.Answer);
        OfflineOutcome? r = _actions.Perform(OfflineTask.Sync);
        Assert.True(r is { Failure: "busy", RetryAfter: > 100 and <= 120 } && _server.Requests.Length == 0);   // 手动也要等
        _actions.Change(s => s with { NotBefore = null });

        _server.Reset(_ => TestServer.Reply.With(401, ("WWW-Authenticate", "Basic realm=\"test\"")));
        Assert.Equal(OfflineBackground.NeedsUser, _actions.Background());
        _server.Reset(_dav.Answer);
        Assert.Equal(OfflineBackground.Skipped, _actions.Background());
        Assert.Empty(_server.Requests);
        Assert.Null(_actions.SetUp(_draft, OfflineSetupKind.Edit).Problem);
        Assert.True(!Auto.NeedsUser && _actions.Background() == OfflineBackground.Done);
    }
}
