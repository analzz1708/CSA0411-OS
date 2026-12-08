/*
 * REAL-TIME TASK SCHEDULING AND DEADLINE MONITORING
 * FOR AUTONOMOUS VEHICLE SYSTEMS  -  C scheduling backend
 *
 * This is a SOFTWARE SIMULATION only. It does not control any vehicle.
 *
 * The backend does ALL scheduling work:
 *   - FCFS (non-preemptive)
 *   - Preemptive Priority Scheduling (smaller number = higher priority)
 *   - response / waiting / turnaround / completion times
 *   - deadline MET / MISSED decision, CPU timeline, preemptions
 *
 * Communication with the Python dashboard (stdin -> stdout):
 *
 *   INPUT  (stdin, whitespace separated):
 *       MODE                      FCFS | PRIORITY | BOTH
 *       N                         number of tasks (1..20)
 *       Name Arrival Burst Priority Deadline     (N lines)
 *
 *   OUTPUT (stdout): one JSON document.
 *       {"ok":true, ...results...}          exit code 0
 *       {"ok":false,"error":"message"}      exit code 1
 *
 *   Extra: run with  --sample  to schedule the five built-in sample tasks
 *          (no stdin needed), handy for quick testing in a terminal.
 *
 * Compile (MSYS2 UCRT64):
 *   gcc -Wall -Wextra -O2 -o av_task_scheduler.exe av_task_scheduler.c
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>
#include <errno.h>

#define MAX            20      /* maximum number of tasks               */
#define NAME_LEN       40      /* 39 characters + '\0'                  */
#define MAX_ARRIVAL    1000
#define MAX_BURST      1000
#define MAX_PRIORITY   1000
#define MAX_DEADLINE   100000
/* Worst case finish time = latest arrival + all bursts
 * = 1000 + 20 * 1000 = 21000, so 25000 ticks can never overflow.      */
#define MAX_TIME       25000
#define CRITICAL_PRIORITY 2    /* priority <= 2 is flagged "critical"   */

typedef struct {
    char name[NAME_LEN];
    int arrival;
    int burst;
    int priority;      /* smaller number = higher priority */
    int deadline;      /* RELATIVE deadline (from arrival)  */
    int remaining;
    int first_start;
    int completion;
} Task;

/* Timelines: one entry per CPU tick = index of running task, or -1 = idle.
 * (Declared static inside main() so the big arrays are not on the stack.) */

/* ------------------------------------------------------------------ */
/*  Error handling: always answer with valid JSON                      */
/* ------------------------------------------------------------------ */
static int fail(const char *message) {
    printf("{\"ok\":false,\"error\":\"%s\"}\n", message);
    return 1;
}

/* ------------------------------------------------------------------ */
/*  Scheduling helpers (original logic preserved)                      */
/* ------------------------------------------------------------------ */
static void resetTasks(Task t[], int n) {
    for (int i = 0; i < n; i++) {
        t[i].remaining = t[i].burst;
        t[i].first_start = -1;
        t[i].completion = -1;
    }
}

/* FCFS, non-preemptive. Returns the finish time, or -1 on failure. */
static int fcfs(const Task original[], int n, Task t[], int tl[]) {
    int time = 0;
    int completed = 0;

    memcpy(t, original, (size_t)n * sizeof(Task));
    resetTasks(t, n);

    for (int i = 0; i < MAX_TIME; i++)
        tl[i] = -1;

    while (completed < n && time < MAX_TIME) {
        int selected = -1;

        /* pick the earliest-arrived task that is waiting */
        for (int i = 0; i < n; i++) {
            if (t[i].remaining > 0 && t[i].arrival <= time) {
                if (selected == -1 ||
                    t[i].arrival < t[selected].arrival) {
                    selected = i;
                }
            }
        }

        if (selected == -1) {      /* nothing ready: CPU idles */
            time++;
            continue;
        }

        t[selected].first_start = time;

        /* run to completion (non-preemptive) */
        while (t[selected].remaining > 0 && time < MAX_TIME) {
            tl[time] = selected;
            t[selected].remaining--;
            time++;
        }

        if (t[selected].remaining > 0)
            return -1;

        t[selected].completion = time;
        completed++;
    }

    return (completed == n) ? time : -1;
}

/* Preemptive priority. Returns the finish time, or -1 on failure. */
static int priorityScheduling(const Task original[], int n, Task t[], int tl[]) {
    int time = 0;
    int completed = 0;

    memcpy(t, original, (size_t)n * sizeof(Task));
    resetTasks(t, n);

    for (int i = 0; i < MAX_TIME; i++)
        tl[i] = -1;

    while (completed < n && time < MAX_TIME) {
        int selected = -1;

        /* re-evaluated EVERY tick, so a newly arrived higher-priority
           task immediately preempts the running one */
        for (int i = 0; i < n; i++) {
            if (t[i].remaining > 0 && t[i].arrival <= time) {
                if (selected == -1 ||
                    t[i].priority < t[selected].priority ||
                    (t[i].priority == t[selected].priority &&
                     t[i].arrival < t[selected].arrival)) {
                    selected = i;
                }
            }
        }

        if (selected == -1) {
            time++;
            continue;
        }

        if (t[selected].first_start == -1)
            t[selected].first_start = time;

        tl[time] = selected;
        t[selected].remaining--;
        time++;

        if (t[selected].remaining == 0) {
            t[selected].completion = time;
            completed++;
        }
    }

    return (completed == n) ? time : -1;
}

/* ------------------------------------------------------------------ */
/*  JSON output                                                        */
/* ------------------------------------------------------------------ */
static void printJsonString(const char *s) {
    putchar('"');
    for (; *s; s++) {
        unsigned char c = (unsigned char)*s;
        if (c == '"' || c == '\\') { putchar('\\'); putchar(c); }
        else if (c < 0x20)         { printf("\\u%04x", c); }
        else                       { putchar(c); }
    }
    putchar('"');
}

static int isCritical(const Task *t) {
    return t->priority <= CRITICAL_PRIORITY ||
           strstr(t->name, "Emergency") != NULL ||
           strstr(t->name, "emergency") != NULL;
}

/* Prints  "KEY":{ label, timeline[], tasks[], summary{} }  */
static void printAlgorithm(const char *key, const char *label,
                           Task t[], int n, int tl[], int end) {
    int segments = 0, preemptions = 0, idle = 0;
    int start = 0;

    printf("\"%s\":{\"label\":", key);
    printJsonString(label);

    /* ---- timeline: merge identical consecutive ticks into segments ---- */
    printf(",\"timeline\":[");
    while (start < end) {
        int finish = start + 1;
        while (finish < end && tl[finish] == tl[start])
            finish++;

        int idx = tl[start];
        /* preempted = stopped before finishing, someone else runs next */
        int preempted = (idx >= 0 && t[idx].completion > finish);

        if (segments > 0) putchar(',');
        printf("{\"start\":%d,\"end\":%d,\"task\":%d,\"name\":",
               start, finish, idx);
        printJsonString(idx >= 0 ? t[idx].name : "IDLE");
        printf(",\"preempted\":%s,\"preempted_by\":",
               preempted ? "true" : "false");
        printJsonString(preempted ? t[tl[finish]].name : "");
        putchar('}');

        if (preempted) preemptions++;
        if (idx < 0)   idle += finish - start;
        segments++;
        start = finish;
    }

    /* ---- per-task results ---- */
    double totalResponse = 0, totalWaiting = 0, totalTurnaround = 0;
    int missed = 0;

    printf("],\"tasks\":[");
    for (int i = 0; i < n; i++) {
        int response   = t[i].first_start - t[i].arrival;
        int turnaround = t[i].completion - t[i].arrival;
        int waiting    = turnaround - t[i].burst;
        int absDeadline = t[i].arrival + t[i].deadline;
        int met = (t[i].completion <= absDeadline);

        totalResponse   += response;
        totalWaiting    += waiting;
        totalTurnaround += turnaround;
        if (!met) missed++;

        if (i > 0) putchar(',');
        printf("{\"name\":");
        printJsonString(t[i].name);
        printf(",\"arrival\":%d,\"burst\":%d,\"priority\":%d,"
               "\"deadline\":%d,\"abs_deadline\":%d,"
               "\"first_start\":%d,\"completion\":%d,"
               "\"response\":%d,\"waiting\":%d,\"turnaround\":%d,"
               "\"critical\":%s,\"status\":\"%s\"}",
               t[i].arrival, t[i].burst, t[i].priority,
               t[i].deadline, absDeadline,
               t[i].first_start, t[i].completion,
               response, waiting, turnaround,
               isCritical(&t[i]) ? "true" : "false",
               met ? "MET" : "MISSED");
    }

    /* ---- summary ---- */
    printf("],\"summary\":{\"avg_response\":%.2f,\"avg_waiting\":%.2f,"
           "\"avg_turnaround\":%.2f,\"missed\":%d,\"met\":%d,\"total\":%d,"
           "\"completion_time\":%d,\"idle_time\":%d,"
           "\"segments\":%d,\"preemptions\":%d}}",
           totalResponse / n, totalWaiting / n, totalTurnaround / n,
           missed, n - missed, n, end, idle, segments, preemptions);
}

/* ------------------------------------------------------------------ */
/*  Input parsing + validation                                         */
/* ------------------------------------------------------------------ */
static int parseInt(const char *text, long lo, long hi, int *out) {
    char *endp = NULL;
    errno = 0;
    long v = strtol(text, &endp, 10);
    if (errno != 0 || endp == text || *endp != '\0' || v < lo || v > hi)
        return 0;
    *out = (int)v;
    return 1;
}

static int validName(const char *s) {
    size_t len = strlen(s);
    if (len == 0 || len >= NAME_LEN) return 0;
    for (size_t i = 0; i < len; i++) {
        unsigned char c = (unsigned char)s[i];
        if (!(isalnum(c) || c == '_' || c == '-')) return 0;
    }
    return 1;
}

static void loadSample(Task tasks[]) {
    static const struct { const char *n; int a, b, p, d; } S[5] = {
        {"Entertainment",      0, 5, 5, 20},
        {"Navigation",         1, 4, 4, 20},
        {"Lane_Detection",     2, 3, 3, 12},
        {"Obstacle_Detection", 3, 2, 2,  6},
        {"Emergency_Braking",  4, 1, 1,  3}
    };
    for (int i = 0; i < 5; i++) {
        strcpy(tasks[i].name, S[i].n);
        tasks[i].arrival  = S[i].a;
        tasks[i].burst    = S[i].b;
        tasks[i].priority = S[i].p;
        tasks[i].deadline = S[i].d;
    }
}

int main(int argc, char *argv[]) {
    Task tasks[MAX];
    char mode[32] = "BOTH";
    int n = 0;

    if (argc > 1 && strcmp(argv[1], "--sample") == 0) {
        n = 5;
        loadSample(tasks);
    } else {
        char token[128];

        /* ---- mode ---- */
        if (scanf("%31s", mode) != 1)
            return fail("No input received. Expected: MODE, N, then N task lines.");
        for (char *p = mode; *p; p++) *p = (char)toupper((unsigned char)*p);
        if (strcmp(mode, "FCFS") && strcmp(mode, "PRIORITY") && strcmp(mode, "BOTH"))
            return fail("Invalid mode. Use FCFS, PRIORITY or BOTH.");

        /* ---- number of tasks ---- */
        if (scanf("%127s", token) != 1 || !parseInt(token, 1, 1000000, &n))
            return fail("Invalid number of tasks.");
        if (n > MAX)
            return fail("Too many tasks. Maximum is 20.");

        /* ---- tasks ---- */
        for (int i = 0; i < n; i++) {
            char name[128], a[128], b[128], p[128], d[128];

            if (scanf("%127s %127s %127s %127s %127s", name, a, b, p, d) != 5)
                return fail("Incomplete task data. Each task needs: Name Arrival Burst Priority Deadline.");

            if (!validName(name))
                return fail("Invalid task name. Use 1-39 letters, digits, underscore or hyphen (no spaces).");
            for (int j = 0; j < i; j++)
                if (strcmp(tasks[j].name, name) == 0)
                    return fail("Duplicate task name. Every task name must be unique.");

            strcpy(tasks[i].name, name);
            if (!parseInt(a, 0, MAX_ARRIVAL, &tasks[i].arrival))
                return fail("Invalid arrival time. Must be a whole number from 0 to 1000.");
            if (!parseInt(b, 1, MAX_BURST, &tasks[i].burst))
                return fail("Invalid burst time. Must be a whole number from 1 to 1000.");
            if (!parseInt(p, 0, MAX_PRIORITY, &tasks[i].priority))
                return fail("Invalid priority. Must be a whole number from 0 to 1000.");
            if (!parseInt(d, 1, MAX_DEADLINE, &tasks[i].deadline))
                return fail("Invalid deadline. Must be a whole number from 1 to 100000.");
        }
    }

    int runFcfs = (strcmp(mode, "FCFS") == 0 || strcmp(mode, "BOTH") == 0);
    int runPrio = (strcmp(mode, "PRIORITY") == 0 || strcmp(mode, "BOTH") == 0);

    /* run the algorithms first so any internal failure is reported cleanly */
    Task fcfsTasks[MAX], prioTasks[MAX];
    static int fcfsTimeline[MAX_TIME], prioTimeline[MAX_TIME];
    int fcfsEnd = 0, prioEnd = 0;

    if (runFcfs && (fcfsEnd = fcfs(tasks, n, fcfsTasks, fcfsTimeline)) < 0)
        return fail("FCFS scheduling did not finish within the time limit.");
    if (runPrio && (prioEnd = priorityScheduling(tasks, n, prioTasks, prioTimeline)) < 0)
        return fail("Priority scheduling did not finish within the time limit.");

    /* ---- emit JSON ---- */
    printf("{\"ok\":true,\"mode\":\"%s\",\"task_count\":%d,\"tasks\":[", mode, n);
    for (int i = 0; i < n; i++) {
        if (i > 0) putchar(',');
        printf("{\"name\":");
        printJsonString(tasks[i].name);
        printf(",\"arrival\":%d,\"burst\":%d,\"priority\":%d,"
               "\"deadline\":%d,\"critical\":%s}",
               tasks[i].arrival, tasks[i].burst, tasks[i].priority,
               tasks[i].deadline, isCritical(&tasks[i]) ? "true" : "false");
    }
    putchar(']');

    if (runFcfs) {
        putchar(',');
        printAlgorithm("FCFS", "FCFS (Non-preemptive)",
                       fcfsTasks, n, fcfsTimeline, fcfsEnd);
    }
    if (runPrio) {
        putchar(',');
        printAlgorithm("PRIORITY", "Preemptive Priority",
                       prioTasks, n, prioTimeline, prioEnd);
    }
    printf("}\n");
    return 0;
}
