# Software-Defined Networking (SDN) Course Project
**Helwan National University – Faculty of Engineering (ISE)**  
**Course:** Computer Networks (ECE2606)  
**Coordinator:** Prof. Ahmed M. Abdelhaleem  
**Selected Track:** Track 3 – Smart Campus Network Slicing  

---

## Project Structure

```text
sdn-project/
├── controller/
│   └── common_core.py               # Common Core (C1-C5): LLDP, Dijkstra, Stats, REST API
├── topology/
│   └── lab_topology.py              # Common Core 2x3 Grid (S1-S6, H1-H6, 100 Mbps, 2 ms)
├── track3/
│   ├── campus_topology.py           # HNU Campus Topology (2 Core, 3 Dist, 6 Access, 20 Hosts) + OVS Queues
│   ├── campus_policy.yaml           # Unified YAML Slicing, Bandwidth, ACL, and Exam Mode Policy
│   ├── campus_controller.py         # Track 3 OpenFlow 1.3 Slicing Controller & Flask Dashboard
│   └── experiments/
│       ├── run_experiments.py       # 5-Run Automated Experiments vs Baseline + Matplotlib Plots
│       ├── results.json             # Raw Experimental Measurements (Mean +/- Std)
│       └── plots/                   # Generated Graphs (exp1..exp4.png)
├── scripts/
│   └── setup_sdn_env.sh             # Ubuntu Environment Setup Script
├── tests/
│   └── test_rest_api.py             # REST API Verification Script for Common Core
├── openflow_c1.pcap                 # C1 OpenFlow 1.3 Handshake Capture (Wireshark / tshark)
└── README.md                        # Setup and Execution Instructions
```

---

## Environment Setup (Ubuntu 20.04 / Mininet 2.3.0 VM)

Mininet and Open vSwitch require Linux kernel network namespaces (`ip netns`) and therefore run inside an Ubuntu Linux VM (VirtualBox).

1. **Recommended VM:** Official Mininet 2.3.0 VM (Ubuntu 20.04 LTS, native Python 3.8).
2. **Install Python dependencies inside the VM:**
   ```bash
   sudo apt-get update
   sudo apt-get install -y python3-pip python3-dev iperf3 python3-matplotlib curl
   pip3 install ryu eventlet==0.30.2 networkx matplotlib flask requests pyyaml
   ```
   *(Note: Pinning `eventlet==0.30.2` prevents the `ALREADY_HANDLED` ImportError in Ryu 4.34).*

---

## Part 1: Running the Common Core (Checkpoint CP2)

1. **Start the Common Core Ryu controller (Terminal 1):**
   ```bash
   ryu-manager --observe-links controller/common_core.py ryu.topology.switches
   ```
2. **Start the 2x3 Lab Grid Topology (Terminal 2):**
   ```bash
   sudo python3 topology/lab_topology.py
   ```
3. **Verify in Mininet CLI:**
   ```mininet
   mininet> pingall
   mininet> iperf h1 h6
   ```
   Check REST endpoints (`/topology`, `/links`, `/flows`) via `python3 tests/test_rest_api.py`.

---

## Part 2: Running Track 3 – Smart Campus Network Slicing

### 1. Start the Track 3 Controller
Run directly (moving Ryu's built-in WSAPI away from port 8080 so Flask serves the dashboard on 8080):
```bash
ryu-manager --observe-links --wsapi-port 8089 track3/campus_controller.py ryu.topology.switches
```
*(Or if installed as a systemd service: `sudo systemctl start campus-controller`).*

### 2. Start the HNU Campus Topology
```bash
sudo python3 track3/campus_topology.py
```
This builds **11 OpenFlow 1.3 switches** (`c1, c2`, `d1..d3`, `a1..a6`), **20 hosts** across 5 slices (`servers`, `staff`, `students`, `labs`, `cameras`), configures host default routes, and attaches OVS `linux-htb` priority queues (`Q1`: Staff priority, `Q2`: Labs/Students, `Q3`: Cameras capped at 5 Mbps).

### 3. Open the Web Dashboard
Open in your browser: `http://127.0.0.1:8080/` (or `http://localhost:8085/` via VirtualBox port forwarding).
* View all 5 slices, subnets, bandwidth limits, and OVS queues.
* Modify inter-slice `ALLOW`/`BLOCK` policies live from the **Live Policy Control** panel.
* Toggle the time-based **Exam Mode** rule dynamically.

### 4. Quick Verification in Mininet CLI
```mininet
mininet> stf_dean ping -c 2 srv_admin    # ALLOW (0% loss)
mininet> stud1 ping -c 2 srv_admin       # BLOCK (100% loss)
mininet> stud1 ping -c 2 srv_web         # ALLOW Exception (0% loss)
mininet> stud1 ping -c 2 cam_gate        # BLOCK (100% loss)
```

---

## Part 3: Running the 4 Required Experiments & Generating Plots

While `campus_topology.py` and `campus_controller.py` are running:
```bash
sudo python3 track3/experiments/run_experiments.py
```
This runs all 4 experiments **5 times each** against a Baseline (unshaped / no ACL), computes `mean ± std`, writes `track3/experiments/results.json`, and saves the 4 Matplotlib plots in `track3/experiments/plots/`.

### Summary of Measured Results
| Experiment | SDN Slicing (Mean +/- Std) | Baseline |
|---|---|---|
| **1. Isolation Pass Rate** | `100.00% ± 0.00%` | `50.00% ± 0.00%` |
| **2. Bandwidth Under Contention** *(Camera 80M UDP vs Staff TCP)* | Camera: `6.99 ± 0.40 Mbps` \| Staff: `56.84 ± 0.39 Mbps` | Camera: `57.98 ± 3.62 Mbps` \| Staff: `6.51 ± 0.57 Mbps` |
| **3. Policy Change Latency** *(Exam Mode -> OVS a1)* | `29.13 ± 1.52 ms` | — |
| **4. Flow Rules vs Hosts** *(5 / 10 / 15 / 20 hosts)* | `230.8` → `240.8` → `250.8` → `256.0` rules | `175.8` → `185.8` → `195.8` → `201.0` rules |
