#!/usr/bin/env python3
"""On-call drill: run a program through simulated incidents and check whether its logs
answer the questions someone asks at 3am.

  python oncall.py oncall.json [--workdir DIR] [--only NAME] [--show] [--json]

oncall.json:

{
  "workdir": "before",                      # copied for every run (default: oncall.json's folder)
  "env": {"GATEWAY_URL": "{server}", "GATEWAY_KEY": "sk_live_..."},
  "secrets": ["sk_live_..."],               # exact strings that must never be logged (values of env vars
                                            # named *TOKEN*, *KEY*, *SECRET*, *PASSWORD* are added automatically)
  "never_log": {"card token": "tok_live_\\\\w+", "customer email": "[\\\\w.+-]+@[\\\\w-]+\\\\.\\\\w+"},
  "log_files": ["logs/job.log"],            # read these too, besides stdout and stderr
  "timeout": 60,
  "runs": [
    {
      "name": "night batch",
      "cmd": "{python} job.py orders.csv",
      "setup": {"write": {"path": "content"}, "remove": ["path"]},
      "env": {"VAR": "value"},              # null unsets
      "gateway": [                          # how the fake server answers; first rule whose "match" is in
        {"match": "A-1042", "status": 503}, # the request path or body wins; default is 200 {"id": "ch_..."}
        {"match": "A-1044", "statuses": [502, 200]},
        {"match": "A-1043", "delay": 2.5},
        {"match": "A-1017", "status": 402, "body": {"error": "card_declined"}}
      ],
      "questions": [
        {"ask": "Which order failed, and what did the gateway say?", "line_has": ["A-1042", "503"]}
      ],
      "misleading": [
        {"why": "says the run succeeded although orders failed", "line_has": ["completed successfully"]}
      ]
    }
  ]
}

A question counts as answered when ONE log line matches every regex in line_has
(case-insensitive). One line, because that is what grep finds, and because lines from
parallel workers interleave: "the line after" is not reliable at 3am.

Placeholders in cmd, env values, written files and patterns:
  {server}  the fake gateway's URL    {server_host}  its host:port
  {python}  the Python running this script

Exit status: 0 if every question is answered and nothing leaks or misleads, 1 otherwise,
2 on a setup problem.
"""
import argparse
import hashlib
import http.server
import json
import os
import re
import shutil
import signal
import socketserver
import subprocess
import sys
import tempfile
import threading
import time

SECRET_ENV = re.compile(r"TOKEN|KEY|SECRET|PASSWORD|PASSWD|CREDENTIAL", re.I)
TRACEBACK = re.compile(r"Traceback \(most recent call last\)|^\s+at .+:\d+:\d+\)?$|^goroutine \d+ \[", re.M)


# ---------------------------------------------------------------- fake gateway

class Gateway:
    def __init__(self):
        self.rules = []
        self.hits = {}
        self.requests = 0
        self.lock = threading.Lock()

    def reset(self, rules):
        with self.lock:
            self.rules, self.hits, self.requests = rules or [], {}, 0

    def answer(self, path, body):
        with self.lock:
            self.requests += 1
            text = path + "\n" + body.decode("utf-8", "replace")
            for i, rule in enumerate(self.rules):
                if rule.get("match", "") in text:
                    n = self.hits.get(i, 0)
                    self.hits[i] = n + 1
                    if "statuses" in rule:
                        seq = rule["statuses"]
                        status = seq[min(n, len(seq) - 1)]
                    else:
                        status = rule.get("status", 200)
                    return status, rule.get("delay", 0), rule.get("body")
            return 200, 0, None


GATEWAY = Gateway()


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _reply(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        status, delay, rbody = GATEWAY.answer(self.path, body)
        if delay:
            time.sleep(delay)
        if rbody is None:
            if status < 400:
                rbody = {"id": "ch_" + hashlib.sha1(body).hexdigest()[:10], "status": "succeeded"}
            else:
                rbody = {"error": {"code": "server_error" if status >= 500 else "request_failed"}}
        data = json.dumps(rbody).encode()
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except OSError:
            pass  # client gave up (its own timeout)

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _reply

    def log_message(self, *a):
        pass


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


# ---------------------------------------------------------------- running

def fill(text, ph):
    for k, v in ph.items():
        text = text.replace("{" + k + "}", v)
    return text


def run_shell(cmd, timeout, **kw):
    """Like subprocess.run(cmd, shell=True), but a timeout also ends the program, not only the shell that started it."""
    kw.setdefault("stdout", subprocess.PIPE)
    kw.setdefault("stderr", subprocess.PIPE)
    p = subprocess.Popen(cmd, shell=True, stdin=subprocess.DEVNULL, start_new_session=True, **kw)
    try:
        out, err = p.communicate(timeout=timeout)
    except BaseException as e:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        out, err = p.communicate()
        if isinstance(e, subprocess.TimeoutExpired):
            raise subprocess.TimeoutExpired(cmd, timeout, out, err) from None
        raise
    return subprocess.CompletedProcess(cmd, p.returncode, out, err)


def run_one(run, cfg, workdir, ph):
    tmp = tempfile.mkdtemp(prefix="oncall-")
    work = os.path.join(tmp, "work")
    shutil.copytree(workdir, work, ignore=shutil.ignore_patterns("__pycache__", ".git", "node_modules", ".venv"))
    g, s = cfg.get("setup", {}), run.get("setup", {})
    for rel, content in {**g.get("write", {}), **s.get("write", {})}.items():
        p = os.path.join(work, rel)
        os.makedirs(os.path.dirname(p) or work, exist_ok=True)
        with open(p, "w", encoding="utf-8", newline="") as f:
            f.write(fill(content, ph))
    for rel in g.get("remove", []) + s.get("remove", []):
        p = os.path.join(work, rel)
        shutil.rmtree(p) if os.path.isdir(p) else (os.path.exists(p) and os.remove(p))

    env = dict(os.environ)
    env.update({"PYTHONDONTWRITEBYTECODE": "1", "NO_COLOR": "1", "PYTHONUNBUFFERED": "1"})
    secrets = set(fill(x, ph) for x in cfg.get("secrets", []))
    for src in (cfg.get("env", {}), run.get("env", {})):
        for k, v in src.items():
            if v is None:
                env.pop(k, None)
            else:
                env[k] = fill(str(v), ph)
                if SECRET_ENV.search(k) and len(str(v)) >= 6:
                    secrets.add(env[k])

    GATEWAY.reset(run.get("gateway", cfg.get("gateway", [])))
    timeout = run.get("timeout", cfg.get("timeout", 60))
    cmd = fill(run["cmd"], ph)
    start = time.time()
    try:
        p = run_shell(cmd, cwd=work, env=env, timeout=timeout)
        out, err, code, hung = p.stdout, p.stderr, p.returncode, False
    except subprocess.TimeoutExpired as e:
        out, err, code, hung = e.stdout or b"", e.stderr or b"", None, True
    seconds = time.time() - start
    texts = [out.decode("utf-8", "replace"), err.decode("utf-8", "replace")]
    for rel in run.get("log_files", cfg.get("log_files", [])):
        path = os.path.join(work, fill(rel, ph))
        if os.path.isfile(path):
            with open(path, encoding="utf-8", errors="replace") as f:
                texts.append(f.read())
    shutil.rmtree(tmp, ignore_errors=True)

    log = "\n".join(t for t in texts if t)
    lines = [l for l in log.splitlines() if l.strip()]

    answers = []
    for q in run.get("questions", []):
        pats = [re.compile(fill(x, ph), re.I) for x in q["line_has"]]
        hit = next((l for l in lines if all(pt.search(l) for pt in pats)), None)
        answers.append({"ask": q["ask"], "answered": hit is not None, "line": hit})

    misleading = []
    for m in run.get("misleading", []):
        pats = [re.compile(fill(x, ph), re.I) for x in m["line_has"]]
        hit = next((l for l in lines if all(pt.search(l) for pt in pats)), None)
        if hit:
            misleading.append({"why": m["why"], "line": hit})

    leaks = {}
    for sec in secrets:
        n = log.count(sec)
        if n:
            leaks[sec[:6] + "..."] = n
    for name, pat in cfg.get("never_log", {}).items():
        n = len(re.findall(pat, log))
        if n:
            leaks[name] = n

    structured = 0
    for l in lines:
        st = l.strip()
        if st.startswith("{"):
            try:
                json.loads(st)
                structured += 1
                continue
            except ValueError:
                pass
        if len(re.findall(r"(?:^|\s)[\w.]+=\S", st)) >= 2:
            structured += 1

    return {"name": run["name"], "cmd": cmd, "exit": code, "hung": hung, "seconds": round(seconds, 1),
            "gateway_requests": GATEWAY.requests, "lines": len(lines), "structured": structured,
            "tracebacks": len(TRACEBACK.findall(log)), "leaks": leaks,
            "answers": answers, "misleading": misleading}


# ---------------------------------------------------------------- report

def short(line, width=130):
    line = line.strip()
    if line.startswith("{"):
        try:  # JSON lines read better as key=value, and the ids stay visible
            entry = json.loads(line)
            line = " ".join(f"{k}={v}" if not isinstance(v, str) or " " not in v else f"{k}={v!r}"
                            for k, v in entry.items() if k not in ("run_id", "exc"))
        except ValueError:
            pass
    return line if len(line) <= width else line[:width - 3] + "..."


def print_report(results, show):
    total_q = sum(len(r["answers"]) for r in results)
    total_a = sum(a["answered"] for r in results for a in r["answers"])
    for r in results:
        status = "hung" if r["hung"] else f"exit {r['exit']}"
        print(f"== {r['name']}   ({status}, {r['lines']} log lines, {r['seconds']} s)")
        for a in r["answers"]:
            print(f"  {'ok  ' if a['answered'] else 'MISS'}  {a['ask']}")
            if show and a["answered"]:
                print(f"          {short(a['line'])}")
        for m in r["misleading"]:
            print(f"  LIES  {m['why']}")
            print(f"          {short(m['line'])}")
        print()

    lines = sum(r["lines"] for r in results)
    traces = sum(r["tracebacks"] for r in results)
    leaks = {}
    for r in results:
        for k, n in r["leaks"].items():
            leaks[k] = leaks.get(k, 0) + n
    structured = sum(r["structured"] for r in results)
    misleading = sum(len(r["misleading"]) for r in results)
    print(f"Questions answered from the logs: {total_a} of {total_q}")
    print(f"Log lines: {lines} ({structured} structured)   Stack traces: {traces}   Misleading lines: {misleading}")
    if leaks:
        print("Leaked: " + ", ".join(f"{k} x{n}" for k, n in sorted(leaks.items(), key=lambda kv: -kv[1])))
    else:
        print("Leaked: nothing")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("config", help="oncall.json")
    ap.add_argument("--workdir", help="folder to copy for each run (overrides oncall.json)")
    ap.add_argument("--only", help="run only runs whose name contains this")
    ap.add_argument("--show", action="store_true", help="print the log line that answers each question")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    try:
        with open(a.config, encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError) as e:
        print(f"oncall: cannot read {a.config}: {e}", file=sys.stderr)
        sys.exit(2)
    base = os.path.dirname(os.path.abspath(a.config))
    workdir = os.path.abspath(a.workdir or os.path.join(base, cfg.get("workdir", ".")))
    if not os.path.isdir(workdir):
        print(f"oncall: work directory not found: {workdir}", file=sys.stderr)
        sys.exit(2)
    try:
        for r in cfg.get("runs", []):
            for item in r.get("questions", []) + r.get("misleading", []):
                for pat in item["line_has"]:
                    re.compile(pat)
        for pat in cfg.get("never_log", {}).values():
            re.compile(pat)
    except (re.error, KeyError) as e:
        print(f"oncall: bad pattern in {a.config}: {e}", file=sys.stderr)
        sys.exit(2)

    srv = Server(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    host = f"127.0.0.1:{srv.server_port}"
    ph = {"server": f"http://{host}", "server_host": host, "python": sys.executable}
    runs = [r for r in cfg.get("runs", []) if not a.only or a.only.lower() in r["name"].lower()]
    if not runs:
        print(f"oncall: no runs in {a.config}" + (f" matching {a.only!r}" if a.only else ""), file=sys.stderr)
        sys.exit(2)
    results = [run_one(r, cfg, workdir, ph) for r in runs]
    if a.json:
        print(json.dumps(results, indent=2))
    else:
        print(f"On-call drill: {len(results)} incident run(s) on a copy of {workdir}\n")
        print_report(results, a.show)
    ok = all(a_["answered"] for r in results for a_ in r["answers"]) and \
        not any(r["leaks"] or r["misleading"] or r["hung"] for r in results)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
