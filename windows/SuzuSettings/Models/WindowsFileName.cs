namespace SuzuSettings.Models;

/// <summary>从名录、外观包或主题工具得到的单个文件名。按目标文件系统校验，避免设备名和路径别名。</summary>
internal static class WindowsFileName
{
    public static bool IsValid(string name)
    {
        if (name.Length == 0 || name[0] == '.' || name[^1] == '.' || name.Trim() != name ||
            name.Any(c => char.IsControl(c) || "/\\:\"<>|?*".Contains(c))) return false;
        int dot = name.IndexOf('.');
        string stem = (dot < 0 ? name : name[..dot]).TrimEnd().ToUpperInvariant();
        if (stem is "CON" or "PRN" or "AUX" or "NUL" or "CONIN$" or "CONOUT$") return false;
        return !(stem.Length == 4 && (stem[..3] is "COM" or "LPT") && (stem[3] is >= '1' and <= '9' or '¹' or '²' or '³'));
    }
}
