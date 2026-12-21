#!/usr/bin/env python3
"""Track 3 Smart Campus Network Slicing controller (OpenFlow 1.3 + Flask UI)."""

import json
import os
import re
import subprocess
import sys
import tempfile
import yaml
import time
import ipaddress
import eventlet
from eventlet import wsgi
import networkx as nx
from flask import Flask, jsonify, request, render_template_string

from ryu.base import app_manager
from ryu.controller import ofp_event
from ryu.controller.handler import CONFIG_DISPATCHER, MAIN_DISPATCHER, set_ev_cls
from ryu.ofproto import ofproto_v1_3
from ryu.lib.packet import packet, ethernet, arp, ipv4, ether_types
from ryu.topology import event as topo_event

# Ensure sibling module imports work when ryu-manager runs from any cwd.
_TRACK3_DIR = os.path.dirname(os.path.abspath(__file__))
if _TRACK3_DIR not in sys.path:
    sys.path.insert(0, _TRACK3_DIR)
from policy_validator import validate_policies

POLICY_FILE_PATH = os.path.join(os.path.dirname(__file__), 'campus_policy.yaml')

PREDEFINED_HOSTS = {
    '10.0.10.1': (0x24, 2, '00:00:10:00:00:01'),
    '10.0.10.2': (0x24, 3, '00:00:10:00:00:02'),
    '10.0.10.3': (0x24, 4, '00:00:10:00:00:03'),
    '10.0.20.1': (0x23, 2, '00:00:20:00:00:01'),
    '10.0.20.2': (0x23, 3, '00:00:20:00:00:02'),
    '10.0.20.3': (0x23, 4, '00:00:20:00:00:03'),
    '10.0.20.4': (0x23, 5, '00:00:20:00:00:04'),
    '10.0.30.1': (0x25, 2, '00:00:30:00:00:01'),
    '10.0.30.2': (0x25, 3, '00:00:30:00:00:02'),
    '10.0.30.3': (0x25, 4, '00:00:30:00:00:03'),
    '10.0.30.4': (0x25, 5, '00:00:30:00:00:04'),
    '10.0.30.5': (0x25, 6, '00:00:30:00:00:05'),
    '10.0.40.1': (0x21, 2, '00:00:40:00:00:01'),
    '10.0.40.2': (0x21, 3, '00:00:40:00:00:02'),
    '10.0.40.3': (0x21, 4, '00:00:40:00:00:03'),
    '10.0.40.4': (0x21, 5, '00:00:40:00:00:04'),
    '10.0.50.1': (0x22, 2, '00:00:50:00:00:01'),
    '10.0.50.2': (0x22, 3, '00:00:50:00:00:02'),
    '10.0.50.3': (0x26, 2, '00:00:50:00:00:03'),
    '10.0.50.4': (0x26, 3, '00:00:50:00:00:04'),
    '10.0.60.1': (0x25, 7, '00:00:60:00:00:01'),
}

HOST_LIST = [
    ('srv_admin', '10.0.10.1', 'servers'),
    ('srv_web',   '10.0.10.2', 'servers'),
    ('srv_db',    '10.0.10.3', 'servers'),
    ('stf_dean',  '10.0.20.1', 'staff'),
    ('stf_prof1', '10.0.20.2', 'staff'),
    ('stf_prof2', '10.0.20.3', 'staff'),
    ('stf_admin', '10.0.20.4', 'staff'),
    ('stud1',     '10.0.30.1', 'students'),
    ('stud2',     '10.0.30.2', 'students'),
    ('stud3',     '10.0.30.3', 'students'),
    ('stud4',     '10.0.30.4', 'students'),
    ('stud5',     '10.0.30.5', 'students'),
    ('lab1',      '10.0.40.1', 'labs'),
    ('lab2',      '10.0.40.2', 'labs'),
    ('lab3',      '10.0.40.3', 'labs'),
    ('lab4',      '10.0.40.4', 'labs'),
    ('cam_lab',   '10.0.50.1', 'cameras'),
    ('cam_bldg',  '10.0.50.2', 'cameras'),
    ('cam_gate',  '10.0.50.3', 'cameras'),
    ('cam_hall',  '10.0.50.4', 'cameras'),
    ('guest1',    '10.0.60.1', 'guest'),
]
HOST_MAP = {name: (ip, sl) for name, ip, sl in HOST_LIST}
ALLOWED_SWITCHES = ['c1', 'c2', 'd1', 'd2', 'd3', 'a1', 'a2', 'a3', 'a4', 'a5', 'a6']
TOPO_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'campus_topology.py')

flask_app = Flask(__name__)
controller_instance = None
qos_busy = False

def _run_cmd_nb(cmd, timeout=20):
    """Run a subprocess without blocking Eventlet greenlets."""
    with tempfile.TemporaryFile(mode='w+b') as out_f, tempfile.TemporaryFile(mode='w+b') as err_f:
        proc = subprocess.Popen(cmd, stdout=out_f, stderr=err_f)
        deadline = time.time() + timeout
        while proc.poll() is None:
            if time.time() > deadline:
                proc.kill()
                proc.wait()
                return 124, '', 'Command timed out'
            eventlet.sleep(0.05)
        out_f.seek(0)
        err_f.seek(0)
        return proc.returncode, out_f.read().decode(errors='replace'), err_f.read().decode(errors='replace')

def _cleanup_mininet_keep_controller():
    """Remove stale Mininet bridges, veth links, and host procs without killing Ryu."""
    _run_cmd_nb(['sudo', 'pkill', '-x', 'iperf3'], timeout=5)
    _run_cmd_nb(['sudo', 'pkill', '-f', 'campus_topology.py'], timeout=5)
    _run_cmd_nb(['sudo', 'pkill', '-9', '-f', 'mininet:'], timeout=5)
    _, br_out, _ = _run_cmd_nb(['sudo', 'ovs-vsctl', '--timeout=2', 'list-br'], timeout=6)
    for br in br_out.splitlines():
        br = br.strip()
        if br:
            _run_cmd_nb(['sudo', 'ovs-vsctl', '--if-exists', 'del-br', br], timeout=6)
    _run_cmd_nb(['sudo', 'ovs-vsctl', '--', '--all', 'destroy', 'QoS', '--', '--all', 'destroy', 'Queue'], timeout=6)
    _, link_out, _ = _run_cmd_nb(['ip', '-o', 'link', 'show'], timeout=6)
    for ln in link_out.splitlines():
        m = re.search(r'\b([a-zA-Z0-9_]+-eth\d+)\b', ln)
        if m:
            _run_cmd_nb(['sudo', 'ip', 'link', 'del', m.group(1)], timeout=4)

def _get_host_pid(host_name):
    rc, out, _ = _run_cmd_nb(['ps', '-eo', 'pid,args'], timeout=5)
    if rc != 0:
        return None
    suffix = f'mininet:{host_name}'
    for line in out.splitlines():
        if line.strip().endswith(suffix):
            return int(line.strip().split()[0])
    return None

def _is_topo_running():
    return _get_host_pid('stf_dean') is not None and _get_host_pid('cam_hall') is not None

def _host_exec(host_name, args, timeout=15):
    pid = _get_host_pid(host_name)
    if pid is None:
        raise RuntimeError(f"Host {host_name} is not running. Start the Campus Topology first.")
    return _run_cmd_nb(['sudo', 'mnexec', '-a', str(pid)] + args, timeout=timeout)

DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>HNU Smart Campus Network Slicing Dashboard</title>
    <style>
        body { font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; background: #0f172a; color: #f8fafc; margin: 0; padding: 24px; }
        .header { background: #1e293b; padding: 20px 24px; border-radius: 12px; margin-bottom: 24px; display: flex; justify-content: space-between; align-items: center; box-shadow: 0 4px 6px -1px rgba(0,0,0,0.3); }
        h1 { margin: 0; font-size: 24px; color: #38bdf8; font-weight: 700; }
        .subtitle { color: #94a3b8; font-size: 14px; margin-top: 4px; }
        .badge { background: #0284c7; color: white; padding: 6px 14px; border-radius: 20px; font-weight: 600; font-size: 13px; }
        .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 18px; margin-bottom: 24px; }
        .card { background: #1e293b; border-radius: 10px; padding: 20px; border-top: 4px solid #38bdf8; box-shadow: 0 4px 6px -1px rgba(0,0,0,0.2); }
        .card.servers { border-top-color: #ef4444; }
        .card.staff { border-top-color: #8b5cf6; }
        .card.students { border-top-color: #3b82f6; }
        .card.labs { border-top-color: #f59e0b; }
        .card.cameras { border-top-color: #10b981; }
        .card.guest { border-top-color: #94a3b8; }
        .card h3 { margin: 0 0 12px 0; font-size: 18px; display: flex; justify-content: space-between; align-items: center; }
        .stat { margin: 8px 0; color: #94a3b8; font-size: 14px; }
        .val { color: #f8fafc; font-weight: 600; }
        .exam-panel { background: #1e293b; padding: 20px 24px; border-radius: 12px; display: flex; align-items: center; justify-content: space-between; border: 2px dashed #f59e0b; margin-bottom: 24px; }
        .exam-panel h2 { margin: 0; color: #f59e0b; font-size: 20px; }
        .btn-exam { background: #f59e0b; color: #000; border: none; padding: 12px 24px; border-radius: 8px; font-weight: 700; cursor: pointer; font-size: 15px; transition: background 0.2s; }
        .btn-exam:hover { background: #d97706; }
        .pill { display: inline-block; padding: 3px 10px; border-radius: 12px; font-size: 12px; font-weight: 700; }
        .pill.active { background: #22c55e; color: #000; }
        .pill.inactive { background: #64748b; color: #fff; }
        .acl-table { width: 100%; border-collapse: collapse; margin-top: 12px; background: #1e293b; border-radius: 8px; overflow: hidden; }
        .acl-table th, .acl-table td { padding: 12px 16px; text-align: left; border-bottom: 1px solid #334155; font-size: 14px; }
        .acl-table th { background: #0f172a; color: #38bdf8; font-weight: 600; }
        .policy-form { background: #1e293b; padding: 18px 24px; border-radius: 12px; display: flex; flex-wrap: wrap; gap: 14px; align-items: center; margin-bottom: 20px; border: 1px solid #334155; }
        .policy-form select, .policy-form button { padding: 10px 14px; border-radius: 8px; border: 1px solid #475569; background: #0f172a; color: #f8fafc; font-size: 14px; }
        .policy-form button { background: #0284c7; border: none; font-weight: 700; cursor: pointer; padding: 10px 20px; }
        .policy-form button:hover { background: #0369a1; }
        .policy-form button:disabled, .btn-action:disabled { opacity: 0.55; cursor: not-allowed; }
        .btn-green { background: #10b981; color: #052e16; border: none; padding: 9px 16px; border-radius: 8px; font-weight: 700; cursor: pointer; font-size: 13px; }
        .btn-green:hover { background: #059669; color: #fff; }
        .btn-red { background: #ef4444; color: #fff; border: none; padding: 9px 16px; border-radius: 8px; font-weight: 700; cursor: pointer; font-size: 13px; }
        .btn-red:hover { background: #dc2626; }
        .btn-action { background: #0284c7; color: #fff; border: none; padding: 10px 18px; border-radius: 8px; font-weight: 700; cursor: pointer; font-size: 14px; }
        .btn-action:hover { background: #0369a1; }
        .demo-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(380px, 1fr)); gap: 18px; margin-bottom: 20px; }
        .demo-card { background: #1e293b; border-radius: 12px; padding: 20px; border: 1px solid #334155; }
        .demo-card h3 { margin: 0 0 10px 0; color: #38bdf8; font-size: 17px; display: flex; justify-content: space-between; align-items: center; }
        .meter-bar-wrap { background: #0f172a; border-radius: 8px; height: 22px; overflow: hidden; margin: 6px 0 12px 0; border: 1px solid #334155; }
        .meter-bar { height: 100%; border-radius: 8px; transition: width 0.5s ease; }
        .terminal-box { background: #020617; color: #e2e8f0; border: 1px solid #334155; border-radius: 8px; padding: 12px; font-family: Consolas, monospace; font-size: 12px; white-space: pre-wrap; word-break: break-all; max-height: 290px; overflow-y: auto; margin-top: 10px; }
        .status-row { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
        .pill.danger { background: #ef4444; color: #fff; }
        .badge-pass { background: #22c55e; color: #052e16; padding: 2px 9px; border-radius: 10px; font-size: 12px; font-weight: 700; }
        .badge-fail { background: #ef4444; color: #fff; padding: 2px 9px; border-radius: 10px; font-size: 12px; font-weight: 700; }
        .mini-table { width: 100%; border-collapse: collapse; margin-top: 10px; font-size: 13px; }
        .mini-table th, .mini-table td { padding: 8px 10px; border-bottom: 1px solid #334155; text-align: left; }
        .mini-table th { color: #38bdf8; background: #0f172a; }
    </style>
</head>
<body>
    <div class="header">
        <div>
            <h1>Helwan National University (HNU)</h1>
            <div class="subtitle">Smart Campus Network Slicing & QoS Management (Track 3)</div>
        </div>
        <div class="status-row">
            <span id="topoStatusPill" class="pill inactive">CHECKING TOPOLOGY...</span>
            <button id="btnStartTopo" class="btn-green" onclick="controlTopo('start')">Start Topology</button>
            <button id="btnStopTopo" class="btn-red" onclick="controlTopo('stop')">Stop Topology</button>
            <div class="badge">OpenFlow 1.3 | Ryu Controller</div>
        </div>
    </div>

    <div class="exam-panel">
        <div>
            <h2>Time-Based Rule: Exam Mode <span id="examStatusPill" class="pill inactive">INACTIVE</span></h2>
            <div class="subtitle" style="margin-top: 6px;">When active, all computer labs are instantly isolated from accessing servers and internet.</div>
        </div>
        <button class="btn-exam" onclick="toggleExam()">Toggle Exam Mode</button>
    </div>

    <h2 style="font-size: 20px; margin-bottom: 14px; color: #38bdf8;">Network Slices (Bandwidth QoS & OVS Queues)</h2>
    <div class="grid" id="slicesGrid"></div>

    <h2 style="font-size: 20px; margin: 28px 0 14px 0; color: #38bdf8;">Live Policy Control (Modify Access Rules)</h2>
    <div class="policy-form">
        <label>From Slice:
            <select id="fromSlice">
                <option value="students">students</option>
                <option value="staff">staff</option>
                <option value="labs">labs</option>
                <option value="cameras">cameras</option>
                <option value="servers">servers</option>
                <option value="guest">guest</option>
            </select>
        </label>
        <label>To Slice:
            <select id="toSlice">
                <option value="servers">servers</option>
                <option value="staff">staff</option>
                <option value="students">students</option>
                <option value="labs">labs</option>
                <option value="cameras">cameras</option>
                <option value="guest">guest</option>
            </select>
        </label>
        <label>Action:
            <select id="policyAction">
                <option value="allow">ALLOW</option>
                <option value="block">BLOCK</option>
            </select>
        </label>
        <button onclick="applyLivePolicy()">Apply Policy Live</button>
        <span id="policyMsg" style="color: #22c55e; font-size: 13px; font-weight: 600;"></span>
    </div>

    <h2 style="font-size: 20px; margin: 20px 0 14px 0; color: #38bdf8; display:flex; align-items:center; gap:12px;">
        <span>Inter-Slice Access Control Matrix (ACL)</span>
        <span id="validatorPill" class="pill active">POLICY: VALID</span>
    </h2>
    <table class="acl-table">
        <thead>
            <tr>
                <th>Source Slice</th>
                <th>Destination Slice</th>
                <th>Action</th>
                <th>Exceptions / Enforcement</th>
            </tr>
        </thead>
        <tbody id="aclBody"></tbody>
    </table>

    <h2 style="font-size: 22px; margin: 34px 0 14px 0; color: #38bdf8;">Live Demo &amp; Verification Lab (Zero-CMD Testing)</h2>
    <div id="demoBanner" class="subtitle" style="margin-bottom: 14px;">Run isolation checks, bandwidth contention (QoS), custom host-to-host pings, and inspect OpenFlow 1.3 tables directly from this page.</div>

    <div class="demo-grid">
        <div class="demo-card">
            <h3><span>1. Inter-Slice Isolation Suite (11 Live Checks)</span><button id="btnIso" class="btn-action" onclick="runIsolation()">Run Isolation Test</button></h3>
            <div class="subtitle">Tests allowed paths, ACL drops (Priority 80), web exception (100/110), and live Exam Mode (150).</div>
            <div id="isoSummary" style="margin-top: 10px; font-weight: 700; color: #22c55e;"></div>
            <table class="mini-table">
                <thead><tr><th>Source -&gt; Dest</th><th>Expected</th><th>Observed</th><th>Status</th></tr></thead>
                <tbody id="isoBody"><tr><td colspan="4" style="color:#94a3b8;">Click "Run Isolation Test" to verify live rules.</td></tr></tbody>
            </table>
        </div>

        <div class="demo-card">
            <h3><span>2. QoS Contention (80M Camera vs Staff TCP)</span><button id="btnQos" class="btn-action" onclick="runQos()">Run 5s QoS Test</button></h3>
            <div class="subtitle">Simultaneous UDP 80 Mbps camera flood (cam_gate -&gt; srv_web) vs Staff TCP video (stf_dean -&gt; srv_admin) sharing 100 Mbps link d2-&gt;a4.</div>
            <div style="margin-top: 16px;">
                <div class="stat">IoT Camera Flood (Cap 5M Meter + Q3): <span id="qosCamVal" class="val">-</span></div>
                <div class="meter-bar-wrap"><div id="qosCamBar" class="meter-bar" style="width:0%; background:#f59e0b;"></div></div>
                <div class="stat">Staff Video TCP (Min-Rate 50M + Q1 Pri 1): <span id="qosStfVal" class="val">-</span></div>
                <div class="meter-bar-wrap"><div id="qosStfBar" class="meter-bar" style="width:0%; background:#10b981;"></div></div>
                <div id="qosNote" class="subtitle" style="color:#cbd5e1;"></div>
            </div>
        </div>
    </div>

    <div class="demo-grid">
        <div class="demo-card">
            <h3><span>3. Interactive Host-to-Host Ping Tester</span></h3>
            <div class="policy-form" style="margin: 8px 0 12px 0; padding: 12px;">
                <label>From:
                    <select id="pingSrc"></select>
                </label>
                <label>To:
                    <select id="pingDst"></select>
                </label>
                <button id="btnPing" onclick="runCustomPing()">Ping Live</button>
            </div>
            <div id="pingSummary" class="subtitle" style="font-weight:700;"></div>
            <div id="pingOut" class="terminal-box">Select any two hosts and click "Ping Live".</div>
        </div>

        <div class="demo-card">
            <h3><span>4. Live OpenFlow 1.3 Flows &amp; Meters</span>
                <div class="status-row">
                    <select id="ovsSwitch" style="padding:7px 10px; border-radius:6px; background:#0f172a; color:#f8fafc; border:1px solid #475569;"></select>
                    <button id="btnOvs" class="btn-action" style="padding:7px 14px; font-size:13px;" onclick="inspectOvs()">Inspect</button>
                </div>
            </h3>
            <div class="subtitle">Flow Table 0 (Priorities 150 / 110 / 100 / 80 / 20 / 0)</div>
            <div id="ovsFlows" class="terminal-box" style="max-height:175px;">Click "Inspect" to read live switch flows.</div>
            <div class="subtitle" style="margin-top:8px;">OpenFlow 1.3 Rate Meters</div>
            <div id="ovsMeters" class="terminal-box" style="max-height:110px;">Click "Inspect" to read live meters.</div>
        </div>
    </div>

    <script>
        let hostOptionsLoaded = false;

        async function loadData() {
            try {
                const [sliceRes, polRes, demoRes, valRes] = await Promise.all([
                    fetch('/api/slices'),
                    fetch('/api/policies'),
                    fetch('/api/demo/status'),
                    fetch('/api/policy_conflicts')
                ]);
                const data = await sliceRes.json();
                const policies = await polRes.json();
                const demo = await demoRes.json();
                const valReport = await valRes.json();

                const vPill = document.getElementById('validatorPill');
                if (valReport.valid && valReport.warning_count === 0) {
                    vPill.className = 'pill active';
                    vPill.innerText = `POLICY CHECK: CLEAN (${valReport.checked_rules} rules)`;
                } else if (valReport.valid) {
                    vPill.className = 'pill inactive';
                    vPill.innerText = `POLICY CHECK: ${valReport.warning_count} WARN`;
                } else {
                    vPill.className = 'pill danger';
                    vPill.innerText = `POLICY CONFLICT: ${valReport.error_count} ERR`;
                }

                const topoPill = document.getElementById('topoStatusPill');
                const btnStart = document.getElementById('btnStartTopo');
                const btnStop = document.getElementById('btnStopTopo');
                if (demo.topology_running) {
                    topoPill.className = 'pill active';
                    topoPill.innerText = `TOPOLOGY: LIVE (11 SW / ${demo.hosts.length} HOSTS)`;
                    btnStart.disabled = true;
                    btnStop.disabled = false;
                } else {
                    topoPill.className = 'pill danger';
                    topoPill.innerText = 'TOPOLOGY: STOPPED';
                    btnStart.disabled = false;
                    btnStop.disabled = true;
                }

                if (!hostOptionsLoaded && demo.hosts && demo.hosts.length) {
                    const srcSel = document.getElementById('pingSrc');
                    const dstSel = document.getElementById('pingDst');
                    const swSel = document.getElementById('ovsSwitch');
                    srcSel.innerHTML = '';
                    dstSel.innerHTML = '';
                    swSel.innerHTML = '';
                    for (const h of demo.hosts) {
                        const txt = `${h.name} (${h.ip} - ${h.slice})`;
                        srcSel.innerHTML += `<option value="${h.name}">${txt}</option>`;
                        dstSel.innerHTML += `<option value="${h.name}">${txt}</option>`;
                    }
                    srcSel.value = 'stud1';
                    dstSel.value = 'srv_admin';
                    for (const sw of demo.switches) {
                        swSel.innerHTML += `<option value="${sw}">${sw}</option>`;
                    }
                    swSel.value = 'a1';
                    hostOptionsLoaded = true;
                }

                const pill = document.getElementById('examStatusPill');
                if (data.exam_mode) {
                    pill.className = 'pill active';
                    pill.innerText = 'ACTIVE (LABS BLOCKED)';
                } else {
                    pill.className = 'pill inactive';
                    pill.innerText = 'INACTIVE (NORMAL)';
                }

                const grid = document.getElementById('slicesGrid');
                grid.innerHTML = '';
                for (const [name, info] of Object.entries(data.slices)) {
                    grid.innerHTML += `
                        <div class="card ${name}">
                            <h3><span>${name.toUpperCase()}</span> <span class="val" style="color:#38bdf8;">${info.bandwidth_mbps} Mbps</span></h3>
                            <div class="stat">Subnet: <span class="val">${info.subnet}</span></div>
                            <div class="stat">Priority: <span class="val">${info.priority}</span> | OVS Queue: <span class="val">Q${info.queue_id || 2}</span></div>
                            <div class="stat">${info.description}</div>
                        </div>
                    `;
                }

                const aclBody = document.getElementById('aclBody');
                aclBody.innerHTML = '';
                for (const rule of policies) {
                    const isAllow = rule.action === 'allow';
                    const color = isAllow ? '#22c55e' : '#ef4444';
                    const excText = (rule.exceptions && rule.exceptions.length)
                        ? 'Exception: ' + rule.exceptions.map(e => `${e.dst_ip} (${e.action.toUpperCase()})`).join(', ')
                        : (isAllow ? 'Shortest-Path + OVS Queue/Meter' : 'OpenFlow Drop (Priority 80)');
                    aclBody.innerHTML += `
                        <tr>
                            <td><b>${rule.from}</b></td>
                            <td><b>${rule.to}</b></td>
                            <td><span class="val" style="color:${color};">${rule.action.toUpperCase()}</span></td>
                            <td>${excText}</td>
                        </tr>
                    `;
                }
                if (data.exam_mode) {
                    aclBody.innerHTML += `
                        <tr>
                            <td><b>labs</b></td>
                            <td><b>ALL EXTERNAL</b></td>
                            <td><span class="val" style="color:#ef4444;">BLOCKED (EXAM MODE)</span></td>
                            <td>Dynamic OpenFlow Drop (Priority 150)</td>
                        </tr>
                    `;
                }
            } catch (err) {
                console.error(err);
            }
        }

        async function controlTopo(action) {
            const banner = document.getElementById('demoBanner');
            document.getElementById('btnStartTopo').disabled = true;
            document.getElementById('btnStopTopo').disabled = true;
            banner.innerText = action === 'start'
                ? 'Starting HNU Campus Topology (11 switches, 20 hosts, OVS linux-htb queues)... please wait ~8 seconds.'
                : 'Stopping HNU Campus Topology and cleaning Mininet state...';
            try {
                const res = await fetch('/api/demo/topology', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({action})
                });
                const d = await res.json();
                banner.innerText = d.message || (d.error ? 'Error: ' + d.error : 'Done.');
            } catch (e) {
                banner.innerText = 'Request failed: ' + e;
            }
            loadData();
        }

        async function runIsolation() {
            const btn = document.getElementById('btnIso');
            const sum = document.getElementById('isoSummary');
            const tbody = document.getElementById('isoBody');
            btn.disabled = true;
            btn.innerText = 'Running...';
            sum.innerText = 'Testing 9 inter-slice routes live... (~5s)';
            sum.style.color = '#f59e0b';
            try {
                const res = await fetch('/api/demo/isolation', {method: 'POST'});
                const d = await res.json();
                if (!res.ok) {
                    sum.style.color = '#ef4444';
                    sum.innerText = d.error || 'Error running isolation tests';
                } else {
                    sum.style.color = d.passed === d.total ? '#22c55e' : '#f59e0b';
                    sum.innerText = `Passed: ${d.passed}/${d.total} (${d.pass_rate}%) | Exam Mode: ${d.exam_mode ? 'ACTIVE' : 'INACTIVE'}`;
                    tbody.innerHTML = '';
                    for (const row of d.results) {
                        const expCol = row.expected === 'ALLOW' ? '#22c55e' : '#ef4444';
                        const gotTxt = row.reachable ? '0% loss (REACHABLE)' : '100% loss (BLOCKED)';
                        const badge = row.ok ? '<span class="badge-pass">PASS</span>' : '<span class="badge-fail">FAIL</span>';
                        tbody.innerHTML += `<tr>
                            <td><b>${row.src}</b> -&gt; <b>${row.dst}</b><br><span style="font-size:11px;color:#94a3b8;">${row.note}</span></td>
                            <td style="color:${expCol};font-weight:700;">${row.expected}</td>
                            <td>${gotTxt}</td>
                            <td>${badge}</td>
                        </tr>`;
                    }
                }
            } catch (e) {
                sum.style.color = '#ef4444';
                sum.innerText = 'Error: ' + e;
            }
            btn.disabled = false;
            btn.innerText = 'Run Isolation Test';
        }

        async function runQos() {
            const btn = document.getElementById('btnQos');
            const note = document.getElementById('qosNote');
            btn.disabled = true;
            btn.innerText = 'Measuring (5s)...';
            note.innerText = 'Sending simultaneous 80 Mbps UDP camera flood + Staff TCP stream across bottleneck d2->a4...';
            try {
                const res = await fetch('/api/demo/qos', {method: 'POST'});
                const d = await res.json();
                if (!res.ok) {
                    note.innerText = d.error || 'QoS test failed';
                } else {
                    document.getElementById('qosCamVal').innerText = `${d.camera_mbps.toFixed(2)} Mbps (Capped)`;
                    document.getElementById('qosStfVal').innerText = `${d.staff_mbps.toFixed(2)} Mbps (Protected)`;
                    document.getElementById('qosCamBar').style.width = `${Math.min(100, d.camera_mbps)}%`;
                    document.getElementById('qosStfBar').style.width = `${Math.min(100, d.staff_mbps)}%`;
                    note.innerText = `Result: Camera capped via Meter 5 + Q3; Staff TCP protected at ${d.staff_mbps.toFixed(2)} Mbps (${d.ratio.toFixed(1)}x higher than camera).`;
                }
            } catch (e) {
                note.innerText = 'Error: ' + e;
            }
            btn.disabled = false;
            btn.innerText = 'Run 5s QoS Test';
        }

        async function runCustomPing() {
            const btn = document.getElementById('btnPing');
            const sum = document.getElementById('pingSummary');
            const out = document.getElementById('pingOut');
            const src = document.getElementById('pingSrc').value;
            const dst = document.getElementById('pingDst').value;
            btn.disabled = true;
            sum.innerText = `Pinging ${src} -> ${dst}...`;
            sum.style.color = '#f59e0b';
            try {
                const res = await fetch('/api/demo/ping', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({src, dst})
                });
                const d = await res.json();
                if (!res.ok) {
                    sum.style.color = '#ef4444';
                    sum.innerText = d.error || 'Ping failed';
                    out.textContent = d.error || '';
                } else {
                    sum.style.color = d.reachable ? '#22c55e' : '#ef4444';
                    sum.innerText = `${src} -> ${dst} (${d.dst_ip}) | Policy: ${d.policy_expected} | Got: ${d.reachable ? 'REACHABLE' : 'BLOCKED'} (${d.packet_loss_pct}% loss)`;
                    out.textContent = d.raw || '(No response)';
                }
            } catch (e) {
                sum.style.color = '#ef4444';
                sum.innerText = 'Error: ' + e;
            }
            btn.disabled = false;
        }

        async function inspectOvs() {
            const sw = document.getElementById('ovsSwitch').value;
            const fBox = document.getElementById('ovsFlows');
            const mBox = document.getElementById('ovsMeters');
            fBox.textContent = `Reading OpenFlow 1.3 flows from ${sw}...`;
            mBox.textContent = `Reading meters from ${sw}...`;
            try {
                const res = await fetch(`/api/demo/ovs/${encodeURIComponent(sw)}`);
                const d = await res.json();
                if (!res.ok) {
                    fBox.textContent = d.error || 'Error';
                    mBox.textContent = '';
                } else {
                    fBox.textContent = d.flows || '(Empty)';
                    mBox.textContent = d.meters || '(No meters)';
                }
            } catch (e) {
                fBox.textContent = 'Error: ' + e;
            }
        }

        async function applyLivePolicy() {
            const payload = {
                from: document.getElementById('fromSlice').value,
                to: document.getElementById('toSlice').value,
                action: document.getElementById('policyAction').value
            };
            const res = await fetch('/api/policies', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify(payload)
            });
            if (res.ok) {
                const msg = document.getElementById('policyMsg');
                msg.innerText = `Applied: ${payload.from} -> ${payload.to} (${payload.action.toUpperCase()})`;
                setTimeout(() => { msg.innerText = ''; }, 3000);
                loadData();
            }
        }

        async function toggleExam() {
            await fetch('/api/exam_mode', {method: 'POST'});
            loadData();
        }

        loadData();
        setInterval(loadData, 4000);
    </script>
</body>
</html>"""

@flask_app.route('/')
def dashboard():
    return render_template_string(DASHBOARD_HTML)

@flask_app.route('/api/slices')
def get_slices():
    if not controller_instance:
        return jsonify({})
    return jsonify({
        'campus': controller_instance.policy_data.get('campus', {}),
        'slices': controller_instance.slices,
        'exam_mode': controller_instance.exam_mode_active,
        'switches': list(controller_instance.datapaths.keys()),
        'links': len(controller_instance.topo_graph.edges()),
        'hosts': {ip: {'switch': f"S{v[0]}", 'port': v[1], 'slice': controller_instance.get_slice_for_ip(ip)}
                  for ip, v in controller_instance.hosts.items()}
    })

@flask_app.route('/api/policies', methods=['GET', 'POST'])
def handle_policies():
    if not controller_instance:
        return jsonify([])
    if request.method == 'POST':
        new_rule = request.get_json(silent=True) or {}
        if 'from' in new_rule and 'to' in new_rule and 'action' in new_rule:
            controller_instance.add_dynamic_policy(new_rule)
            return jsonify({'status': 'applied', 'rule': new_rule})
        return jsonify({'error': 'Invalid policy payload'}), 400
    return jsonify(controller_instance.policy_data.get('access_policies', []))

@flask_app.route('/api/exam_mode', methods=['POST'])
def toggle_exam():
    if not controller_instance:
        return jsonify({'error': 'Controller not ready'}), 500
    body = request.get_json(silent=True)
    if body is not None and 'active' in body:
        new_state = controller_instance.set_exam_mode(body['active'])
    else:
        new_state = controller_instance.set_exam_mode(not controller_instance.exam_mode_active)
    return jsonify({'exam_mode': new_state, 'message': 'Exam mode toggled successfully'})

@flask_app.route('/api/policy_conflicts')
def get_policy_conflicts():
    """Return automated static validation and conflict-detection report."""
    if not controller_instance:
        return jsonify({'valid': False, 'error_count': 1, 'warning_count': 0, 'issues': []})
    return jsonify(validate_policies(controller_instance.policy_data))

@flask_app.route('/api/demo/status')
def demo_status():
    return jsonify({
        'topology_running': _is_topo_running(),
        'exam_mode': controller_instance.exam_mode_active if controller_instance else False,
        'hosts': [{'name': n, 'ip': ip, 'slice': sl} for n, ip, sl in HOST_LIST],
        'switches': ALLOWED_SWITCHES,
    })

@flask_app.route('/api/demo/topology', methods=['POST'])
def demo_topology():
    body = request.get_json(silent=True) or {}
    action = body.get('action', '')
    if action not in ('start', 'stop'):
        return jsonify({'error': 'Invalid action'}), 400

    if action == 'stop':
        _cleanup_mininet_keep_controller()
        if controller_instance:
            controller_instance.topo_graph.clear()
            controller_instance.datapaths.clear()
        return jsonify({'status': 'stopped', 'topology_running': False, 'message': 'Topology stopped cleanly (controller kept active).'})

    if _is_topo_running():
        return jsonify({'status': 'already_running', 'topology_running': True, 'message': f'Topology is already running (11 switches, {len(HOST_LIST)} hosts).'})

    _cleanup_mininet_keep_controller()
    if controller_instance:
        controller_instance.topo_graph.clear()
        controller_instance.datapaths.clear()
    launch_cmd = f"tail -f /dev/null | python3 {TOPO_SCRIPT} > /tmp/campus_topo.log 2>&1"
    subprocess.Popen(
        ['sudo', 'bash', '-c', launch_cmd],
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    for _ in range(30):
        eventlet.sleep(0.5)
        if _is_topo_running():
            eventlet.sleep(5.0)
            return jsonify({'status': 'started', 'topology_running': True, 'message': f'HNU Campus Topology started (11 switches, {len(HOST_LIST)} hosts, OVS linux-htb queues active).'})
    return jsonify({'error': 'Topology startup timed out. Check /tmp/campus_topo.log'}), 500

@flask_app.route('/api/demo/ping', methods=['POST'])
def demo_ping():
    if not _is_topo_running():
        return jsonify({'error': 'Campus topology is not running. Click "Start Topology" first.'}), 400
    body = request.get_json(silent=True) or {}
    src = body.get('src', '')
    dst = body.get('dst', '')
    if src not in HOST_MAP or dst not in HOST_MAP:
        return jsonify({'error': 'Unknown host selection.'}), 400
    src_ip, _ = HOST_MAP[src]
    dst_ip, _ = HOST_MAP[dst]
    allowed = True
    if controller_instance:
        allowed, _ = controller_instance._check_traffic_policy(src_ip, dst_ip)
    rc, out, err = _host_exec(src, ['ping', '-c', '2', '-W', '1', dst_ip], timeout=10)
    loss_pct = 100
    m = re.search(r'(\d+(?:\.\d+)?)%\s+packet loss', out)
    if m:
        loss_pct = int(float(m.group(1)))
    return jsonify({
        'src': src, 'src_ip': src_ip, 'dst': dst, 'dst_ip': dst_ip,
        'reachable': (rc == 0),
        'packet_loss_pct': loss_pct,
        'policy_expected': 'ALLOW' if allowed else 'BLOCK',
        'raw': (out + err).strip(),
    })

@flask_app.route('/api/demo/isolation', methods=['POST'])
def demo_isolation():
    if not _is_topo_running():
        return jsonify({'error': 'Campus topology is not running. Click "Start Topology" first.'}), 400
    cases = [
        ('stf_dean', 'srv_admin', 'Staff -> Admin'),
        ('stf_dean', 'srv_web',   'Staff -> Web Portal'),
        ('stud1',    'srv_web',   'Exception Pri-100/110'),
        ('stud1',    'srv_admin', 'ACL Block (Pri-80)'),
        ('stud1',    'srv_db',    'ACL Block (Pri-80)'),
        ('stud1',    'stf_dean',  'Dynamic Student->Staff Policy'),
        ('stud1',    'cam_gate',  'ACL Block (Pri-80)'),
        ('cam_gate', 'stud1',     'ACL Block (Pri-80)'),
        ('lab1',     'srv_web',   'Exam Mode Dependent (Pri-150)'),
        ('guest1',   'srv_web',   'Guest Web Exception (Pri-100/110)'),
        ('guest1',   'srv_admin', 'Guest Restricted Block (Pri-80)'),
    ]
    results = []
    passed = 0
    for src, dst, note in cases:
        src_ip, _ = HOST_MAP[src]
        dst_ip, _ = HOST_MAP[dst]
        allowed = True
        if controller_instance:
            allowed, _ = controller_instance._check_traffic_policy(src_ip, dst_ip)
        rc, _, _ = _host_exec(src, ['ping', '-c', '1', '-W', '1', dst_ip], timeout=6)
        reachable = (rc == 0)
        ok = (reachable == allowed)
        if ok:
            passed += 1
        results.append({
            'src': src, 'dst': dst, 'dst_ip': dst_ip,
            'expected': 'ALLOW' if allowed else 'BLOCK',
            'reachable': reachable,
            'ok': ok,
            'note': note,
        })
    return jsonify({
        'passed': passed,
        'total': len(cases),
        'pass_rate': round((passed / len(cases)) * 100.0, 1),
        'exam_mode': controller_instance.exam_mode_active if controller_instance else False,
        'results': results,
    })

@flask_app.route('/api/demo/qos', methods=['POST'])
def demo_qos():
    global qos_busy
    if not _is_topo_running():
        return jsonify({'error': 'Campus topology is not running. Click "Start Topology" first.'}), 400
    if qos_busy:
        return jsonify({'error': 'A QoS test is already running. Please wait.'}), 409
    qos_busy = True
    try:
        _run_cmd_nb(['sudo', 'pkill', '-x', 'iperf3'], timeout=5)
        eventlet.sleep(0.2)
        _host_exec('cam_gate', ['ping', '-c', '1', '-W', '1', '10.0.10.2'], timeout=5)
        _host_exec('stf_dean', ['ping', '-c', '1', '-W', '1', '10.0.10.1'], timeout=5)
        eventlet.sleep(0.2)
        _host_exec('srv_web', ['iperf3', '-s', '-D', '-p', '5201'], timeout=5)
        _host_exec('srv_admin', ['iperf3', '-s', '-D', '-p', '5202'], timeout=5)
        eventlet.sleep(0.4)
        pid_cam = _get_host_pid('cam_gate')
        pid_stf = _get_host_pid('stf_dean')
        with tempfile.TemporaryFile(mode='w+b') as f_cam, tempfile.TemporaryFile(mode='w+b') as f_stf:
            p_stf = subprocess.Popen(
                ['sudo', 'mnexec', '-a', str(pid_stf), 'iperf3', '-c', '10.0.10.1', '-p', '5202', '-t', '5', '-J'],
                stdout=f_stf, stderr=subprocess.DEVNULL
            )
            p_cam = subprocess.Popen(
                ['sudo', 'mnexec', '-a', str(pid_cam), 'iperf3', '-c', '10.0.10.2', '-p', '5201', '-u', '-b', '80M', '-t', '5', '-J'],
                stdout=f_cam, stderr=subprocess.DEVNULL
            )
            deadline = time.time() + 20
            while (p_cam.poll() is None or p_stf.poll() is None) and time.time() < deadline:
                eventlet.sleep(0.25)
            for p in (p_cam, p_stf):
                if p.poll() is None:
                    p.kill()
                    p.wait()
            f_cam.seek(0)
            f_stf.seek(0)
            cam_json = json.loads(f_cam.read().decode(errors='replace'))
            stf_json = json.loads(f_stf.read().decode(errors='replace'))
        if 'error' in cam_json or 'error' in stf_json:
            return jsonify({'error': cam_json.get('error') or stf_json.get('error')}), 500
        cam_sum = cam_json['end']['sum']
        cam_mbps = (cam_sum['bits_per_second'] * (1.0 - cam_sum.get('lost_percent', 0.0) / 100.0)) / 1e6
        stf_mbps = stf_json['end']['sum_received']['bits_per_second'] / 1e6
        ratio = (stf_mbps / cam_mbps) if cam_mbps > 0.01 else 0.0
        return jsonify({
            'camera_mbps': round(cam_mbps, 2),
            'staff_mbps': round(stf_mbps, 2),
            'ratio': round(ratio, 2),
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500
    finally:
        _run_cmd_nb(['sudo', 'pkill', '-x', 'iperf3'], timeout=5)
        qos_busy = False

@flask_app.route('/api/demo/ovs/<sw_name>')
def demo_ovs(sw_name):
    if sw_name not in ALLOWED_SWITCHES:
        return jsonify({'error': 'Invalid switch name'}), 400
    if not _is_topo_running():
        return jsonify({'error': 'Campus topology is not running. Click "Start Topology" first.'}), 400
    _, f_out, f_err = _run_cmd_nb(['sudo', 'ovs-ofctl', '-O', 'OpenFlow13', 'dump-flows', sw_name], timeout=8)
    _, m_out, m_err = _run_cmd_nb(['sudo', 'ovs-ofctl', '-O', 'OpenFlow13', 'dump-meters', sw_name], timeout=8)
    return jsonify({
        'switch': sw_name,
        'flows': (f_out or f_err).strip(),
        'meters': (m_out or m_err).strip(),
    })

class CampusSlicingController(app_manager.RyuApp):
    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]

    def __init__(self, *args, **kwargs):
        super(CampusSlicingController, self).__init__(*args, **kwargs)
        global controller_instance
        controller_instance = self

        self.topo_graph = nx.DiGraph()
        self.datapaths = {}
        self.hosts = dict(PREDEFINED_HOSTS)
        self.arp_table = {ip: v[2] for ip, v in PREDEFINED_HOSTS.items()}

        self.policy_data = {}
        self.slices = {}
        self.exam_mode_active = False
        self.load_policy()

        eventlet.spawn(wsgi.server, eventlet.listen(('0.0.0.0', 8080)), flask_app, log_output=False)
        self.logger.info("[Campus-SDN] Controller & Flask Dashboard running on port 8080.")

    def load_policy(self):
        """Load YAML slicing policy and run static conflict detection."""
        if os.path.exists(POLICY_FILE_PATH):
            with open(POLICY_FILE_PATH, 'r') as f:
                self.policy_data = yaml.safe_load(f)
                self.slices = self.policy_data.get('slices', {})
                exam_cfg = self.policy_data.get('time_based_rules', {}).get('exam_mode', {})
                self.exam_mode_active = exam_cfg.get('active', False)
                self.logger.info(f"[Campus-SDN] Loaded YAML policy with {len(self.slices)} slices.")
                report = validate_policies(self.policy_data)
                if report['valid'] and report['warning_count'] == 0:
                    self.logger.info("[Campus-Policy] Conflict validator passed (0 errors, 0 warnings).")
                else:
                    for issue in report['issues']:
                        self.logger.warning(f"[Campus-Policy {issue['severity'].upper()}] {issue['message']}")
        else:
            self.logger.error(f"[Campus-SDN] Policy file not found at {POLICY_FILE_PATH}")

    def get_slice_for_ip(self, ip_str):
        try:
            ip_obj = ipaddress.ip_address(ip_str)
            for slice_name, info in self.slices.items():
                subnet = ipaddress.ip_network(info['subnet'], strict=False)
                if ip_obj in subnet:
                    return slice_name
        except Exception:
            pass
        return None

    @set_ev_cls(ofp_event.EventOFPSwitchFeatures, CONFIG_DISPATCHER)
    def switch_features_handler(self, ev):
        datapath = ev.msg.datapath
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        dpid = datapath.id

        self.datapaths[dpid] = datapath
        self.topo_graph.add_node(dpid)

        match = parser.OFPMatch()
        actions = [parser.OFPActionOutput(ofproto.OFPP_CONTROLLER, ofproto.OFPCML_NO_BUFFER)]
        self.add_flow(datapath, priority=0, match=match, actions=actions)

        self._setup_slice_meters(datapath)
        self._apply_slicing_acls(datapath)
        self.logger.info(f"[Campus-SDN] Switch S{dpid} configured.")

    def _setup_slice_meters(self, datapath):
        parser = datapath.ofproto_parser
        ofproto = datapath.ofproto

        for slice_name, slice_info in self.slices.items():
            meter_id = slice_info.get('id', 1)
            rate_kbps = slice_info.get('bandwidth_mbps', 10) * 1000
            burst_kbps = max(128, rate_kbps // 20)

            del_mod = parser.OFPMeterMod(
                datapath=datapath,
                command=ofproto.OFPMC_DELETE,
                flags=0,
                meter_id=meter_id,
                bands=[]
            )
            try:
                datapath.send_msg(del_mod)
            except Exception:
                pass

            bands = [parser.OFPMeterBandDrop(rate=rate_kbps, burst_size=burst_kbps)]
            meter_mod = parser.OFPMeterMod(
                datapath=datapath,
                command=ofproto.OFPMC_ADD,
                flags=ofproto.OFPMF_KBPS | ofproto.OFPMF_BURST,
                meter_id=meter_id,
                bands=bands
            )
            try:
                datapath.send_msg(meter_mod)
            except Exception:
                pass

    def _apply_slicing_acls(self, datapath):
        parser = datapath.ofproto_parser
        ofproto = datapath.ofproto
        policies = self.policy_data.get('access_policies', [])

        for rule in policies:
            src_slice = rule.get('from')
            dst_slice = rule.get('to')
            action = rule.get('action')

            if src_slice not in self.slices or dst_slice not in self.slices:
                continue

            src_sub = self.slices[src_slice]['subnet']
            dst_sub = self.slices[dst_slice]['subnet']

            for exc in rule.get('exceptions', []):
                if exc.get('action') == 'allow' and exc.get('dst_ip'):
                    exc_match = parser.OFPMatch(
                        eth_type=ether_types.ETH_TYPE_IP,
                        ipv4_src=(src_sub.split('/')[0], '255.255.255.0'),
                        ipv4_dst=exc.get('dst_ip')
                    )
                    exc_actions = [parser.OFPActionOutput(ofproto.OFPP_CONTROLLER, ofproto.OFPCML_NO_BUFFER)]
                    self.add_flow(datapath, priority=100, match=exc_match, actions=exc_actions)

            if action == 'block':
                match = parser.OFPMatch(
                    eth_type=ether_types.ETH_TYPE_IP,
                    ipv4_src=(src_sub.split('/')[0], '255.255.255.0'),
                    ipv4_dst=(dst_sub.split('/')[0], '255.255.255.0')
                )
                self.add_flow(datapath, priority=80, match=match, actions=[])

        self._update_exam_mode_rules(datapath)

    def add_dynamic_policy(self, rule):
        src_slice = rule.get('from')
        dst_slice = rule.get('to')
        action = rule.get('action')
        if src_slice not in self.slices or dst_slice not in self.slices:
            return

        policies = self.policy_data.setdefault('access_policies', [])

        self.policy_data['access_policies'] = [
            r for r in policies if not (r.get('from') == src_slice and r.get('to') == dst_slice)
        ]
        self.policy_data['access_policies'].append(rule)

        src_sub = self.slices[src_slice]['subnet'].split('/')[0]
        dst_sub = self.slices[dst_slice]['subnet'].split('/')[0]

        for dp in self.datapaths.values():
            parser = dp.ofproto_parser
            ofproto = dp.ofproto
            match_sub = parser.OFPMatch(
                eth_type=ether_types.ETH_TYPE_IP,
                ipv4_src=(src_sub, '255.255.255.0'),
                ipv4_dst=(dst_sub, '255.255.255.0')
            )
            if action == 'allow':

                mod = parser.OFPFlowMod(
                    datapath=dp,
                    command=ofproto.OFPFC_DELETE,
                    match=match_sub,
                    out_port=ofproto.OFPP_ANY,
                    out_group=ofproto.OFPG_ANY
                )
                dp.send_msg(mod)
            else:

                mod = parser.OFPFlowMod(
                    datapath=dp,
                    command=ofproto.OFPFC_DELETE,
                    match=match_sub,
                    out_port=ofproto.OFPP_ANY,
                    out_group=ofproto.OFPG_ANY
                )
                dp.send_msg(mod)
            self._apply_slicing_acls(dp)

        self.logger.info(f"[Campus-SDN] Live policy updated: {src_slice} -> {dst_slice} = {action}")

    def _update_exam_mode_rules(self, datapath):
        parser = datapath.ofproto_parser
        ofproto = datapath.ofproto
        labs_subnet = self.slices.get('labs', {}).get('subnet', '10.0.40.0/24')

        for slice_name, slice_info in self.slices.items():
            if slice_name == 'labs':
                continue
            dst_sub = slice_info['subnet']
            match = parser.OFPMatch(
                eth_type=ether_types.ETH_TYPE_IP,
                ipv4_src=(labs_subnet.split('/')[0], '255.255.255.0'),
                ipv4_dst=(dst_sub.split('/')[0], '255.255.255.0')
            )
            if self.exam_mode_active:
                self.add_flow(datapath, priority=150, match=match, actions=[])
            else:
                mod = parser.OFPFlowMod(
                    datapath=datapath,
                    command=ofproto.OFPFC_DELETE_STRICT,
                    priority=150,
                    match=match,
                    out_port=ofproto.OFPP_ANY,
                    out_group=ofproto.OFPG_ANY
                )
                datapath.send_msg(mod)

        state_str = "ACTIVE" if self.exam_mode_active else "INACTIVE"
        self.logger.info(f"[Campus-SDN] Exam Mode {state_str} on S{datapath.id}.")

    def set_exam_mode(self, active_state):
        self.exam_mode_active = bool(active_state)
        for dp in self.datapaths.values():
            self._update_exam_mode_rules(dp)
        return self.exam_mode_active

    @set_ev_cls(topo_event.EventSwitchEnter)
    def switch_enter_handler(self, ev):
        dpid = ev.switch.dp.id
        self.datapaths[dpid] = ev.switch.dp
        self.topo_graph.add_node(dpid)

    @set_ev_cls(topo_event.EventLinkAdd)
    def link_add_handler(self, ev):
        src = ev.link.src
        dst = ev.link.dst
        self.topo_graph.add_edge(src.dpid, dst.dpid, port=src.port_no)
        self.logger.info(f"[Campus-SDN] LLDP Link: S{src.dpid} (port {src.port_no}) -> S{dst.dpid}")

    @set_ev_cls(topo_event.EventLinkDelete)
    def link_delete_handler(self, ev):
        src = ev.link.src
        dst = ev.link.dst
        if self.topo_graph.has_edge(src.dpid, dst.dpid):
            self.topo_graph.remove_edge(src.dpid, dst.dpid)

    @set_ev_cls(ofp_event.EventOFPPacketIn, MAIN_DISPATCHER)
    def packet_in_handler(self, ev):
        msg = ev.msg
        datapath = msg.datapath
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        in_port = msg.match['in_port']

        pkt = packet.Packet(msg.data)
        eth = pkt.get_protocol(ethernet.ethernet)

        if not eth or eth.ethertype == ether_types.ETH_TYPE_LLDP:
            return

        src_mac = eth.src
        dpid = datapath.id
        is_switch_port = any(d.get('port') == in_port for _, _, d in self.topo_graph.edges(dpid, data=True))

        # Never overwrite known campus host locations during transient LLDP discovery
        arp_pkt = pkt.get_protocol(arp.arp)
        if arp_pkt:
            if not is_switch_port and arp_pkt.src_ip not in PREDEFINED_HOSTS:
                self.hosts[arp_pkt.src_ip] = (dpid, in_port, src_mac)
            self._handle_arp(datapath, in_port, pkt, arp_pkt)
            return

        ip_pkt = pkt.get_protocol(ipv4.ipv4)
        if ip_pkt:
            src_ip = ip_pkt.src
            dst_ip = ip_pkt.dst
            if not is_switch_port and src_ip not in PREDEFINED_HOSTS:
                self.hosts[src_ip] = (dpid, in_port, src_mac)

            allowed, is_exception = self._check_traffic_policy(src_ip, dst_ip)
            if not allowed:
                self.logger.warning(f"[Campus-ACL DROP] Forbidden: {src_ip} -> {dst_ip}")
                return

            if dst_ip in self.hosts:
                dst_dpid, dst_port, _ = self.hosts[dst_ip]
                flow_prio = 110 if is_exception else 20
                self._route_shortest_path(src_ip, dst_ip, dpid, dst_dpid, dst_port, msg, priority=flow_prio)
                return

        actions = [parser.OFPActionOutput(ofproto.OFPP_FLOOD)]
        out = parser.OFPPacketOut(datapath=datapath, buffer_id=msg.buffer_id,
                                  in_port=in_port, actions=actions, data=msg.data)
        datapath.send_msg(out)

    def _check_traffic_policy(self, src_ip, dst_ip):

        src_slice = self.get_slice_for_ip(src_ip)
        dst_slice = self.get_slice_for_ip(dst_ip)

        if src_slice and dst_slice and src_slice == dst_slice:
            return True, False

        if self.exam_mode_active and src_slice == 'labs' and dst_slice != 'labs':
            return False, False

        for rule in self.policy_data.get('access_policies', []):
            if rule.get('from') == src_slice and rule.get('to') == dst_slice:
                for exc in rule.get('exceptions', []):
                    if exc.get('dst_ip') == dst_ip:
                        return (exc.get('action') == 'allow'), True
                return (rule.get('action') == 'allow'), False

        return True, False

    def _is_traffic_allowed(self, src_ip, dst_ip):
        allowed, _ = self._check_traffic_policy(src_ip, dst_ip)
        return allowed

    def _handle_arp(self, datapath, in_port, pkt, arp_pkt):

        target_ip = arp_pkt.dst_ip
        src_ip = arp_pkt.src_ip

        if not self._is_traffic_allowed(src_ip, target_ip):
            return

        if target_ip in self.hosts:
            target_mac = self.hosts[target_ip][2]
            reply_pkt = packet.Packet()
            reply_pkt.add_protocol(ethernet.ethernet(
                ethertype=ether_types.ETH_TYPE_ARP,
                dst=arp_pkt.src_mac,
                src=target_mac
            ))
            reply_pkt.add_protocol(arp.arp(
                opcode=arp.ARP_REPLY,
                src_mac=target_mac,
                src_ip=target_ip,
                dst_mac=arp_pkt.src_mac,
                dst_ip=src_ip
            ))
            reply_pkt.serialize()

            actions = [datapath.ofproto_parser.OFPActionOutput(in_port)]
            out = datapath.ofproto_parser.OFPPacketOut(
                datapath=datapath, buffer_id=datapath.ofproto.OFP_NO_BUFFER,
                in_port=datapath.ofproto.OFPP_CONTROLLER, actions=actions, data=reply_pkt.data
            )
            datapath.send_msg(out)
            return

        actions = [datapath.ofproto_parser.OFPActionOutput(datapath.ofproto.OFPP_FLOOD)]
        out = datapath.ofproto_parser.OFPPacketOut(
            datapath=datapath, buffer_id=datapath.ofproto.OFP_NO_BUFFER,
            in_port=in_port, actions=actions, data=pkt.data
        )
        datapath.send_msg(out)

    def _route_shortest_path(self, src_ip, dst_ip, src_dpid, dst_dpid, dst_port, msg, priority=20):
        """Install Dijkstra rules egress-to-ingress with metering only at source access switch."""
        try:
            path = nx.shortest_path(self.topo_graph, source=src_dpid, target=dst_dpid)
        except Exception:
            self.logger.warning(f"[Campus-Routing] No path from S{src_dpid} to S{dst_dpid}")
            return

        src_slice = self.get_slice_for_ip(src_ip)
        meter_id = self.slices.get(src_slice, {}).get('id', 1) if src_slice else 1
        queue_id = self.slices.get(src_slice, {}).get('queue_id', 2) if src_slice else 2
        src_host_dpid = self.hosts[src_ip][0] if src_ip in self.hosts else src_dpid

        for i in reversed(range(len(path))):
            curr_dpid = path[i]
            dp = self.datapaths[curr_dpid]
            parser = dp.ofproto_parser

            out_port = dst_port if i == len(path) - 1 else self.topo_graph[curr_dpid][path[i + 1]]['port']
            match = parser.OFPMatch(eth_type=ether_types.ETH_TYPE_IP, ipv4_src=src_ip, ipv4_dst=dst_ip)
            actions = []
            if curr_dpid >= 0x10:
                actions.append(parser.OFPActionSetQueue(queue_id))
            actions.append(parser.OFPActionOutput(out_port))

            if curr_dpid == src_host_dpid:
                inst = [
                    parser.OFPInstructionMeter(meter_id),
                    parser.OFPInstructionActions(dp.ofproto.OFPIT_APPLY_ACTIONS, actions)
                ]
                mod = parser.OFPFlowMod(datapath=dp, priority=priority, match=match, instructions=inst, idle_timeout=30)
                dp.send_msg(mod)
            else:
                self.add_flow(dp, priority=priority, match=match, actions=actions, idle_timeout=30)

        first_dp = self.datapaths[src_dpid]
        out_port = dst_port if len(path) == 1 else self.topo_graph[src_dpid][path[1]]['port']
        first_actions = []
        if src_dpid >= 0x10:
            first_actions.append(first_dp.ofproto_parser.OFPActionSetQueue(queue_id))
        first_actions.append(first_dp.ofproto_parser.OFPActionOutput(out_port))
        out = first_dp.ofproto_parser.OFPPacketOut(
            datapath=first_dp, buffer_id=msg.buffer_id,
            in_port=msg.match['in_port'], actions=first_actions, data=msg.data
        )
        first_dp.send_msg(out)

    def add_flow(self, datapath, priority, match, actions, idle_timeout=0):
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        inst = [parser.OFPInstructionActions(ofproto.OFPIT_APPLY_ACTIONS, actions)]
        mod = parser.OFPFlowMod(datapath=datapath, priority=priority, match=match,
                                instructions=inst, idle_timeout=idle_timeout)
        datapath.send_msg(mod)
