"""Use the DisplayMOD EXT display (2.8" ILI9341, 320x240) when it's connected.

DisplayMOD brings the panel up as an fbtft framebuffer named "...ili9341" in
/proc/fb and mirrors the built-in screen onto it. While PDF Viewer draws there,
we ask DisplayMOD to pause the mirror, the same way its own settings app does:

  - DisplayMOD 3.x: "ui on" / "ui off" on /run/displaymod/ctl.sock
    (the service also resumes the mirror by itself if we go away)
  - DisplayMOD 2.x: flag file /run/user/UID/displaymod-ui holding our PID,
    the mirror answers with /run/user/UID/displaymod-ui-ack

No ui import here: this runs before the screen size is chosen.
"""

import glob
import os
import socket
import time

SOCK = "/run/displaymod/ctl.sock"
EXT_W, EXT_H = 320, 240

_legacy_flags = []


def find_ext_fb(proc="/proc/fb"):
    """Path of the EXT display framebuffer, or None if it isn't up."""
    try:
        with open(proc) as fh:
            lines = fh.readlines()
    except OSError:
        return None
    for line in lines:
        parts = line.split(None, 1)
        if len(parts) == 2 and "ili9341" in parts[1].lower():
            path = "/dev/fb" + parts[0]
            if os.access(path, os.R_OK | os.W_OK):
                return path
    return None


def _service(*words):
    """Ask the DisplayMOD 3.x service; True when it answered "done".

    Over its socket, not with displaymod-send: Gh0st OS runs every app in a PID
    namespace of its own, so os.getpid() means nothing to the service. Without a
    PID in the request it takes our real one from the socket."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(5)
            s.connect(SOCK)
            s.sendall(b"".join(w.encode() + b"\0" for w in words))
            s.shutdown(socket.SHUT_WR)
            answer = b""
            while True:
                part = s.recv(256)
                if not part:
                    return answer[-1:] == b"\0"
                answer += part
    except (OSError, AttributeError):
        return False


def claim():
    """Pause the DisplayMOD mirror while we draw on the EXT display."""
    if os.path.exists(SOCK):
        _service("ui", "on")
        return
    pid = str(os.getpid())
    # DisplayMOD 2.x: the mirror runs as the launcher user
    dirs = ["/run/user/%d" % os.getuid()]
    if os.getuid() == 0:
        dirs = sorted(glob.glob("/run/user/[0-9]*"))
    acks = []
    for d in dirs:
        flag = os.path.join(d, "displaymod-ui")
        try:
            with open(flag, "w") as fh:
                fh.write(pid + "\n")
            _legacy_flags.append(flag)
            acks.append(flag + "-ack")
        except OSError:
            continue
    end = time.time() + 2.0
    while acks and time.time() < end and not any(os.path.exists(a) for a in acks):
        time.sleep(0.1)


def release():
    """Let the mirror take the EXT display back."""
    if os.path.exists(SOCK):
        _service("ui", "off")
    while _legacy_flags:
        try:
            os.unlink(_legacy_flags.pop())
        except OSError:
            pass


def choose(pref):
    """EXT framebuffer path to use, or None for the built-in screen.

    pref: "auto" (default) or "builtin"; CZPDF_SCREEN overrides it.
    """
    pref = (os.environ.get("CZPDF_SCREEN") or pref or "auto").lower()
    if pref == "builtin":
        return None
    return find_ext_fb()
