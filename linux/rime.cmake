# Only an explicit "cmake -P linux/rime.cmake" may download the two archives.
# Normal builds use a local, verified source cache, including on reconfigure.
if(NOT DEFINED SUZU_RIME_CACHE)
  if(DEFINED ENV{IME_DEPS})
    set(_deps "$ENV{IME_DEPS}")
  else()
    set(_deps "$ENV{HOME}/Dev/ime-deps")
  endif()
  set(SUZU_RIME_CACHE "${_deps}" CACHE PATH "librime 与 Octagram 源码压缩包目录")
endif()

function(suzu_rime_source owner name commit sha256 destination output)
  set(archive "${SUZU_RIME_CACHE}/${name}-${commit}.tar.gz")
  if(CMAKE_SCRIPT_MODE_FILE AND NOT EXISTS "${archive}")
    file(MAKE_DIRECTORY "${SUZU_RIME_CACHE}")
    file(DOWNLOAD "https://codeload.github.com/${owner}/${name}/tar.gz/${commit}"
      "${archive}.part" TLS_VERIFY ON EXPECTED_HASH "SHA256=${sha256}" TIMEOUT 120)
    file(RENAME "${archive}.part" "${archive}")
  endif()
  if(NOT EXISTS "${archive}")
    message(FATAL_ERROR "缺少 ${archive}。请先按 linux/RIME.md 准备固定版源码。")
  endif()
  file(SHA256 "${archive}" actual)
  if(NOT actual STREQUAL sha256)
    message(FATAL_ERROR "${archive} SHA256 校验失败")
  endif()
  message(STATUS "Verified ${name} ${commit}")
  if(NOT CMAKE_SCRIPT_MODE_FILE)
    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${archive}")
    file(ARCHIVE_EXTRACT INPUT "${archive}" DESTINATION "${destination}")
    set(${output} "${destination}/${name}-${commit}" PARENT_SCOPE)
  endif()
endfunction()

# Same revisions as the Android gitlinks, built together with the host compiler.
suzu_rime_source(rime librime 1c0a468e7fff2b2763400abe1e892ed66d08b00e
  1c60dec9d82c4bab9f214cf28c3e9422267d7837bbb172845b7199da9aecf6bf
  "${CMAKE_CURRENT_BINARY_DIR}/_deps" rime_src)
suzu_rime_source(lotem librime-octagram bd12863f45fbbd5c7db06d5ec8be8987b10253bf
  b76d1d01375dffea9ef3052f092eaffe6c67b3e802510cf5ceb4c184b30c311d
  "${rime_src}/plugins" octagram_src)
if(CMAKE_SCRIPT_MODE_FILE)
  return()
endif()

function(suzu_private_rime)
  set(CMAKE_POLICY_DEFAULT_CMP0167 NEW)
  set(CMAKE_POSITION_INDEPENDENT_CODE ON)
  set(CMAKE_CXX_VISIBILITY_PRESET hidden)
  set(CMAKE_VISIBILITY_INLINES_HIDDEN ON)
  set(BUILD_SHARED_LIBS OFF)
  set(BUILD_STATIC OFF) # Only librime itself is static. Use distro libraries for its dependencies.
  set(BUILD_TEST OFF)
  set(BUILD_MERGED_PLUGINS ON)
  set(ENABLE_EXTERNAL_PLUGINS OFF)
  set(ENABLE_LOGGING OFF)
  get_filename_component(plugin "${octagram_src}" NAME)
  set(saved_plugins "$ENV{RIME_PLUGINS}")
  set(ENV{RIME_PLUGINS} "${plugin}")
  set(build "${CMAKE_CURRENT_BINARY_DIR}/_deps/rime-build")
  add_subdirectory("${rime_src}" "${build}" EXCLUDE_FROM_ALL)
  set(ENV{RIME_PLUGINS} "${saved_plugins}")
  # With logging compiled out 1.18's common.h no longer includes rime_api.h.
  # candidate.h still uses RIME_DLL, defined as empty on Linux.
  target_compile_definitions(rime-static PRIVATE RIME_DLL=)
  target_precompile_headers(rime-static PRIVATE <rime/common.h>)
  target_include_directories(rime-static INTERFACE
    "${build}/src" "${rime_src}/src" "${rime_src}/include" "${Marisa_INCLUDE_PATH}")
  add_library(suzu::librime ALIAS rime-static)
endfunction()
suzu_private_rime()

set(doc "${CMAKE_INSTALL_DATADIR}/doc/fcitx5-suzu")
install(FILES "${rime_src}/LICENSE" DESTINATION "${doc}" RENAME LICENSE.librime)
install(FILES "${octagram_src}/LICENSE" DESTINATION "${doc}" RENAME LICENSE.octagram)
install(FILES "${rime_src}/include/COPYING.darts-clone" DESTINATION "${doc}")
# Keep the bundled header notices without installing development headers.
foreach(header utf8.h X11/keysym.h X11/keysymdef.h)
  file(READ "${rime_src}/include/${header}" text)
  string(FIND "${text}" "*/" end)
  math(EXPR end "${end} + 2")
  string(SUBSTRING "${text}" 0 ${end} notice)
  string(APPEND notices "${header}\n${notice}\n\n")
endforeach()
file(WRITE "${CMAKE_CURRENT_BINARY_DIR}/NOTICE.rime-headers" "${notices}")
install(FILES "${CMAKE_CURRENT_BINARY_DIR}/NOTICE.rime-headers" DESTINATION "${doc}")
