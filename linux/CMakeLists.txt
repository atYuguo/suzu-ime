cmake_minimum_required(VERSION 3.30)
project(suzu_fcitx5 VERSION 2.3.0.5 LANGUAGES CXX C)
include(GNUInstallDirs)
include(CTest)
find_package(Fcitx5Core 5.1.13 REQUIRED)
set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(SUZU_INPUT_CORE_TESTS OFF CACHE BOOL "")
set(SUZU_INPUT_CORE_WITH_RIME ON)
set(SUZU_INPUT_CORE_WITH_AI ON)
if(NOT CMAKE_SYSTEM_NAME STREQUAL "Linux")
  message(FATAL_ERROR "该前端仅适用于 Linux")
endif()
find_package(Git REQUIRED)
set(_deps "$ENV{HOME}/Dev/ime-deps")
if(DEFINED ENV{IME_DEPS})
  set(_deps "$ENV{IME_DEPS}")
endif()
set(SUZU_LLAMA_DIR "${_deps}/llama.cpp" CACHE PATH "Hardened 固定版本的 llama.cpp 源码")
execute_process(COMMAND "${GIT_EXECUTABLE}" -C "${SUZU_LLAMA_DIR}" rev-parse HEAD
                OUTPUT_VARIABLE llama_revision OUTPUT_STRIP_TRAILING_WHITESPACE)
if(NOT llama_revision STREQUAL "62df1815bc053066761f4eac58e288f23778e164")
  message(FATAL_ERROR "请用 -DSUZU_LLAMA_DIR 指定 Hardened 固定的 llama.cpp b11632 工作树")
endif()
include(rime.cmake)
add_subdirectory(../input-core input-core EXCLUDE_FROM_ALL)

# Reuse the desktop release's pinned, Lua-free scheme and dictionary. Preparing
# the two build dependencies is explicit, including on a clean build machine.
set(SUZU_RIME_SUZU_DIR "${_deps}/rime-suzu" CACHE PATH "rime-suzu Git 仓库")
set(SUZU_DICT_CACHE "${_deps}" CACHE PATH "dicts.json 固定版本的白霜压缩包目录")
set(stage "${CMAKE_CURRENT_SOURCE_DIR}/../macos/scripts/stage_shared_data.sh")
add_custom_command(OUTPUT "${CMAKE_BINARY_DIR}/rime.stamp"
  COMMAND "${CMAKE_COMMAND}" -E env SUZU_OFFLINE=1 SUZU_RIME_SUZU_REF= SUZU_ALLOW_UNPINNED_RIME_CONFIG=0
          bash "${stage}" "${CMAKE_CURRENT_SOURCE_DIR}/.." "${SUZU_RIME_SUZU_DIR}" frost
          "${CMAKE_BINARY_DIR}/rime" "${SUZU_DICT_CACHE}"
  COMMAND sed -i "/suzu_grammar:/a\\  - suzu_linux:/patch?" "${CMAKE_BINARY_DIR}/rime/rime_ice.schema.yaml"
  COMMAND "${CMAKE_COMMAND}" -E touch "${CMAKE_BINARY_DIR}/rime.stamp"
  DEPENDS "${stage}" ../dicts.json ../android/trime/rime-suzu.ref VERBATIM)
add_custom_target(suzu-data DEPENDS "${CMAKE_BINARY_DIR}/rime.stamp")

# The Linux build never opts into diagnostic capture, even with stale marker files.
foreach(target suzu_logic suzu_runtime suzu_input_core)
  target_compile_definitions(${target} PRIVATE SUZU_NO_INPUT_RECORDING=1)
endforeach()

target_compile_definitions(suzu_input_core PRIVATE SUZU_FCITX5=1)
target_sources(suzu_input_core PRIVATE grammar.cpp)
set_source_files_properties(grammar.cpp TARGET_DIRECTORY suzu_input_core
  PROPERTIES INCLUDE_DIRECTORIES "${octagram_src}/src")
find_library(SECCOMP_LIBRARY seccomp REQUIRED)
find_path(SECCOMP_INCLUDE_DIR seccomp.h REQUIRED)
add_executable(suzu-worker worker.cpp cursor_swap_worker.cpp)
add_dependencies(suzu-worker suzu-data)
configure_file(../models.json models.json COPYONLY)
configure_file(../pleroma.json pleroma.json COPYONLY)
configure_file(../dicts.json dicts.json COPYONLY)
target_include_directories(suzu-worker PRIVATE "${SECCOMP_INCLUDE_DIR}")
target_link_libraries(suzu-worker PRIVATE suzu_input_core suzu_logic "${SECCOMP_LIBRARY}")
set_target_properties(suzu-worker PROPERTIES INSTALL_RPATH "$ORIGIN")
set(exports "${CMAKE_CURRENT_SOURCE_DIR}/input-core.map")
target_link_options(suzu_input_core PRIVATE -Wl,-z,defs "LINKER:--version-script=${exports}")
set_property(TARGET suzu_input_core APPEND PROPERTY LINK_DEPENDS "${exports}")
configure_file(default.custom.yaml default.custom.yaml COPYONLY)

add_library(suzu MODULE addon.cpp client.cpp panel_client.cpp host_context.cpp cursor_swap.cpp)
target_include_directories(suzu PRIVATE ../input-core/include)
target_link_libraries(suzu PRIVATE Fcitx5::Core ${CMAKE_DL_LIBS})
set_target_properties(suzu PROPERTIES CXX_VISIBILITY_PRESET hidden VISIBILITY_INLINES_HIDDEN ON)
add_dependencies(suzu suzu-worker)
foreach(target suzu suzu-worker)
  target_compile_options(${target} PRIVATE -Wall -Wextra -Wpedantic)
endforeach()

set(addondir "${CMAKE_INSTALL_LIBDIR}/fcitx5")
install(TARGETS suzu DESTINATION "${addondir}")
install(TARGETS suzu-worker suzu_input_core DESTINATION "${addondir}/suzu")
install(FILES ../models.json ../pleroma.json ../dicts.json default.custom.yaml DESTINATION "${addondir}/suzu")
install(DIRECTORY "${CMAKE_BINARY_DIR}/rime" DESTINATION "${addondir}/suzu")
install(DIRECTORY settings DESTINATION "${addondir}/suzu" FILES_MATCHING PATTERN "*.py" PATTERN "__pycache__" EXCLUDE)
install(PROGRAMS suzu-panel DESTINATION "${addondir}/suzu")
install(DIRECTORY gnome/ DESTINATION "${CMAKE_INSTALL_DATADIR}/gnome-shell/extensions" FILES_MATCHING
        PATTERN "*.js" PATTERN "metadata.json")
install(FILES ../assets/default-theme/cream-studio.zip ../assets/default-theme/cream-studio.json
        ../macos/SuzuSettings/Resources/SakuraNap.zip ../macos/SuzuSettings/Resources/StarlitSnow.zip
        DESTINATION "${addondir}/suzu/themes")
install(PROGRAMS suzu-settings DESTINATION "${CMAKE_INSTALL_BINDIR}")
install(FILES org.suzu.Fcitx5Settings.desktop DESTINATION "${CMAKE_INSTALL_DATADIR}/applications")
install(DIRECTORY addon inputmethod DESTINATION "${CMAKE_INSTALL_DATADIR}/fcitx5")
install(FILES ../assets/branding/source/app-icon.svg
        DESTINATION "${CMAKE_INSTALL_DATADIR}/icons/hicolor/scalable/apps" RENAME fcitx-suzu.svg)

if(BUILD_TESTING)
  find_package(Python3 REQUIRED COMPONENTS Interpreter)
  foreach(suite render panel gallery)
    add_test(NAME suzu-${suite} COMMAND "${Python3_EXECUTABLE}" -I -B
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/test_${suite}.py")
  endforeach()
  add_test(NAME suzu-appearance COMMAND "${Python3_EXECUTABLE}" -I -B
    "${CMAKE_CURRENT_SOURCE_DIR}/tests/test_appearance.py" "$<TARGET_FILE:suzu_input_core>")
  add_executable(suzu-grammar-cache tests/grammar_cache.cpp)
  add_test(NAME suzu-grammar-cache COMMAND suzu-grammar-cache)
  add_executable(suzu-deleted-words ../input-core/tests/deleted_words_test.cpp)
  set_target_properties(suzu-deleted-words PROPERTIES CXX_STANDARD 17)
  target_link_libraries(suzu-deleted-words PRIVATE suzu_input_core)
  add_test(NAME suzu-deleted-words COMMAND suzu-deleted-words
    "${CMAKE_CURRENT_BINARY_DIR}/test-scratch/deleted-words")
  add_executable(suzu-host-context tests/host_context.cpp host_context.cpp)
  target_link_libraries(suzu-host-context PRIVATE Fcitx5::Core)
  add_test(NAME suzu-host-context COMMAND suzu-host-context)
  add_executable(suzu-client tests/client.cpp client.cpp)
  target_link_libraries(suzu-client PRIVATE Fcitx5::Core)
  add_test(NAME suzu-client COMMAND suzu-client)
  set_tests_properties(suzu-client PROPERTIES TIMEOUT 15)
  add_executable(suzu-cursor-swap tests/cursor_swap.cpp cursor_swap.cpp)
  target_link_libraries(suzu-cursor-swap PRIVATE Fcitx5::Core)
  add_executable(suzu-surrounding tests/surrounding.cpp)
  target_link_libraries(suzu-surrounding PRIVATE Fcitx5::Core)
  add_dependencies(suzu-surrounding suzu)
  add_executable(suzu-integration tests/integration.cpp)
  target_link_libraries(suzu-integration PRIVATE Fcitx5::Core)
  add_dependencies(suzu-integration suzu suzu-cursor-swap suzu-surrounding)
  add_test(NAME suzu-fcitx5 COMMAND "${Python3_EXECUTABLE}" -I
    "${CMAKE_CURRENT_SOURCE_DIR}/tests/run.py" "${CMAKE_BINARY_DIR}" "${CMAKE_INSTALL_PREFIX}"
    "${CMAKE_INSTALL_LIBDIR}" "${CMAKE_INSTALL_DATADIR}")
  # Link the core objects directly so the test can inject delays without exporting test hooks.
  add_executable(suzu-space tests/space.cpp $<TARGET_OBJECTS:suzu_input_core>)
  target_include_directories(suzu-space PRIVATE ../input-core/include)
  target_link_libraries(suzu-space PRIVATE suzu::librime suzu_pipeline suzu_addons suzu_runtime suzu_logic)
  add_dependencies(suzu-space suzu-data)
  add_test(NAME suzu-space COMMAND "${Python3_EXECUTABLE}" -I -B
    "${CMAKE_CURRENT_SOURCE_DIR}/tests/space.py" "$<TARGET_FILE:suzu-space>"
    "${CMAKE_BINARY_DIR}/rime")
endif()


install(FILES ../LICENSE ../NOTICE.md README.md RIME.md rime.cmake
        DESTINATION "${CMAKE_INSTALL_DATADIR}/doc/fcitx5-suzu")
install(FILES "${SUZU_LLAMA_DIR}/LICENSE" DESTINATION "${CMAKE_INSTALL_DATADIR}/doc/fcitx5-suzu" RENAME LICENSE.llama)
set(CPACK_GENERATOR DEB)
set(CPACK_PACKAGE_NAME fcitx5-suzu)
set(CPACK_PACKAGE_VERSION "${PROJECT_VERSION}+local14")
set(CPACK_PACKAGE_CONTACT "Suzu IME contributors")
set(CPACK_PACKAGE_DESCRIPTION_SUMMARY "Suzu Hardened offline Pinyin for Fcitx 5")
set(CPACK_DEBIAN_FILE_NAME DEB-DEFAULT)
string(CONCAT CPACK_DEBIAN_PACKAGE_DEPENDS
  "python3-gi, python3-pil, python3-cryptography, libpangocairo-1.0-0, gir1.2-adw-1 (>= 1.7), gir1.2-gtk-4.0 (>= 4.14), "
  "fcitx5 (>= 5.1.13), libfcitx5core7, libfcitx5config6, libfcitx5utils2, "
  "libleveldb1d, libmarisa1, libyaml-cpp0.8, libopencc1.1, libopencc-data, "
  "libseccomp2, libstdc++6, libc6 (>= 2.34)")
set(CPACK_STRIP_FILES ON)
include(CPack)
