#include "device_sync.h"
#include "server_log.h"

#include <cstdio>
#include <filesystem>
#include <fstream>

#include <suzu/win/transport/pipe_endpoint.h>


namespace suzu::win::server {

namespace {

namespace json = suzu::input::json;

std::string W2U(const wchar_t* w) {
  std::string out;
  if (w) transport::WideToUtf8(w, out);
  return out;
}

const json::Value* Field(const DeviceSync::JsonKVList& kv, const char* key) {
  for (const auto& e : kv) {
    if (e.first == key) return &e.second;
  }
  return nullptr;
}

std::string StrField(const DeviceSync::JsonKVList& kv, const char* key) {
  const auto* v = Field(kv, key);
  return (v && v->kind == json::Value::String) ? v->str : std::string();
}

bool BoolField(const DeviceSync::JsonKVList& kv, const char* key, bool def) {
  const auto* v = Field(kv, key);
  return (v && v->kind == json::Value::Bool) ? v->b : def;
}

std::string ComputerName() {
  wchar_t buf[256]{};
  DWORD n = static_cast<DWORD>(std::size(buf));
  if (GetComputerNameExW(ComputerNamePhysicalDnsHostname, buf, &n) && n > 0) return W2U(buf);
  n = static_cast<DWORD>(std::size(buf));
  if (GetComputerNameW(buf, &n) && n > 0) return W2U(buf);
  return "Windows";
}

std::string TakeString(decltype(&suzu_string_free) free_fn, char* s) {
  if (!s) return {};
  std::string out(s);
  if (free_fn) free_fn(s);
  return out;
}

// 一层 JSON 里的字符串字段（事件 detail 用）
std::string JsonStr(const std::string& obj, const char* key) {
  std::vector<std::pair<std::string, json::Value>> kv;
  std::string err;
  if (!json::parse_flat_object(obj, &kv, &err)) return {};
  for (auto& e : kv) {
    if (e.first == key && e.second.kind == json::Value::String) return e.second.str;
  }
  return {};
}

bool JsonBool(const std::string& obj, const char* key) {
  std::vector<std::pair<std::string, json::Value>> kv;
  std::string err;
  if (!json::parse_flat_object(obj, &kv, &err)) return false;
  for (auto& e : kv) {
    if (e.first == key && e.second.kind == json::Value::Bool) return e.second.b;
  }
  return false;
}

void Log(const char* what, long code = 0) {
  ServerLog("stage=sync %s code=%ld", what, code);
}

}  // namespace

DeviceSync::DeviceSync(CoreBridge& bridge, std::string state_dir_utf8, std::function<void()> on_config_applied)
    : bridge_(bridge), state_dir_(std::move(state_dir_utf8)), on_config_applied_(std::move(on_config_applied)) {}

DeviceSync::~DeviceSync() { Stop(); }

bool DeviceSync::NearbyOn() const {
  std::error_code ec;
  return std::filesystem::is_regular_file(std::filesystem::u8path(state_dir_) / "hardened.BluetoothSync.enabled", ec);
}

bool DeviceSync::SetNearby(bool on) {
  const auto file = std::filesystem::u8path(state_dir_) / "hardened.BluetoothSync.enabled";
  std::error_code ec;
  if (!on) {
    std::filesystem::remove(file, ec);
    return !ec;
  }
  std::filesystem::create_directories(file.parent_path(), ec);
  if (ec) return false;
  std::ofstream out(file, std::ios::binary);
  out.close();
  return out.good();
}

bool DeviceSync::EnsureStarted() {
  const auto* api = bridge_.management_api();
  SuzuCore* core = bridge_.raw_core();
  std::lock_guard<std::mutex> lk(mu_);
  if (sync_) return true;
  if (!api || !core || !api->sync_create || !api->sync_destroy || !api->sync_link_open || !api->sync_link_start ||
      !api->sync_link_packet || !api->sync_link_ready || !api->sync_link_close || !api->sync_link_free ||
      !api->sync_pair_linked) {
    return false;
  }
  const std::string name = ComputerName();
  SuzuSync* h = nullptr;
  auto cb = [](void* user, const char* event, const char* detail) {
    if (user && event) static_cast<DeviceSync*>(user)->OnEvent(event, detail ? detail : "");
  };
  if (api->sync_create(core, name.c_str(), "windows", cb, this, &h) != SUZU_OK || !h) {
    Log("create_failed");
    return false;
  }
  sync_ = h;
  my_name_ = name;
  char* ident = nullptr;
  if (api->sync_identity_json && api->sync_identity_json(h, &ident) == SUZU_OK) {
    my_id_ = JsonStr(TakeString(api->string_free, ident), "id");
  }
  Log("started");
  return true;
}

void DeviceSync::DropLinks(bool lan) {
  for (auto it = nearby_.begin(); it != nearby_.end();) {
    if (it->second.lan != lan) { ++it; continue; }
    busy_.erase(it->first);
    if (!prompt_.empty() && JsonStr(prompt_, "peer") == it->first) prompt_.clear();
    it = nearby_.erase(it);
  }
  if (nearby_.empty()) pairing_ = false;
}

void DeviceSync::StopNearby() {
  std::shared_ptr<BleSync> ble;
  SuzuSync* lan = nullptr;
  {
    std::lock_guard<std::mutex> lk(mu_);
    ble.swap(ble_);
    if (lan_on_) lan = sync_;
    lan_on_ = false;
    nearby_.clear();
    prompt_.clear();
    busy_.clear();
    pairing_ = false;
  }
  ble.reset();   // 断开的回调里会拿 mu_，这里不能持有
  const auto* api = bridge_.management_api();
  if (lan && api && api->sync_lan_set) api->sync_lan_set(lan, false);
}

void DeviceSync::Stop() {
  std::lock_guard<std::mutex> control(lifecycle_);
  SuzuSync* h = nullptr;
  {
    std::lock_guard<std::mutex> lk(mu_);
    h = sync_;
    sync_ = nullptr;
  }
  StopNearby();
  if (h) {
    const auto* api = bridge_.management_api();
    if (api && api->sync_destroy) api->sync_destroy(h);   // 等进行中的会话结束；回调里会拿 mu_，这里不能持有
  }
}

// ------------------------------------------------------------------ 事件（核心的工作线程）

void DeviceSync::OnEvent(const std::string& event, const std::string& detail) {
  const std::string peer = JsonStr(detail, "peer");
  bool apply_config = false;
  {
    std::lock_guard<std::mutex> lk(mu_);
    // 正在关闭的连接仍可能回调，不能把已经清空的设备、配对码或进度放回状态。
    if (!sync_ || (!ble_ && !lan_on_ && (event == "link" || event == "pair_code" || event == "sync_progress"))) return;
    if (event == "pair_code") {
      if (nearby_.count(peer)) prompt_ = detail;
    } else if (event == "paired") {
      prompt_.clear();
      pairing_ = false;
    } else if (event == "link") {
      const bool lan = JsonBool(detail, "lan");
      if (JsonBool(detail, "up")) {
        if (lan ? !lan_on_ : !ble_) return;
        Nearby n;
        n.lan = lan;
        n.id = peer;
        n.name = JsonStr(detail, "name");
        n.platform = JsonStr(detail, "platform");
        nearby_[peer] = n;
      } else if (nearby_.count(peer) && nearby_.at(peer).lan == lan) {
        nearby_.erase(peer);
        if (!prompt_.empty() && JsonStr(prompt_, "peer") == peer) prompt_.clear();
      }
    } else if (event == "unpaired") {
      busy_.erase(peer);
    } else if (event == "pair_failed") {
      prompt_.clear();
      pairing_ = false;
      AddNotice(peer, false, JsonStr(detail, "error"), true);
    } else if (event == "sync_progress") {
      busy_[peer] = JsonStr(detail, "stage");
    } else if (event == "synced") {
      busy_.erase(peer);
      const bool ok = JsonBool(detail, "ok");
      const bool unpaired = JsonBool(detail, "unpaired");
      std::string text = JsonStr(detail, ok ? "note" : "error");
      if (unpaired && text.empty()) text = "对方已解除配对";
      AddNotice(peer, ok || unpaired, text, false);
      const std::string applied = JsonStr(detail, "config_applied");
      apply_config = ok && !applied.empty() && applied != "[]";
    }
  }
  // 收到对方的配置：重新读设置并部署，让需要部署的项生效
  if (apply_config && on_config_applied_) on_config_applied_();
}

void DeviceSync::AddNotice(const std::string& peer, bool ok, const std::string& text, bool pair) {
  notice_seq_++;
  notices_.push_back("{\"seq\":" + std::to_string(notice_seq_) + ",\"peer\":" + json::quote(peer) +
                     ",\"ok\":" + (ok ? "true" : "false") + ",\"text\":" + json::quote(text) +
                     ",\"pair\":" + (pair ? "true" : "false") + "}");
  if (notices_.size() > 8) notices_.erase(notices_.begin(), notices_.end() - 8);
}

// ------------------------------------------------------------------ 控制通道

void DeviceSync::Handle(const std::string& action, const JsonKVList& kv, uint32_t& out_status,
                        std::string& out_json) {
  std::lock_guard<std::mutex> control(lifecycle_);
  out_status = SUZU_OK;
  if (action == "sync.leave") {
    StopNearby();
    out_json = R"({"nearby_on":false,"searching":false,"bluetooth":"none","lan":{}})";
    return;
  }
  if (!EnsureStarted()) {   // 打开同步页：开始用同步功能
    out_status = SUZU_E_NOT_READY;
    out_json = "{\"error\":\"输入核心不支持设备同步或尚未就绪\"}";
    return;
  }
  const auto* api = bridge_.management_api();
  SuzuSync* h = nullptr;
  {
    std::lock_guard<std::mutex> lk(mu_);
    h = sync_;
  }
  if (!api || !h) {
    out_status = SUZU_E_NOT_READY;
    out_json = "{\"error\":\"输入核心不支持设备同步或尚未就绪\"}";
    return;
  }
  const std::string peer = StrField(kv, "peer");
  auto fail = [&](const char* err) {
    out_status = SUZU_E_INVALID_ARGUMENT;
    out_json = std::string("{\"error\":") + json::quote(err) + "}";
  };

  const bool change = action == "sync.nearby";
  const auto* accept = Field(kv, "accept");
  if (change && (!accept || accept->kind != json::Value::Bool)) return fail("未指定蓝牙同步权限");
  const bool enabled = change ? accept->b : NearbyOn();
  if (!enabled) {
    std::shared_ptr<BleSync> stopped;
    std::lock_guard<std::mutex> lk(mu_);
    stopped.swap(ble_);
    DropLinks(false);
  }
  if (change && !SetNearby(enabled)) return fail("无法保存蓝牙同步权限");
  std::shared_ptr<BleSync> ble;
  bool lan;
  {
    std::lock_guard<std::mutex> lk(mu_);
    ble = ble_;
    lan = lan_on_;
  }
  if (action == "sync.state" || change) {
    if (enabled) {
      if (!ble) {
        ble = std::make_shared<BleSync>(*api, h);
        std::lock_guard<std::mutex> lk(mu_);
        ble_ = ble;
      }
      ble->KeepAlive();
    }
  } else if (action == "sync.lan") {
    if (!accept || accept->kind != json::Value::Bool) return fail("未指定局域网同步权限");
    if (!api->sync_lan_set || !api->sync_lan_state_json || api->sync_lan_set(h, accept->b) != SUZU_OK)
      return fail("输入核心无法启用局域网同步");
    std::lock_guard<std::mutex> lk(mu_);
    lan_on_ = accept->b;
    if (!lan_on_) DropLinks(true);
  } else if (action == "sync.lan_discover") {
    if (!lan || !accept || accept->kind != json::Value::Bool || !api->sync_lan_discover ||
        api->sync_lan_discover(h, accept->b) != SUZU_OK) return fail("请先开启局域网同步并明确指定发现权限");
  } else if (action == "sync.lan_connect") {
    if (!lan || !api->sync_lan_connect) return fail("请先开启局域网同步");
    if (peer.find('\0') != std::string::npos || api->sync_lan_connect(h, peer.c_str()) != SUZU_OK)
      return fail("请输入同一局域网中其他设备的私有 IPv4 地址，并等待上一次连接结束");
  } else if (!ble && !lan && (action == "sync.pair" || action == "sync.now" || action == "sync.confirm")) {
    return fail("设备同步已关闭");
  } else if (action == "sync.pair") {
    {
      std::lock_guard<std::mutex> lk(mu_);
      if (!nearby_.count(peer)) return fail("请先连接对方设备");
      pairing_ = true;   // 先标上：失败的事件可能在调用返回前就到了
    }
    if (api->sync_pair_linked(h, peer.c_str(), BoolField(kv, "accept", false)) != SUZU_OK) {
      {
        std::lock_guard<std::mutex> lk(mu_);
        pairing_ = false;
      }
      return fail("无法发起配对");
    }
  } else if (action == "sync.confirm") {
    // 已经没有等待确认的配对（超时或对方先取消）时也算处理完
    if (api->sync_confirm) (void)api->sync_confirm(h, peer.c_str(), BoolField(kv, "accept", false));
    std::lock_guard<std::mutex> lk(mu_);
    prompt_.clear();
  } else if (action == "sync.now") {
    {
      // 先标“同步中”再发起：没做成时 synced 事件可能在调用返回前就到了
      std::lock_guard<std::mutex> lk(mu_);
      busy_[peer] = "connect";
    }
    if (!api->sync_now || api->sync_now(h, peer.c_str()) != SUZU_OK) {
      {
        std::lock_guard<std::mutex> lk(mu_);
        busy_.erase(peer);
      }
      return fail("没有连上对方，请确认两台设备都已打开同步页面并启用了相同的连接方式");
    }
  } else if (action == "sync.set_peer") {
    const std::string prefs = StrField(kv, "prefs");
    if (!api->sync_set_peer || api->sync_set_peer(h, peer.c_str(), prefs.empty() ? "{}" : prefs.c_str()) != SUZU_OK)
      return fail("设置没有保存");
  } else if (action == "sync.forget") {
    if (!api->sync_forget || api->sync_forget(h, peer.c_str()) != SUZU_OK) return fail("取消配对失败");
  } else {
    out_status = SUZU_E_NOT_FOUND;
    out_json = "{\"error\":\"未知的控制动作\"}";
    return;
  }
  out_json = StateJson();
}

std::string DeviceSync::StateJson() {
  const auto* api = bridge_.management_api();
  std::string peers = "[]";
  SuzuSync* h = nullptr;
  std::shared_ptr<BleSync> ble;
  {
    std::lock_guard<std::mutex> lk(mu_);
    h = sync_;
    ble = ble_;
  }
  const std::string bluetooth = ble ? ble->State() : "none";
  if (h && api && api->sync_peers_json) {
    char* raw = nullptr;
    if (api->sync_peers_json(h, &raw) == SUZU_OK) peers = TakeString(api->string_free, raw);
    if (peers.empty()) peers = "[]";
  }
  std::string lan = "{}";
  if (h && api && api->sync_lan_state_json) {
    char* raw = nullptr;
    if (api->sync_lan_state_json(h, &raw) == SUZU_OK) lan = TakeString(api->string_free, raw);
    if (lan.empty()) lan = "{}";
  }
  const bool searching = ble && ble->Searching();
  const bool visible = !ble || ble->Visible();
  const bool nearby_on = NearbyOn();
  std::lock_guard<std::mutex> lk(mu_);
  if (lan_on_ && lan == "{}") {
    lan_on_ = false;
    DropLinks(true);
  }
  std::string o = "{\"id\":" + json::quote(my_id_) + ",\"name\":" + json::quote(my_name_) + ",\"peers\":" + peers;
  o += ",\"lan\":" + lan + ",\"nearby\":[";
  bool first = true;
  for (const auto& e : nearby_) {
    const Nearby& n = e.second;
    if (!first) o += ",";
    first = false;
    o += "{\"id\":" + json::quote(n.id) + ",\"name\":" + json::quote(n.name) + ",\"platform\":" + json::quote(n.platform) +
         ",\"lan\":" + (n.lan ? "true" : "false") + "}";
  }
  o += "],\"progress\":{";
  first = true;
  for (const auto& b : busy_) {
    if (!first) o += ",";
    first = false;
    o += json::quote(b.first) + ":" + json::quote(b.second);
  }
  o += "},\"busy\":[";
  first = true;
  for (const auto& b : busy_) {
    if (!first) o += ",";
    first = false;
    o += json::quote(b.first);
  }
  o += std::string("],\"pairing\":") + (pairing_ ? "true" : "false") + ",\"searching\":" + (searching ? "true" : "false") +
       ",\"bluetooth\":" + json::quote(bluetooth) + ",\"visible\":" + (visible ? "true" : "false") +
       ",\"nearby_on\":" + (nearby_on ? "true" : "false") + ",\"notices\":[";
  for (size_t i = 0; i < notices_.size(); i++) o += (i ? "," : "") + notices_[i];
  o += "]";
  if (!prompt_.empty()) o += ",\"prompt\":" + prompt_;
  return o + "}";
}

}  // namespace suzu::win::server
