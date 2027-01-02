using System.IO.Compression;
using System.Text;

namespace SuzuSettings.Services;

/// <summary>仅导出版本和运行状态。旧版日志、配置、转储和操作系统事件均不读取。</summary>
public static class DiagnosticsBundle
{
    public static string SuggestedFileName => $"Suzu 诊断日志 {DateTime.Now:yyyyMMdd-HHmm}";

    public static void Write(string outputPath, string summary)
    {
        string tmp = outputPath + ".tmp";
        try
        {
            using (ZipArchive zip = ZipFile.Open(tmp, ZipArchiveMode.Create))
                Add(zip, "说明.txt", summary);
            File.Move(tmp, outputPath, overwrite: true);
        }
        finally
        {
            File.Delete(tmp);
        }
    }

    private static void Add(ZipArchive zip, string name, string text)
    {
        using var w = new StreamWriter(zip.CreateEntry(name).Open(), new UTF8Encoding(false));
        w.Write(HideUser(text, Environment.GetFolderPath(Environment.SpecialFolder.UserProfile)));
    }

    /// <summary>路径里的用户目录换成 %USERPROFILE%；正斜杠和 JSON 里双写的反斜杠也认。</summary>
    internal static string HideUser(string text, string profile)
    {
        if (profile.Length == 0) return text;
        foreach (string form in new[] { profile, profile.Replace("\\", "\\\\"), profile.Replace('\\', '/') })
            text = text.Replace(form, "%USERPROFILE%", StringComparison.OrdinalIgnoreCase);
        return text;
    }
}
