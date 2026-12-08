# Real-Time Task Scheduling and Deadline Monitoring for Autonomous Vehicle Systems

A **software simulation** for an Operating Systems project. It shows how an OS scheduler handles
autonomous-vehicle tasks (Navigation, Lane Detection, Obstacle Detection, Emergency Braking,
Entertainment) and whether each task meets its deadline. It does not control any real vehicle and needs no hardware.

## Architecture

```
 Tkinter dashboard (av_dashboard.py)          C backend (av_task_scheduler.exe)
 ------------------------------------         ----------------------------------
 forms, tables, charts, messages   --stdin-->  validates input
 (NO scheduling logic)                         FCFS + preemptive priority scheduling
                                   <-stdout--  response / waiting / turnaround / completion
                                               deadline MET/MISSED, timeline, preemptions (JSON)
```

Folder:

```
OS_Implementation/
  av_task_scheduler.c    C backend (all scheduling + metrics)
  av_dashboard.py        Python Tkinter + Matplotlib frontend
  av_task_scheduler.exe  created by you with the compile command below
  dashboard_output.txt   latest backend JSON, written by the dashboard on every run
  requirements.txt       Python packages (matplotlib)
  test_backend.py        automated backend tests (optional)
  README.md
```

## Setup (Windows)

1. Install **MSYS2** and open the **MSYS2 UCRT64** terminal. Install GCC once:
   `pacman -S mingw-w64-ucrt-x86_64-gcc`
2. Install **Python 3** (python.org, tick "Add python.exe to PATH"). Tkinter is included.
3. In a normal Windows terminal (or the VS Code terminal) inside the project folder:
   `python -m pip install -r requirements.txt`

### Compile the backend (MSYS2 UCRT64 terminal)

```bash
cd /c/path/to/OS_Implementation
gcc -Wall -Wextra -O2 -o av_task_scheduler.exe av_task_scheduler.c
```

(Replace `/c/path/to/` with your folder, e.g. `/c/Users/you/Desktop/OS_Implementation`.)

### Launch the dashboard (Windows terminal / VS Code terminal)

```bat
cd C:\path\to\OS_Implementation
python av_dashboard.py
```

The `.exe` is a normal Windows program, so it runs from the Windows terminal without the MSYS2 shell.

## Backend protocol

Input on stdin: `MODE` (`FCFS`, `PRIORITY` or `BOTH`), then `N`, then `N` lines `Name Arrival Burst Priority Deadline`.
Output: one JSON document (`{"ok":true,...}` or `{"ok":false,"error":"..."}`).
Quick terminal check: `av_task_scheduler.exe --sample`

Limits: 1-20 tasks; names 1-39 chars of letters/digits/`_`/`-`, unique; arrival 0-1000; burst 1-1000;
priority 0-1000 (0 = highest, used for emergencies); relative deadline 1-100000.

Formulas (calculated in C): Response = first start - arrival; Turnaround = completion - arrival;
Waiting = turnaround - burst; Deadline **MET** if completion <= arrival + relative deadline, else **MISSED**.

## Testing the four features

Start the dashboard; the sample tasks load and run automatically.

**Feature 1 - Deadline alerts** (Dashboard page)
- Red banner: FCFS misses `Obstacle_Detection` (finished 14, due 9) and `Emergency_Braking` (finished 15, due 7). Priority: all met (green).
- Task tables show MET in green and MISSED in red; star = critical/emergency task. Cards show the missed counts.
- Try it: Tasks page, add `Late_Job 0 3 9 1` (arrival 0, burst 3, priority 9, deadline 1) and watch a new miss appear.

**Feature 2 - Algorithm comparison** (Comparison page)
- Six Matplotlib bar charts built from backend numbers. Sample result: FCFS 6.00/6.00/9.00 averages with 2 missed; Priority 0.00/4.00/7.00 with 0 missed.
- The verdict line is computed from the results (fewer missed deadlines first, then waiting, then response time). Priority is not assumed to win: try tasks `A 0 1 1 5` only, or equal priorities with FCFS-friendly arrival, and read the verdict.

**Feature 3 - CPU timeline** (Timeline page)
- Gantt chart per algorithm: names in blocks, start/finish ticks on the axis, colours per task, red outline + triangle = preempted, hatched grey = idle.
- Idle demo: add `Late_Job 30 2 3 5` to the sample; a hatched IDLE block appears from t=15 to t=30.
- Every add/remove/sample/reset re-runs the C backend and refreshes the charts.

**Feature 4 - Emergency simulation** (Emergency page)
- Defaults: arrival 7, burst 2, priority 0 (highest), deadline 4. Click **SIMULATE EMERGENCY**.
- The task is sent to the C scheduler. The left panel explains the preemption (e.g. `Emergency_Braking_2` takes the CPU from `Lane_Detection` at t=7) and how every other task's completion, waiting time and deadline changed. The right chart shows before/after timelines; the Timeline, Dashboard and Comparison pages update too.
- If a task named `Emergency_Braking` already exists (it does in the sample), the new one is named `Emergency_Braking_2`, `_3`, ... because names must be unique.
- **UNDO EMERGENCY** removes the added task(s).

Automated backend tests: `python test_backend.py` (hand-calculated sample values, 30 random workloads vs an independent reference model, idle gaps, equal priorities, emergency preemption, 16 invalid-input cases).

## Viva notes

- **Why C + Python?** C plays the "OS kernel scheduler"; Python is only the user interface. They talk through a pipe (stdin/stdout) using JSON, so the two parts are independent.
- **FCFS (non-preemptive):** repeatedly choose the arrived, unfinished task with the earliest arrival time and run it to completion. Simple and fair, but a short urgent task waits behind a long one (convoy effect) - that is why `Emergency_Braking` misses its deadline in the sample.
- **Preemptive priority:** the simulation advances one tick at a time. At every tick the scheduler picks the arrived task with the smallest priority number (ties: earlier arrival, then input order), so a newly arrived emergency task preempts the running one immediately.
- **Timeline:** C stores which task ran at every tick (-1 = idle) and merges equal consecutive ticks into segments. A segment is "preempted" if the task still had work left when it stopped.
- **Metrics:** computed per task with the formulas above, then averaged. Deadline status compares completion time with arrival + relative deadline.
- **Validation / safety:** every field is range-checked with `strtol`, names are checked and must be unique, at most 20 tasks, fixed-size arrays sized for the worst case (21000 ticks < 25000), so no buffer overflow.
- **Trade-off:** priority scheduling helps urgent tasks but can starve low-priority ones (Entertainment finishes last, t=15) and costs more context switches (9 segments vs 5). It is not always better - the dashboard reports the actual result.
- **Limitation:** no real-time clock, aging or priority inversion handling; all times are abstract ticks.
