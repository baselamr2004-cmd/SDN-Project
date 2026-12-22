# Network Topology Notes

Topology architecture, Datapath IDs (DPIDs), link budgets, and switch port mappings for the **HNU Smart Campus Network Slicing** SDN project (ECE2606 – Track 3).

All specifications below match `topology/lab_topology.py`, `track3/campus_topology.py`, `track3/campus_controller.py`, and `track3/campus_policy.yaml`.

---

## 1. Common Core: 2×3 Lab Grid (`topology/lab_topology.py`)

Used to validate Common Core modules (**C1–C5**: OpenFlow 1.3 handshake, LLDP discovery, loop-free Dijkstra routing, edge-only ARP flooding, and port/flow statistics monitoring).

- **Class:** `LabGridTopo` (registered as `labgrid`)
- **Switches (`6`):** `s1`–`s6`, all configured with `protocols='OpenFlow13'`
- **Hosts (`6`):** `h1`–`h6` (`10.0.0.1/24` – `10.0.0.6/24`)
- **Inter-Switch Links (`7` undirected / `14` directed LLDP links):** All configured via Mininet `TCLink` with `bw=100` Mbps and `delay='2ms'`.

### 1.1 Visual Layout & Explicit Link Verification

```text
  h1 (10.0.0.1)           h3 (10.0.0.3)           h5 (10.0.0.5)
       |                       |                       |
     [s1] ---- 100M/2ms ---- [s2] ---- 100M/2ms ---- [s3]
       |                       |                       |
    100M/2ms                100M/2ms                100M/2ms
       |                       |                       |
     [s4] ---- 100M/2ms ---- [s5] ---- 100M/2ms ---- [s6]
       |                       |                       |
  h2 (10.0.0.2)           h4 (10.0.0.4)           h6 (10.0.0.6)
```

> **Important Link Notes:**
> - There are **exactly 7 switch-to-switch links**: 4 horizontal (`s1–s2`, `s2–s3`, `s4–s5`, `s5–s6`) and 3 vertical (`s1–s4`, `s2–s5`, `s3–s6`).
> - There is **NO `s4–s6` direct link** (traffic between `s4` and `s6` traverses `s5`).
> - There is **NO `s2–s4` diagonal link** (and no other diagonal or skip links such as `s1–s3`, `s1–s5`, `s1–s6`, `s2–s6`, `s3–s4`, or `s3–s5`).
> - The grid forms two closed 4-switch cycles (`s1–s2–s5–s4–s1` and `s2–s3–s6–s5–s2`), so naive flooding would trigger ARP broadcast storms; `controller/common_core.py` avoids loops by flooding unknown ARP requests exclusively on non-switch edge ports and installing NetworkX Dijkstra shortest paths.

### 1.2 Lab Grid Switch DPIDs & Port Mapping

Host links are added first in `LabGridTopo.build()`, followed by horizontal links and vertical links:

| Switch | DPID (Hex) | Port 1 (Host) | Host IP & MAC | Inter-Switch Ports (`TCLink 100 Mbps, 2 ms`) |
|---|---|---|---|---|
| `s1` | `0000000000000001` (`0x01`) | `h1` | `10.0.0.1/24` (`00:00:00:00:00:01`) | Port 2 → `s2`, Port 3 → `s4` |
| `s2` | `0000000000000002` (`0x02`) | `h3` | `10.0.0.3/24` (`00:00:00:00:00:03`) | Port 2 → `s1`, Port 3 → `s3`, Port 4 → `s5` |
| `s3` | `0000000000000003` (`0x03`) | `h5` | `10.0.0.5/24` (`00:00:00:00:00:05`) | Port 2 → `s2`, Port 3 → `s6` |
| `s4` | `0000000000000004` (`0x04`) | `h2` | `10.0.0.2/24` (`00:00:00:00:00:02`) | Port 2 → `s5`, Port 3 → `s1` |
| `s5` | `0000000000000005` (`0x05`) | `h4` | `10.0.0.4/24` (`00:00:00:00:00:04`) | Port 2 → `s4`, Port 3 → `s6`, Port 4 → `s2` |
| `s6` | `0000000000000006` (`0x06`) | `h6` | `10.0.0.6/24` (`00:00:00:00:00:06`) | Port 2 → `s5`, Port 3 → `s3` |

---

## 2. Track 3: 3-Tier HNU Smart Campus Topology (`track3/campus_topology.py`)

Models the Helwan National University (HNU) multi-building campus network across **11 OpenFlow 1.3 switches**, **13 switch-to-switch links**, and **21 hosts** partitioned into **6 policy-governed slices** (including the restricted `guest` slice).

- **Class:** `CampusSmartTopo` (registered as `campustopo`)

```text
                      [c1 (0x01)] === 1 Gbps / 1 ms === [c2 (0x02)]
                       /   |   \                         /   |   \
                      /    |    \---- 500 Mbps / 1 ms --/----|----\
                     v     v                                 v     v
            [d1 (0x11)]             [d2 (0x12)]             [d3 (0x13)]
          Eng & Labs Bldg         Admin & Faculty         Students & Halls
            /        \              /        \              /        \
       100M/2ms    100M/2ms    100M/2ms    100M/2ms    100M/2ms    100M/2ms
          /            \          /            \          /            \
      [a1:0x21]    [a2:0x22]  [a3:0x23]    [a4:0x24]  [a5:0x25]    [a6:0x26]
        Labs        Cam-Eng     Staff       Servers   Stud+Guest    Cam-Gate
     (lab1..4)    (cam_lab,   (stf_dean,  (srv_admin, (stud1..5,   (cam_gate,
                   cam_bldg)   prof1/2,    web, db)    guest1@p7)   cam_hall)
                               admin)
```

### 2.1 Switch Inventory & DPID Allocation (11 Switches)

| Tier | Switch | Role / Building | DPID (Hex) | DPID (Int) | Controller QoS Queue Behavior |
|---|---|---|---|---|---|
| **Core** | `c1` | Backbone Core 1 | `0000000000000001` (`0x01`) | `1` | Pure forwarding (`dpid < 0x10`) |
| **Core** | `c2` | Backbone Core 2 | `0000000000000002` (`0x02`) | `2` | Pure forwarding (`dpid < 0x10`) |
| **Distribution** | `d1` | Engineering & Labs Building | `0000000000000011` (`0x11`) | `17` | Applies `OFPActionSetQueue` (`dpid >= 0x10`) + OVS HTB |
| **Distribution** | `d2` | Administration & Faculty Building | `0000000000000012` (`0x12`) | `18` | Applies `OFPActionSetQueue` (`dpid >= 0x10`) + OVS HTB |
| **Distribution** | `d3` | Student Affairs & Lecture Halls | `0000000000000013` (`0x13`) | `19` | Applies `OFPActionSetQueue` (`dpid >= 0x10`) + OVS HTB |
| **Access** | `a1` | Engineering Labs Access | `0000000000000021` (`0x21`) | `33` | Applies `OFPActionSetQueue` + Ingress Meter + OVS HTB |
| **Access** | `a2` | Engineering Cameras Access | `0000000000000022` (`0x22`) | `34` | Applies `OFPActionSetQueue` + Ingress Meter + OVS HTB |
| **Access** | `a3` | Staff Offices Access | `0000000000000023` (`0x23`) | `35` | Applies `OFPActionSetQueue` + Ingress Meter + OVS HTB |
| **Access** | `a4` | Campus Data Center Servers | `0000000000000024` (`0x24`) | `36` | Applies `OFPActionSetQueue` + Ingress Meter + OVS HTB |
| **Access** | `a5` | Student Wi-Fi & Guest Access | `0000000000000025` (`0x25`) | `37` | Applies `OFPActionSetQueue` + Ingress Meter + OVS HTB |
| **Access** | `a6` | Campus Gate & Hall Cameras | `0000000000000026` (`0x26`) | `38` | Applies `OFPActionSetQueue` + Ingress Meter + OVS HTB |

### 2.2 Core & Distribution Inter-Switch Links and Port Mapping

| Layer Link | Switch Pair | Bandwidth | Delay | Port Mapping |
|---|---|---|---|---|
| Core Trunk | `c1` ↔ `c2` | `1000 Mbps` (1 Gbps) | `1 ms` | `c1:1` ↔ `c2:1` |
| Core–Dist | `c1` ↔ `d1`, `c2` ↔ `d1` | `500 Mbps` | `1 ms` | `c1:2` ↔ `d1:1`, `c2:2` ↔ `d1:2` |
| Core–Dist | `c1` ↔ `d2`, `c2` ↔ `d2` | `500 Mbps` | `1 ms` | `c1:3` ↔ `d2:1`, `c2:3` ↔ `d2:2` |
| Core–Dist | `c1` ↔ `d3`, `c2` ↔ `d3` | `500 Mbps` | `1 ms` | `c1:4` ↔ `d3:1`, `c2:4` ↔ `d3:2` |
| Dist–Access | `d1` ↔ `a1`, `d1` ↔ `a2` | `100 Mbps` | `2 ms` | `d1:3` ↔ `a1:1`, `d1:4` ↔ `a2:1` |
| Dist–Access | `d2` ↔ `a3`, `d2` ↔ `a4` | `100 Mbps` | `2 ms` | `d2:3` ↔ `a3:1`, **`d2:4` (`d2-eth4`) ↔ `a4:1`** |
| Dist–Access | `d3` ↔ `a5`, `d3` ↔ `a6` | `100 Mbps` | `2 ms` | `d3:3` ↔ `a5:1`, `d3:4` ↔ `a6:1` |

> **Shared Contention Bottleneck (`d2-eth4`):** All traffic destined for the Data Center Servers (`a4`) traverses the `100 Mbps` `d2 → a4` link (`d2` Port 4 / `d2-eth4`). This is the link inspected during QoS contention tests (`ovs-appctl qos/show d2-eth4` and `ovs-ofctl -O OpenFlow13 queue-stats d2 4`).

---

## 3. Access Switch Port Mapping (`Ports 2..7`, incl. `guest1`)

Because `CampusSmartTopo.build()` attaches all distribution-to-access links before host links, **Port 1 on every access switch (`a1`–`a6`) is reserved for the distribution uplink**, and host interfaces occupy **Ports 2–7**. These port numbers are synchronized with `PREDEFINED_HOSTS` in `track3/campus_controller.py`.

All access-to-host links use `TCLink(bw=100, delay='1ms')`.

| Access Switch (DPID) | Port 1 (Uplink) | Host Port (`2..7`) | Host Name | IP Address | MAC Address | Slice |
|---|---|---|---|---|---|---|
| `a1` (`0x21`) | `d1` (Port 3) | **Port 2** | `lab1` | `10.0.40.1/24` | `00:00:40:00:00:01` | `labs` |
| `a1` (`0x21`) | `d1` (Port 3) | **Port 3** | `lab2` | `10.0.40.2/24` | `00:00:40:00:00:02` | `labs` |
| `a1` (`0x21`) | `d1` (Port 3) | **Port 4** | `lab3` | `10.0.40.3/24` | `00:00:40:00:00:03` | `labs` |
| `a1` (`0x21`) | `d1` (Port 3) | **Port 5** | `lab4` | `10.0.40.4/24` | `00:00:40:00:00:04` | `labs` |
| `a2` (`0x22`) | `d1` (Port 4) | **Port 2** | `cam_lab` | `10.0.50.1/24` | `00:00:50:00:00:01` | `cameras` |
| `a2` (`0x22`) | `d1` (Port 4) | **Port 3** | `cam_bldg` | `10.0.50.2/24` | `00:00:50:00:00:02` | `cameras` |
| `a3` (`0x23`) | `d2` (Port 3) | **Port 2** | `stf_dean` | `10.0.20.1/24` | `00:00:20:00:00:01` | `staff` |
| `a3` (`0x23`) | `d2` (Port 3) | **Port 3** | `stf_prof1` | `10.0.20.2/24` | `00:00:20:00:00:02` | `staff` |
| `a3` (`0x23`) | `d2` (Port 3) | **Port 4** | `stf_prof2` | `10.0.20.3/24` | `00:00:20:00:00:03` | `staff` |
| `a3` (`0x23`) | `d2` (Port 3) | **Port 5** | `stf_admin` | `10.0.20.4/24` | `00:00:20:00:00:04` | `staff` |
| `a4` (`0x24`) | `d2` (Port 4) | **Port 2** | `srv_admin` | `10.0.10.1/24` | `00:00:10:00:00:01` | `servers` |
| `a4` (`0x24`) | `d2` (Port 4) | **Port 3** | `srv_web` | `10.0.10.2/24` | `00:00:10:00:00:02` | `servers` |
| `a4` (`0x24`) | `d2` (Port 4) | **Port 4** | `srv_db` | `10.0.10.3/24` | `00:00:10:00:00:03` | `servers` |
| `a5` (`0x25`) | `d3` (Port 3) | **Port 2** | `stud1` | `10.0.30.1/24` | `00:00:30:00:00:01` | `students` |
| `a5` (`0x25`) | `d3` (Port 3) | **Port 3** | `stud2` | `10.0.30.2/24` | `00:00:30:00:00:02` | `students` |
| `a5` (`0x25`) | `d3` (Port 3) | **Port 4** | `stud3` | `10.0.30.3/24` | `00:00:30:00:00:03` | `students` |
| `a5` (`0x25`) | `d3` (Port 3) | **Port 5** | `stud4` | `10.0.30.4/24` | `00:00:30:00:00:04` | `students` |
| `a5` (`0x25`) | `d3` (Port 3) | **Port 6** | `stud5` | `10.0.30.5/24` | `00:00:30:00:00:05` | `students` |
| **`a5` (`0x25`)** | `d3` (Port 3) | **Port 7** | **`guest1`** | **`10.0.60.1/24`** | **`00:00:60:00:00:01`** | **`guest`** |
| `a6` (`0x26`) | `d3` (Port 4) | **Port 2** | `cam_gate` | `10.0.50.3/24` | `00:00:50:00:00:03` | `cameras` |
| `a6` (`0x26`) | `d3` (Port 4) | **Port 3** | `cam_hall` | `10.0.50.4/24` | `00:00:50:00:00:04` | `cameras` |

> **Why `guest1` sits on `a5` Port 7:** `stud1`–`stud5` are added first on `a5` Ports `2`–`6`, so appending `guest1` afterward places it cleanly on `a5` Port `7` without shifting any student port numbers.

---

## 4. Campus Slices, OVS `linux-htb` Queues & Topology Notes

### 4.1 Slice Summary (`track3/campus_policy.yaml`)

| Slice | Meter ID | Subnet | Meter Cap | OVS Queue | Priority | Hosts |
|---|---|---|---|---|---|---|
| `servers` | `1` | `10.0.10.0/24` | `100 Mbps` | `Q1` | `10` | `srv_admin`, `srv_web`, `srv_db` |
| `staff` | `2` | `10.0.20.0/24` | `50 Mbps` | `Q1` | `8` | `stf_dean`, `stf_prof1`, `stf_prof2`, `stf_admin` |
| `students` | `3` | `10.0.30.0/24` | `10 Mbps` | `Q2` | `3` | `stud1`–`stud5` |
| `labs` | `4` | `10.0.40.0/24` | `20 Mbps` | `Q2` | `5` | `lab1`–`lab4` |
| `cameras` | `5` | `10.0.50.0/24` | `5 Mbps` | `Q3` | `2` | `cam_lab`, `cam_bldg`, `cam_gate`, `cam_hall` |
| `guest` | `6` | `10.0.60.0/24` | `2 Mbps` | `Q3` | `1` | `guest1` |

### 4.2 OVS `linux-htb` Queue Profiles (`configure_ovs_queues()`)

On all access and distribution switch ports (`a*`, `d*`), `configure_ovs_queues()` clears Mininet's root `TCLink` `tc` qdisc (`tc qdisc del dev <intf> root`) so OVS `linux-htb` attaches directly at the Linux `tc` root (`max-rate=100000000` bps):

| Queue ID | Traffic Classes | Min Rate | Max Rate | HTB Priority |
|---|---|---|---|---|
| `Q1` | `servers`, `staff` | `50 Mbps` (`50000000`) | `100 Mbps` (`100000000`) | `1` (Highest) |
| `Q2` | `labs`, `students` | `10 Mbps` (`10000000`) | `30 Mbps` (`30000000`) | `5` (Medium) |
| `Q3` | `cameras`, `guest` | — | `5 Mbps` (`5000000`) | `10` (Lowest) |

### 4.3 Host Routing & Naming Constraints
- **Linux `IFNAMSIZ` (15-character limit):** Host interface names follow `<hostname>-eth0`, so hostnames are kept `<= 10` characters (e.g., `stf_dean`, `stf_prof1`, `stf_admin`, `srv_admin`) to avoid `RTNETLINK` errors.
- **Inter-Subnet Default Routes:** Each host runs `ip route replace default dev <intf>` inside `run()` so cross-subnet packets enter the OpenFlow switch and reach the controller's policy-aware ARP proxy and Dijkstra router.
- **Single-Ingress Metering Guard:** `CampusSlicingController` attaches `OFPInstructionMeter` only when `curr_dpid == src_host_dpid` (the source host's access switch in `PREDEFINED_HOSTS`) and guards dynamic learning with `src_ip not in PREDEFINED_HOSTS` to prevent double-metering and inter-switch forwarding loops.
