#!/usr/bin/env python3

import json
import os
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
}

flask_app = Flask(__name__)
controller_instance = None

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
    </style>
</head>
<body>
    <div class="header">
        <div>
            <h1>Helwan National University (HNU)</h1>
            <div class="subtitle">Smart Campus Network Slicing & QoS Management (Track 3)</div>
        </div>
        <div class="badge">OpenFlow 1.3 | Ryu Controller</div>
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
            </select>
        </label>
        <label>To Slice:
            <select id="toSlice">
                <option value="servers">servers</option>
                <option value="staff">staff</option>
                <option value="students">students</option>
                <option value="labs">labs</option>
                <option value="cameras">cameras</option>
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

    <h2 style="font-size: 20px; margin: 20px 0 14px 0; color: #38bdf8;">Inter-Slice Access Control Matrix (ACL)</h2>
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

    <script>
        async function loadData() {
            try {
                const [sliceRes, polRes] = await Promise.all([
                    fetch('/api/slices'),
                    fetch('/api/policies')
                ]);
                const data = await sliceRes.json();
                const policies = await polRes.json();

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

        if os.path.exists(POLICY_FILE_PATH):
            with open(POLICY_FILE_PATH, 'r') as f:
                self.policy_data = yaml.safe_load(f)
                self.slices = self.policy_data.get('slices', {})
                exam_cfg = self.policy_data.get('time_based_rules', {}).get('exam_mode', {})
                self.exam_mode_active = exam_cfg.get('active', False)
                self.logger.info(f"[Campus-SDN] Loaded YAML policy with {len(self.slices)} slices.")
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

        arp_pkt = pkt.get_protocol(arp.arp)
        if arp_pkt:
            if not is_switch_port:
                self.hosts[arp_pkt.src_ip] = (dpid, in_port, src_mac)
            self._handle_arp(datapath, in_port, pkt, arp_pkt)
            return

        ip_pkt = pkt.get_protocol(ipv4.ipv4)
        if ip_pkt:
            src_ip = ip_pkt.src
            dst_ip = ip_pkt.dst
            if not is_switch_port:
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
        try:
            path = nx.shortest_path(self.topo_graph, source=src_dpid, target=dst_dpid)
        except Exception:
            self.logger.warning(f"[Campus-Routing] No path from S{src_dpid} to S{dst_dpid}")
            return

        src_slice = self.get_slice_for_ip(src_ip)
        meter_id = self.slices.get(src_slice, {}).get('id', 1) if src_slice else 1
        queue_id = self.slices.get(src_slice, {}).get('queue_id', 2) if src_slice else 2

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

            if i == 0:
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
