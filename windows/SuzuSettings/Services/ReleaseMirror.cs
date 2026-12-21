namespace SuzuSettings.Services;

/// <summary>镜像只提供文件。模型、语法和词库的校验值由本机或 Hardened 名录给出。</summary>
internal static class ReleaseMirror
{
    private static IEnumerable<string> Hosts => NetworkRoutes.Shared.Snapshot.OrderedMirrorEndpoints().Select(NetworkRoutes.Host);

    internal static bool IsMirror(Uri? uri) => uri != null && Hosts.Contains(uri.Host);
    internal static bool ValidHash(string? sha) => sha is { Length: 64 } && sha.All(char.IsAsciiHexDigit);

    internal static IEnumerable<Uri> Blobs(string sha)
    {
        if (!ValidHash(sha)) throw new InvalidDataException("下载名录缺少有效的 SHA-256。");
        return Hosts.Select(host => new Uri($"https://{host}/blob/{sha.ToLowerInvariant()}"));
    }

    internal static IEnumerable<Uri> Gallery(string path)
    {
        if (path.Length == 0 || (!char.IsAsciiLetterOrDigit(path[0]) && path[0] != '_') ||
            path.Contains("..") || path.Any(c => !char.IsAsciiLetterOrDigit(c) && !"._/-".Contains(c)))
            return Array.Empty<Uri>();
        return Hosts.Select(host => new Uri($"https://{host}/gallery/{path}"));
    }

    // 按顺序尝试，主站成功就不联系镜像。失败的文件不能交给安装器。
    internal static async Task<T> FirstAsync<T>(IEnumerable<Uri> sources, Func<Uri, Task<T>> attempt, CancellationToken ct)
    {
        using var urls = sources.GetEnumerator();
        if (!urls.MoveNext()) throw new InvalidDataException("没有可用的下载地址。");
        while (true)
        {
            ct.ThrowIfCancellationRequested();
            try { return await attempt(urls.Current); }
            catch (Exception ex) when (ex is HttpRequestException or IOException or InvalidDataException
                                       or OperationCanceledException or OnlineGalleryException or System.Text.Json.JsonException)
            {
                ct.ThrowIfCancellationRequested();
                if (!urls.MoveNext()) throw;
            }
        }
    }
}
