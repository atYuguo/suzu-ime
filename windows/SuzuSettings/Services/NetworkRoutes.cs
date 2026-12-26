using System.Diagnostics;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace SuzuSettings.Services;

/// <summary>Suzu 外部资源涉及的五个站点/镜像节点。</summary>
public enum RouteEndpoint
{
    GitHub,
    Cloudflare,
    EdgeOne,
    HuggingFace,
    HfMirror,
}

/// <summary>备用镜像的尝试顺序，不影响原站、应用更新与词库名录。</summary>
public enum ResourceRoutePreference
{
    Auto,
    Cloudflare,
    EdgeOne,
}

/// <summary>模型下载线路偏好（通用模型、Pleroma 模型）。</summary>
public enum ModelRoutePreference
{
    Auto,
    HuggingFace,
    HfMirror,
}

public enum RouteProbeKind
{
    Unknown,
    Probing,
    Reachable,
    Unreachable,
}

public readonly record struct RouteProbeStatus(RouteProbeKind Kind, int LatencyMs = 0)
{
    public static readonly RouteProbeStatus Unknown = new(RouteProbeKind.Unknown);
    public static readonly RouteProbeStatus Probing = new(RouteProbeKind.Probing);
    public static readonly RouteProbeStatus Unreachable = new(RouteProbeKind.Unreachable);

    public static RouteProbeStatus Reachable(int latencyMs) => new(RouteProbeKind.Reachable, Math.Max(1, latencyMs));

    public bool IsReachable => Kind == RouteProbeKind.Reachable;
}

public sealed record NetworkRouteConfig
{
    public ResourceRoutePreference ResourceRoute { get; init; } = ResourceRoutePreference.Auto;
    public ModelRoutePreference ModelRoute { get; init; } = ModelRoutePreference.Auto;
}

public sealed record NetworkRouteSnapshot(
    NetworkRouteConfig Config,
    IReadOnlyDictionary<RouteEndpoint, RouteProbeStatus> Statuses,
    DateTimeOffset? LastProbedAt,
    bool IsProbing)
{
    public static readonly RouteEndpoint[] AllEndpoints =
    {
        RouteEndpoint.GitHub,
        RouteEndpoint.Cloudflare,
        RouteEndpoint.EdgeOne,
        RouteEndpoint.HuggingFace,
        RouteEndpoint.HfMirror,
    };

    public static NetworkRouteSnapshot Initial() => new(
        new NetworkRouteConfig(),
        AllEndpoints.ToDictionary(e => e, _ => RouteProbeStatus.Unknown),
        null,
        false);

    public RouteProbeStatus StatusOf(RouteEndpoint endpoint) =>
        Statuses.TryGetValue(endpoint, out RouteProbeStatus status) ? status : RouteProbeStatus.Unknown;

    /// <summary>两个 Suzu 镜像节点（Cloudflare / EdgeOne）的先后顺序。</summary>
    public RouteEndpoint[] OrderedMirrorEndpoints()
    {
        if (Config.ResourceRoute == ResourceRoutePreference.EdgeOne)
            return new[] { RouteEndpoint.EdgeOne, RouteEndpoint.Cloudflare };
        if (Config.ResourceRoute == ResourceRoutePreference.Cloudflare)
            return new[] { RouteEndpoint.Cloudflare, RouteEndpoint.EdgeOne };

        RouteProbeStatus cf = StatusOf(RouteEndpoint.Cloudflare);
        RouteProbeStatus eo = StatusOf(RouteEndpoint.EdgeOne);
        if (cf.Kind == RouteProbeKind.Unreachable && eo.IsReachable)
            return new[] { RouteEndpoint.EdgeOne, RouteEndpoint.Cloudflare };
        if (cf.IsReachable && eo.IsReachable && eo.LatencyMs + 40 < cf.LatencyMs)
            return new[] { RouteEndpoint.EdgeOne, RouteEndpoint.Cloudflare };
        return new[] { RouteEndpoint.Cloudflare, RouteEndpoint.EdgeOne };
    }

    // 模型原站排在两条备用镜像之前。手动选定时不再额外下载数据测速。
    public string[] ModelOrigins()
    {
        bool useMirror = Config.ModelRoute == ModelRoutePreference.HfMirror ||
            (Config.ModelRoute == ModelRoutePreference.Auto &&
             StatusOf(RouteEndpoint.HuggingFace).Kind == RouteProbeKind.Unreachable && StatusOf(RouteEndpoint.HfMirror).IsReachable);
        string hf = "https://" + NetworkRoutes.Host(RouteEndpoint.HuggingFace);
        string mirror = "https://" + NetworkRoutes.Host(RouteEndpoint.HfMirror);
        return useMirror ? new[] { mirror, hf } : new[] { hf, mirror };
    }
}

/// <summary>应用级网络线路探测与路由中心（线程安全，供下载服务与诊断页共用）。</summary>
public sealed class NetworkRoutes
{
    public static NetworkRoutes Shared { get; } = new();

    public event Action? Changed;

    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.CamelCase,
        WriteIndented = true,
        Converters = { new JsonStringEnumConverter(JsonNamingPolicy.CamelCase) },
    };

    private readonly object _gate = new();
    private NetworkRouteSnapshot _snapshot = NetworkRouteSnapshot.Initial();
    private string? _configPath;
    private Task? _probeTask;

    public NetworkRouteSnapshot Snapshot
    {
        get { lock (_gate) return _snapshot; }
    }

    public static string DefaultConfigPath => Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        "Suzu", "state", "network_routes.hardened.json");

    public static string DisplayName(RouteEndpoint endpoint) => endpoint switch
    {
        RouteEndpoint.GitHub => "GitHub",
        RouteEndpoint.Cloudflare => "Cloudflare 镜像",
        RouteEndpoint.EdgeOne => "EdgeOne 镜像",
        RouteEndpoint.HuggingFace => "Hugging Face",
        RouteEndpoint.HfMirror => "HF-Mirror",
        _ => endpoint.ToString(),
    };

    public static string Host(RouteEndpoint endpoint) => endpoint switch
    {
        RouteEndpoint.GitHub => "github.com",
        RouteEndpoint.Cloudflare => "download.suzu-ime.com",
        RouteEndpoint.EdgeOne => "mirror.suzu-ime.com",
        RouteEndpoint.HuggingFace => "huggingface.co",
        RouteEndpoint.HfMirror => "hf-mirror.com",
        _ => "",
    };

    // models.json 中 PG200 和 PG100 共用的词表。只用于手动 HEAD 探测。
    internal const string ProbeSha256 = "16a9b481d23159418c6455d76f36569a9d97d6ce1d5303f5431ce0c621e4fc7c";

    public static string ProbeUrl(RouteEndpoint endpoint) => endpoint switch
    {
        // 只查固定文件的响应头，不访问原版的更新清单或画廊。
        RouteEndpoint.Cloudflare or RouteEndpoint.EdgeOne =>
            $"https://{Host(endpoint)}/blob/{ProbeSha256}",
        _ => $"https://{Host(endpoint)}/",
    };

    public void BindDefault() => Bind(DefaultConfigPath);

    public void Bind(string configPath)
    {
        NetworkRouteConfig loaded = LoadConfig(configPath);
        lock (_gate)
        {
            _configPath = configPath;
            _snapshot = _snapshot with { Config = loaded };
        }
        NotifyChanged();
    }

    public void SetResourceRoute(ResourceRoutePreference pref)
    {
        string? path;
        NetworkRouteConfig cfg;
        lock (_gate)
        {
            cfg = _snapshot.Config with { ResourceRoute = pref };
            _snapshot = _snapshot with { Config = cfg };
            path = _configPath;
        }
        if (path != null) SaveConfig(path, cfg);
        NotifyChanged();
    }

    public void SetModelRoute(ModelRoutePreference pref)
    {
        string? path;
        NetworkRouteConfig cfg;
        lock (_gate)
        {
            cfg = _snapshot.Config with { ModelRoute = pref };
            _snapshot = _snapshot with { Config = cfg };
            path = _configPath;
        }
        if (path != null) SaveConfig(path, cfg);
        NotifyChanged();
    }

    public Task ProbeAllAsync(TimeSpan? timeout = null)
    {
        if (!HardenedAccess.Internet) return Task.CompletedTask;
        Task task;
        lock (_gate)
        {
            if (_probeTask != null) return _probeTask;
            Dictionary<RouteEndpoint, RouteProbeStatus> probing =
                NetworkRouteSnapshot.AllEndpoints.ToDictionary(e => e, _ => RouteProbeStatus.Probing);
            _snapshot = _snapshot with { Statuses = probing, IsProbing = true };
            task = Task.Run(() => RunProbesAsync(timeout ?? TimeSpan.FromMilliseconds(3500)));
            _probeTask = task;
        }
        NotifyChanged();
        return task;
    }

    private async Task RunProbesAsync(TimeSpan timeout)
    {
        using var handler = new HardenedAccess.Gate(redirect: false);
        using var http = new HttpClient(handler) { Timeout = timeout };
        http.DefaultRequestHeaders.UserAgent.ParseAdd("Suzu");

        Task[] tasks = NetworkRouteSnapshot.AllEndpoints.Select(async endpoint =>
        {
            RouteProbeStatus status = await ProbeOneAsync(http, endpoint, timeout);
            lock (_gate)
            {
                Dictionary<RouteEndpoint, RouteProbeStatus> next = new(_snapshot.Statuses)
                {
                    [endpoint] = status,
                };
                _snapshot = _snapshot with { Statuses = next };
            }
            NotifyChanged();
        }).ToArray();

        await Task.WhenAll(tasks);

        lock (_gate)
        {
            _snapshot = _snapshot with { IsProbing = false, LastProbedAt = DateTimeOffset.UtcNow };
            _probeTask = null;
        }
        NotifyChanged();
    }

    private static async Task<RouteProbeStatus> ProbeOneAsync(HttpClient http, RouteEndpoint endpoint, TimeSpan timeout)
    {
        using var cts = new CancellationTokenSource(timeout);
        var sw = Stopwatch.StartNew();
        try
        {
            using var req = new HttpRequestMessage(HttpMethod.Head, ProbeUrl(endpoint));
            using HttpResponseMessage resp = await http.SendAsync(req, HttpCompletionOption.ResponseHeadersRead, cts.Token);
            int code = (int)resp.StatusCode;
            if (code >= 200 && code < 400)
                return RouteProbeStatus.Reachable((int)Math.Max(1, sw.ElapsedMilliseconds));
            return RouteProbeStatus.Unreachable;
        }
        catch (Exception ex) when (ex is HttpRequestException or TaskCanceledException or IOException)
        {
            return RouteProbeStatus.Unreachable;
        }
    }

    private void NotifyChanged() => Changed?.Invoke();

    private static NetworkRouteConfig LoadConfig(string path)
    {
        try
        {
            if (File.Exists(path))
                return JsonSerializer.Deserialize<NetworkRouteConfig>(File.ReadAllText(path), JsonOptions) ?? new NetworkRouteConfig();
        }
        catch (Exception ex) when (ex is IOException or JsonException or UnauthorizedAccessException)
        {
        }
        return new NetworkRouteConfig();
    }

    private static void SaveConfig(string path, NetworkRouteConfig config)
    {
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(path)!);
            string tmp = path + ".tmp";
            File.WriteAllText(tmp, JsonSerializer.Serialize(config, JsonOptions), new UTF8Encoding(false));
            File.Move(tmp, path, overwrite: true);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
        }
    }
}
