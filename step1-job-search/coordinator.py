"""Coordinator for the find-a-job moons. Runs and manages the other agents through the panel's own API.

  python coordinator.py run [--only a,b] [--timeout 1800]   run each moon in panel order, one at a time
  python coordinator.py status                              show every moon
  python coordinator.py start|stop|restart NAME             manage one moon
  python coordinator.py stop-all                            stop every running moon

`run` stops at the first moon that crashes or times out. Moons are the panel agents in GROUP, in agents.yaml
order, excluding this coordinator. Stdlib only; the panel must be running on 127.0.0.1:8777.
"""
import argparse, json, signal, sys, time, urllib.request

PANEL = "http://127.0.0.1:8777"
GROUP, ME = "find-a-job", "coordinator"
HDR = {"X-Panel": "1"}  # the panel rejects POSTs without it


def call(path, post=False):
    req = urllib.request.Request(PANEL + path, method="POST" if post else "GET", headers=HDR, data=b"" if post else None)
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8")) if "json" in r.headers.get("content-type", "") else r.read().decode("utf-8", "replace")


def agents():
    return call("/api/agents")


def moons(only=None):
    names = [a["name"] for a in agents() if a.get("group") == GROUP and a["name"] != ME]
    if only:
        missing = [n for n in only if n not in {a["name"] for a in agents()}]
        if missing:
            sys.exit(f"no such agent: {', '.join(missing)}")
        return only
    return names


def state(name):
    return next(a["status"] for a in agents() if a["name"] == name)


def wait_done(name, timeout):
    """Poll until the moon is no longer running. Returns its final status, or 'timeout'."""
    end = time.time() + timeout
    while time.time() < end:
        s = state(name)
        if s != "running":
            return s
        time.sleep(3)
    return "timeout"


def run(only, timeout):
    started, results = [], []
    try:
        for name in moons(only):
            if state(name) == "running":
                print(f"[{name}] already running, waiting for it", flush=True)
            else:
                call(f"/api/agents/{name}/start", post=True)
                started.append(name)
                print(f"[{name}] started", flush=True)
            result = wait_done(name, timeout)
            results.append((name, result))
            print(f"[{name}] {result}", flush=True)
            if result != "stopped":  # 'crashed' or 'timeout'
                print(f"[{name}] last log lines:\n{call(f'/api/agents/{name}/log?lines=8')}", flush=True)
                print("stopping the pipeline here; later moons were not started", flush=True)
                return 1
        print("pipeline finished: " + ", ".join(f"{n}={r}" for n, r in results), flush=True)
        return 0
    finally:  # Stop from the panel (or Ctrl+C) also stops whatever this run started
        for name in started:
            if state(name) == "running":
                call(f"/api/agents/{name}/stop", post=True)
                print(f"[{name}] stopped by coordinator", flush=True)


def status():
    for a in agents():
        mark = "*" if a.get("group") == GROUP else " "
        up = f"{int(a['uptime'])}s" if a.get("uptime") else ""
        print(f"{mark} {a['name']:<20}{a['status']:<9}{up:<8}{a.get('group') or ''}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run", "status", "start", "stop", "restart", "stop-all"])
    ap.add_argument("name", nargs="?")
    ap.add_argument("--only", help="comma-separated agent names instead of the whole group")
    ap.add_argument("--timeout", type=int, default=1800, help="seconds to wait per moon")
    a = ap.parse_args()
    signal.signal(signal.SIGBREAK if hasattr(signal, "SIGBREAK") else signal.SIGTERM, lambda *_: sys.exit(130))
    if a.cmd == "run":
        sys.exit(run(a.only.split(",") if a.only else None, a.timeout))
    if a.cmd == "status":
        return status()
    if a.cmd == "stop-all":
        for n in moons():
            if state(n) == "running":
                call(f"/api/agents/{n}/stop", post=True)
                print(f"[{n}] stopped")
        return
    if not a.name or a.name not in {x["name"] for x in agents()}:
        sys.exit("give an agent name from `status`")
    if a.cmd in ("stop", "restart"):
        call(f"/api/agents/{a.name}/stop", post=True)
    if a.cmd in ("start", "restart"):
        call(f"/api/agents/{a.name}/start", post=True)
    print(a.name, state(a.name))


if __name__ == "__main__":
    main()
