#!/usr/bin/env bash
# 新的 Suzu.app 换入之后调用：正在运行的输入法进程支持进程内换核心（suzu_runtime.txt 里 swap=1）时，
# 先确认进程没有从其他 Suzu.app 启动，再请它换上新核心。它答应（accepted）或已是新版（current）就不结束进程；
# 回答 restart（前端有改动等），或进程是不支持换核心的旧版（swap=0），就有序结束进程，由系统按需拉起新版；
# 回答 unknown、没有回答或状态文件对不上时，读不到构建身份，不动进程，只报告。
# 正式版 postinstall 与开发安装脚本共用。每个进程输出一行：<pid> kept|stopped|untouched <回答>
SUPPORT="$HOME/Library/Application Support/Suzu"
STATE="$SUPPORT/suzu_runtime.txt"
REPLY="$SUPPORT/suzu_swap_reply.txt"
INSTALLED_APP="$HOME/Library/Input Methods/Suzu.app"

# 旧进程按 Bundle.main.bundleURL 读版本。构建目录里的副本会拿自己比较，即使 IMK 拒绝了
# 它的签名也会答 current。只在确认是同一输入法的另一份应用包时才让它退出。
running_suzu_bundle() {
  local executable running_app installed_id running_id
  executable=$(/bin/ps -ww -p "$1" -o comm= 2>/dev/null) || return 1
  [[ "$executable" == /*.app/Contents/MacOS/Suzu ]] || return 1
  running_app="${executable%/Contents/MacOS/Suzu}"
  if [[ "$running_app" -ef "$INSTALLED_APP" ]]; then
    echo installed
    return
  fi
  installed_id=$(/usr/bin/plutil -extract CFBundleIdentifier raw "$INSTALLED_APP/Contents/Info.plist" 2>/dev/null) || return 1
  running_id=$(/usr/bin/plutil -extract CFBundleIdentifier raw "$running_app/Contents/Info.plist" 2>/dev/null) || return 1
  [[ -n "$installed_id" && "$installed_id" == "$running_id" ]] || return 1
  echo other
}

for pid in $(/usr/bin/pgrep -U "$(/usr/bin/id -u)" -x Suzu); do
  action=untouched
  answer=none
  if ! /usr/bin/grep -qx "pid=$pid" "$STATE" 2>/dev/null ||
     ! /usr/bin/grep -Eqx 'swap=[01]' "$STATE" 2>/dev/null ||
     ! bundle=$(running_suzu_bundle "$pid"); then
    answer=unknown
  elif [[ "$bundle" == other ]]; then
    action=stop
    answer=other-bundle
  elif /usr/bin/grep -qx "swap=0" "$STATE" 2>/dev/null; then
    action=stop
    answer=no-swap
  else
    /bin/rm -f "$REPLY"
    if /bin/kill -USR1 "$pid" 2>/dev/null; then
      for _ in $(/usr/bin/seq 1 100); do
        if [[ -f "$REPLY" ]]; then
          read -r reply_pid reply_answer < "$REPLY" || true
          if [[ "$reply_pid" == "$pid" ]]; then
            answer="$reply_answer"
            case "$answer" in
              accepted|current) action=keep ;;
              restart) action=stop ;;
            esac
            break
          fi
        fi
        /bin/sleep 0.1
      done
    fi
  fi
  case "$action" in
    keep) echo "$pid kept $answer" ;;
    stop) /bin/kill -TERM "$pid" 2>/dev/null || true; echo "$pid stopped $answer" ;;
    *) echo "$pid untouched ${answer}：读不到构建身份，未替换。新版在进程重启后生效" ;;
  esac
done
