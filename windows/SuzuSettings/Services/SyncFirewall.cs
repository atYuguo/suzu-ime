using System.ComponentModel;
using System.Diagnostics;

namespace SuzuSettings.Services;

internal static class SyncFirewall
{
    // 只提升系统 netsh。应用路径由安装布局决定，不从 IPC、用户配置或搜索路径读取。
    internal static ProcessStartInfo Command(bool enable, string server)
    {
        var info = new ProcessStartInfo(Path.Combine(Environment.SystemDirectory, "netsh.exe"))
        {
            UseShellExecute = true,
            Verb = "runas",
            WorkingDirectory = Environment.SystemDirectory,
            WindowStyle = ProcessWindowStyle.Hidden
        };
        foreach (string arg in new[] { "advfirewall", "firewall", enable ? "add" : "delete", "rule",
            "name=Suzu Hardened Device Sync", "dir=in", "program=" + server })
            info.ArgumentList.Add(arg);
        if (enable)
            foreach (string arg in new[] { "action=allow", "protocol=TCP", "localport=47321",
                "remoteip=localsubnet", "profile=private,domain", "enable=yes" })
                info.ArgumentList.Add(arg);
        return info;
    }

    internal static async Task ChangeAsync(bool enable)
    {
        string server = Path.GetFullPath(Path.Combine(AppContext.BaseDirectory, "..", "SuzuServer.exe"));
        if (enable && !File.Exists(server))
            throw new InvalidOperationException("找不到安装目录中的 SuzuServer.exe。");
        try
        {
            using var process = Process.Start(Command(enable, server))
                ?? throw new InvalidOperationException("无法启动 Windows 防火墙管理工具。");
            await process.WaitForExitAsync();
            if (process.ExitCode != 0) throw new InvalidOperationException($"无法更改防火墙规则（{process.ExitCode}）。");
        }
        catch (Win32Exception ex) when (ex.NativeErrorCode == 1223)
        {
            throw new InvalidOperationException("已取消管理员授权。", ex);
        }
    }
}
