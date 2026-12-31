"""Run the actual offline compositor over two unnamed sockets, without a display."""
import errno
import os
from pathlib import Path
import runpy
import socket
import struct
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "suzu-panel"
PANEL = runpy.run_path(str(SCRIPT))
STATE = "20 60 1 24 1 1000 1 2 0 0 1 1\0ni\0\0" + "1\0你\0nǐ"


class PanelTests(unittest.TestCase):
    def test_unavailable_session(self):
        with tempfile.TemporaryDirectory() as home:
            env = {"HOME": home, "LANG": "C.UTF-8", "DBUS_SESSION_BUS_ADDRESS": "unix:path=" + home + "/missing"}
            parent, child = socket.socketpair(type=socket.SOCK_SEQPACKET)
            with parent, child:
                for stdin in (subprocess.DEVNULL, child):
                    proc = subprocess.run([SCRIPT], env=env, stdin=stdin, capture_output=True, timeout=5)
                    self.assertEqual(proc.returncode, 2, proc.stderr)
                    self.assertEqual((proc.stdout, proc.stderr), (b"", b""))

    def test_wire_format(self):
        seq, rect, state = PANEL["decode"](("S 16 " + STATE).encode())
        self.assertEqual((seq, rect), (16, [20, 60, 1, 24, 1, 1000]))
        self.assertEqual(state["candidates"], [dict(label="1", text="你", comment="nǐ")])
        self.assertTrue(state["next"])
        with self.assertRaises(ValueError):
            PANEL["decode"](("S 16 " + STATE + "\0extra").encode())

    def test_offline_channel(self):
        p, control = socket.socketpair(type=socket.SOCK_SEQPACKET)
        channel, screen = socket.socketpair()
        with tempfile.TemporaryDirectory() as root, control, screen:
            pid = os.fork()
            if not pid:
                control.close()
                screen.close()
                os.environ["HOME"] = root
                try:
                    PANEL["isolate"]()
                    # Once the private display endpoint exists, even another
                    # local socket must fail from within the renderer.
                    with self.assertRaises(PermissionError) as err:
                        socket.socket(socket.AF_UNIX)
                    self.assertEqual(err.exception.errno, errno.EPERM)
                    scene = PANEL["Scene"](Path(root), 1)
                    PANEL["serve"](p, channel, scene)
                except BaseException:
                    import traceback
                    traceback.print_exc()
                    os._exit(1)
                os._exit(0)
            p.close()
            channel.close()
            screen.settimeout(4)
            control.settimeout(4)

            def read(length):
                buf = bytearray()
                while len(buf) < length:
                    part = screen.recv(length - len(buf))
                    self.assertTrue(part)
                    buf.extend(part)
                return buf

            def frame():
                length, = struct.unpack("<I", read(4))
                return read(length)

            try:
                self.assertEqual(control.recv(32), b"R")
                control.sendall(("S 16 " + STATE).encode())
                body = frame()
                header = struct.unpack("<15i", body[:60])
                self.assertEqual(header[0], 16)
                self.assertEqual(header[14], 120)
                self.assertEqual(len(body), 4 * (15 + 5 * header[13] + header[7] * header[8]))
                screen.sendall(b"C 15 1\nA 16 0\nV 16 0\n")
                self.assertEqual(control.recv(32), b"A 16")
                self.assertGreater(len(frame()), 60)  # hover repaint
                # Stale requests are ignored. A scale change repaints a static
                # composition even when no key or cursor movement follows.
                screen.sendall(b"S 15 240\nS 16 150\n")
                scaled = struct.unpack("<15i", frame()[:60])
                self.assertEqual(scaled[14], 150)
                self.assertGreater(scaled[7], header[7])
                self.assertEqual(scaled[13], header[13])
                control.sendall(b"M 16 45 62 1 24 1 1000")
                self.assertEqual(struct.unpack("<7i", frame()), (16, 45, 62, 1, 24, 1, 1000))
                screen.sendall(b"C 16 0\n")
                self.assertEqual(control.recv(32), b"C 16 0")
                control.sendall(b"H")
                self.assertEqual(len(frame()), 0)
                screen.sendall(b"C 16 0\n")
                control.sendall(("S 17 " + STATE).encode())
                self.assertEqual(struct.unpack("<i", frame()[:4]), (17,))
                screen.sendall(b"D 17 0\nC 17 1\n")
                screen.close()
                self.assertEqual(control.recv(32), b"")
            finally:
                control.close()
                screen.close()
                _, status = os.waitpid(pid, 0)
                self.assertEqual(status, 0)
            self.assertFalse(list(Path(root).glob("**/appearance.json")))


if __name__ == "__main__":
    unittest.main()
