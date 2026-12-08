"""
Backend test suite for av_task_scheduler.exe  (run:  python test_backend.py)

It feeds many workloads to the C program and checks its JSON answers against
(1) hand-calculated values for the sample data and
(2) an independent, deliberately simple reference simulator written here.
The reference simulator exists ONLY for testing - the dashboard never uses it.
"""
import json, subprocess, sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
EXE = BASE / "av_task_scheduler.exe"
if not EXE.exists():
    EXE = BASE / "av_task_scheduler"

SAMPLE = [("Entertainment", 0, 5, 5, 20), ("Navigation", 1, 4, 4, 20),
          ("Lane_Detection", 2, 3, 3, 12), ("Obstacle_Detection", 3, 2, 2, 6),
          ("Emergency_Braking", 4, 1, 1, 3)]


def run(mode, tasks, raw=None):
    payload = raw if raw is not None else f"{mode}\n{len(tasks)}\n" + "".join(
        " ".join(map(str, t)) + "\n" for t in tasks)
    p = subprocess.run([str(EXE)], input=payload, text=True, capture_output=True, timeout=15)
    return json.loads(p.stdout), p.returncode


def reference(tasks, preemptive):
    """Tick-by-tick reference model: returns {name: (first_start, completion)}."""
    rem = [t[2] for t in tasks]
    first, done = [None] * len(tasks), [None] * len(tasks)
    time, running = 0, None
    while any(r > 0 for r in rem):
        ready = [i for i, t in enumerate(tasks) if rem[i] > 0 and t[1] <= time]
        if not ready:
            time, running = time + 1, None
            continue
        if not preemptive and running is not None and rem[running] > 0:
            pick = running
        elif preemptive:
            pick = min(ready, key=lambda i: (tasks[i][3], tasks[i][1], i))
        else:
            pick = min(ready, key=lambda i: (tasks[i][1], i))
        running = pick
        if first[pick] is None:
            first[pick] = time
        rem[pick] -= 1
        time += 1
        if rem[pick] == 0:
            done[pick] = time
    return first, done


fails = 0


def check(label, ok, extra=""):
    global fails
    print(("PASS  " if ok else "FAIL  ") + label + (f"  {extra}" if extra and not ok else ""))
    fails += (not ok)


def verify_against_reference(label, tasks):
    data, code = run("BOTH", tasks)
    ok = code == 0 and data["ok"]
    check(f"{label}: backend accepted input", ok, str(data))
    if not ok:
        return
    for key, pre in (("FCFS", False), ("PRIORITY", True)):
        first, done = reference(tasks, pre)
        res = data[key]
        good = True
        missed = 0
        for i, t in enumerate(res["tasks"]):
            name, a, b, p, d = tasks[i]
            resp, turn = first[i] - a, done[i] - a
            met = done[i] <= a + d
            missed += (not met)
            good &= (t["first_start"] == first[i] and t["completion"] == done[i]
                     and t["response"] == resp and t["turnaround"] == turn
                     and t["waiting"] == turn - b and t["status"] == ("MET" if met else "MISSED"))
        s = res["summary"]
        good &= s["missed"] == missed and s["met"] == len(tasks) - missed
        good &= s["completion_time"] == max(done)
        # timeline must cover exactly burst ticks per task, no overlaps
        ticks = {}
        prev_end = 0
        for seg in res["timeline"]:
            good &= seg["start"] >= prev_end
            prev_end = seg["end"]
            if seg["task"] >= 0:
                ticks[seg["name"]] = ticks.get(seg["name"], 0) + seg["end"] - seg["start"]
        good &= all(ticks.get(t[0]) == t[2] for t in tasks)
        check(f"{label}: {key} matches reference model", good)


# ---- 1. hand-calculated sample values --------------------------------------
data, _ = run("BOTH", SAMPLE)
f, p = data["FCFS"]["summary"], data["PRIORITY"]["summary"]
check("sample FCFS averages 6.00 / 6.00 / 9.00, missed 2, met 3",
      (f["avg_response"], f["avg_waiting"], f["avg_turnaround"], f["missed"], f["met"]) == (6.0, 6.0, 9.0, 2, 3))
check("sample PRIORITY averages 0.00 / 4.00 / 7.00, missed 0, met 5",
      (p["avg_response"], p["avg_waiting"], p["avg_turnaround"], p["missed"], p["met"]) == (0.0, 4.0, 7.0, 0, 5))
check("sample completion time 15 for both", f["completion_time"] == p["completion_time"] == 15)
check("sample PRIORITY has 4 preemptions, FCFS has 0", p["preemptions"] == 4 and f["preemptions"] == 0)
missed_names = [t["name"] for t in data["FCFS"]["tasks"] if t["status"] == "MISSED"]
check("sample FCFS misses Obstacle_Detection and Emergency_Braking",
      missed_names == ["Obstacle_Detection", "Emergency_Braking"])

# ---- 2. workloads compared with the reference model ----------------------
verify_against_reference("sample", SAMPLE)
verify_against_reference("all deadlines met", [("A", 0, 2, 2, 50), ("B", 1, 2, 1, 50), ("C", 2, 1, 3, 50)])
verify_against_reference("idle CPU gaps", [("A", 0, 2, 1, 5), ("B", 10, 3, 2, 5), ("C", 20, 1, 1, 2)])
verify_against_reference("equal priorities", [("A", 0, 3, 2, 10), ("B", 1, 3, 2, 10), ("C", 1, 2, 2, 4)])
verify_against_reference("same arrival time", [("A", 0, 3, 3, 10), ("B", 0, 2, 1, 10), ("C", 0, 4, 2, 5)])
verify_against_reference("single task", [("Solo", 3, 4, 1, 4)])
verify_against_reference("tight deadlines", [("A", 0, 4, 1, 2), ("B", 0, 4, 2, 2), ("C", 0, 4, 3, 2)])
verify_against_reference("emergency during execution",
                         SAMPLE[:4] + [("Emergency_Braking", 7, 2, 0, 4)])
import random
random.seed(7)
for k in range(30):
    n = random.randint(1, 12)
    ts = [(f"T{i}", random.randint(0, 30), random.randint(1, 8), random.randint(0, 5),
           random.randint(1, 25)) for i in range(n)]
    verify_against_reference(f"random workload {k + 1}", ts)

# ---- 3. emergency preempts the running task ------------------------------
tasks = [("Nav", 0, 6, 5, 30), ("Emergency_Braking", 2, 1, 0, 2)]
data, _ = run("PRIORITY", tasks)
seg = data["PRIORITY"]["timeline"]
check("emergency preempts Nav at t=2",
      seg[0]["name"] == "Nav" and seg[0]["preempted"] and seg[0]["preempted_by"] == "Emergency_Braking"
      and seg[1]["name"] == "Emergency_Braking" and seg[1]["start"] == 2)
check("emergency response time is 0", data["PRIORITY"]["tasks"][1]["response"] == 0)
check("critical flag set for emergency task", data["PRIORITY"]["tasks"][1]["critical"] is True)

# ---- 4. idle time is reported ---------------------------------------------
data, _ = run("FCFS", [("A", 0, 1, 1, 5), ("B", 5, 1, 1, 5)])
check("idle segment 1-5 reported", any(s["task"] == -1 and (s["start"], s["end"]) == (1, 5)
                                       for s in data["FCFS"]["timeline"])
      and data["FCFS"]["summary"]["idle_time"] == 4)

# ---- 5. invalid input must be rejected cleanly ---------------------------
bad = {
    "negative burst": "BOTH\n1\nA 0 -1 1 5\n",
    "zero burst": "BOTH\n1\nA 0 0 1 5\n",
    "negative arrival": "BOTH\n1\nA -1 2 1 5\n",
    "zero deadline": "BOTH\n1\nA 0 2 1 0\n",
    "negative priority": "BOTH\n1\nA 0 2 -1 5\n",
    "text instead of number": "BOTH\n1\nA zero 2 1 5\n",
    "decimal number": "BOTH\n1\nA 0 2.5 1 5\n",
    "huge number": "BOTH\n1\nA 0 99999999999 1 5\n",
    "name too long": "BOTH\n1\n" + "X" * 40 + " 0 2 1 5\n",
    "bad characters in name": "BOTH\n1\nA;B 0 2 1 5\n",
    "duplicate names": "BOTH\n2\nA 0 2 1 5\nA 1 2 1 5\n",
    "21 tasks": "BOTH\n21\n" + "".join(f"T{i} 0 1 1 5\n" for i in range(21)),
    "zero tasks": "BOTH\n0\n",
    "missing task lines": "BOTH\n3\nA 0 2 1 5\n",
    "unknown mode": "ROUNDROBIN\n1\nA 0 2 1 5\n",
    "empty input": "",
}
for label, raw in bad.items():
    try:
        data, code = run(None, None, raw=raw)
        check(f"rejects {label}", code != 0 and data["ok"] is False and data["error"])
    except Exception as exc:
        check(f"rejects {label}", False, str(exc))

data, code = run("BOTH", [(f"T{i}", 0, 1, 1, 50) for i in range(20)])
check("accepts exactly 20 tasks", code == 0 and data["ok"])
data, code = run("BOTH", [(f"T{i}", 1000, 1000, 1, 5) for i in range(20)])
check("worst-case size (20 tasks, arrival 1000, burst 1000) completes",
      code == 0 and data["PRIORITY"]["summary"]["completion_time"] == 21000)

print("\n" + ("ALL TESTS PASSED" if not fails else f"{fails} TEST(S) FAILED"))
sys.exit(1 if fails else 0)
