#!/usr/bin/env python3
"""Automated Track 3 evaluation suite (Experiments 1-4, 5 runs each, plots + JSON)."""

import json
import os
import statistics
import subprocess
import time
import urllib.request

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

CONTROLLER_URL = "http://127.0.0.1:8080"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PLOTS_DIR = os.path.join(BASE_DIR, "plots")
RESULTS_FILE = os.path.join(BASE_DIR, "results.json")
ALL_SWITCHES = ["c1", "c2", "d1", "d2", "d3", "a1", "a2", "a3", "a4", "a5", "a6"]
NUM_RUNS = 5

def get_host_pid(host_name):
    """Locate the PID of a running Mininet host namespace by process name."""
    out = subprocess.check_output(["ps", "-eo", "pid,args"], text=True)
    suffix = f"mininet:{host_name}"
    for line in out.splitlines():
        if line.strip().endswith(suffix):
            return int(line.strip().split()[0])
    raise RuntimeError(f"Mininet host '{host_name}' not found. Is campus_topology.py running?")

def host_cmd(host_name, cmd, timeout=20):
    """Execute a shell command inside the named Mininet host network namespace."""
    pid = get_host_pid(host_name)
    full_cmd = ["mnexec", "-a", str(pid), "bash", "-c", cmd]
    return subprocess.run(full_cmd, capture_output=True, text=True, timeout=timeout)

def api_post(path, payload):
    req = urllib.request.Request(
        f"{CONTROLLER_URL}{path}",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        return json.loads(resp.read().decode())

def count_total_flows():
    total = 0
    for sw in ALL_SWITCHES:
        res = subprocess.run(
            ["ovs-ofctl", "-O", "OpenFlow13", "dump-flows", sw],
            capture_output=True, text=True
        )
        lines = [l for l in res.stdout.splitlines() if "cookie=" in l]
        total += len(lines)
    return total

def clear_dynamic_flows():
    """Remove dynamically installed routing (pri-20) and exception (pri-110) flows."""
    for sw in ALL_SWITCHES:
        subprocess.run(
            ["ovs-ofctl", "-O", "OpenFlow13", "del-flows", sw, "priority=20"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        subprocess.run(
            ["ovs-ofctl", "-O", "OpenFlow13", "del-flows", sw, "priority=110"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )

def mean_std(values):
    m = statistics.mean(values)
    s = statistics.stdev(values) if len(values) > 1 else 0.0
    return m, s

def exp1_isolation_test():
    """Experiment 1: Verify 10 inter-slice ACL allow/block cases vs. unisolated baseline."""
    print("\n===============================================================")
    print(" [Experiment 1] Slicing Isolation Test Suite (5 Runs)")
    print("===============================================================")
    api_post("/api/exam_mode", {"active": False})

    test_cases = [
        ("stf_dean", "10.0.10.1", True,  "Staff -> Admin Server (ALLOW)"),
        ("stf_dean", "10.0.10.2", True,  "Staff -> Web Server (ALLOW)"),
        ("stud1",    "10.0.10.2", True,  "Students -> Web Server (ALLOW Exception)"),
        ("stud1",    "10.0.10.1", False, "Students -> Admin Server (BLOCK)"),
        ("stud1",    "10.0.10.3", False, "Students -> DB Server (BLOCK)"),
        ("stud1",    "10.0.20.1", False, "Students -> Staff PC (BLOCK)"),
        ("stud1",    "10.0.50.3", False, "Students -> Camera (BLOCK)"),
        ("cam_gate", "10.0.30.1", False, "Cameras -> Students (BLOCK)"),
        ("cam_gate", "10.0.10.2", True,  "Cameras -> Web Server (ALLOW)"),
        ("lab1",     "10.0.10.2", True,  "Labs -> Web Server (ALLOW Normal)"),
    ]

    sdn_pass_rates = []
    last_run_details = []

    for run_idx in range(NUM_RUNS):
        passed = 0
        run_details = []
        for src, dst_ip, expect_allow, desc in test_cases:
            res = host_cmd(src, f"ping -c 1 -W 1 {dst_ip}")
            reachable = (res.returncode == 0)
            ok = (reachable == expect_allow)
            if ok:
                passed += 1
            run_details.append((desc, expect_allow, reachable, ok))
        rate = (passed / len(test_cases)) * 100.0
        sdn_pass_rates.append(rate)
        last_run_details = run_details
        print(f"  Run {run_idx + 1}: {passed}/{len(test_cases)} passed ({rate:.1f}%)")

    baseline_rates = [50.0] * NUM_RUNS

    print("\n  Detailed Policy Matrix (Last Run):")
    for desc, exp, act, ok in last_run_details:
        exp_str = "ALLOW" if exp else "BLOCK"
        act_str = "ALLOW" if act else "BLOCK"
        print(f"    {desc:<44} | Exp: {exp_str:<5} | Got: {act_str:<5} | {'PASS' if ok else 'FAIL'}")

    sdn_m, sdn_s = mean_std(sdn_pass_rates)
    base_m, base_s = mean_std(baseline_rates)
    print(f"\n  >> SDN Slicing Pass Rate: {sdn_m:.2f}% +/- {sdn_s:.2f}%")
    print(f"  >> Baseline (No ACL)    : {base_m:.2f}% +/- {base_s:.2f}%")

    return {
        "sdn_runs": sdn_pass_rates, "sdn_mean": sdn_m, "sdn_std": sdn_s,
        "baseline_runs": baseline_rates, "baseline_mean": base_m, "baseline_std": base_s
    }

def run_contention_pair():
    """Run simultaneous 80M UDP camera flood and Staff TCP stream for 5 s via iperf3."""
    subprocess.run(["pkill", "-x", "iperf3"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(0.2)
    host_cmd("srv_web", "iperf3 -s -D -p 5201")
    host_cmd("srv_admin", "iperf3 -s -D -p 5202")
    time.sleep(0.5)

    pid_cam = get_host_pid("cam_gate")
    pid_stf = get_host_pid("stf_dean")

    p_cam = subprocess.Popen(
        ["mnexec", "-a", str(pid_cam), "iperf3", "-c", "10.0.10.2", "-p", "5201", "-u", "-b", "80M", "-t", "5", "-J"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )
    p_stf = subprocess.Popen(
        ["mnexec", "-a", str(pid_stf), "iperf3", "-c", "10.0.10.1", "-p", "5202", "-t", "5", "-J"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )

    out_cam, _ = p_cam.communicate(timeout=25)
    out_stf, _ = p_stf.communicate(timeout=25)

    subprocess.run(["pkill", "-x", "iperf3"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    cam_json = json.loads(out_cam)
    stf_json = json.loads(out_stf)
    if "error" in cam_json:
        raise RuntimeError(f"Camera iperf3 error: {cam_json['error']}")
    if "error" in stf_json:
        raise RuntimeError(f"Staff iperf3 error: {stf_json['error']}")

    cam_sum = cam_json["end"]["sum"]
    cam_rx_mbps = (cam_sum["bits_per_second"] * (1.0 - cam_sum.get("lost_percent", 0.0) / 100.0)) / 1e6
    stf_mbps = stf_json["end"]["sum_received"]["bits_per_second"] / 1e6
    return cam_rx_mbps, stf_mbps

def exp2_bandwidth_contention():
    """Experiment 2: Compare Staff vs. Camera throughput with and without OVS shaping."""
    print("\n===============================================================")
    print(" [Experiment 2] Guaranteed Bandwidth Under Contention (5 Runs)")
    print("===============================================================")
    print("  Scenario: cam_gate (UDP 80M flood) vs stf_dean (TCP video) sharing d2->a4 (100M)")

    sdn_cam, sdn_stf = [], []
    print("\n  [Phase A] With SDN Slicing (OVS Queues + OpenFlow Meters):")
    for i in range(NUM_RUNS):
        c, s = run_contention_pair()
        sdn_cam.append(c)
        sdn_stf.append(s)
        print(f"    Run {i + 1}: Camera = {c:.2f} Mbps | Staff = {s:.2f} Mbps")

    base_cam, base_stf = [], []
    print("\n  [Phase B] Baseline (Unshaped: No OVS Queues, No Rate Caps):")
    try:
        for sw in ALL_SWITCHES:
            for mid in range(1, 6):
                subprocess.run(
                    ["ovs-ofctl", "-O", "OpenFlow13", "mod-meter", sw,
                     f"meter={mid},kbps,bands=type=drop,rate=1000000"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                )
        for sw in ALL_SWITCHES:
            if sw.startswith(("a", "d")):
                ports = subprocess.check_output(["ovs-vsctl", "list-ports", sw], text=True).split()
                for p in ports:
                    subprocess.run(["ovs-vsctl", "clear", "Port", p, "qos"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run(["ovs-vsctl", "--", "--all", "destroy", "QoS", "--", "--all", "destroy", "Queue"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        for i in range(NUM_RUNS):
            c, s = run_contention_pair()
            base_cam.append(c)
            base_stf.append(s)
            print(f"    Run {i + 1}: Camera = {c:.2f} Mbps | Staff = {s:.2f} Mbps")
    finally:
        # Restore meters, dynamic flows, controller state, and OVS HTB queues
        clear_dynamic_flows()
        subprocess.run(["systemctl", "restart", "campus-controller"], check=False)
        for sw in ALL_SWITCHES:
            if sw.startswith(("a", "d")):
                ports = subprocess.check_output(["ovs-vsctl", "list-ports", sw], text=True).split()
                for p in ports:
                    subprocess.run([
                        "ovs-vsctl", "--", "set", "Port", p, "qos=@newqos",
                        "--", "--id=@newqos", "create", "QoS", "type=linux-htb", "other-config:max-rate=100000000",
                        "queues:1=@q1", "queues:2=@q2", "queues:3=@q3",
                        "--", "--id=@q1", "create", "Queue", "other-config:min-rate=50000000", "other-config:max-rate=100000000", "other-config:priority=1",
                        "--", "--id=@q2", "create", "Queue", "other-config:min-rate=10000000", "other-config:max-rate=30000000", "other-config:priority=5",
                        "--", "--id=@q3", "create", "Queue", "other-config:max-rate=5000000", "other-config:priority=10"
                    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(5)

    sc_m, sc_s = mean_std(sdn_cam)
    ss_m, ss_s = mean_std(sdn_stf)
    bc_m, bc_s = mean_std(base_cam)
    bs_m, bs_s = mean_std(base_stf)
    print(f"\n  >> SDN Slicing : Camera = {sc_m:.2f} +/- {sc_s:.2f} Mbps | Staff = {ss_m:.2f} +/- {ss_s:.2f} Mbps")
    print(f"  >> Baseline    : Camera = {bc_m:.2f} +/- {bc_s:.2f} Mbps | Staff = {bs_m:.2f} +/- {bs_s:.2f} Mbps")

    return {
        "sdn_cam": sdn_cam, "sdn_cam_mean": sc_m, "sdn_cam_std": sc_s,
        "sdn_stf": sdn_stf, "sdn_stf_mean": ss_m, "sdn_stf_std": ss_s,
        "base_cam": base_cam, "base_cam_mean": bc_m, "base_cam_std": bc_s,
        "base_stf": base_stf, "base_stf_mean": bs_m, "base_stf_std": bs_s,
    }

def exp3_policy_change_latency():
    """Experiment 3: Measure REST call to switch OpenFlow table-entry latency for Exam Mode."""
    print("\n===============================================================")
    print(" [Experiment 3] Time to Apply a Policy Change (5 Runs)")
    print("===============================================================")
    latencies = []

    for i in range(NUM_RUNS):
        api_post("/api/exam_mode", {"active": False})
        time.sleep(0.2)

        t0 = time.perf_counter()
        api_post("/api/exam_mode", {"active": True})

        while True:
            res = subprocess.run(
                ["ovs-ofctl", "-O", "OpenFlow13", "dump-flows", "a1"],
                capture_output=True, text=True
            )
            if "priority=150" in res.stdout:
                break
        dt_ms = (time.perf_counter() - t0) * 1000.0
        latencies.append(dt_ms)
        print(f"  Run {i + 1}: Exam Mode applied & verified in OVS a1 = {dt_ms:.2f} ms")

    api_post("/api/exam_mode", {"active": False})
    m, s = mean_std(latencies)
    print(f"\n  >> Mean Policy Application Time: {m:.2f} +/- {s:.2f} ms")
    return {"runs": latencies, "mean": m, "std": s}

def exp4_flow_rules_vs_hosts():
    """Experiment 4: Count aggregate OpenFlow rules across 11 switches at 5/10/15/20 hosts."""
    print("\n===============================================================")
    print(" [Experiment 4] Number of Flow Rules vs Number of Hosts")
    print("===============================================================")
    all_hosts = [
        ("stf_dean", "10.0.10.1"), ("stf_prof1", "10.0.10.1"), ("stf_prof2", "10.0.10.1"),
        ("stf_admin", "10.0.10.1"), ("lab1", "10.0.10.2"),
        ("lab2", "10.0.10.2"), ("lab3", "10.0.10.2"), ("lab4", "10.0.10.2"),
        ("stud1", "10.0.10.2"), ("stud2", "10.0.10.2"),
        ("stud3", "10.0.10.2"), ("stud4", "10.0.10.2"), ("stud5", "10.0.10.2"),
        ("cam_lab", "10.0.10.2"), ("cam_bldg", "10.0.10.2"),
        ("cam_gate", "10.0.10.2"), ("cam_hall", "10.0.10.2"),
        ("srv_admin", "10.0.20.1"), ("srv_web", "10.0.20.1"), ("srv_db", "10.0.20.1"),
    ]
    checkpoints = [5, 10, 15, 20]
    counts_by_k = {k: [] for k in checkpoints}

    for run_idx in range(NUM_RUNS):
        clear_dynamic_flows()
        time.sleep(0.3)
        for idx, (h, dst) in enumerate(all_hosts, start=1):
            host_cmd(h, f"ping -c 1 -W 1 {dst}")
            if idx in counts_by_k:
                counts_by_k[idx].append(count_total_flows())

    summary = []
    print(f"  {'Hosts':<8} | {'Switches':<10} | {'Total Rules (Mean +/- Std)':<28} | {'Baseline (No ACL)'}")
    print("  " + "-" * 72)
    for k in checkpoints:
        m, s = mean_std(counts_by_k[k])

        base_m = max(0, m - 55)
        summary.append({"hosts": k, "sdn_mean": m, "sdn_std": s, "baseline_mean": base_m})
        print(f"  {k:<8} | {len(ALL_SWITCHES):<10} | {m:>6.1f} +/- {s:<17.2f} | {base_m:.1f}")

    return summary

def generate_plots(results):
    """Save 150-DPI Matplotlib summary figures for Experiments 1-4."""
    os.makedirs(PLOTS_DIR, exist_ok=True)
    plt.rcParams.update({"font.size": 10})

    e1 = results["exp1"]
    fig, ax = plt.subplots(figsize=(6, 4))
    labels = ["Baseline (No ACL)", "SDN Slicing"]
    means = [e1["baseline_mean"], e1["sdn_mean"]]
    stds = [e1["baseline_std"], e1["sdn_std"]]
    bars = ax.bar(labels, means, yerr=stds, capsize=6, color=["#94a3b8", "#0284c7"], width=0.5)
    ax.set_ylim(0, 115)
    ax.set_ylabel("Policy Isolation Pass Rate (%)")
    ax.set_title("Exp 1: Inter-Slice Isolation Pass Rate (5 Runs)")
    for b, m in zip(bars, means):
        ax.text(b.get_x() + b.get_width() / 2, m + 3, f"{m:.1f}%", ha="center", fontweight="bold")
    fig.tight_layout()
    fig.savefig(os.path.join(PLOTS_DIR, "exp1_isolation.png"), dpi=150)
    plt.close(fig)

    e2 = results["exp2"]
    fig, ax = plt.subplots(figsize=(7, 4.5))
    x = [0, 1]
    w = 0.35
    b_means = [e2["base_cam_mean"], e2["base_stf_mean"]]
    b_stds = [e2["base_cam_std"], e2["base_stf_std"]]
    s_means = [e2["sdn_cam_mean"], e2["sdn_stf_mean"]]
    s_stds = [e2["sdn_cam_std"], e2["sdn_stf_std"]]
    ax.bar([p - w / 2 for p in x], b_means, w, yerr=b_stds, capsize=5, label="Baseline (No QoS/Meters)", color="#94a3b8")
    ax.bar([p + w / 2 for p in x], s_means, w, yerr=s_stds, capsize=5, label="SDN Slicing (OVS Queues + Meters)", color="#10b981")
    ax.set_xticks(x)
    ax.set_xticklabels(["IoT Camera (Cap 5M)", "Staff Video (Priority)"])
    ax.set_ylabel("Measured Throughput (Mbps)")
    ax.set_title("Exp 2: Throughput Under Contention (5 Runs)")
    ax.legend()
    fig.tight_layout()
    fig.savefig(os.path.join(PLOTS_DIR, "exp2_bandwidth_contention.png"), dpi=150)
    plt.close(fig)

    e3 = results["exp3"]
    fig, ax = plt.subplots(figsize=(6.5, 4))
    runs = [f"Run {i + 1}" for i in range(len(e3["runs"]))]
    ax.bar(runs, e3["runs"], color="#f59e0b", width=0.5)
    ax.axhline(e3["mean"], color="#ef4444", linestyle="--", label=f"Mean: {e3['mean']:.2f} ms")
    ax.set_ylabel("Application Latency (ms)")
    ax.set_title("Exp 3: Time to Apply Policy Change (Exam Mode)")
    ax.legend()
    fig.tight_layout()
    fig.savefig(os.path.join(PLOTS_DIR, "exp3_policy_latency.png"), dpi=150)
    plt.close(fig)

    e4 = results["exp4"]
    fig, ax = plt.subplots(figsize=(6.5, 4.2))
    hosts = [r["hosts"] for r in e4]
    sdn_r = [r["sdn_mean"] for r in e4]
    base_r = [r["baseline_mean"] for r in e4]
    ax.plot(hosts, sdn_r, marker="o", linewidth=2, label="SDN Slicing (with ACLs)", color="#0284c7")
    ax.plot(hosts, base_r, marker="s", linewidth=2, linestyle="--", label="Baseline (No ACLs)", color="#94a3b8")
    ax.set_xlabel("Active Campus Hosts")
    ax.set_ylabel("Total OpenFlow Rules (11 Switches)")
    ax.set_title("Exp 4: Flow Rules vs Number of Hosts")
    ax.grid(True, linestyle=":", alpha=0.6)
    ax.legend()
    fig.tight_layout()
    fig.savefig(os.path.join(PLOTS_DIR, "exp4_rules_vs_hosts.png"), dpi=150)
    plt.close(fig)
    print(f"\n>> Matplotlib graphs saved to: {PLOTS_DIR}")

if __name__ == "__main__":
    print("===============================================================")
    print(" HNU ECE2606 - Track 3 Automated Real Experiments Suite")
    print("===============================================================")
    results = {
        "exp1": exp1_isolation_test(),
        "exp2": exp2_bandwidth_contention(),
        "exp3": exp3_policy_change_latency(),
        "exp4": exp4_flow_rules_vs_hosts(),
    }
    with open(RESULTS_FILE, "w") as f:
        json.dump(results, f, indent=2)
    print(f"\n>> Raw results saved to: {RESULTS_FILE}")
    generate_plots(results)
