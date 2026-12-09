"""Chrome Native Messaging host: starts the PriceMind backend on demand.
  python host.py --install   (one time; registers this host for Chrome/Edge/Brave/Chromium)
Protocol: 4-byte little-endian length + JSON. In: {"cmd":"start"}. Out: {"status":"installing|ready|error", ...}"""
import json, os, struct, subprocess, sys, time, urllib.request
EXT_ID = "mmjckmkpgnibdojjeibnnclekgnkjdmc"
HOST = "com.pricemind.host"
HERE = os.path.dirname(os.path.abspath(__file__))
BACK = os.path.join(os.path.dirname(HERE), "backend")
PORT = int(os.environ.get("PM_PORT", 8787))
_vp = os.path.join(BACK, "venv", "Scripts", "python.exe") if os.name == "nt" else os.path.join(BACK, "venv", "bin", "python")
PY = _vp if os.path.exists(_vp) else sys.executable

def log(*a):
    try:
        open(os.path.join(HERE, "host.log"), "a", encoding="utf-8").write(time.strftime("%H:%M:%S ") + " ".join(str(x) for x in a) + "\n")
    except OSError:
        pass

def install():
    home, win = os.path.expanduser("~"), os.name == "nt"
    wrapper = os.path.join(HERE, "host.bat" if win else "host.sh")
    with open(wrapper, "w", newline="") as f:
        f.write('@echo off\r\n"%s" "%s"\r\n' % (sys.executable, os.path.join(HERE, "host.py")) if win else
                '#!/bin/sh\nexec "%s" "%s"\n' % (sys.executable, os.path.join(HERE, "host.py")))
    if not win:
        os.chmod(wrapper, 0o755)
    manifest = {"name": HOST, "description": "PriceMind backend launcher", "path": wrapper, "type": "stdio",
                "allowed_origins": ["chrome-extension://%s/" % EXT_ID]}
    mpath = os.path.join(HERE, HOST + ".json")
    json.dump(manifest, open(mpath, "w"), indent=2)
    n = 0
    if win:
        import winreg
        for key in ("Software\\Google\\Chrome", "Software\\Microsoft\\Edge", "Software\\BraveSoftware\\Brave-Browser", "Software\\Chromium"):
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key + "\\NativeMessagingHosts\\" + HOST) as k:
                winreg.SetValueEx(k, "", 0, winreg.REG_SZ, mpath); n += 1
    else:
        base = [os.path.join(home, "Library/Application Support", d) for d in ("Google/Chrome", "Chromium", "BraveSoftware/Brave-Browser", "Microsoft Edge")] \
            if sys.platform == "darwin" else [os.path.join(home, ".config", d) for d in ("google-chrome", "chromium", "BraveSoftware/Brave-Browser", "microsoft-edge")]
        for b in base:
            if os.path.isdir(b):
                d = os.path.join(b, "NativeMessagingHosts"); os.makedirs(d, exist_ok=True)
                json.dump(manifest, open(os.path.join(d, HOST + ".json"), "w"), indent=2); n += 1
    print("PriceMind host registered for %d browser location(s) using %s.\nExpected extension ID: %s  (check chrome://extensions)\nRestart your browser." % (n, PY, EXT_ID))

def send(o):
    b = json.dumps(o).encode()
    sys.stdout.buffer.write(struct.pack("<I", len(b)) + b); sys.stdout.buffer.flush()

def recv():
    h = sys.stdin.buffer.read(4)
    return json.loads(sys.stdin.buffer.read(struct.unpack("<I", h)[0])) if len(h) == 4 else None

def healthy():
    try:
        return urllib.request.urlopen("http://127.0.0.1:%d/api/health" % PORT, timeout=1.5).status == 200
    except Exception:
        return False

def deps_ok():
    return subprocess.run([PY, "-c", "import flask,bs4,lxml"], capture_output=True).returncode == 0

def start():
    if healthy():
        return send({"status": "ready"})
    if not deps_ok() and not os.environ.get("PM_SKIP_PIP"):
        send({"status": "installing", "message": "Installing backend dependencies (first run only)..."})
        subprocess.run([PY, "-m", "pip", "install", "--default-timeout", "60", "--retries", "8", "-r", os.path.join(BACK, "requirements.txt")], timeout=3600)
    if not deps_ok():
        return send({"status": "error", "message": "Python packages missing (flask, beautifulsoup4, lxml). Run native/install.bat once."})
    log = open(os.path.join(BACK, "server.log"), "ab")
    kw = dict(cwd=BACK, stdin=subprocess.DEVNULL, stdout=log, stderr=log, env=dict(os.environ, PM_PORT=str(PORT)))
    if os.name == "nt":
        flags = 0x00000008 | 0x00000200 | 0x08000000   # DETACHED | NEW_PROCESS_GROUP | NO_WINDOW
        try:
            p = subprocess.Popen([PY, "app.py"], creationflags=flags | 0x01000000, **kw)   # + BREAKAWAY_FROM_JOB
        except OSError:
            p = subprocess.Popen([PY, "app.py"], creationflags=flags, **kw)
    else:
        p = subprocess.Popen([PY, "app.py"], start_new_session=True, **kw)
    open(os.path.join(BACK, "server.pid"), "w").write(str(p.pid))
    for _ in range(80):
        if healthy():
            return send({"status": "ready"})
        if p.poll() is not None:
            break
        time.sleep(0.5)
    tail = open(os.path.join(BACK, "server.log"), "rb").read()[-400:].decode("utf-8", "replace")
    send({"status": "error", "message": "Backend did not start: " + tail})

if __name__ == "__main__":
    if "--install" in sys.argv:
        install()
    else:
        while True:
            m = recv()
            if m is None:
                break
            log("received", m)
            if m.get("cmd") == "start":
                try:
                    start()
                except Exception as e:
                    log("start failed", repr(e))
                    send({"status": "error", "message": "host error: %r" % e})
            else:
                send({"status": "error", "message": "unknown command"})
