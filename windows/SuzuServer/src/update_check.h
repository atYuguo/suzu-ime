#pragma once

#include <functional>
#include <string>
#include <thread>

namespace suzu::win::server {

// 低频更新检查的定时器。联网与判断都在设置应用里（SuzuSettings.exe --background-update-check，
// 成功检查后间隔 24 小时，同一版本的系统通知每 3 天最多一次，见 Services/UpdateService.cs）。
// 启动 1 分钟后、之后每小时查看一次本机联网权限，仅在开启时调起设置程序。它的退出码为 10 时，
// 从状态文件读出要提醒的版本号交给 on_notify（托盘通知）。
class UpdateCheckTimer {
 public:
  UpdateCheckTimer() = default;
  ~UpdateCheckTimer();

  UpdateCheckTimer(const UpdateCheckTimer&) = delete;
  UpdateCheckTimer& operator=(const UpdateCheckTimer&) = delete;

  void Start(std::wstring settings_exe, std::wstring state_file,
             std::function<void(const std::wstring& version)> on_notify);
  void Stop();

 private:
  void ThreadProc();
  void RunOnce();

  std::wstring settings_exe_;
  std::wstring state_file_;
  std::function<void(const std::wstring&)> on_notify_;
  void* stop_event_ = nullptr;
  std::thread thread_;
};

// 与设置程序共用本机授权标记，不沿用上游的自动检查设置。
bool HasUpdateInternetPermission(const std::wstring& state_file);

// 从 update_state.hardened.json 里取 lastNotifiedVersion 的值；取不到返回空串。只认这一个顶层字符串字段
std::wstring ReadNotifiedVersion(const std::string& json);

}  // namespace suzu::win::server
