# REST API Reference

Northbound HTTP/JSON REST API reference for the **HNU Smart Campus Network Slicing** SDN project (ECE2606 – Track 3).

All **14 endpoints** are documented directly from `controller/common_core.py` and `track3/campus_controller.py`, including HTTP methods, request payloads, `curl` examples, exact JSON response schemas, and error codes.

---

## Base URLs & Ports

| Mode | Service | Base URL (Inside VM) | Base URL (Host via VirtualBox NAT) |
|---|---|---|---|
| **Common Core** (`controller/common_core.py`) | Ryu WSGI (`RestApiController`) | `http://127.0.0.1:8080` | — |
| **Track 3** (`track3/campus_controller.py`) | Flask + Eventlet WSGI (`flask_app`) | `http://127.0.0.1:8080` | `http://localhost:8085` |
| **Track 3 Ryu WSAPI** (`--wsapi-port`) | Built-in Ryu WSAPI (moved off `8080`) | `http://127.0.0.1:8089` | — |

> **Note:** Common Core and Track 3 both bind to port `8080` inside the Mininet VM and are run separately. All Track 3 examples below use `http://localhost:8085` (replace with `http://127.0.0.1:8080` if calling from inside the VM).

---

## Endpoint Summary (14 Total)

| # | Controller / Group | Method(s) | Path | Purpose |
|---|---|---|---|---|
| 1 | Common Core | `GET` | `/topology` | Discovered switches, directed LLDP links, and learned hosts |
| 2 | Common Core | `GET` | `/links` | Per-link TX throughput (Mbps) and utilization (%) polled every 3 s |
| 3 | Common Core | `GET` | `/flows` | Active OpenFlow 1.3 flow entries per switch |
| 4 | Track 3 | `GET` | `/` | Serves the HNU Smart Campus Dashboard & Live Demo Lab UI |
| 5 | Track 3 | `GET` | `/api/slices` | Campus metadata, 6 slice definitions, Exam Mode state, and hosts |
| 6 | Track 3 | `GET`, `POST` | `/api/policies` | Read the ACL matrix or update an inter-slice policy live |
| 7 | Track 3 | `POST` | `/api/exam_mode` | Enable, disable, or toggle Priority-150 Exam Mode across all switches |
| 8 | Track 3 (Bonus) | `GET` | `/api/policy_conflicts` | Run static validation & conflict detection (`policy_validator.py`) |
| 9 | Demo Lab | `GET` | `/api/demo/status` | Live Mininet topology state, Exam Mode, 21 hosts, and 11 switches |
| 10 | Demo Lab | `POST` | `/api/demo/topology` | Safely start or stop `campus_topology.py` without killing Ryu |
| 11 | Demo Lab | `POST` | `/api/demo/ping` | Execute a policy-checked ping between any two campus hosts |
| 12 | Demo Lab | `POST` | `/api/demo/isolation` | Run the 11-case inter-slice isolation test suite (incl. `guest1`) |
| 13 | Demo Lab | `POST` | `/api/demo/qos` | Run warm-up + 5 s iperf3 contention test (Camera UDP vs. Staff TCP) |
| 14 | Demo Lab | `GET` | `/api/demo/ovs/<sw_name>` | Return live OpenFlow 1.3 `dump-flows` and `dump-meters` for a switch |

---

## Common Core Endpoints (`controller/common_core.py`)

### 1. `GET /topology`
Returns all connected OpenFlow 1.3 switches, directed LLDP inter-switch links (`port` is the egress port on `src`), and dynamically learned host mappings (MAC and IP keys).

```bash
curl -s http://127.0.0.1:8080/topology
```

**Response (`200 OK`, `application/json`):**
```json
{
  "switches": [1, 2, 3, 4, 5, 6],
  "links": [
    { "src": 1, "dst": 2, "port": 2 },
    { "src": 2, "dst": 1, "port": 2 }
  ],
  "hosts": {
    "00:00:00:00:00:01": { "switch": 1, "port": 1 },
    "10.0.0.1": { "switch": 1, "port": 1 }
  }
}
```

---

### 2. `GET /links`
Returns cumulative-delta link utilization computed every `POLL_INTERVAL = 3` seconds against the `100 Mbps` reference capacity (`LINK_CAPACITY_BPS = 100_000_000`).

```bash
curl -s http://127.0.0.1:8080/links
```

**Response (`200 OK`, `application/json`):**
```json
{
  "S1->S2": {
    "utilization_percent": 51.49,
    "throughput_mbps": 51.486,
    "delta_tx_bytes": 19307250
  },
  "S2->S3": {
    "utilization_percent": 51.49,
    "throughput_mbps": 51.49,
    "delta_tx_bytes": 19308750
  }
}
```

---

### 3. `GET /flows`
Returns active OpenFlow 1.3 flow statistics collected via `OFPFlowStatsRequest`, keyed by `"S<dpid>"`.

```bash
curl -s http://127.0.0.1:8080/flows
```

**Response (`200 OK`, `application/json`):**
```json
{
  "S1": [
    {
      "priority": 10,
      "match": "OFPMatch(oxm_fields={'eth_type': 2048, 'ipv4_dst': '10.0.0.6'})",
      "packet_count": 41250,
      "byte_count": 62370000,
      "duration_sec": 12
    },
    {
      "priority": 0,
      "match": "OFPMatch(oxm_fields={})",
      "packet_count": 14,
      "byte_count": 1092,
      "duration_sec": 45
    }
  ]
}
```

---

## Track 3 Controller & Policy Endpoints (`track3/campus_controller.py`)

### 4. `GET /`
Serves the HTML/JS **HNU Smart Campus Network Slicing Dashboard & Live Demo Lab** rendered from `DASHBOARD_HTML`.

```bash
curl -i http://localhost:8085/
```

**Response (`200 OK`, `text/html; charset=utf-8`):** HTML document containing the 6 slice cards, Exam Mode toggle, live ACL policy editor, validator status pill, and Verification Lab controls.

---

### 5. `GET /api/slices`
Returns campus metadata, all 6 slice configurations from `track3/campus_policy.yaml`, current Exam Mode state, connected switch DPIDs, directed link count, and known host attachments (`switch` is formatted as `"S<dpid>"` in decimal, e.g., `0x24` -> `"S36"`).

```bash
curl -s http://localhost:8085/api/slices
```

**Response (`200 OK`, `application/json`):**
```json
{
  "campus": {
    "name": "Helwan National University Campus",
    "version": "1.0"
  },
  "slices": {
    "servers": {
      "id": 1,
      "queue_id": 1,
      "subnet": "10.0.10.0/24",
      "bandwidth_mbps": 100,
      "priority": 10,
      "description": "Central Campus Data Center (Admin, Web, Database)",
      "hosts": [
        { "name": "srv_admin", "ip": "10.0.10.1", "type": "restricted_admin" },
        { "name": "srv_web", "ip": "10.0.10.2", "type": "public_portal" },
        { "name": "srv_db", "ip": "10.0.10.3", "type": "internal_db" }
      ]
    },
    "staff": {
      "id": 2,
      "queue_id": 1,
      "subnet": "10.0.20.0/24",
      "bandwidth_mbps": 50,
      "priority": 8,
      "description": "Deans, Faculty Members, and Academic Staff (High Priority Video)"
    },
    "students": {
      "id": 3,
      "queue_id": 2,
      "subnet": "10.0.30.0/24",
      "bandwidth_mbps": 10,
      "priority": 3,
      "description": "Students Wi-Fi and Study Halls"
    },
    "labs": {
      "id": 4,
      "queue_id": 2,
      "subnet": "10.0.40.0/24",
      "bandwidth_mbps": 20,
      "priority": 5,
      "description": "Computer Laboratories & Engineering Workstations"
    },
    "cameras": {
      "id": 5,
      "queue_id": 3,
      "subnet": "10.0.50.0/24",
      "bandwidth_mbps": 5,
      "priority": 2,
      "description": "IoT Security Surveillance Cameras"
    },
    "guest": {
      "id": 6,
      "queue_id": 3,
      "subnet": "10.0.60.0/24",
      "bandwidth_mbps": 2,
      "priority": 1,
      "description": "Restricted Campus Guest Access (Public Web Portal Only)"
    }
  },
  "exam_mode": false,
  "switches": [1, 2, 17, 18, 19, 33, 34, 35, 36, 37, 38],
  "links": 26,
  "hosts": {
    "10.0.10.1": { "switch": "S36", "port": 2, "slice": "servers" },
    "10.0.60.1": { "switch": "S37", "port": 7, "slice": "guest" }
  }
}
```

If the controller is not yet initialized, returns `{}` (`200 OK`).

---

### 6. `GET / POST /api/policies`

#### `GET /api/policies`
Returns the active list of inter-slice `access_policies` (13 rules in the default `campus_policy.yaml`).

```bash
curl -s http://localhost:8085/api/policies
```

**Response (`200 OK`, `application/json`):**
```json
[
  { "from": "staff", "to": "servers", "action": "allow" },
  {
    "from": "students",
    "to": "servers",
    "action": "block",
    "exceptions": [
      { "dst_ip": "10.0.10.2", "action": "allow" }
    ]
  },
  { "from": "students", "to": "staff", "action": "block" },
  {
    "from": "guest",
    "to": "servers",
    "action": "block",
    "exceptions": [
      { "dst_ip": "10.0.10.2", "action": "allow" }
    ]
  }
]
```

#### `POST /api/policies`
Replaces or adds an inter-slice ACL rule in memory, deletes stale OpenFlow entries matching `(from, to)` subnets, and reapplies slicing ACLs across all connected switches live.

**Request Body:** JSON object requiring `from`, `to`, and `action` (`"allow"` or `"block"`), with optional `exceptions`.

```bash
curl -s -X POST http://localhost:8085/api/policies \
  -H "Content-Type: application/json" \
  -d '{"from": "students", "to": "staff", "action": "allow"}'
```

**Response (`200 OK`, `application/json`):**
```json
{
  "status": "applied",
  "rule": {
    "from": "students",
    "to": "staff",
    "action": "allow"
  }
}
```

**Error (`400 Bad Request`):** Returned when any of `from`, `to`, or `action` is missing:
```json
{ "error": "Invalid policy payload" }
```

---

### 7. `POST /api/exam_mode`
Enables, disables, or toggles **Exam Mode** across all connected switches. When active, Priority-150 drop rules isolate `labs` (`10.0.40.0/24`) from every other slice; when inactive, those strict Priority-150 entries are deleted.

**Request Body (Optional):**
- `{"active": true}` / `{"active": false}` — sets Exam Mode explicitly.
- Empty body `{}` or no body — toggles the current state.

```bash
# Enable explicitly
curl -s -X POST http://localhost:8085/api/exam_mode \
  -H "Content-Type: application/json" \
  -d '{"active": true}'

# Toggle current state
curl -s -X POST http://localhost:8085/api/exam_mode
```

**Response (`200 OK`, `application/json`):**
```json
{
  "exam_mode": true,
  "message": "Exam mode toggled successfully"
}
```

**Error (`500 Internal Server Error`):** `{ "error": "Controller not ready" }` if the controller instance is unavailable.

---

### 8. `GET /api/policy_conflicts` *(Bonus)*
Runs `validate_policies()` from `track3/policy_validator.py` against the active in-memory policy dictionary and returns a structured validation report.

Checks performed:
- **Errors (`valid: false`):** `duplicate_slice_id`, `invalid_bandwidth`, `overlapping_subnet`, `invalid_subnet`, `undefined_slice`, `invalid_action`, `contradictory_policy`, `invalid_exception_ip`, `undefined_exam_target`.
- **Warnings (`valid: true`):** `unknown_queue_id`, `duplicate_policy`, `redundant_exception`, `exception_out_of_subnet`.

```bash
curl -s http://localhost:8085/api/policy_conflicts
```

**Response (`200 OK`, clean default policy):**
```json
{
  "valid": true,
  "error_count": 0,
  "warning_count": 0,
  "checked_slices": 6,
  "checked_rules": 13,
  "issues": []
}
```

**Example issue entry (when a conflict exists):**
```json
{
  "severity": "error",
  "type": "contradictory_policy",
  "message": "Policy students -> staff has contradictory_policy: 'block' vs 'allow'."
}
```

If the controller is not initialized, returns `{"valid": false, "error_count": 1, "warning_count": 0, "issues": []}`.

---

## Live Demo & Verification Lab Endpoints (`track3/campus_controller.py`)

### 9. `GET /api/demo/status`
Reports whether the Mininet campus topology is running, current Exam Mode state, all 21 whitelisted hosts (`HOST_LIST`), and all 11 whitelisted switch names (`ALLOWED_SWITCHES`).

```bash
curl -s http://localhost:8085/api/demo/status
```

**Response (`200 OK`, `application/json`):**
```json
{
  "topology_running": true,
  "exam_mode": false,
  "hosts": [
    { "name": "srv_admin", "ip": "10.0.10.1", "slice": "servers" },
    { "name": "srv_web", "ip": "10.0.10.2", "slice": "servers" },
    { "name": "stf_dean", "ip": "10.0.20.1", "slice": "staff" },
    { "name": "guest1", "ip": "10.0.60.1", "slice": "guest" }
  ],
  "switches": ["c1", "c2", "d1", "d2", "d3", "a1", "a2", "a3", "a4", "a5", "a6"]
}
```
*(The full `hosts` array contains all 21 campus hosts across the 6 slices.)*

---

### 10. `POST /api/demo/topology`
Starts or stops `track3/campus_topology.py` using `_cleanup_mininet_keep_controller()`, which cleans stale OVS bridges, QoS/Queue rows, veth links, and Mininet host processes **without killing `ryu-manager`**.

**Request Body:** `{"action": "start"}` or `{"action": "stop"}`.

```bash
curl -s -X POST http://localhost:8085/api/demo/topology \
  -H "Content-Type: application/json" \
  -d '{"action": "start"}'
```

**Responses (`200 OK`, `application/json`):**
```json
{
  "status": "started",
  "topology_running": true,
  "message": "HNU Campus Topology started (11 switches, 21 hosts, OVS linux-htb queues active)."
}
```
Other `status` values returned with `200 OK`: `"already_running"` (`topology_running: true`), `"stopped"` (`topology_running: false`).

**Errors:**
- `400 Bad Request`: `{ "error": "Invalid action" }`
- `500 Internal Server Error`: `{ "error": "Topology startup timed out. Check /tmp/campus_topo.log" }`

---

### 11. `POST /api/demo/ping`
Runs `ping -c 2 -W 1 <dst_ip>` inside the source host's Mininet namespace via `mnexec` and compares reachability against `_check_traffic_policy(src_ip, dst_ip)`. Both host names must exist in `HOST_MAP`.

```bash
curl -s -X POST http://localhost:8085/api/demo/ping \
  -H "Content-Type: application/json" \
  -d '{"src": "stud1", "dst": "srv_web"}'
```

**Response (`200 OK`, `application/json`):**
```json
{
  "src": "stud1",
  "src_ip": "10.0.30.1",
  "dst": "srv_web",
  "dst_ip": "10.0.10.2",
  "reachable": true,
  "packet_loss_pct": 0,
  "policy_expected": "ALLOW",
  "raw": "PING 10.0.10.2 (10.0.10.2) 56(84) bytes of data.\n64 bytes from 10.0.10.2: icmp_seq=1 ttl=64 time=9.12 ms\n64 bytes from 10.0.10.2: icmp_seq=2 ttl=64 time=8.24 ms\n\n--- 10.0.10.2 ping statistics ---\n2 packets transmitted, 2 received, 0% packet loss, time 1002ms"
}
```

**Errors (`400 Bad Request`):**
- Topology stopped: `{ "error": "Campus topology is not running. Click \"Start Topology\" first." }`
- Invalid host name: `{ "error": "Unknown host selection." }`

---

### 12. `POST /api/demo/isolation`
Runs **11 automated inter-slice ping checks** (`ping -c 1 -W 1`) covering Staff access, Student web exception (Pri-100/110), ACL blocks (Pri-80), dynamic Student->Staff policy, Exam Mode-dependent `lab1 -> srv_web` (Pri-150), and bonus Guest slice rules (`guest1 -> srv_web` ALLOW, `guest1 -> srv_admin` BLOCK).

```bash
curl -s -X POST http://localhost:8085/api/demo/isolation
```

**Response (`200 OK`, `application/json`):**
```json
{
  "passed": 11,
  "total": 11,
  "pass_rate": 100.0,
  "exam_mode": false,
  "results": [
    { "src": "stf_dean", "dst": "srv_admin", "dst_ip": "10.0.10.1", "expected": "ALLOW", "reachable": true, "ok": true, "note": "Staff -> Admin" },
    { "src": "stf_dean", "dst": "srv_web", "dst_ip": "10.0.10.2", "expected": "ALLOW", "reachable": true, "ok": true, "note": "Staff -> Web Portal" },
    { "src": "stud1", "dst": "srv_web", "dst_ip": "10.0.10.2", "expected": "ALLOW", "reachable": true, "ok": true, "note": "Exception Pri-100/110" },
    { "src": "stud1", "dst": "srv_admin", "dst_ip": "10.0.10.1", "expected": "BLOCK", "reachable": false, "ok": true, "note": "ACL Block (Pri-80)" },
    { "src": "stud1", "dst": "srv_db", "dst_ip": "10.0.10.3", "expected": "BLOCK", "reachable": false, "ok": true, "note": "ACL Block (Pri-80)" },
    { "src": "stud1", "dst": "stf_dean", "dst_ip": "10.0.20.1", "expected": "BLOCK", "reachable": false, "ok": true, "note": "Dynamic Student->Staff Policy" },
    { "src": "stud1", "dst": "cam_gate", "dst_ip": "10.0.50.3", "expected": "BLOCK", "reachable": false, "ok": true, "note": "ACL Block (Pri-80)" },
    { "src": "cam_gate", "dst": "stud1", "dst_ip": "10.0.30.1", "expected": "BLOCK", "reachable": false, "ok": true, "note": "ACL Block (Pri-80)" },
    { "src": "lab1", "dst": "srv_web", "dst_ip": "10.0.10.2", "expected": "ALLOW", "reachable": true, "ok": true, "note": "Exam Mode Dependent (Pri-150)" },
    { "src": "guest1", "dst": "srv_web", "dst_ip": "10.0.10.2", "expected": "ALLOW", "reachable": true, "ok": true, "note": "Guest Web Exception (Pri-100/110)" },
    { "src": "guest1", "dst": "srv_admin", "dst_ip": "10.0.10.1", "expected": "BLOCK", "reachable": false, "ok": true, "note": "Guest Restricted Block (Pri-80)" }
  ]
}
```

**Error (`400 Bad Request`):** Topology is not running.

---

### 13. `POST /api/demo/qos`
Executes a 1-packet warm-up ping for both paths, then launches simultaneous 5-second `iperf3` streams across the shared `100 Mbps` bottleneck (`d2 -> a4`):
- **Staff TCP (Priority):** `stf_dean -> srv_admin` (`10.0.10.1:5202`, Meter 2 / OVS `Q1` min-rate 50 Mbps, priority 1)
- **Camera UDP Flood:** `cam_gate -> srv_web` (`10.0.10.2:5201`, `-u -b 80M`, Meter 5 at 5 Mbps / OVS `Q3` max-rate 5 Mbps, priority 10)

```bash
curl -s -X POST http://localhost:8085/api/demo/qos
```

**Response (`200 OK`, `application/json`):**
```json
{
  "camera_mbps": 6.41,
  "staff_mbps": 59.52,
  "ratio": 9.29
}
```

**Errors:**
- `400 Bad Request`: Topology is not running.
- `409 Conflict`: `{ "error": "A QoS test is already running. Please wait." }` (guarded by `qos_busy`).
- `500 Internal Server Error`: `iperf3` execution or JSON parsing error.

---

### 14. `GET /api/demo/ovs/<sw_name>`
Inspects live OpenFlow 1.3 flow entries and rate meters for any whitelisted switch (`c1`, `c2`, `d1`, `d2`, `d3`, `a1`, `a2`, `a3`, `a4`, `a5`, `a6`) via `ovs-ofctl -O OpenFlow13 dump-flows` and `dump-meters`.

```bash
curl -s http://localhost:8085/api/demo/ovs/a6
```

**Response (`200 OK`, `application/json`):**
```json
{
  "switch": "a6",
  "flows": "cookie=0x0, duration=42.1s, table=0, n_packets=120, n_bytes=168000, priority=20,ip,nw_src=10.0.50.3,nw_dst=10.0.10.2 actions=meter:5,set_queue:3,output:1\ncookie=0x0, duration=60.0s, table=0, n_packets=8, n_bytes=560, priority=0 actions=CONTROLLER:65535",
  "meters": "OFPST_METER_CONFIG reply (OF1.3):\nmeter=5 kbps burst bands=\ntype=drop rate=5000 burst_size=250"
}
```

**Errors (`400 Bad Request`):**
- Invalid switch: `{ "error": "Invalid switch name" }`
- Topology stopped: `{ "error": "Campus topology is not running. Click \"Start Topology\" first." }`

---

## Author & Role
- **Roaa Ahmed Bakr** (`@rue200`) — Track Developer B & Evaluation Support (REST API, Flask Dashboard, Live Demo Lab, Exam Mode, Plots)
