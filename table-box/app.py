"""Table Box: the app inside each table's Lambda MicroVM.

One MicroVM per cafe table. It runs the order() code the AI wrote, as the
unprivileged user "guest", and keeps the table's order history in memory so
the AI's code can say "the same as before" (this survives suspend/resume).

Port 8080 (reached through the MicroVM endpoint with an auth token):
  POST /run       {job_id, code, menu}       -> proposal from order(menu, history)
  POST /remember  {job_id, order}            -> add a confirmed order to history
  GET  /state                                -> memory size, boot time, resumes
  GET  /health
Port 9000: lifecycle hooks (ready / run / suspend / resume / terminate).

Safety: no execution role on the VM (no AWS keys inside), code runs as
"guest" with CPU/memory/process/file limits and a 5 s timeout, one job at a
time, and after every job all of guest's processes are killed and its files
in /tmp removed, so nothing survives into the next order.
"""

import json
import os
import pwd
import signal
import subprocess
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

APP_PORT, HOOKS_PORT = 8080, 9000
RUN_TIMEOUT_SEC = 5
MAX_CODE_CHARS = 6000
GUEST = "guest"

_ready = threading.Event()
_job_lock = threading.Lock()          # one job at a time
_state_lock = threading.Lock()
STATE = {
    "microvm_id": None,
    "booted_at": int(time.time()),
    "resume_count": 0,
    "history": [],                    # confirmed orders of this table
    "done_jobs": [],                  # job_ids that ran here (for /remember)
}

HARNESS = r"""
import json, resource, sys
resource.setrlimit(resource.RLIMIT_CPU, (3, 3))
resource.setrlimit(resource.RLIMIT_AS, (256 * 1024 * 1024, 256 * 1024 * 1024))
resource.setrlimit(resource.RLIMIT_NPROC, (16, 16))
resource.setrlimit(resource.RLIMIT_FSIZE, (1024 * 1024, 1024 * 1024))
job = json.loads(sys.stdin.read())
marker = job["marker"]
ns = {"__name__": "__ai__"}
try:
    exec(compile(job["code"], "order.py", "exec"), ns)
    result = ns["order"](job["menu"], job["history"])
    out = {"proposal": result}
except BaseException as e:
    out = {"error": type(e).__name__ + ": " + str(e)[:300]}
print(marker + json.dumps(out, default=str), flush=True)
"""


def guest_pids(uid):
    pids = []
    for pid in os.listdir("/proc"):
        if pid.isdigit():
            try:
                if os.stat(f"/proc/{pid}").st_uid == uid:
                    pids.append(int(pid))
            except FileNotFoundError:
                pass
    return pids


def reap_children():
    """This server is PID 1 inside the VM, so orphaned processes become its
    children: reap them, or zombies would keep counting against guest's limit."""
    while True:
        try:
            pid, _ = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            return
        if pid == 0:
            return


def cleanup_guest():
    """Kill every process owned by guest (repeatedly, a fork bomb keeps
    spawning), reap them, and remove guest's files in /tmp."""
    uid = pwd.getpwnam(GUEST).pw_uid
    for _ in range(40):
        pids = guest_pids(uid)
        for pid in pids:
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        reap_children()
        if not pids:
            break
        time.sleep(0.05)
    for root, dirs, files in os.walk("/tmp", topdown=False):
        for name in files + dirs:
            path = os.path.join(root, name)
            try:
                if os.lstat(path).st_uid == uid:
                    (os.rmdir if os.path.isdir(path) and not os.path.islink(path)
                     else os.remove)(path)
            except OSError:
                pass


def run_order_code(code, menu, history):
    marker = "@@" + uuid.uuid4().hex + "@@"
    payload = json.dumps({"code": code, "menu": menu, "history": history, "marker": marker})
    started = time.time()
    # stdout/stderr go to files, not pipes: the guest's 1 MB file-size limit then
    # caps its output, so printing in a loop can't fill this server's memory.
    out_f, err_f = tempfile.TemporaryFile(), tempfile.TemporaryFile()
    proc = subprocess.Popen(
        ["python3", "-I", "-c", HARNESS],
        stdin=subprocess.PIPE, stdout=out_f, stderr=err_f,
        text=True, cwd="/tmp", user=GUEST, group=GUEST,
        env={"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": "/tmp"},
        start_new_session=True,
    )
    try:
        proc.communicate(payload, timeout=RUN_TIMEOUT_SEC)
        timed_out = False
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
        timed_out = True
    except BrokenPipeError:   # the code died before reading its input
        proc.wait()
        timed_out = False
    finally:
        cleanup_guest()
    out_f.seek(0); err_f.seek(0)
    out = out_f.read(1_100_000).decode("utf-8", "replace")
    err = err_f.read(20_000).decode("utf-8", "replace")
    out_f.close(); err_f.close()
    duration_ms = int((time.time() - started) * 1000)

    report, stdout_lines = None, []
    for line in (out or "").splitlines():
        if line.startswith(marker):
            try:
                report = json.loads(line[len(marker):])
            except ValueError:
                pass
        else:
            stdout_lines.append(line)
    if timed_out:
        report = {"error": f"code ran longer than {RUN_TIMEOUT_SEC} seconds"}
    elif report is None and proc.returncode is not None and proc.returncode < 0:
        report = {"error": f"code was stopped by a limit (signal {-proc.returncode})"}
    elif report is None:
        report = {"error": "code exited without a result: " + (err or "").strip()[-300:]}
    report["stdout"] = "\n".join(stdout_lines)[-1000:]
    report["duration_ms"] = duration_ms
    return report


class AppHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print("APP", fmt % args, flush=True)

    def _json(self, status, body):
        data = json.dumps(body, default=str).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _body(self):
        length = int(self.headers.get("Content-Length", "0"))
        return json.loads(self.rfile.read(length) or b"{}")

    def do_GET(self):
        if self.path == "/health":
            self._json(200, {"status": "ok"})
        elif self.path == "/state":
            with _state_lock:
                self._json(200, {"microvm_id": STATE["microvm_id"],
                                 "booted_at": STATE["booted_at"],
                                 "resume_count": STATE["resume_count"],
                                 "orders_in_memory": len(STATE["history"])})
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self):
        try:
            body = self._body()
        except ValueError:
            self._json(400, {"error": "invalid json"})
            return
        if self.path == "/run":
            code, menu, job_id = body.get("code"), body.get("menu"), body.get("job_id")
            if not (isinstance(code, str) and len(code) <= MAX_CODE_CHARS
                    and isinstance(menu, list) and isinstance(job_id, str)):
                self._json(400, {"error": "invalid job"})
                return
            if not _job_lock.acquire(blocking=False):
                self._json(409, {"error": "busy"})
                return
            try:
                with _state_lock:
                    history = list(STATE["history"][-10:])
                result = run_order_code(code, menu, history)
                with _state_lock:
                    STATE["done_jobs"] = (STATE["done_jobs"] + [job_id])[-50:]
                self._json(200, result)
            finally:
                _job_lock.release()
        elif self.path == "/remember":
            with _state_lock:
                if body.get("job_id") not in STATE["done_jobs"]:
                    self._json(403, {"error": "unknown job"})
                    return
                STATE["history"] = (STATE["history"] + [body.get("order")])[-50:]
                self._json(200, {"orders_in_memory": len(STATE["history"])})
        else:
            self._json(404, {"error": "not found"})


class HooksHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print("HOOK", fmt % args, flush=True)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length else b""
        status = 200
        if self.path.endswith("/ready"):
            status = 200 if _ready.is_set() else 503
        elif self.path.endswith("/run"):
            try:
                with _state_lock:
                    STATE["microvm_id"] = json.loads(raw or b"{}").get("microvmId")
                    STATE["booted_at"] = int(time.time())
            except ValueError:
                pass
        elif self.path.endswith("/resume"):
            with _state_lock:
                STATE["resume_count"] += 1
        self.send_response(status)
        self.send_header("Content-Length", "0")
        self.end_headers()


def main():
    hooks = ThreadingHTTPServer(("0.0.0.0", HOOKS_PORT), HooksHandler)
    threading.Thread(target=hooks.serve_forever, daemon=True).start()
    app = ThreadingHTTPServer(("0.0.0.0", APP_PORT), AppHandler)
    _ready.set()
    print(f"table box listening on :{APP_PORT}, hooks on :{HOOKS_PORT}", flush=True)
    app.serve_forever()


if __name__ == "__main__":
    main()
