"""Medians per arm and phase over all builds.tsv files under a directory."""
import csv, glob, statistics, sys
rows = []
for p in glob.glob(sys.argv[1] + "/**/builds.tsv", recursive=True):
    rows += list(csv.DictReader(open(p), delimiter="\t"))
keys = ["wall_s", "worker_spawns", "setup_s", "worker_total_s", "peak_mb", "final_mb", "workers_single_mb", "workers_linked_files", "denied"]
print("| arm | phase | n | failed | " + " | ".join(keys) + " |")
print("|" + "---|" * (len(keys) + 4))
for arm in sorted({r["arm"] for r in rows}):
    for phase in ("clean", "incr", "noop"):
        rs = [r for r in rows if r["arm"] == arm and r["phase"] == phase]
        if not rs:
            continue
        def med(k):
            v = [float(r[k]) for r in rs if r[k] != ""]
            return "%.1f" % statistics.median(v) if v else ""
        failed = sum(r["rc"] != "0" for r in rs)
        print("| %s | %s | %d | %d | %s |" % (arm, phase, len(rs), failed, " | ".join(med(k) for k in keys)))
