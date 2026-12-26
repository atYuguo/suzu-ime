#pragma once

// 设备同步（ime-201）：服务进程持有输入核心，同步服务跑在这里；设置程序经控制通道读状态、发操作。
// 照 macOS 的 DeviceSync.swift：
//
// - 设置程序打开同步页才创建服务。局域网由核心处理，仅授权本次页面访问，发现另行开启。
// - 同步页打开着、“蓝牙同步与发现”也开着，才查找并连接附近的设备（ble_sync.h）。
// - 只读实例（同一账号的另一个登录会话）不启动同步。

#include <windows.h>

#include <cstdint>
#include <functional>
#include <map>
#include <memory>
#include <mutex>
#include <string>
#include <utility>
#include <vector>

#include "ble_sync.h"
#include "core_bridge.h"
#include "util/json_lite.h"

namespace suzu::win::server {

class DeviceSync {
 public:
  using JsonKVList = std::vector<std::pair<std::string, suzu::input::json::Value>>;

  // on_config_applied：收到主机的配置并写入后调用（在核心的工作线程上），由调用方重读设置并部署
  DeviceSync(CoreBridge& bridge, std::string state_dir_utf8, std::function<void()> on_config_applied);
  ~DeviceSync();
  DeviceSync(const DeviceSync&) = delete;
  DeviceSync& operator=(const DeviceSync&) = delete;

  // 销毁核心之前调用：断开连接，停掉同步服务（等进行中的会话结束）
  void Stop();

  // 控制通道的 sync.* 动作。请求 JSON：{"peer","accept","prefs"}
  void Handle(const std::string& action, const JsonKVList& kv, uint32_t& out_status,
              std::string& out_json);

 private:
  struct Nearby {
    std::string id, name, platform;
    bool lan = false;
  };

  bool EnsureStarted();
  void StopNearby();   // 调用方持有 lifecycle_，停止连接并清空本次发现及配对状态
  // 本机显式授权，旧版的局域网开关、上游偏好和配对记录均不能授权蓝牙。
  void DropLinks(bool lan);   // 调用方持有 mu_
  bool NearbyOn() const;
  bool SetNearby(bool on);
  void OnEvent(const std::string& event, const std::string& detail);
  void AddNotice(const std::string& peer, bool ok, const std::string& text, bool pair);
  std::string StateJson();

  CoreBridge& bridge_;
  const std::string state_dir_;
  std::function<void()> on_config_applied_;

  std::mutex lifecycle_;   // 控制请求和停止串行，回调只拿 mu_
  std::mutex mu_;   // 下面的状态
  SuzuSync* sync_ = nullptr;
  std::shared_ptr<BleSync> ble_;
  bool lan_on_ = false;
  std::string my_id_, my_name_;
  std::map<std::string, Nearby> nearby_;   // 接上的设备，按设备 id
  std::string prompt_;                     // pair_code 事件的原始 JSON，空为没有
  std::map<std::string, std::string> busy_;
  bool pairing_ = false;
  int notice_seq_ = 0;
  std::vector<std::string> notices_;       // 每项一段 JSON
};

}  // namespace suzu::win::server
