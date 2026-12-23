// GNOME Shell 50. The D-Bus method transfers one anonymous Unix socket.
// It never carries text, coordinates, pixels or candidate-selection events.
import Clutter from 'gi://Clutter';
import Cogl from 'gi://Cogl';
import Gio from 'gi://Gio';
import GioUnix from 'gi://GioUnix';
import GLib from 'gi://GLib';
import Mtk from 'gi://Mtk';
import St from 'gi://St';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const iface = '<node><interface name="org.suzu.Panel1"><method name="Attach">' +
    '<arg direction="in" type="h"/><arg direction="out" type="i"/>' +
    '</method></interface></node>';

function ownerPid(bus, name) {
    return new Promise((resolve, reject) => {
        bus.call('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus',
            'GetConnectionUnixProcessID', new GLib.Variant('(s)', [name]), null,
            Gio.DBusCallFlags.NO_AUTO_START, 750, null, (c, res) => {
                try {
                    resolve(c.call_finish(res).deepUnpack()[0]);
                } catch (e) {
                    reject(e);
                }
            });
    });
}

function fileText(path) {
    return new TextDecoder().decode(GLib.file_get_contents(path)[1]);
}

async function read(input, length, cancel) {
    const buffer = new Uint8Array(length);
    let n = 0;
    while (n < length) {
        const chunk = await new Promise((resolve, reject) => {
            input.read_bytes_async(length - n, GLib.PRIORITY_DEFAULT, cancel, (stream, res) => {
                try {
                    resolve(stream.read_bytes_finish(res).get_data());
                } catch (e) {
                    reject(e);
                }
            });
        });
        if (!chunk?.length)
            throw new Error('Closed');
        buffer.set(chunk, n);
        n += chunk.length;
    }
    return buffer;
}

function scale() {
    return St.ThemeContext.get_for_stage(global.stage).scale_factor;
}

class Panel {
    constructor(socket) {
        this.socket = socket;
        socket.set_blocking(false);
        this.input = new GioUnix.InputStream({fd: socket.get_fd(), close_fd: false});
        this.cancel = new Gio.Cancellable();
        this.picture = new St.Widget({visible: false, reactive: false});
        // Only the panel body takes pointer events, never the widget or outer shadow.
        this.target = new St.Widget({visible: false, reactive: true, can_focus: false});
        Main.uiGroup.add_child(this.picture);
        Main.uiGroup.add_child(this.target);
        this.target.connect('button-press-event', (_, event) => {
            if (event.get_button() === 1) {
                const hit = this.hit(event);
                if (hit !== null)
                    this.send('C', hit);
            }
            return Clutter.EVENT_STOP;
        });
        this.target.connect('scroll-event', (_, event) => {
            const dir = event.get_scroll_direction();
            let step = dir === Clutter.ScrollDirection.UP || dir === Clutter.ScrollDirection.LEFT ? -1 : 1;
            if (dir === Clutter.ScrollDirection.SMOOTH) {
                const [dx, dy] = event.get_scroll_delta();
                this.scroll += dy || dx;
                if (Math.abs(this.scroll) < 1)
                    return Clutter.EVENT_STOP;
                step = Math.sign(this.scroll);
                this.scroll = 0;
            }
            this.send('C', step < 0 ? -1 : -2);
            return Clutter.EVENT_STOP;
        });
        this.target.connect('motion-event', (_, event) => {
            const hit = this.hit(event);
            this.hover(hit === null || hit < 0 ? -1 : hit);
            return Clutter.EVENT_PROPAGATE;
        });
        this.target.connect('leave-event', () => this.hover(-1));
        this.focusId = global.display.connect('notify::focus-window', () => this.dismiss());
        this.overviewId = Main.overview.connect('showing', () => this.dismiss());
        this.hide();
        this.run().catch(() => this.destroy());
    }

    send(kind, arg = 0) {
        if (this.seq === null || !this.socket)
            return;
        const bytes = new TextEncoder().encode(kind + ' ' + this.seq + ' ' + arg + '\n');
        try {
            if (this.socket.send(bytes, null) === bytes.length)
                return;
        } catch {
            // No logging, even when a frame is abandoned.
        }
        this.destroy();
    }

    hover(i) {
        if (this.hovered !== i) {
            this.hovered = i;
            this.send('V', i);
        }
    }

    hit(event) {
        const [x, y] = event.get_coords();
        const u = (x - this.left) / this.ratio;
        const v = (y - this.top) / this.ratio;
        for (const [a, b, w, h, index] of this.hits) {
            if (u >= a && v >= b && u < a + w && v < b + h)
                return index;
        }
        return null;
    }

    dismiss() {
        // Ignore animation frames already queued for an old focus.
        if (this.seq !== null) {
            this.dismissed = this.seq;
            this.send('D');
            this.hide();
        }
    }

    hide() {
        this.seq = null;
        this.hits = [];
        this.hovered = -1;
        this.scroll = 0;
        this.target.hide();
        this.picture.hide();
        this.picture.content = null;
    }

    destroy() {
        if (!this.socket)
            return;
        this.cancel.cancel();
        this.socket.close();
        this.socket = null;
        global.display.disconnect(this.focusId);
        Main.overview.disconnect(this.overviewId);
        this.target.destroy();
        this.picture.destroy();
    }

    async run() {
        while (this.socket) {
            const size = new DataView((await read(this.input, 4, this.cancel)).buffer).getUint32(0, true);
            if (size === 0) {
                this.hide();
                continue;
            }
            if (size < 28 || size % 4 || size > 16 * 1024 * 1024 + 416)
                throw new Error('Invalid size');
            const bytes = await read(this.input, size, this.cancel);
            if (!this.socket)
                return;
            const words = new Int32Array(bytes.buffer);
            if (this.dismissed === words[0] || (size === 28 && this.seq !== words[0]))
                continue;
            const updated = this.seq !== words[0];
            if (size !== 28)
                this.frame(words, bytes);
            this.place(words);
            if (updated)
                this.send('A');
        }
    }

    frame(words, bytes) {
        const w = words[7], h = words[8], count = words[13];
        const offset = (14 + 5 * count) * 4;
        if (w < 1 || w > 8192 || h < 1 || h > 8192 || count < 0 || count > 18 ||
            bytes.length !== offset + w * h * 4)
            throw new Error('Invalid frame');
        const image = St.ImageContent.new_with_preferred_size(w, h);
        const context = global.stage.get_context().get_backend().get_cogl_context();
        if (!image.set_data(context, bytes.subarray(offset), Cogl.PixelFormat.RGBA_8888, w, h, w * 4))
            throw new Error('Upload failed');
        this.picture.content = image;
        if (this.seq !== words[0])
            this.hovered = -1;
        this.seq = words[0];
        this.width = w;
        this.height = h;
        this.anchor = words.slice(9, 13);
        this.hits = [];
        for (let i = 14; i < 14 + count * 5; i += 5)
            this.hits.push(words.slice(i, i + 5));
    }

    place(words) {
        const win = global.display.focus_window;
        if (!win || Main.sessionMode.isLocked || Main.overview.visible)
            throw new Error('No focused window');
        const relative = words[5] !== 0;
        const factor = relative ? scale() * 1000 / Math.max(1, words[6]) : 1;
        const rect = win.protocol_to_stage_rect(new Mtk.Rectangle({
            x: Math.round(words[1] * factor), y: Math.round(words[2] * factor),
            width: Math.round(words[3] * factor), height: Math.round(words[4] * factor),
        }));
        if (relative) {
            const surface = win.get_compositor_private();
            if (!surface)
                throw new Error('No surface');
            rect.x += surface.x;
            rect.y += surface.y;
        }
        const index = global.display.get_monitor_index_for_rect(rect);
        const area = Main.layoutManager.getWorkAreaForMonitor(index);
        const [ax, ay, aw, ah] = this.anchor;
        const r = this.ratio = Math.min(1, area.width / this.width, area.height / this.height);
        const w = this.width * r, h = this.height * r;
        let x = rect.x - ax * r;
        let y = rect.y + rect.height + 4 - ay * r;
        if (y + h > area.y + area.height && rect.y > area.y + h)
            y = rect.y - 4 - (ay + ah) * r;
        this.left = Math.round(Math.max(area.x, Math.min(x, area.x + area.width - w)));
        this.top = Math.round(Math.max(area.y, Math.min(y, area.y + area.height - h)));
        this.picture.set_position(this.left, this.top);
        this.picture.set_size(w, h);
        this.target.set_position(this.left + ax * r, this.top + ay * r);
        this.target.set_size(aw * r, ah * r);
        for (const actor of [this.picture, this.target]) {
            Main.uiGroup.set_child_above_sibling(actor, null);
            actor.show();
        }
    }
}

export default class SuzuExtension extends Extension {
    enable() {
        this.handle = Gio.DBusExportedObject.wrapJSObject(iface, this);
        this.handle.export(Gio.DBus.session, '/org/gnome/Shell/Extensions/SuzuPanel');
    }

    async AttachAsync([index], invocation) {
        try {
            const bus = invocation.get_connection();
            const [pid, parent] = await Promise.all([
                ownerPid(bus, invocation.get_sender()), ownerPid(bus, 'org.fcitx.Fcitx5'),
            ]);
            const status = fileText('/proc/' + pid + '/status');
            const args = fileText('/proc/' + pid + '/cmdline').split('\0');
            const prefix = this.path.split('/share/gnome-shell/extensions/')[0];
            if (!this.handle || GLib.file_read_link('/proc/' + parent + '/exe') !== '/usr/bin/fcitx5' ||
                Number(/^PPid:\s+(\d+)/m.exec(status)?.[1]) !== parent ||
                !args.includes(prefix + '/lib/x86_64-linux-gnu/fcitx5/suzu/suzu-panel'))
                throw new Error('Denied');
            const fd = invocation.get_message().get_unix_fd_list().get(index);
            const socket = Gio.Socket.new_from_fd(fd);
            this.panel?.destroy();
            this.panel = new Panel(socket);
            invocation.return_value(new GLib.Variant('(i)', [scale()]));
        } catch {
            invocation.return_dbus_error('org.suzu.Panel1.Unavailable', 'Unavailable');
        }
    }

    disable() {
        this.handle.unexport();
        this.handle = null;
        this.panel?.destroy();
        this.panel = null;
    }
}
