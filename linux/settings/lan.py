"""Session-only LAN permission, separate from HTTP and the offline input worker."""
import ctypes as c
import ipaddress
import json
import os

from backend import encode
from controls import Adw, GLib, button, row, spin, toggle

EVENT = c.CFUNCTYPE(None, c.c_void_p, c.c_char_p, c.c_char_p)


class Sync:
    def __init__(self, backend, name, callback, port=47321):
        self.lib = backend.lib
        self.ptr = c.c_void_p()
        self.port = c.c_int32()

        def event(_, kind, detail):
            payload = json.loads(detail)
            GLib.idle_add(lambda: callback(self, kind.decode(), payload) if self.ptr.value else None)
        self.event = EVENT(event)
        if self.lib.suzu_sync_create_fcitx5(os.fsencode(backend.data), name.encode(),
                                           self.event, c.byref(self.ptr)):
            raise ValueError("无法创建本机同步身份")
        if self.lib.suzu_sync_start(self.ptr, port, c.byref(self.port)):
            self.close()
            raise ValueError("无法启动局域网监听")

    def close(self):
        if self.ptr.value:
            ptr, self.ptr = self.ptr, c.c_void_p()
            self.lib.suzu_sync_destroy(ptr)

    def peers(self):
        value = c.c_char_p()
        if self.lib.suzu_sync_peers_json(self.ptr, c.byref(value)):
            raise ValueError("无法读取配对列表")
        try:
            return json.loads(value.value)
        finally:
            self.lib.suzu_string_free(value)

    def action(self, op, name, *args):
        if not self.ptr.value or getattr(self.lib, "suzu_sync_" + op)(self.ptr, name.encode(), *args):
            raise ValueError("操作失败，检查设备状态、地址与配对时限")

    def pair(self, host, port, host_role):
        ip = ipaddress.ip_address(host.strip())
        if not ip.is_private or ip.is_unspecified or ip.is_multicast:
            raise ValueError("请输入对方的局域网 IP 地址")
        self.action("pair", str(ip), port, host_role)


class Devices:
    sync = None

    def devices(self):
        g = self.group("局域网同步", "与互联网权限相互独立。只在本次设置窗口中有效，关闭窗口或停止同步会断开连接。")
        if not self.sync:
            name = Adw.EntryRow(title="本机显示名称", text="Suzu Linux")
            g.add(name)

            def enable():
                text = name.get_text().strip()
                if not text or len(text) > 48:
                    raise ValueError("请输入 1 至 48 个字符的显示名称")
                self.sync = Sync(self.b, text, self.sync_event)
                self.refresh_status()
                self.show_page("migration")
            row(g, "未开启", "手动输入私有网络地址配对，不自动发现设备。",
                button("开启…", lambda: self.ask("允许本次局域网同步？",
                    "设置程序将监听本机 TCP 端口并允许已配对设备请求同步。仅在可信网络上使用。"
                    "词频来自最近的本机快照，候选映射须按设备单独授权。", "允许并启动", enable)))
            return
        sync = self.sync
        row(g, "正在监听", f"本机端口 {sync.port.value}  ·  输入进程仍保持离线",
            button("停止同步", self.stop_sync, "destructive-action"))
        addr = Adw.EntryRow(title="对方的局域网 IP 地址")
        g.add(addr)
        port = spin(g, "对方端口", 47321, 1, 65535, 1)
        role = toggle(g, "本机为主机", False, lambda _: None, "主机可向连接方单向同步核心设置")
        row(g, "添加设备", "配对时请在两端核对六位短码。",
            button("发起配对", lambda: self.guard(lambda: sync.pair(
                addr.get_text(), int(port.get_value()), role.get_active()))))
        for peer in sync.peers():
            self.peer(peer, sync)

    def peer(self, peer, sync):
        pid = peer["id"]
        def preference(k, v):
            sync.action("set_peer", pid, encode({k: v}).encode())
        g = self.group(GLib.markup_escape_text(peer["name"]), peer["addr"])
        for key, title in (("userdb", "词频快照"), ("cold", "删词、隐藏、降频和置顶"),
                           ("recent", "最近使用"), ("mapping", "候选映射"), ("config", "发送本机设置")):
            if key == "config" and peer["role"] != "host":
                continue
            toggle(g, title, peer[key], lambda v, k=key: self.guard(lambda: preference(k, v), True),
                   "需要双方都开启，删除记录也会同步。" if key == "mapping" else "")
        def remove():
            sync.action("forget", pid)
            self.show_page("migration")
        row(g, "本机是" + ("主机" if peer["role"] == "host" else "连接方"), peer.get("last_error", ""),
            button("立即同步", lambda: self.guard(lambda: sync.action("now", pid, None, 0))),
            button("解除配对", lambda: self.ask("解除配对？", peer["name"], "解除", remove, True)))

    def sync_event(self, sync, kind, detail):
        if sync is not self.sync:
            return
        if kind == "pair_code":
            role = "发送本机设置" if detail["role"] == "host" else "接收对方的设置并覆盖本机核心参数"
            def decide(v):
                if sync is self.sync:
                    sync.action("confirm", detail["peer"], v)
            self.ask("请核对配对码  " + detail["code"], detail["name"] + "\n请确认两台设备显示相同的短码。"
                     "同步时默认交换词频、最近使用和冷词记录，并" + role + "。候选映射默认关闭。",
                     "一致，配对", lambda: decide(True), reject=lambda: decide(False))
        elif kind in ("paired", "synced", "pair_failed"):
            if kind == "synced" and detail.get("ok"):
                if detail.get("userdb_received"):
                    self.sync_local()
                if detail.get("config_received"):
                    self.redeploy()
                self.toast("已同步")
            elif kind == "paired":
                self.toast("已配对，可按设备选择同步内容")
            else:
                self.toast(detail.get("error") or "设备操作未完成")
            if self.current == "migration":
                self.show_page("migration")

    def stop_sync(self):
        if self.sync:
            self.sync.close()
            self.sync = None
            self.refresh_status()
            self.show_page("migration")
