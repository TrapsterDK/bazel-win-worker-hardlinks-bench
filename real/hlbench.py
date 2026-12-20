"""A/B of two Bazel binaries on a sandboxed persistent-worker Java build on Windows.

Usage: python hlbench.py <rounds> <workspace> <results dir> <scratch root> <arm>=<bazel.exe>...

Every round, each arm (in alternating order) gets a fresh server and output base, then runs
  clean: a full build,
  incr:  a build after an API change in every layer-0 library,
  noop:  a build with no change, which must run no process.
Per build it records wall time, worker spawns and the sum of their setupTime (exec log), the exit
code, "Permission denied" lines, and the peak and final growth of the volume's used bytes. After
the clean build it records the bytes in bazel-workers held only by the sandboxes (link count 1)
and the number of files there that are hard links (link count > 1).
"""

import glob
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time

rounds = int(sys.argv[1])
ws, res, root = (os.path.abspath(p) for p in sys.argv[2:5])
arms = dict(a.split("=", 1) for a in sys.argv[5:])
os.makedirs(res, exist_ok=True)

FLAGS = [
    "--color=no",
    "--curses=no",
    "--show_progress_rate_limit=30",
    # Javac supports multiplex workers, which are not sandboxed by default.
    "--worker_sandboxing",
    "--noworker_multiplex",
    "--repository_cache=" + os.path.join(root, "repo"),
    "--disk_cache=",
    "--noexecution_log_sort",
    # The arms share the workspace; a bazel-ws junction of one would leak into the other's //...
    "--symlink_prefix=/",
    "--keep_going",
]


def bazel(arm, *args, log=None):
    cmd = [arms[arm], "--nohome_rc", "--nosystem_rc", "--output_user_root=" + os.path.join(root, "our-" + arm)]
    cmd += list(args)
    with open(log, "w") if log else open(os.devnull, "w") as out:
        return subprocess.run(cmd, cwd=ws, stdout=out, stderr=subprocess.STDOUT).returncode


class PeakUsed:
    def __init__(self):
        self.base = shutil.disk_usage(root).used
        self.peak = self.base
        self.stop = threading.Event()
        self.t = threading.Thread(target=self.run, daemon=True)
        self.t.start()

    def run(self):
        while not self.stop.wait(0.05):
            self.peak = max(self.peak, shutil.disk_usage(root).used)

    def end(self):
        self.stop.set()
        self.t.join()
        final = shutil.disk_usage(root).used
        return (max(self.peak, final) - self.base) / 1e6, (final - self.base) / 1e6


def spawns(path):
    n = 0
    setup = total = 0.0
    sec = lambda d: float(d.rstrip("s")) if d else 0.0
    text = open(path, encoding="utf-8").read()
    dec = json.JSONDecoder()
    pos = 0
    while True:
        while pos < len(text) and text[pos].isspace():
            pos += 1
        if pos >= len(text):
            break
        s, pos = dec.raw_decode(text, pos)
        if s.get("runner") == "worker":
            m = s.get("metrics", {})
            n += 1
            setup += sec(m.get("setupTime"))
            total += sec(m.get("totalTime"))
    return n, setup, total


def workers_dir_stats(arm):
    single = linked = 0
    for d in glob.glob(os.path.join(root, "our-" + arm, "*", "bazel-workers")):
        for dirpath, dirs, files in os.walk(d):
            # Bazel deletes the trash directory asynchronously; it isn't sandbox content.
            dirs[:] = [x for x in dirs if x != "_moved_trash_dir"]
            for f in files:
                try:
                    st = os.lstat(os.path.join(dirpath, f))
                except FileNotFoundError:
                    continue
                if st.st_nlink > 1:
                    linked += 1
                else:
                    single += st.st_size
    return single / 1e6, linked


def processes(log):
    m = re.findall(r"INFO: (\d+) process", open(log, encoding="utf-8", errors="replace").read())
    return int(m[-1]) if m else -1


def denied(log):
    return open(log, encoding="utf-8", errors="replace").read().count("Permission denied")


layer0 = sorted(glob.glob(os.path.join(ws, "l0", "*", "src", "C0.java")))
originals = {p: open(p, encoding="utf-8").read() for p in layer0}


def restore():
    for p, text in originals.items():
        with open(p, "w", newline="\n", encoding="utf-8") as f:
            f.write(text)


def change_api(r):
    for p, text in originals.items():
        i = text.rindex("}")
        with open(p, "w", newline="\n", encoding="utf-8") as f:
            f.write(text[:i] + "\n  public static int added%d() {\n    return %d;\n  }\n}\n" % (r, r))


for arm in arms:
    restore()
    print("warm-up", arm, bazel(arm, "build", *FLAGS, "//...", log=os.path.join(res, "warmup-%s.log" % arm)), flush=True)
    bazel(arm, "shutdown")

cols = ["round", "arm", "pos", "phase", "rc", "wall_s", "worker_spawns", "setup_s", "worker_total_s",
        "processes", "denied", "peak_mb", "final_mb", "workers_single_mb", "workers_linked_files"]
out = open(os.path.join(res, "builds.tsv"), "w")
out.write("\t".join(cols) + "\n")
for r in range(rounds):
    order = list(arms) if r % 2 == 0 else list(reversed(list(arms)))
    for pos, arm in enumerate(order):
        restore()
        bazel(arm, "shutdown")
        if bazel(arm, "clean", "--expunge") != 0:
            sys.exit("clean --expunge failed for " + arm)
        for phase in ("clean", "incr", "noop"):
            if phase == "incr":
                change_api(r)
            log = os.path.join(res, "%s-%s-%d.log" % (phase, arm, r))
            ex = os.path.join(res, "exec-%s-%s-%d.json" % (phase, arm, r))
            disk = PeakUsed()
            t0 = time.time()
            rc = bazel(arm, "build", *FLAGS, "--execution_log_json_file=" + ex, "//...", log=log)
            wall = time.time() - t0
            peak, final = disk.end()
            n, setup, total = spawns(ex)
            os.remove(ex)
            single, linked = workers_dir_stats(arm) if phase == "clean" else ("", "")
            row = [r, arm, pos, phase, rc, "%.2f" % wall, n, "%.2f" % setup, "%.2f" % total,
                   processes(log), denied(log), "%.0f" % peak, "%.0f" % final,
                   single if single == "" else "%.0f" % single, linked]
            out.write("\t".join(map(str, row)) + "\n")
            out.flush()
            print("\t".join(map(str, row)), flush=True)
for arm in arms:
    bazel(arm, "shutdown")
restore()
