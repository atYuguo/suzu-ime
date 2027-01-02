#pragma once

#include <windows.h>
#include <shlobj.h>
#include <filesystem>

namespace suzu::win::server::network_policy {

// Keep in sync with SuzuSettings/Services/NetworkPolicy.cs. Never infer a grant
// from a saved endpoint, paired device, or a synced preference.
inline constexpr wchar_t kBluetooth[] = L"allow-bluetooth.v1";
inline constexpr wchar_t kWebDav[] = L"allow-webdav.v1";
inline constexpr wchar_t kInternet[] = L"allow-internet.v1";

inline bool AllowedIn(const std::filesystem::path& state, const wchar_t* grant) noexcept {
  try {
    if (state.empty()) return false;
    const auto path = state / grant;
    HANDLE file = CreateFileW(path.c_str(), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_DELETE, nullptr,
                              OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (file == INVALID_HANDLE_VALUE) return false;
    char flags[2]{};
    DWORD n = 0;
    const bool granted = ReadFile(file, flags, sizeof(flags), &n, nullptr) && n == 1 && flags[0] == '1';
    CloseHandle(file);
    return granted;
  } catch (...) {
    return false;
  }
}

inline bool Allowed(const wchar_t* grant) noexcept {
  static const auto state = []() -> std::filesystem::path {
    wchar_t root[MAX_PATH]{};
    if (FAILED(SHGetFolderPathW(nullptr, CSIDL_LOCAL_APPDATA, nullptr, SHGFP_TYPE_CURRENT, root))) return {};
    return std::filesystem::path(root) / L"Suzu" / L"state";
  }();
  return AllowedIn(state, grant);
}
}  // namespace suzu::win::server::network_policy
