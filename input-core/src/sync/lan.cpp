#include "sync/lan.h"

#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <winsock2.h>
#include <ws2tcpip.h>
#include <iphlpapi.h>
#else
#include <arpa/inet.h>
#include <cerrno>
#include <fcntl.h>
#include <ifaddrs.h>
#include <net/if.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <sys/socket.h>
#include <unistd.h>
#endif

#include <algorithm>
#include <array>
#include <atomic>
#include <cstring>
#include <memory>

#include "sync/service.h"
#include "util/json_lite.h"

namespace suzu::input::sync {

namespace {

using namespace std::chrono_literals;
using Clock = std::chrono::steady_clock;
constexpr uint16_t kPort = 47321;
constexpr size_t kMaxLinks = 6, kPacket = 16384;
constexpr auto kExpiry = 15s;
constexpr char kBeacon[] = "Suzu-LAN/1";
constexpr char kMagic[] = "SZL1";

// 局域网同步只接受与本机网卡直连的私有 IPv4 单播。掩码过宽时也不越过私有地址段。
uint32_t private_mask(uint32_t ip) {
    if ((ip >> 24) == 10) return 0xff000000;
    if ((ip >> 20) == 0xac1) return 0xfff00000;
    if ((ip >> 16) == 0xc0a8) return 0xffff0000;
    return 0;
}

#ifdef _WIN32
using Fd = SOCKET;
using Poll = WSAPOLLFD;
using Len = int;
constexpr Fd invalid = INVALID_SOCKET;
int wait_io(Poll * fds, size_t n, int ms) { return WSAPoll(fds, static_cast<ULONG>(n), ms); }
bool blocked() {
    const int e = WSAGetLastError();
    return e == WSAEWOULDBLOCK || e == WSAEINPROGRESS || e == WSAEINTR;
}
void drop(Fd s) { closesocket(s); }
#else
using Fd = int;
using Poll = pollfd;
using Len = socklen_t;
constexpr Fd invalid = -1;
int wait_io(Poll * fds, size_t n, int ms) { return poll(fds, static_cast<nfds_t>(n), ms); }
bool blocked() { return errno == EWOULDBLOCK || errno == EAGAIN || errno == EINPROGRESS || errno == EINTR; }
void drop(Fd s) { ::close(s); }
#endif

bool option(Fd fd, int level, int key, int v) {
    return setsockopt(fd, level, key, reinterpret_cast<const char *>(&v), sizeof v) == 0;
}

sockaddr_in endpoint(uint32_t ip, uint16_t port) {
    sockaddr_in v{};
    v.sin_family = AF_INET;
    v.sin_port = htons(port);
#ifdef SUZU_LAN_TESTING
    // 测试把 192.168.4.35/24 映射到环回端口，所有系统调用只能访问本机。
    (void)ip;
    v.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
#else
    v.sin_addr.s_addr = htonl(ip);
#endif
    return v;
}

uint32_t source_ip(const sockaddr_in & addr) {
    const auto value = ntohl(addr.sin_addr.s_addr);
#ifdef SUZU_LAN_TESTING
    if (value == INADDR_LOOPBACK) return 0xc0a80424;
#endif
    return value;
}

std::string numeric(uint32_t ip) {
    char text[INET_ADDRSTRLEN]{};
    in_addr addr{};
    addr.s_addr = htonl(ip);
    return inet_ntop(AF_INET, &addr, text, sizeof text) ? text : "";
}

std::vector<LanInterface> interfaces() {
#ifdef SUZU_LAN_TESTING
    return {{0xc0a80423, 0xffffff00}};
#else
    std::vector<LanInterface> result;
    const auto add = [&](LanInterface net) {
        if (net.usable() && result.size() < 16 &&
            std::find(result.begin(), result.end(), net) == result.end()) result.push_back(net);
    };
#ifdef _WIN32
    ULONG bytes = 16384;
    std::vector<unsigned char> buffer;
    for (int i = 0; i < 3 && bytes <= 1u << 20; ++i) {
        buffer.resize(bytes);
        auto * head = reinterpret_cast<IP_ADAPTER_ADDRESSES *>(buffer.data());
        const ULONG status = GetAdaptersAddresses(AF_INET, GAA_FLAG_SKIP_ANYCAST | GAA_FLAG_SKIP_MULTICAST |
                                                  GAA_FLAG_SKIP_DNS_SERVER, nullptr, head, &bytes);
        if (status == ERROR_BUFFER_OVERFLOW) continue;
        if (status != NO_ERROR) break;
        for (auto * a = head; a; a = a->Next) {
            if (a->OperStatus != IfOperStatusUp ||
                (a->IfType != IF_TYPE_ETHERNET_CSMACD && a->IfType != IF_TYPE_IEEE80211)) continue;
            for (auto * u = a->FirstUnicastAddress; u; u = u->Next) {
                const auto * sa = u->Address.lpSockaddr;
                const auto bits = u->OnLinkPrefixLength;
                if (!sa || sa->sa_family != AF_INET || !bits || bits > 30) continue;
                add({ntohl(reinterpret_cast<const sockaddr_in *>(sa)->sin_addr.s_addr), 0xffffffffu << (32 - bits)});
            }
        }
        break;
    }
#else
    ifaddrs * list = nullptr;
    if (getifaddrs(&list) == 0) {
        for (auto * i = list; i; i = i->ifa_next) {
            const unsigned flags = i->ifa_flags;
            if (!i->ifa_addr || !i->ifa_netmask || i->ifa_addr->sa_family != AF_INET ||
                !(flags & IFF_UP) || !(flags & IFF_BROADCAST) || (flags & (IFF_LOOPBACK | IFF_POINTOPOINT))) continue;
            add({ntohl(reinterpret_cast<sockaddr_in *>(i->ifa_addr)->sin_addr.s_addr),
                 ntohl(reinterpret_cast<sockaddr_in *>(i->ifa_netmask)->sin_addr.s_addr)});
        }
        freeifaddrs(list);
    }
#endif
    std::sort(result.begin(), result.end(), [](auto a, auto b) { return a.ip < b.ip; });
    return result;
#endif
}

bool remote(const std::vector<LanInterface> & nets, uint32_t ip) {
    return std::none_of(nets.begin(), nets.end(), [&](auto n) { return ip == n.ip; }) &&
           std::any_of(nets.begin(), nets.end(), [&](auto n) { return n.accepts(ip); });
}

// 网络工作线程持有描述符，核心的发送线程借用。退出时先停发，再关闭描述符，
// 防止系统复用后旧回调写到新连接，也让 Windows 上所有 close 都先于 WSACleanup。
struct Socket {
    Fd fd;
    std::atomic<bool> ended{false};

    explicit Socket(Fd s) : fd(s) {}
    ~Socket() { if (fd != invalid) drop(fd); }
    void disconnect() {
        ended = true;
        std::lock_guard<std::mutex> lock(send_mu_);
        ::shutdown(fd, 2);
        drop(fd);
        fd = invalid;
    }

    bool prepare(bool tcp) {
#ifdef _WIN32
        u_long on = 1;
        if (ioctlsocket(fd, FIONBIO, &on) != 0) return false;
#else
        if (fcntl(fd, F_SETFD, FD_CLOEXEC) != 0 || fcntl(fd, F_SETFL, O_NONBLOCK) != 0) return false;
#ifdef SO_NOSIGPIPE
        if (!option(fd, SOL_SOCKET, SO_NOSIGPIPE, 1)) return false;
#endif
#endif
        if (tcp) {
            if (!option(fd, IPPROTO_IP, IP_TTL, 1)) return false;
            option(fd, IPPROTO_TCP, TCP_NODELAY, 1);
        }
        return true;
    }

    bool bind_to(uint32_t ip, uint16_t port) {
        if (port) {
#ifdef _WIN32
            if (!option(fd, SOL_SOCKET, SO_EXCLUSIVEADDRUSE, 1)) return false;
#else
            option(fd, SOL_SOCKET, SO_REUSEADDR, 1);
#endif
        }
        auto addr = endpoint(ip, port);
        return ::bind(fd, reinterpret_cast<sockaddr *>(&addr), sizeof addr) == 0;
    }

    // 每条 TCP 流以 SZL1 开始，此后每个核心链路包前有一个 16 位大端长度。
    // 仅由该连接独立的 PacketStream 发送线程调用，不排队积累大词库。
    int send_packet(const uint8_t * data, size_t n) {
        std::lock_guard<std::mutex> lock(send_mu_);
        if (ended || !n || n > kPacket) return -1;
        std::array<char, kPacket + 6> buf;
        size_t size = 0;
        if (first_) {
            std::memcpy(buf.data(), kMagic, 4);
            size = 4;
            first_ = false;
        }
        buf[size++] = char(n >> 8);
        buf[size++] = char(n);
        std::memcpy(buf.data() + size, data, n);
        size += n;
        const auto until = Clock::now() + 5s;
        for (size_t pos = 0; pos < size;) {
            if (ended || Clock::now() >= until) return -1;
#ifdef MSG_NOSIGNAL
            constexpr int flags = MSG_NOSIGNAL;
#else
            constexpr int flags = 0;
#endif
            const auto written = ::send(fd, buf.data() + pos, static_cast<int>(size - pos), flags);
            if (written > 0) pos += written;
            else if (written < 0 && blocked()) {
                Poll out{fd, POLLOUT, 0};
                if (wait_io(&out, 1, 100) < 0 && !blocked()) return -1;
            } else return -1;
        }
        return 1;
    }

private:
    std::mutex send_mu_;
    bool first_ = true;
};

using Sock = std::shared_ptr<Socket>;
Sock make_socket(bool tcp, Fd accepted = invalid) {
    auto s = std::make_shared<Socket>(accepted == invalid ? ::socket(AF_INET, tcp ? SOCK_STREAM : SOCK_DGRAM, 0) : accepted);
    return s->fd != invalid && s->prepare(tcp) ? s : nullptr;
}

struct Connection {
    Sock socket;
    std::shared_ptr<PacketStream> stream;
    uint32_t address;
    bool outbound;
    bool hello = false;
    const Clock::time_point deadline = Clock::now() + 5s;
    std::string incoming;

    Connection(Sock s, uint32_t ip, bool dial) : socket(std::move(s)), address(ip), outbound(dial) {}
    ~Connection() {
        socket->disconnect();
        if (stream && !stream->closed()) stream->close(LinkClose::Down);
    }

    bool start(Service & service) {
        Len len = sizeof(int);
        int err = 0;
        if (getsockopt(socket->fd, SOL_SOCKET, SO_ERROR, reinterpret_cast<char *>(&err), &len) != 0 || err) return false;
        stream = service.open_link(outbound, kPacket,
            [s = socket](const uint8_t * data, size_t n) { return s->send_packet(data, n); },
            [s = socket](LinkClose) { s->ended = true; }, true);
        if (!stream) return false;
        stream->start();
        return true;
    }

    bool receive() {
        char buf[kPacket + 6];
        const auto n = ::recv(socket->fd, buf, sizeof buf, 0);
        if (n <= 0) return n < 0 && blocked();
        incoming.append(buf, n);
        size_t pos = 0;
        if (!hello) {
            if (incoming.size() < 6) return true;
            if (incoming.compare(0, 4, kMagic) != 0) return false;
            pos = 4;
        }
        while (incoming.size() - pos >= 2) {
            const auto * p = reinterpret_cast<const uint8_t *>(incoming.data() + pos);
            const size_t len = (size_t(p[0]) << 8) | p[1];
            if (!len || len > kPacket || (!hello && len != 4)) return false;
            if (incoming.size() - pos < len + 2) break;
            if (!hello && (p[2] != 0x10 || p[3] != PacketStream::kVersion)) return false;
            hello = true;
            stream->on_packet(p + 2, len);
            pos += len + 2;
            if (stream->closed()) return false;
        }
        // 半个 HELLO 还未读完时，保留开头的魔数供下次检查。
        if (hello) incoming.erase(0, pos);
        return true;
    }
};

}  // namespace

bool LanInterface::usable() const {
    const uint32_t range = private_mask(ip);
    const uint32_t host = ~mask;
    return range && (mask & range) == range && host >= 3 && (host & (host + 1)) == 0 &&
           (ip & host) && (ip & host) != host;
}

bool LanInterface::accepts(uint32_t peer) const {
    return usable() && peer != ip && (peer & mask) == (ip & mask) && (peer & ~mask) && (peer & ~mask) != ~mask;
}

LanSync::LanSync(Service & service) : service_(service), worker_([this] { run(); }) {}

LanSync::~LanSync() {
    {
        std::lock_guard<std::mutex> lock(mu_);
        enabled_ = false;
    }
    worker_.join();
}

bool LanSync::live() const {
    return enabled_ && Clock::now() - seen_ < kExpiry && std::chrono::system_clock::now() - wall_ < kExpiry;
}

bool LanSync::active() const {
    std::lock_guard<std::mutex> lock(mu_);
    return live();
}

bool LanSync::discover(bool on) {
    std::lock_guard<std::mutex> lock(mu_);
    if (!live()) return false;
    discovery_ = on;
    if (!on) found_.clear();
    error_.clear();
    return true;
}

bool LanSync::connect(const std::string & address) {
    in_addr addr{};
    if (address.size() > 15 || address.find('\0') != std::string::npos ||
        inet_pton(AF_INET, address.c_str(), &addr) != 1) return false;
    const uint32_t ip = ntohl(addr.s_addr);
    std::lock_guard<std::mutex> lock(mu_);
    if (!live() || connecting_ || numeric(ip) != address || !remote(nets_, ip)) return false;
    target_ = ip;
    connecting_ = true;
    error_.clear();
    return true;
}

std::string LanSync::state_json() {
    std::lock_guard<std::mutex> lock(mu_);
    if (!live()) return "{}";
    seen_ = Clock::now();
    wall_ = std::chrono::system_clock::now();
    std::string o = std::string("{\"on\":true,\"discover\":") + (discovery_ ? "true" : "false") +
                    ",\"connecting\":" + (connecting_ ? "true" : "false") + ",\"error\":" + json::quote(error_) +
                    ",\"addresses\":[";
    for (const auto & n : nets_) {
        if (o.back() != '[') o += ',';
        o += json::quote(numeric(n.ip));
    }
    o += "],\"found\":[";
    for (const auto & f : found_) {
        if (o.back() != '[') o += ',';
        o += json::quote(numeric(f.first));
    }
    return o + "]}";
}

void LanSync::run() {
#ifdef _WIN32
    WSADATA data{};
    const bool ready = WSAStartup(MAKEWORD(2, 2), &data) == 0;
    if (ready)
#endif
    try {
        serve();
    } catch (...) {
        // 资源不足或系统网络接口异常也要关闭全部连接。
    }
#ifdef _WIN32
    if (ready) WSACleanup();
#endif
    std::lock_guard<std::mutex> lock(mu_);
    enabled_ = false;
    nets_.clear();
    found_.clear();
}

void LanSync::serve() {
    std::vector<LanInterface> nets;
    std::map<Fd, std::pair<Sock, LanInterface>> listeners;
    std::map<Fd, std::unique_ptr<Connection>> links;
    Sock udp;
    auto refresh = Clock::time_point{}, announce = refresh, next_accept = refresh;
    auto report = [&](const char * why, bool dial = false) {
        std::lock_guard<std::mutex> lock(mu_);
        if (dial) connecting_ = false;
        error_ = why;
    };
    const char * failed = "连接失败，请检查对方是否开启局域网同步，以及系统的本地网络和防火墙权限。";
    while (active()) {
        const auto now = Clock::now();
        if (now >= refresh) {
            refresh = now + 3s;
            const auto current = interfaces();
            if (current != nets) {
                // 地址或掩码发生变化，旧连接不能跟着切换到新网络。
                links.clear();
                listeners.clear();
                udp.reset();
                nets = current;
                std::lock_guard<std::mutex> lock(mu_);
                nets_ = nets;
                found_.clear();
                target_ = 0;
                connecting_ = false;
                error_.clear();
            }
            for (const auto & net : nets) {
                if (std::any_of(listeners.begin(), listeners.end(),
                                [&](const auto & p) { return p.second.second == net; })) continue;
                auto server = make_socket(true);
#ifdef SUZU_LAN_TESTING
                constexpr uint16_t port = 0;
#else
                constexpr uint16_t port = kPort;
#endif
                if (!server || !server->bind_to(net.ip, port) || ::listen(server->fd, 4) != 0) {
                    report("无法监听本机 TCP 端口 47321。仍可尝试连接对方。");
                    continue;
                }
                listeners.emplace(server->fd, std::make_pair(server, net));
#ifdef SUZU_LAN_TESTING
                sockaddr_in bound{};
                Len size = sizeof bound;
                getsockname(server->fd, reinterpret_cast<sockaddr *>(&bound), &size);
                std::lock_guard<std::mutex> lock(mu_);
                test_port_ = ntohs(bound.sin_port);
#endif
            }
        }

        bool discover;
        uint32_t ip;
        uint16_t port = kPort;
        {
            std::lock_guard<std::mutex> lock(mu_);
            if (!live()) return;
            discover = discovery_;
            ip = target_;
            target_ = 0;
#ifdef SUZU_LAN_TESTING
            port = target_port_;
#endif
            for (auto it = found_.begin(); it != found_.end();) {
                if (now - it->second > 10s) it = found_.erase(it);
                else ++it;
            }
        }
        if (!discover || nets.empty()) {
            udp.reset();
            announce = {};
        } else if (now >= announce) {
            announce = now + 3s;
            if (!udp) {
                udp = make_socket(false);
#ifdef SUZU_LAN_TESTING
                const bool bound = udp && udp->bind_to(0x7f000001, 0);
#else
                const bool bound = udp && udp->bind_to(INADDR_ANY, kPort);
#endif
                if (!bound) {
                    udp.reset();
                    report("局域网发现不可用，请输入对方的 IP 地址连接。");
                }
            }
            // 只在用户同时允许发现时向本子网定向广播，数据报里没有名称、设备 ID 或配对信息。
            for (auto net : nets) {
                if (!udp) break;
                auto beacon = make_socket(false);
                if (!beacon || !beacon->bind_to(net.ip, 0) || !option(beacon->fd, SOL_SOCKET, SO_BROADCAST, 1) ||
                    !option(beacon->fd, IPPROTO_IP, IP_TTL, 1)) continue;
#ifdef SUZU_LAN_TESTING
                sockaddr_in dest{};
                Len len = sizeof dest;
                getsockname(udp->fd, reinterpret_cast<sockaddr *>(&dest), &len);
#else
                auto dest = endpoint(net.ip | ~net.mask, kPort);
#endif
                std::lock_guard<std::mutex> lock(mu_);
                if (!live() || !discovery_) break;
                sendto(beacon->fd, kBeacon, sizeof kBeacon - 1, 0, reinterpret_cast<sockaddr *>(&dest), sizeof dest);
            }
        }

        if (ip) {
            auto dial = [&]() {
                if (links.size() >= kMaxLinks) return false;
                uint32_t local = 0, mask = 0;
                for (auto net : nets) {
                    if (net.accepts(ip) && net.mask > mask) {
                        local = net.ip;
                        mask = net.mask;
                    }
                }
                if (!local) return false;
                for (auto & entry : links)
                    if (entry.second->address == ip) return false;
                auto s = make_socket(true);
                if (!s || !s->bind_to(local, 0)) return false;
                auto dest = endpoint(ip, port);
                if (!active()) return false;
                if (::connect(s->fd, reinterpret_cast<sockaddr *>(&dest), sizeof dest) && !blocked()) return false;
                links.emplace(s->fd, std::make_unique<Connection>(s, ip, true));
                return true;
            };
            if (!dial()) report(failed, true);
        }

        std::vector<Poll> fds;
        for (const auto & p : listeners) fds.push_back({p.first, POLLIN, 0});
        if (udp) fds.push_back({udp->fd, POLLIN, 0});
        for (auto it = links.begin(); it != links.end();) {
            auto & c = *it->second;
            if (c.socket->ended || (!c.hello && now >= c.deadline)) {
                if (!c.hello && c.outbound) report(failed, true);
                it = links.erase(it);
            } else {
                fds.push_back({it->first, static_cast<short>(c.stream ? POLLIN : POLLOUT), 0});
                ++it;
            }
        }
        if (fds.empty()) {
            std::this_thread::sleep_for(100ms);
            continue;
        }
        if (wait_io(fds.data(), fds.size(), 100) < 0) {
            if (!blocked()) std::this_thread::sleep_for(100ms);
            continue;
        }
        if (!active()) return;
        for (const auto & item : fds) {
            if (!item.revents) continue;
            sockaddr_in from{};
            Len size = sizeof from;
            if (udp && item.fd == udp->fd) {
                char body[64];
                const auto n = recvfrom(item.fd, body, sizeof body, 0, reinterpret_cast<sockaddr *>(&from), &size);
                if (n != static_cast<int>(sizeof kBeacon - 1) || std::memcmp(body, kBeacon, sizeof kBeacon - 1)) continue;
                const auto addr = source_ip(from);
                if (!remote(nets, addr)) continue;
                std::lock_guard<std::mutex> lock(mu_);
                if (discovery_ && (found_.size() < 32 || found_.count(addr))) found_[addr] = now;
                continue;
            }
            const auto server = listeners.find(item.fd);
            if (server != listeners.end()) {
                const auto fd = ::accept(item.fd, reinterpret_cast<sockaddr *>(&from), &size);
                if (fd == invalid) continue;
                auto s = make_socket(true, fd);
                const auto addr = source_ip(from);
                if (!remote(nets, addr) || !server->second.second.accepts(addr)) continue;
                if (!s || links.size() >= kMaxLinks || now < next_accept ||
                    std::any_of(links.begin(), links.end(), [&](const auto & p) {
                        return !p.second->outbound && p.second->address == addr;
                    })) continue;
                next_accept = now + 150ms;
                auto c = std::make_unique<Connection>(s, addr, false);
                if (c->start(service_)) links.emplace(fd, std::move(c));
                continue;
            }
            auto p = links.find(item.fd);
            if (p == links.end()) continue;
            auto & c = *p->second;
            const bool pending = c.outbound && !c.hello;
            const bool ok = c.stream ? c.receive() : c.start(service_);
            if (pending && (!ok || c.hello)) report(ok ? "" : failed, true);
            if (!ok) links.erase(p);
        }
    }
}

#ifdef SUZU_LAN_TESTING
uint16_t LanSync::test_port() const {
    std::lock_guard<std::mutex> lock(mu_);
    return test_port_;
}
void LanSync::test_route(uint16_t port) {
    std::lock_guard<std::mutex> lock(mu_);
    target_port_ = port;
}
void LanSync::test_expire() {
    std::lock_guard<std::mutex> lock(mu_);
    seen_ -= kExpiry;
}
#endif

}  // namespace suzu::input::sync
