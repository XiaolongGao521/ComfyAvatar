"""One long job at a time for the page: its steps, its log, and stopping it.

The page polls a task for its state. A step has a label, a state (waiting, running, done, failed,
skipped), a line of detail and, for a download, bytes done of total.
"""
import os
import signal
import subprocess
import threading
import time

from .models import Cancelled

LOG_LINES = 4000


class Task:
    def __init__(self, kind, title):
        self.kind, self.title = kind, title
        self.state = "running"  # running, done, failed, cancelled
        self.error = None
        self.result = {}
        self.steps = []
        self.log = []
        self.log_start = 0  # index of log[0] in the whole log, once old lines are dropped
        self.started = time.time()
        self.finished = None
        self.cancel = threading.Event()
        self.proc = None
        self.lock = threading.Lock()

    # -- steps --
    def add_step(self, sid, label, detail=""):
        with self.lock:
            self.steps.append({"id": sid, "label": label, "state": "waiting", "detail": detail,
                               "done": None, "total": None, "speed": None})

    def step(self, sid):
        return next(s for s in self.steps if s["id"] == sid)

    def update(self, sid, **values):
        with self.lock:
            self.step(sid).update(values)

    def progress(self, sid):
        """A downloader callback for one step: bytes done of total, with a smoothed speed."""
        state = {"t": time.time(), "done": None}

        def report(done, total):
            now = time.time()
            if state["done"] is None:
                state.update(t=now, done=done)
            elif now - state["t"] >= 1:
                speed = (done - state["done"]) / (now - state["t"])
                old = self.step(sid).get("speed")
                state.update(t=now, done=done)
                self.update(sid, speed=speed if old is None else 0.7 * old + 0.3 * speed)
            self.update(sid, done=done, total=total)
        return report

    # -- log --
    def write(self, line):
        line = line.rstrip("\r\n")
        with self.lock:
            self.log.append(line)
            if len(self.log) > LOG_LINES:
                drop = len(self.log) - LOG_LINES
                del self.log[:drop]
                self.log_start += drop

    def lines(self):
        with self.lock:
            return list(self.log)

    # -- ending --
    def stop(self):
        self.cancel.set()
        proc = self.proc
        if proc is not None and proc.poll() is None:
            kill_tree(proc)

    def finish(self, state, error=None):
        with self.lock:
            self.state, self.error, self.finished = state, error, time.time()
            for s in self.steps:
                if s["state"] == "running":
                    s["state"] = "failed" if state == "failed" else "waiting" if state == "cancelled" else s["state"]

    def as_json(self, since=0):
        with self.lock:
            since = max(since, self.log_start)
            return {"kind": self.kind, "title": self.title, "state": self.state, "error": self.error,
                    "result": self.result, "steps": [dict(s) for s in self.steps],
                    "log": self.log[since - self.log_start:], "log_next": self.log_start + len(self.log),
                    "seconds": round((self.finished or time.time()) - self.started)}


def kill_tree(proc):
    """Stop a process and everything it started (a command starts ComfyUI, for one)."""
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True,
                           creationflags=0x08000000)
        else:
            os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, ProcessLookupError):
        try:
            proc.kill()
        except OSError:
            pass


def run_logged(task, cmd, cwd=None, env=None):
    """Run a command, its output going into the task's log line by line. Returns the exit code
    and the lines it printed. Stopping the task stops the command and raises Cancelled."""
    if task.cancel.is_set():
        raise Cancelled()
    task.write("> " + " ".join(str(c) for c in cmd))
    extra = {"creationflags": 0x00000200} if os.name == "nt" else {"start_new_session": True}  # own process group
    proc = subprocess.Popen([str(c) for c in cmd], cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            stdin=subprocess.DEVNULL, **extra)
    task.proc = proc
    printed = []
    try:
        for raw in iter(proc.stdout.readline, b""):
            line = raw.decode("utf-8", errors="replace")
            # uv redraws progress with carriage returns; keep the last state of the line
            line = line.split("\r")[-1] if "\r" in line.rstrip("\r\n") else line
            printed.append(line.rstrip("\r\n"))
            task.write(line)
        code = proc.wait()
    finally:
        task.proc = None
        if proc.poll() is None:
            kill_tree(proc)
        proc.stdout.close()
    if task.cancel.is_set():
        raise Cancelled()
    return code, printed
