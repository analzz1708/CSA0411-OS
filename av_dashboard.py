"""
REAL-TIME TASK SCHEDULING AND DEADLINE MONITORING
FOR AUTONOMOUS VEHICLE SYSTEMS  -  Tkinter dashboard (frontend)

SOFTWARE SIMULATION ONLY - this program does not control any vehicle.

Division of work
    C backend (av_task_scheduler.exe) : ALL scheduling + metric calculations
    This file                         : input forms, tables, charts, messages

The dashboard sends the task list to the C program on stdin and receives one
JSON document on stdout (see av_task_scheduler.c for the exact format).
Nothing in this file schedules tasks or calculates a waiting/response time.
"""

import json
import re
import subprocess
import sys
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from tkinter.scrolledtext import ScrolledText

try:
    import matplotlib
    matplotlib.use("TkAgg")
    from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
    from matplotlib.figure import Figure
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
except ImportError:
    sys.exit("Matplotlib is not installed.  Run:  python -m pip install -r requirements.txt")

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent
EXE_FILE = BASE_DIR / "av_task_scheduler.exe"
if not EXE_FILE.exists() and (BASE_DIR / "av_task_scheduler").exists():
    EXE_FILE = BASE_DIR / "av_task_scheduler"          # non-Windows testing
OUTPUT_FILE = BASE_DIR / "dashboard_output.txt"

MAX_TASKS = 20
NAME_RE = re.compile(r"[A-Za-z0-9_-]{1,39}")

# Dark-blue / white theme
BG = "#0b1a30"
SIDEBAR = "#0f2340"
PANEL = "#16294a"
PANEL2 = "#1f3a63"
WHITE = "#f1f5f9"
MUTED = "#9db0c9"
BLUE = "#38bdf8"
GREEN = "#34d399"
RED = "#f87171"
AMBER = "#fbbf24"
FCFS_COLOR = "#38bdf8"
PRIO_COLOR = "#34d399"

SAMPLE_TASKS = [
    ("Entertainment", 0, 5, 5, 20),
    ("Navigation", 1, 4, 4, 20),
    ("Lane_Detection", 2, 3, 3, 12),
    ("Obstacle_Detection", 3, 2, 2, 6),
    ("Emergency_Braking", 4, 1, 1, 3),
]

PALETTE = ["#38bdf8", "#34d399", "#fbbf24", "#a78bfa", "#fb923c", "#f472b6",
           "#2dd4bf", "#60a5fa", "#a3e635", "#e879f9", "#facc15", "#4ade80"]

ALGOS = [("FCFS", "FCFS", FCFS_COLOR), ("PRIORITY", "Priority", PRIO_COLOR)]

# (card title, summary key, lower-is-better, integer?)
CARD_METRICS = [
    ("AVG RESPONSE TIME", "avg_response", True, False),
    ("AVG WAITING TIME", "avg_waiting", True, False),
    ("AVG TURNAROUND TIME", "avg_turnaround", True, False),
    ("MISSED DEADLINES", "missed", True, True),
    ("DEADLINES MET", "met", False, True),
    ("COMPLETION TIME", "completion_time", True, True),
]

STAR = "\u2605 "

PAGES = ["Dashboard", "Tasks", "Timeline", "Comparison", "Emergency"]


class BackendError(Exception):
    """Raised when the C program rejects the input or fails."""


# ---------------------------------------------------------------------------
# Backend communication
# ---------------------------------------------------------------------------
def call_backend(mode, tasks):
    """Send tasks to the C scheduler and return (parsed_json, raw_stdout)."""
    if not EXE_FILE.exists():
        raise BackendError(
            "av_task_scheduler.exe was not found next to av_dashboard.py.\n"
            "Compile it first (see README.md):\n"
            "gcc -Wall -Wextra -O2 -o av_task_scheduler.exe av_task_scheduler.c")

    payload = f"{mode}\n{len(tasks)}\n"
    for name, arrival, burst, priority, deadline in tasks:
        payload += f"{name} {arrival} {burst} {priority} {deadline}\n"

    try:
        proc = subprocess.run(
            [str(EXE_FILE)], input=payload, text=True, capture_output=True,
            cwd=str(BASE_DIR), timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        raise BackendError("The scheduling program took too long to respond.")
    except OSError as exc:
        raise BackendError(f"Could not start the scheduling program:\n{exc}")

    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        raise BackendError(proc.stderr.strip() or proc.stdout.strip()
                           or "The backend returned no readable output.")
    if not data.get("ok"):
        raise BackendError(data.get("error", "Unknown backend error."))
    return data, proc.stdout


def parse_task_fields(name, arrival, burst, priority, deadline):
    """Quick friendly check before sending. The C backend validates again."""
    name = name.strip()
    if not NAME_RE.fullmatch(name):
        raise ValueError("Task name must be 1-39 characters: letters, digits, "
                         "'_' or '-' (no spaces).")
    values = []
    for label, text, low, high in (("Arrival", arrival, 0, 1000),
                                   ("Burst", burst, 1, 1000),
                                   ("Priority", priority, 0, 1000),
                                   ("Deadline", deadline, 1, 100000)):
        try:
            number = int(str(text).strip())
        except ValueError:
            raise ValueError(f"{label} must be a whole number.")
        if not low <= number <= high:
            raise ValueError(f"{label} must be between {low} and {high}.")
        values.append(number)
    return (name, *values)


def task_colors(names):
    """Stable colour per task name (emergency tasks are always red)."""
    colors, index = {}, 0
    for name in names:
        if name in colors:
            continue
        if "emergency" in name.lower():
            colors[name] = "#ef4444"
        else:
            colors[name] = PALETTE[index % len(PALETTE)]
            index += 1
    return colors


# ---------------------------------------------------------------------------
# Matplotlib helpers
# ---------------------------------------------------------------------------
def style_axes(ax):
    ax.set_facecolor(PANEL2)
    for spine in ax.spines.values():
        spine.set_color(MUTED)
    ax.tick_params(colors=WHITE, labelsize=8)


def draw_gantt(ax, result, title, colors, width_in):
    """Draw one Gantt chart from the C backend's timeline segments."""
    style_axes(ax)
    ax.set_title(title, color=WHITE, fontsize=11, loc="left", fontweight="bold")
    ax.set_yticks([])
    ax.set_ylim(0, 1.4)
    if not result:
        ax.text(0.5, 0.5, "No data yet - run this algorithm", ha="center",
                va="center", color=MUTED, transform=ax.transAxes)
        ax.set_xticks([])
        return

    segments = result["timeline"]
    total = max(seg["end"] for seg in segments)
    for seg in segments:
        start, end = seg["start"], seg["end"]
        length = end - start
        idle = seg["task"] < 0
        if idle:
            ax.broken_barh([(start, length)], (0.1, 1.0), facecolors="#334155",
                           edgecolor=WHITE, hatch="//", linewidth=0.8)
            label, text_color = "IDLE", WHITE
        else:
            pre = seg["preempted"]
            ax.broken_barh([(start, length)], (0.1, 1.0),
                           facecolors=colors.get(seg["name"], "#94a3b8"),
                           edgecolor="#ff3b3b" if pre else "#0b1220",
                           linewidth=2.6 if pre else 1.0)
            if pre:   # red triangle = task preempted at the end of this block
                ax.plot([end], [1.22], marker="v", color="#ff3b3b", markersize=7)
            label, text_color = seg["name"], "#06101d"
        fit = int((length / total) * width_in * 0.7 * 72 / (8 * 0.75))
        if len(label) > fit:
            label = label[:fit] if fit >= 3 else ""
        if label:
            ax.text(start + length / 2, 0.6, label, ha="center", va="center",
                    fontsize=8, fontweight="bold", color=text_color)

    ticks = sorted({seg["start"] for seg in segments} | {seg["end"] for seg in segments})
    if len(ticks) > 30:
        ticks = ticks[::-(-len(ticks) // 30)]
    ax.set_xticks(ticks)
    ax.set_xlim(0, total)
    ax.set_xlabel("Time (CPU ticks)", color=MUTED, fontsize=8)


def gantt_legend(fig, colors, names):
    handles = [Patch(facecolor=colors[n], edgecolor="#0b1220", label=n) for n in names]
    handles.append(Patch(facecolor="#334155", hatch="//", edgecolor=WHITE, label="IDLE"))
    handles.append(Line2D([], [], marker="v", color="#ff3b3b", linestyle="",
                          label="Preempted"))
    fig.legend(handles=handles, loc="lower center", ncol=min(len(handles), 4),
               facecolor=PANEL, edgecolor=PANEL2, labelcolor=WHITE, fontsize=8)


class FigurePage:
    """A Matplotlib figure embedded in a Tkinter frame."""

    def __init__(self, parent, figsize=(10, 6)):
        self.fig = Figure(figsize=figsize, facecolor=PANEL)
        self.canvas = FigureCanvasTkAgg(self.fig, master=parent)
        self.widget = self.canvas.get_tk_widget()
        self.widget.configure(bg=PANEL, highlightthickness=0)

    def width_in(self):
        pixels = self.widget.winfo_width()
        return max(pixels / self.fig.dpi, 6) if pixels > 50 else self.fig.get_figwidth()

    def finish(self, bottom=0.0):
        try:
            self.fig.tight_layout(rect=(0, bottom, 1, 1))
        except Exception:
            pass
        self.canvas.draw_idle()


# ---------------------------------------------------------------------------
# Main application
# ---------------------------------------------------------------------------
class Dashboard:
    def __init__(self, root):
        self.root = root
        self.tasks = []             # list of (name, arrival, burst, priority, deadline)
        self.results = {}           # "FCFS" / "PRIORITY" -> backend result dict
        self.task_info = {}         # task name -> backend task info (critical flag)
        self.last_mode = "BOTH"
        self.emergency_names = []   # tasks added by SIMULATE EMERGENCY
        self.emergency_view = None  # (before_result, after_result) for the chart
        self.current_page = "Dashboard"

        root.title("Autonomous Vehicle Task Scheduling Dashboard")
        root.geometry("1380x840")
        root.minsize(1150, 740)
        root.configure(bg=BG)
        try:
            root.state("zoomed")
        except tk.TclError:
            pass

        self.build_style()
        self.build_ui()
        self.load_sample()

    # ------------------------------------------------------------------ UI
    def build_style(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("Treeview", background=PANEL2, foreground=WHITE,
                        fieldbackground=PANEL2, rowheight=24, font=("Segoe UI", 9),
                        borderwidth=0)
        style.configure("Treeview.Heading", background="#2c4a78", foreground=WHITE,
                        font=("Segoe UI", 9, "bold"), borderwidth=0)
        style.map("Treeview", background=[("selected", "#2563eb")])
        style.configure("Vertical.TScrollbar", background=PANEL2, troughcolor=PANEL)

    def label(self, parent, text, size=9, bold=False, fg=WHITE, bg=PANEL, **kw):
        return tk.Label(parent, text=text, bg=bg, fg=fg,
                        font=("Segoe UI", size, "bold" if bold else "normal"), **kw)

    def button(self, parent, text, command, bg, fg=WHITE, side=None, **pack):
        btn = tk.Button(parent, text=text, command=command, bg=bg, fg=fg,
                        activebackground=bg, activeforeground=fg, relief="flat",
                        font=("Segoe UI", 9, "bold"), cursor="hand2", padx=12)
        if side:
            btn.pack(side=side, padx=4, ipady=5, **pack)
        else:
            options = {"fill": "x", "pady": 3, "ipady": 5}
            options.update(pack)
            btn.pack(**options)
        return btn

    def make_tree(self, parent, columns, height):
        """columns: list of (id, heading, width). Returns the Treeview."""
        frame = tk.Frame(parent, bg=PANEL)
        frame.pack(fill="both", expand=True)
        tree = ttk.Treeview(frame, columns=[c[0] for c in columns],
                            show="headings", height=height)
        for col, heading, width in columns:
            tree.heading(col, text=heading)
            tree.column(col, width=width, anchor="center", minwidth=40)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        tree.tag_configure("met", foreground=GREEN)
        tree.tag_configure("missed", foreground=RED)
        tree.tag_configure("met_crit", foreground=GREEN, font=("Segoe UI", 9, "bold"))
        tree.tag_configure("missed_crit", foreground="#ffb4b4", background="#5b1f2c",
                           font=("Segoe UI", 9, "bold"))
        return tree

    def build_ui(self):
        root = self.root

        # ---- header ----
        header = tk.Frame(root, bg=BG)
        header.pack(fill="x", padx=20, pady=(10, 4))
        self.label(header, "AUTONOMOUS VEHICLE  |  OPERATING SYSTEMS PROJECT",
                   9, True, BLUE, BG).pack(anchor="w")
        self.label(header, "REAL-TIME TASK SCHEDULING AND DEADLINE MONITORING",
                   20, True, WHITE, BG).pack(anchor="w")
        self.label(header, "Software simulation of CPU scheduling for vehicle tasks  -  "
                   "FCFS vs Preemptive Priority  -  C backend + Python dashboard",
                   9, False, MUTED, BG).pack(anchor="w")

        # ---- status bar ----
        self.status = self.label(root, "Ready", 9, False, GREEN, BG, anchor="w")
        self.status.pack(side="bottom", fill="x", padx=20, pady=(0, 6))

        body = tk.Frame(root, bg=BG)
        body.pack(fill="both", expand=True, padx=14, pady=6)

        # ---- sidebar ----
        sidebar = tk.Frame(body, bg=SIDEBAR, width=180)
        sidebar.pack(side="left", fill="y", padx=(0, 10))
        sidebar.pack_propagate(False)
        self.label(sidebar, "MENU", 9, True, MUTED, SIDEBAR).pack(anchor="w", padx=14, pady=(14, 6))
        self.nav_buttons = {}
        for name in PAGES:
            btn = tk.Button(sidebar, text=name.upper(), anchor="w", relief="flat",
                            bg=SIDEBAR, fg=WHITE, activebackground=PANEL2,
                            activeforeground=WHITE, font=("Segoe UI", 10, "bold"),
                            cursor="hand2", padx=14,
                            command=lambda n=name: self.show_page(n))
            btn.pack(fill="x", ipady=7)
            self.nav_buttons[name] = btn
        self.label(sidebar, "Lower priority number\n= higher priority\n\n"
                   "Software simulation only.\nNo real vehicle is controlled.",
                   8, False, MUTED, SIDEBAR, justify="left").pack(side="bottom", anchor="w",
                                                                   padx=14, pady=14)

        # ---- main area: toolbar + pages ----
        main = tk.Frame(body, bg=BG)
        main.pack(side="left", fill="both", expand=True)

        toolbar = tk.Frame(main, bg=BG)
        toolbar.pack(fill="x", pady=(0, 8))
        self.button(toolbar, "SAMPLE TASKS", self.load_sample, PANEL2, side="left")
        self.button(toolbar, "RUN FCFS", lambda: self.run_backend("FCFS"), "#2563eb", side="left")
        self.button(toolbar, "RUN PRIORITY SCHEDULING", lambda: self.run_backend("PRIORITY"),
                    "#2563eb", side="left")
        self.button(toolbar, "RUN BOTH ALGORITHMS", lambda: self.run_backend("BOTH"),
                    "#16845c", side="left")
        self.button(toolbar, "RESET", self.reset_all, "#7f3545", side="left")

        container = tk.Frame(main, bg=BG)
        container.pack(fill="both", expand=True)
        container.grid_rowconfigure(0, weight=1)
        container.grid_columnconfigure(0, weight=1)
        self.pages = {}
        for name in PAGES:
            frame = tk.Frame(container, bg=BG)
            frame.grid(row=0, column=0, sticky="nsew")
            self.pages[name] = frame

        self.build_dashboard_page(self.pages["Dashboard"])
        self.build_tasks_page(self.pages["Tasks"])
        self.build_timeline_page(self.pages["Timeline"])
        self.build_comparison_page(self.pages["Comparison"])
        self.build_emergency_page(self.pages["Emergency"])
        self.show_page("Dashboard")

    # ---- Dashboard page: cards, alert, verdict, result tables ----
    def build_dashboard_page(self, page):
        cards = tk.Frame(page, bg=BG)
        cards.pack(fill="x")
        self.card_labels = {}
        for title, key, _lower, _is_int in CARD_METRICS:
            card = tk.Frame(cards, bg=PANEL, padx=10, pady=7)
            card.pack(side="left", fill="both", expand=True, padx=3)
            self.label(card, title, 8, True, MUTED).pack(anchor="w")
            row_labels = {}
            for algo, short, color in ALGOS:
                row = tk.Frame(card, bg=PANEL)
                row.pack(fill="x")
                self.label(row, short, 8, False, MUTED).pack(side="left")
                value = self.label(row, "--", 13, True, color)
                value.pack(side="right")
                row_labels[algo] = value
            self.card_labels[key] = row_labels

        self.alert = tk.Label(page, text="Run a scheduling algorithm to monitor deadlines.",
                              bg=PANEL, fg=MUTED, font=("Segoe UI", 10, "bold"),
                              justify="left", anchor="w", padx=12, pady=8)
        self.alert.pack(fill="x", pady=(8, 0))
        self.alert.bind("<Configure>", lambda e: self.alert.config(wraplength=e.width - 24))

        self.verdict = tk.Label(page, text="", bg=BG, fg=BLUE, anchor="w",
                                font=("Segoe UI", 10, "bold"))
        self.verdict.pack(fill="x", pady=(6, 2))
        self.verdict.bind("<Configure>", lambda e: self.verdict.config(wraplength=e.width - 8))

        columns = [("name", "Task", 170), ("arrival", "Arrival", 60), ("burst", "Burst", 55),
                   ("priority", "Prio", 50), ("first", "First Start", 75),
                   ("response", "Response", 70), ("waiting", "Waiting", 65),
                   ("turn", "Turnaround", 80), ("finish", "Completion", 80),
                   ("due", "Deadline At", 80), ("status", "Deadline Status", 110)]
        self.result_trees = {}
        for algo, short, color in ALGOS:
            box = tk.Frame(page, bg=PANEL, padx=8, pady=6)
            box.pack(fill="both", expand=True, pady=3)
            self.label(box, f"{'FCFS (NON-PREEMPTIVE)' if algo == 'FCFS' else 'PREEMPTIVE PRIORITY'}"
                       "   -   star = critical / emergency task", 10, True, color).pack(anchor="w")
            self.result_trees[algo] = self.make_tree(box, columns, 5)

    # ---- Tasks page: input form + task table ----
    def build_tasks_page(self, page):
        left = tk.Frame(page, bg=PANEL, width=280, padx=14, pady=12)
        left.pack(side="left", fill="y", padx=(0, 10))
        left.pack_propagate(False)
        self.label(left, "CUSTOM TASK ENTRY", 12, True).pack(anchor="w", pady=(0, 6))
        self.fields = {}
        for name in ["Task Name", "Arrival", "Burst", "Priority", "Deadline"]:
            hint = {"Priority": "Priority (0-1000, smaller = higher)",
                    "Deadline": "Relative Deadline (from arrival)"}.get(name, name)
            self.label(left, hint, 8, False, MUTED).pack(anchor="w", pady=(4, 1))
            entry = tk.Entry(left, bg=PANEL2, fg=WHITE, insertbackground=WHITE,
                             relief="flat", font=("Segoe UI", 10))
            entry.pack(fill="x", ipady=4)
            self.fields[name] = entry
        self.button(left, "+ ADD TASK", self.add_task, BLUE, "#071521", pady=(10, 3))
        self.button(left, "REMOVE SELECTED TASK", self.remove_task, "#7f3545")
        self.button(left, "CLEAR ALL TASKS", self.clear_tasks, PANEL2)
        self.label(left, "Maximum 20 tasks. Names: letters, digits, _ or - .\n"
                   "Every change re-runs the C scheduler automatically.",
                   8, False, MUTED, justify="left", wraplength=250).pack(anchor="w", pady=(10, 0))

        right = tk.Frame(page, bg=PANEL, padx=12, pady=10)
        right.pack(side="left", fill="both", expand=True)
        self.label(right, "TASK DETAILS (INPUT TO THE C BACKEND)", 12, True).pack(anchor="w", pady=(0, 6))
        self.task_tree = self.make_tree(right, [("name", "Task Name", 200), ("arrival", "Arrival", 80),
                                                ("burst", "Burst", 80), ("priority", "Priority", 80),
                                                ("deadline", "Relative Deadline", 130)], 14)

    # ---- Timeline page ----
    def build_timeline_page(self, page):
        frame = tk.Frame(page, bg=PANEL, padx=8, pady=8)
        frame.pack(fill="both", expand=True)
        self.timeline_page = FigurePage(frame)
        self.timeline_page.widget.pack(fill="both", expand=True)

    # ---- Comparison page ----
    def build_comparison_page(self, page):
        self.compare_verdict = tk.Label(page, text="", bg=PANEL, fg=BLUE, anchor="w",
                                        justify="left", font=("Segoe UI", 11, "bold"),
                                        padx=12, pady=8)
        self.compare_verdict.pack(fill="x", pady=(0, 6))
        self.compare_verdict.bind("<Configure>",
                                  lambda e: self.compare_verdict.config(wraplength=e.width - 24))
        frame = tk.Frame(page, bg=PANEL, padx=8, pady=8)
        frame.pack(fill="both", expand=True)
        self.compare_page = FigurePage(frame)
        self.compare_page.widget.pack(fill="both", expand=True)

    # ---- Emergency page ----
    def build_emergency_page(self, page):
        top = tk.Frame(page, bg=PANEL, padx=12, pady=10)
        top.pack(fill="x")
        self.label(top, "EMERGENCY SCENARIO SIMULATION", 12, True, RED).pack(anchor="w")
        self.label(top, "Adds an Emergency_Braking task to the real backend input and re-runs the "
                   "C scheduler. Priority 0 is the highest possible priority.",
                   8, False, MUTED).pack(anchor="w", pady=(0, 6))
        row = tk.Frame(top, bg=PANEL)
        row.pack(fill="x")
        self.em_fields = {}
        for name, default in [("Arrival time", "7"), ("Burst time", "2"),
                              ("Priority", "0"), ("Relative deadline", "4")]:
            col = tk.Frame(row, bg=PANEL)
            col.pack(side="left", padx=(0, 12))
            self.label(col, name, 8, False, MUTED).pack(anchor="w")
            entry = tk.Entry(col, bg=PANEL2, fg=WHITE, insertbackground=WHITE, relief="flat",
                             width=12, font=("Segoe UI", 10))
            entry.insert(0, default)
            entry.pack(ipady=4)
            self.em_fields[name] = entry
        btns = tk.Frame(row, bg=PANEL)
        btns.pack(side="left", padx=(10, 0))
        self.button(btns, "SIMULATE EMERGENCY", self.simulate_emergency, "#dc2626", side="left")
        self.button(btns, "UNDO EMERGENCY", self.undo_emergency, PANEL2, side="left")

        lower = tk.Frame(page, bg=BG)
        lower.pack(fill="both", expand=True, pady=(6, 0))
        self.em_text = ScrolledText(lower, width=52, bg="#0b1220", fg="#dce8f5", relief="flat",
                                    font=("Consolas", 9), wrap="word")
        self.em_text.pack(side="left", fill="y", padx=(0, 8))
        self.set_emergency_text("Click SIMULATE EMERGENCY to add an emergency task and see how\n"
                                "the preemptive priority scheduler reacts.")
        frame = tk.Frame(lower, bg=PANEL, padx=6, pady=6)
        frame.pack(side="left", fill="both", expand=True)
        self.emergency_fig = FigurePage(frame)
        self.emergency_fig.widget.pack(fill="both", expand=True)

    # ------------------------------------------------------------ navigation
    def show_page(self, name):
        self.current_page = name
        self.pages[name].tkraise()
        for page_name, btn in self.nav_buttons.items():
            btn.config(bg=PANEL2 if page_name == name else SIDEBAR)
        self.root.update_idletasks()
        self.redraw_charts()

    def set_status(self, text, color=GREEN):
        self.status.config(text=text, fg=color)

    # --------------------------------------------------------- task handling
    def refresh_task_table(self):
        tree = self.task_tree
        tree.delete(*tree.get_children())
        for i, (name, arrival, burst, priority, deadline) in enumerate(self.tasks):
            star = STAR if self.task_info.get(name, {}).get("critical") else ""
            tree.insert("", "end", iid=str(i),
                        values=(star + name, arrival, burst, priority, deadline))

    def add_task(self):
        try:
            task = parse_task_fields(*(self.fields[k].get() for k in
                                       ["Task Name", "Arrival", "Burst", "Priority", "Deadline"]))
        except ValueError as exc:
            messagebox.showerror("Invalid Input", str(exc))
            return
        if len(self.tasks) >= MAX_TASKS:
            messagebox.showwarning("Task Limit", "Maximum 20 tasks allowed.")
            return
        if any(t[0] == task[0] for t in self.tasks):
            messagebox.showerror("Duplicate Name", "A task with this name already exists.")
            return
        previous = list(self.tasks)
        self.tasks.append(task)
        if self.rerun_after_change(f"Task '{task[0]}' added"):
            for entry in self.fields.values():
                entry.delete(0, tk.END)
        else:                       # backend rejected it: undo the change
            self.tasks = previous
            self.refresh_task_table()

    def remove_task(self):
        selected = self.task_tree.selection()
        if not selected:
            messagebox.showinfo("Remove Task", "Select a task in the table first.")
            return
        for index in sorted((int(i) for i in selected), reverse=True):
            del self.tasks[index]
        self.rerun_after_change("Selected task(s) removed")

    def clear_tasks(self):
        self.tasks.clear()
        self.emergency_names.clear()
        self.emergency_view = None
        self.rerun_after_change("All tasks cleared")

    def load_sample(self):
        self.tasks = list(SAMPLE_TASKS)
        self.emergency_names.clear()
        self.emergency_view = None
        self.last_mode = "BOTH"
        self.set_emergency_text("Sample tasks loaded. Click SIMULATE EMERGENCY to add an "
                                "emergency task.")
        self.rerun_after_change("Sample tasks loaded")

    def reset_all(self):
        self.tasks = []
        self.results = {}
        self.task_info = {}
        self.emergency_names.clear()
        self.emergency_view = None
        self.last_mode = "BOTH"
        for entry in self.fields.values():
            entry.delete(0, tk.END)
        self.set_emergency_text("Reset complete.")
        self.update_all()
        self.set_status("Reset: all tasks and results cleared. Load sample tasks or add custom tasks.", MUTED)

    def rerun_after_change(self, message):
        """Any change to the task list re-runs the backend so charts stay current."""
        self.emergency_view = None      # before/after chart no longer matches
        if not self.tasks:
            self.results, self.task_info = {}, {}
            self.update_all()
            self.set_status(f"{message}. No tasks left.", MUTED)
            return True
        return self.run_backend(self.last_mode, message)

    # -------------------------------------------------------- backend runs
    def run_backend(self, mode, prefix=None):
        if not self.tasks:
            messagebox.showwarning("No Tasks", "Add custom tasks or load the sample tasks first.")
            return False
        try:
            data, _raw = call_backend(mode, self.tasks)
        except BackendError as exc:
            messagebox.showerror("Backend Error", str(exc))
            self.set_status("Backend rejected the input", RED)
            return False
        self.apply_backend_data(data, mode)
        note = f"{prefix} | " if prefix else ""
        self.set_status(f"{note}C backend ran {mode} | results saved in dashboard_output.txt")
        return True

    def apply_backend_data(self, data, mode):
        self.last_mode = mode
        self.results = {key: data[key] for key, _s, _c in ALGOS if key in data}
        self.task_info = {t["name"]: t for t in data["tasks"]}
        try:
            OUTPUT_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except OSError:
            pass
        self.update_all()

    # ---------------------------------------------------- display updating
    def update_all(self):
        self.refresh_task_table()
        self.update_cards()
        self.update_result_tables()
        self.update_alert()
        self.update_verdict()
        self.redraw_charts()

    def update_cards(self):
        for _title, key, _lower, is_int in CARD_METRICS:
            for algo, _short, _color in ALGOS:
                res = self.results.get(algo)
                widget = self.card_labels[key][algo]
                if not res:
                    widget.config(text="--")
                elif key == "missed":
                    widget.config(text=f"{res['summary']['missed']} / {res['summary']['total']}",
                                  fg=RED if res["summary"]["missed"] else GREEN)
                else:
                    value = res["summary"][key]
                    widget.config(text=f"{value}" if is_int else f"{value:.2f}")

    def update_result_tables(self):
        for algo, _short, _color in ALGOS:
            tree = self.result_trees[algo]
            tree.delete(*tree.get_children())
            res = self.results.get(algo)
            if not res:
                continue
            for t in res["tasks"]:
                crit = t["critical"]
                tag = t["status"].lower() + ("_crit" if crit else "")
                status = "\u2714 MET" if t["status"] == "MET" else "\u2716 MISSED"
                tree.insert("", "end", tags=(tag,), values=(
                    (STAR if crit else "") + t["name"], t["arrival"], t["burst"],
                    t["priority"], t["first_start"], t["response"], t["waiting"],
                    t["turnaround"], t["completion"], t["abs_deadline"], status))

    def update_alert(self):
        if not self.results:
            self.alert.config(text="Run a scheduling algorithm to monitor deadlines.",
                              bg=PANEL, fg=MUTED)
            return
        lines, any_missed, critical_missed = [], False, False
        for algo, short, _color in ALGOS:
            res = self.results.get(algo)
            if not res:
                continue
            late = [t for t in res["tasks"] if t["status"] == "MISSED"]
            if not late:
                lines.append(f"{short}: all {res['summary']['total']} deadlines met.")
                continue
            any_missed = True
            parts = []
            for t in late:
                critical_missed |= t["critical"]
                star = STAR if t["critical"] else ""
                parts.append(f"{star}{t['name']} "
                             f"(finished t={t['completion']}, due t={t['abs_deadline']}, "
                             f"late by {t['completion'] - t['abs_deadline']})")
            lines.append(f"{short}: {len(late)} missed -> " + "; ".join(parts))
        if any_missed:
            head = "\u26A0 WARNING: DEADLINE MISSED"
            if critical_missed:
                head += " - CRITICAL TASK AFFECTED"
            self.alert.config(text=head + "\n" + "\n".join(lines), bg="#5b1f2c", fg="#ffd7d7")
        else:
            self.alert.config(text="\u2714 ALL DEADLINES MET\n" + "\n".join(lines),
                              bg="#124434", fg="#c9f7e3")

    def compare_text(self):
        """Describe which algorithm is better using the backend's numbers."""
        fcfs, prio = self.results.get("FCFS"), self.results.get("PRIORITY")
        if not (fcfs and prio):
            return "Run both algorithms to compare them."
        f, p = fcfs["summary"], prio["summary"]
        for key, label in (("missed", "missed deadlines"),
                           ("avg_waiting", "average waiting time"),
                           ("avg_response", "average response time")):
            if f[key] != p[key]:
                winner = "FCFS" if f[key] < p[key] else "Preemptive Priority"
                text = (f"{winner} performs better for this workload: lower {label} "
                        f"(FCFS {f[key]} vs Priority {p[key]}).")
                if key != "missed":
                    text += f" Missed deadlines are equal ({f['missed']})."
                return text
        return "Both algorithms perform identically for this workload."

    def update_verdict(self):
        text = self.compare_text()
        self.verdict.config(text=text if len(self.results) == 2 else "")
        self.compare_verdict.config(text=text)

    # ------------------------------------------------------------- charts
    def all_names(self):
        names = [t[0] for t in self.tasks]
        for res in (self.emergency_view or ()):       # names used by saved charts
            names += [t["name"] for t in res["tasks"] if t["name"] not in names]
        return names

    def redraw_charts(self):
        self.draw_timeline_page()
        self.draw_comparison_page()
        self.draw_emergency_figure()

    def draw_timeline_page(self):
        page = self.timeline_page
        fig = page.fig
        fig.clear()
        names = self.all_names()
        colors = task_colors(names)
        axes = fig.subplots(2, 1)
        width = page.width_in()
        for ax, (algo, short, _c) in zip(axes, ALGOS):
            res = self.results.get(algo)
            title = res["label"] if res else short
            if res:
                title += (f"   |   completion t={res['summary']['completion_time']}, "
                          f"idle={res['summary']['idle_time']}, "
                          f"preemptions={res['summary']['preemptions']}")
            draw_gantt(ax, res, title, colors, width)
        if names:
            gantt_legend(fig, colors, names)
        page.finish(bottom=0.17 if names else 0)

    def draw_comparison_page(self):
        page = self.compare_page
        fig = page.fig
        fig.clear()
        axes = fig.subplots(2, 3).flatten()
        for ax, (title, key, lower, is_int) in zip(axes, CARD_METRICS):
            style_axes(ax)
            ax.set_title(title.title() + ("\n(lower is better)" if lower else "\n(higher is better)"),
                         color=WHITE, fontsize=9)
            top = 0
            for position, (algo, short, color) in enumerate(ALGOS):
                res = self.results.get(algo)
                if not res:
                    ax.text(position, 0, "n/a", ha="center", va="bottom", color=MUTED, fontsize=8)
                    continue
                value = res["summary"][key]
                top = max(top, value)
                ax.bar(position, value, color=color, width=0.6)
                ax.text(position, value, f"{value}" if is_int else f"{value:.2f}", ha="center",
                        va="bottom", color=WHITE, fontsize=9, fontweight="bold")
            ax.set_xticks([0, 1])
            ax.set_xticklabels([a[1] for a in ALGOS], color=WHITE, fontsize=8)
            ax.set_ylim(0, top * 1.25 if top else 1)
        page.finish()

    def draw_emergency_figure(self):
        page = self.emergency_fig
        fig = page.fig
        fig.clear()
        colors = task_colors(self.all_names())
        axes = fig.subplots(2, 1)
        width = page.width_in()
        before, after = self.emergency_view if self.emergency_view else (None, None)
        draw_gantt(axes[0], before, "BEFORE emergency (Preemptive Priority)", colors, width)
        draw_gantt(axes[1], after, "AFTER emergency (Preemptive Priority)", colors, width)
        if self.emergency_view:
            gantt_legend(fig, colors, self.all_names())
        page.finish(bottom=0.17 if self.emergency_view else 0)

    # ------------------------------------------------------ emergency mode
    def set_emergency_text(self, text):
        self.em_text.config(state="normal")
        self.em_text.delete("1.0", tk.END)
        self.em_text.insert(tk.END, text)
        self.em_text.config(state="disabled")

    def simulate_emergency(self):
        if not self.tasks:
            messagebox.showwarning("No Tasks", "Load the sample tasks or add tasks first.")
            return
        if len(self.tasks) >= MAX_TASKS:
            messagebox.showwarning("Task Limit", "Maximum 20 tasks allowed.")
            return

        # unique name: Emergency_Braking, then Emergency_Braking_2, ...
        name, counter = "Emergency_Braking", 2
        existing = {t[0] for t in self.tasks}
        while name in existing:
            name = f"Emergency_Braking_{counter}"
            counter += 1
        try:
            task = parse_task_fields(name, *(self.em_fields[k].get() for k in
                                             ["Arrival time", "Burst time", "Priority",
                                              "Relative deadline"]))
        except ValueError as exc:
            messagebox.showerror("Invalid Emergency Input", str(exc))
            return

        new_tasks = self.tasks + [task]
        try:
            before, _ = call_backend("PRIORITY", self.tasks)     # baseline (no emergency)
            after, _ = call_backend("BOTH", new_tasks)           # with the emergency task
        except BackendError as exc:
            messagebox.showerror("Backend Error", str(exc))
            return

        self.tasks = new_tasks
        self.emergency_names.append(name)
        self.emergency_view = (before["PRIORITY"], after["PRIORITY"])
        self.apply_backend_data(after, "BOTH")
        self.set_emergency_text(self.explain_emergency(name, task, *self.emergency_view))
        self.set_status(f"Emergency '{name}' added and scheduled by the C backend")

    def undo_emergency(self):
        if not self.emergency_names:
            messagebox.showinfo("Undo Emergency", "No emergency task has been added.")
            return
        gone = set(self.emergency_names)
        self.tasks = [t for t in self.tasks if t[0] not in gone]
        self.emergency_names.clear()
        self.emergency_view = None
        self.set_emergency_text("Emergency task(s) removed. Scheduling re-run without them.")
        self.rerun_after_change("Emergency task removed")

    def explain_emergency(self, name, task, before, after):
        """Turn backend results (before vs after) into a readable explanation."""
        _n, arrival, burst, priority, deadline = task
        lines = [f"EMERGENCY ADDED: {name}",
                 f"arrival t={arrival}, burst={burst}, priority={priority}, "
                 f"relative deadline={deadline} (due t={arrival + deadline})", ""]

        preempts = [s for s in after["timeline"] if s["preempted"] and s["preempted_by"] == name]
        if preempts:
            for seg in preempts:
                lines.append(f"PREEMPTION: at t={seg['end']} {name} took the CPU from "
                             f"{seg['name']} (it had been running since t={seg['start']}) "
                             "because it has higher priority.")
        else:
            lines.append("No running task was preempted: the CPU was idle or finishing a "
                         "task when the emergency task became the best choice.")

        em = next(t for t in after["tasks"] if t["name"] == name)
        lines += ["", f"{name}: response={em['response']}, waiting={em['waiting']}, "
                  f"completion t={em['completion']} -> deadline {em['status']}", ""]

        old = {t["name"]: t for t in before["tasks"]}
        delayed = []
        for t in after["tasks"]:
            if t["name"] == name:
                continue
            o = old[t["name"]]
            if t["completion"] != o["completion"] or t["status"] != o["status"]:
                change = f"{t['name']}: completion t={o['completion']} -> {t['completion']}, " \
                         f"waiting {o['waiting']} -> {t['waiting']}, " \
                         f"deadline {o['status']} -> {t['status']}"
                if o["status"] == "MET" and t["status"] == "MISSED":
                    change += "  <-- NEWLY MISSED"
                delayed.append(change)
        lines.append("EFFECT ON OTHER TASKS:")
        lines += delayed if delayed else ["No other task was delayed."]

        b, a = before["summary"], after["summary"]
        lines += ["", f"Missed deadlines: {b['missed']} -> {a['missed']}",
                  f"Avg waiting time: {b['avg_waiting']:.2f} -> {a['avg_waiting']:.2f}",
                  f"Avg response time: {b['avg_response']:.2f} -> {a['avg_response']:.2f}"]
        return "\n".join(lines)


def main():
    root = tk.Tk()
    Dashboard(root)
    root.mainloop()


if __name__ == "__main__":
    main()
