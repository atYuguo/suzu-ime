// 桌面局域网传输。仅在同步页明确授权后创建，不持久化地址、授权或发现结果。
// 复用 Service 的链路和加密会话。发现包只列出可选地址，绝不据此主动连接。
#pragma once

#include <chrono>
#include <cstdint>
#include <map>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

namespace suzu::input::sync {

class Service;

struct LanInterface {
    uint32_t ip, mask;  // 主机字节序
    bool usable() const;
    bool accepts(uint32_t peer) const;
    bool operator==(LanInterface o) const { return ip == o.ip && mask == o.mask; }
};

class LanSync {
public:
    explicit LanSync(Service & service);
    ~LanSync();
    LanSync(const LanSync &) = delete;
    LanSync & operator=(const LanSync &) = delete;

    bool discover(bool on);
    bool connect(const std::string & address);
    // 同步页每秒读取，停止读取后自动撤销授权。过期的实例不能重新激活。
    std::string state_json();
    bool active() const;

#ifdef SUZU_LAN_TESTING
    // 仅测试目标：两端都绑定环回的临时端口，不接触用户所在网络。
    uint16_t test_port() const;
    void test_route(uint16_t port);
    void test_expire();
#endif

private:
    using Clock = std::chrono::steady_clock;
    bool live() const; // 已持有 mu_
    void run();
    void serve();

    Service & service_;
    mutable std::mutex mu_;
    bool enabled_ = true;
    bool discovery_ = false;
    Clock::time_point seen_ = Clock::now();
    std::chrono::system_clock::time_point wall_ = std::chrono::system_clock::now();
    std::vector<LanInterface> nets_;
    std::map<uint32_t, Clock::time_point> found_;
    std::string error_;
    uint32_t target_ = 0;
    bool connecting_ = false;
#ifdef SUZU_LAN_TESTING
    uint16_t test_port_ = 0, target_port_ = 0;
#endif
    std::thread worker_;
};

}  // namespace suzu::input::sync
