#pragma once

#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>

namespace suzu::win::tip {

// Only use for contiguous buffers of characters or bytes.
template<class Buffer>
void WipeText(Buffer& text) noexcept {
  if (!text.empty()) SecureZeroMemory(text.data(), text.size() * sizeof(typename Buffer::value_type));
  text.clear();
}
}  // namespace suzu::win::tip
