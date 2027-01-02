using System.IO.Compression;
using SuzuSettings.Services;
using Xunit;

namespace SuzuSettings.Tests;

public sealed class DiagnosticsBundleTests : IDisposable
{
    private readonly string _dir = Directory.CreateTempSubdirectory("suzu-diag-").FullName;
    public void Dispose() => Directory.Delete(_dir, recursive: true);

    [Fact]
    public void Bundle_includes_only_the_summary()
    {
        string logs = Path.Combine(_dir, "logs"), user = Path.Combine(_dir, "rime"), zip = Path.Combine(_dir, "out.zip");
        Directory.CreateDirectory(Path.Combine(logs, "settings-hang"));
        Directory.CreateDirectory(user);
        string profile = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        File.WriteAllText(Path.Combine(user, "input_log.jsonl"), "secret");
        File.WriteAllText(Path.Combine(user, "custom_phrase.txt"), "secret");
        File.WriteAllText(Path.Combine(logs, "settings-hang", "a.dmp"), "secret");
        File.WriteAllText(Path.Combine(logs, "rime.suzu.windows.1.WARNING.log"), "2.3 及以前的引擎留下的");
        File.WriteAllText(Path.Combine(user, "suzu_appearance.json"), "{}");
        File.WriteAllText(Path.Combine(logs, "settings-diagnostics.log.old"), "很久以前的");
        File.SetLastWriteTimeUtc(Path.Combine(logs, "settings-diagnostics.log.old"), DateTime.UtcNow.AddDays(-30));
        File.WriteAllText(Path.Combine(logs, "tip_diag.log"), "first line\n" + string.Concat(Enumerable.Repeat("0123456789\n", 12)));

        // 服务正开着写自己的日志
        using var open = new FileStream(Path.Combine(logs, "suzu_server.log"), FileMode.Create, FileAccess.Write, FileShare.ReadWrite);
        open.Write(System.Text.Encoding.UTF8.GetBytes($"dir={profile}\\AppData json={profile.Replace("\\", "\\\\")}"));
        open.Flush();
        // 打不开的跳过，不影响其余的
        using var locked = new FileStream(Path.Combine(logs, "settings-errors.log"), FileMode.Create, FileAccess.Write, FileShare.None);

        DiagnosticsBundle.Write(zip, "版本 1");
        using ZipArchive z = ZipFile.OpenRead(zip);
        string Text(string name)
        {
            using var r = new StreamReader(z.GetEntry(name)!.Open());
            return r.ReadToEnd();
        }
        Assert.Equal("说明.txt", Assert.Single(z.Entries).FullName);
        Assert.Equal("版本 1", Text("说明.txt"));
        Assert.Empty(Directory.GetFiles(_dir, "*.tmp"));
    }
}
