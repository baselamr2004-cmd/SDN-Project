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
│   └── common_core.py               # Common Core (C1–C5): LLDP, Dijkstra, Stats, REST API
├── topology/
│   └── lab_topology.py              # Common Core 2×3 Grid (s1–s6, h1–h6, 100 Mbps, 2 ms)
├── track3/
│   ├── campus_topology.py           # HNU Campus Topology (11 switches, 21 hosts) + OVS linux-htb queues
│   ├── campus_policy.yaml           # Declarative YAML policy: 6 slices (incl. Guest), ACLs, Exam Mode
│   ├── policy_validator.py          # Bonus static validator & conflict detector for YAML policies
│   ├── campus_controller.py         # Track 3 OpenFlow 1.3 controller, 11 REST endpoints & Flask Demo Lab
│   └── experiments/
│       ├── run_experiments.py       # 5-Run Automated Experiments vs Baseline + Matplotlib Plots
│       ├── results.json             # Raw Experimental Measurements (Mean ± Std, core 20-host fabric)
│       └── plots/                   # Generated Graphs (exp1..exp4.png)
├── scripts/
│   └── setup_sdn_env.sh             # Ubuntu Environment Setup Script
├── tests/
│   ├── test_policy_validator.py     # Unit tests for Track 3 YAML policy validator
│   └── test_rest_api.py             # Smoke-test client for Common Core REST API
├── openflow_c1.pcap                 # C1 OpenFlow 1.3 Handshake Capture (Wireshark / tshark)
└── README.md                        # Setup, Live Demo, and Execution Instructions
```

---

## Environment Setup (Ubuntu 20.04 / Mininet 2.3.0 VM)

Mininet and Open vSwitch require Linux kernel network namespaces (`ip netns`) and therefore run inside an Ubuntu Linux VM (VirtualBox).

1. **Recommended VM:** Official Mininet 2.3.0 VM (Ubuntu 20.04 LTS, native Python 3.8).
2. **Install dependencies inside the VM:**
   ```bash
   sudo apt-get update
   sudo apt-get install -y python3-pip python3-dev iperf3 python3-matplotlib curl
   pip3 install ryu eventlet==0.30.2 networkx matplotlib flask requests pyyaml
   ```
   *(Pinning `eventlet==0.30.2` avoids the `ALREADY_HANDLED` ImportError in Ryu 4.34.)*

---

## Part 1: Running the Common Core (Checkpoint CP2)

1. **Start the Common Core Ryu controller (Terminal 1):**
   ```bash
   ryu-manager --observe-links controller/common_core.py ryu.topology.switches
   ```
2. **Start the 2×3 Lab Grid Topology (Terminal 2):**
   ```bash
   sudo python3 topology/lab_topology.py
   ```
3. **Verify in Mininet CLI & REST API:**
   ```mininet
   mininet> pingall
   mininet> iperf h1 h6
   ```
   Query `/topology`, `/links`, and `/flows` using `python3 tests/test_rest_api.py`.

---

## Part 2: Running Track 3 – Smart Campus Network Slicing

### 1. Start the Track 3 Controller
Move Ryu's built-in WSAPI away from port `8080` so Flask serves the dashboard and REST API on `8080`:
```bash
ryu-manager --observe-links --wsapi-port 8089 track3/campus_controller.py ryu.topology.switches
```
*(Or as a systemd service: `sudo systemctl restart campus-controller`.)*

On policy load (`campus_policy.yaml`), `track3/policy_validator.py` automatically checks for duplicate slice IDs, overlapping CIDR subnets, invalid bandwidth/queue values, undefined slices, duplicate or contradictory ACL pairs, redundant/out-of-subnet exceptions, and invalid `exam_mode.target_slice`. You can also run it standalone:
```bash
python3 track3/policy_validator.py
```

### 2. Start the HNU Campus Topology
```bash
sudo python3 track3/campus_topology.py
```
This builds **11 OpenFlow 1.3 switches** (`c1, c2`, `d1..d3`, `a1..a6`), **21 hosts** across **6 slices** (`servers`, `staff`, `students`, `labs`, `cameras`, and bonus `guest` at `10.0.60.0/24` capped at 2 Mbps), configures host default routes, and activates real **OVS `linux-htb` priority queues** (`Q1`: min 50M / max 100M, pri 1; `Q2`: 10–30M, pri 5; `Q3`: max 5M, pri 10).

> **Note on OVS `linux-htb` activation:** Mininet's `TCLink` installs a root `tc` qdisc (`htb 5:` + `netem`) on switch ports that otherwise masks OVSDB queues. `configure_ovs_queues()` clears the stale root qdisc on `a*`/`d*` switch ports prior to applying OVS `linux-htb` QoS, so `sudo ovs-ofctl -O OpenFlow13 queue-stats d2 4` reports all 4 active kernel queues with live packet/byte counters.

### 3. Open the Web Dashboard & Live Demo Lab
Open `http://127.0.0.1:8080/` (or `http://localhost:8085/` via VirtualBox port forwarding):
- **6 Slice Cards:** live view of subnets, meter caps, priorities, and OVS queues (including bonus `guest` slice).
- **Policy Validator Badge:** live status from `GET /api/policy_conflicts` (0 errors, 0 warnings on the default policy).
- **Live Policy Control & ACL Matrix:** modify inter-slice `ALLOW`/`BLOCK` rules atomically across all switches.
- **Exam Mode Toggle:** instant `priority=150` lock/unlock for the `labs` slice.
- **Live Demo & Verification Lab (Zero-CMD Testing):**
  - Start/Stop Mininet safely via `_cleanup_mininet_keep_controller()` (never kills `ryu-manager`).
  - Run **11 automated isolation checks** (including `guest1 -> srv_web ALLOW` and `guest1 -> srv_admin BLOCK`).
  - Run the **5 s QoS contention test** (80M UDP Camera flood vs. Staff TCP over `d2->a4`).
  - Execute custom host-to-host pings and inspect live OpenFlow 1.3 flow tables.

### 4. REST API Endpoints (14 Total)
| App | Method & Endpoint | Description |
|---|---|---|
| Common Core | `GET /topology` | Discovered switches, links, and learned hosts |
| Common Core | `GET /links` | Per-link TX throughput and utilization % |
| Common Core | `GET /flows` | Flow statistics across all switches |
| Track 3 | `GET /` | Flask web dashboard & Live Demo Lab UI |
| Track 3 | `GET /api/slices` | Slice configs, rates, queues, Exam Mode state |
| Track 3 | `GET /api/policies` | Active inter-slice ACL matrix & exceptions |
| Track 3 | `POST /api/policies` | Update an ACL rule live and recompile flows |
| Track 3 | `POST /api/exam_mode` | Enable/disable `priority=150` Exam Mode |
| Track 3 | `GET /api/policy_conflicts` | Run `policy_validator.py` on active YAML policy |
| Track 3 | `GET /api/demo/status` | Topology status, switches, 21 hosts, Exam Mode |
| Track 3 | `POST /api/demo/topology` | Start/stop `campus_topology.py` without killing Ryu |
| Track 3 | `POST /api/demo/isolation` | Run 11-case inter-slice isolation test suite |
| Track 3 | `POST /api/demo/qos` | Run 5 s Camera UDP vs. Staff TCP contention test |
| Track 3 | `POST /api/demo/ping` | Custom ping between any two campus hosts |
| Track 3 | `GET /api/demo/flows` | Live `ovs-ofctl dump-flows` snapshot per switch |

### 5. Quick CLI Verification
```bash
# Isolation checks inside Mininet CLI
mininet> stf_dean ping -c 2 srv_admin    # ALLOW (0% loss)
mininet> stud1 ping -c 2 srv_admin       # BLOCK (100% loss)
mininet> stud1 ping -c 2 srv_web         # ALLOW Exception (0% loss)
mininet> guest1 ping -c 2 srv_web        # ALLOW Exception (0% loss, 2 Mbps cap)
mininet> guest1 ping -c 2 srv_admin      # BLOCK (100% loss)

# Verify active OVS linux-htb queues and packet counters
sudo ovs-appctl qos/show d2-eth4
sudo ovs-ofctl -O OpenFlow13 queue-stats d2 4
```
*(If using the helper CLI installed on the VM, `demo` provides menu shortcuts for the same checks.)*

---

## Part 3: Automated Experiments & Plots (`results.json`)

```bash
sudo python3 track3/experiments/run_experiments.py
```
Runs all 4 required experiments **5 times each** against an unshaped / no-ACL baseline, writes `track3/experiments/results.json`, and regenerates `track3/experiments/plots/exp1..exp4.png`.

### Formal 5-Run Benchmark Summary *(core 20-host fabric, `results.json`)*
| Experiment | SDN Slicing (Mean ± Std) | Baseline |
|---|---|---|
| **1. Isolation Pass Rate** | `100.00% ± 0.00%` | `50.00% ± 0.00%` |
| **2. Bandwidth Under Contention** *(Camera 80M UDP vs. Staff TCP)* | Camera: `6.99 ± 0.40 Mbps` \| Staff: `56.84 ± 0.39 Mbps` | Camera: `57.98 ± 3.62 Mbps` \| Staff: `6.51 ± 0.57 Mbps` |
| **3. Policy Change Latency** *(Exam Mode -> OVS `a1`)* | `29.13 ± 1.52 ms` | — |
| **4. Flow Rules vs. Hosts** *(5 / 10 / 15 / 20 hosts)* | `230.8` → `240.8` → `250.8` → `256.0` rules | `175.8` → `185.8` → `195.8` → `201.0` rules |

### Live Bonus & OVS `linux-htb` Verification *(21-host fabric, post-upgrade)*
- **Policy Validator (`policy_validator.py`):** `0` errors / `0` warnings across `6` slices & `13` ACL rules; verified detection of injected subnet overlaps, contradictory ACL pairs, redundant exceptions, and undefined Exam Mode targets.
- **Guest Slice (`10.0.60.0/24`, `guest1`):** `11/11 (100.0%)` live isolation suite; TCP throughput to `srv_web` capped at `2.33 Mbps` (Meter 6 dropped 133 packets / 336 KB).
- **OVS `linux-htb` Queues + Meters (`d2-eth4`):** `4` active kernel queues verified (`Q1`: 79,335 pkts, 0 errors; `Q3`: 8,680 pkts, 1,687 queue drops); 3 consecutive live QoS runs achieved Camera **`5.76–6.41 Mbps`** vs. Staff **`50.53–59.52 Mbps`** (**`8.6×–9.6×`** Staff priority advantage).
