#!/usr/bin/env python3
"""Common Core OpenFlow 1.3 controller: topology discovery, routing, monitoring, REST API."""

import json
import time
import networkx as nx
from webob import Response

try:
    from ryu.base import app_manager
    from ryu.controller import ofp_event
    from ryu.controller.handler import CONFIG_DISPATCHER, MAIN_DISPATCHER, set_ev_cls
    from ryu.ofproto import ofproto_v1_3
    from ryu.lib.packet import packet, ethernet, arp, ipv4, ether_types
    from ryu.lib import hub
    from ryu.topology import event as topo_event
    from ryu.topology.api import get_switch, get_link
    from ryu.app.wsgi import ControllerBase, WSGIApplication, route
except ImportError:
    from os_ken.base import app_manager
    from os_ken.controller import ofp_event
    from os_ken.controller.handler import CONFIG_DISPATCHER, MAIN_DISPATCHER, set_ev_cls
    from os_ken.ofproto import ofproto_v1_3
    from os_ken.lib.packet import packet, ethernet, arp, ipv4, ether_types
    from os_ken.lib import hub
    from os_ken.topology import event as topo_event
    from os_ken.topology.api import get_switch, get_link
    from os_ken.app.wsgi import ControllerBase, WSGIApplication, route

REST_INSTANCE_NAME = 'sdn_rest_api_app'
POLL_INTERVAL = 3          # Seconds between port/flow stats requests
LINK_CAPACITY_BPS = 100 * 10**6  # 100 Mbps reference link speed for utilization

class CommonCoreController(app_manager.RyuApp):
    """Base SDN controller implementing C1-C4 common core functions."""
    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]
    _CONTEXTS = {'wsgi': WSGIApplication}

    def __init__(self, *args, **kwargs):
        super(CommonCoreController, self).__init__(*args, **kwargs)
        wsgi = kwargs['wsgi']
        wsgi.register(RestApiController, {REST_INSTANCE_NAME: self})

        # Network state learned via OpenFlow events and LLDP discovery
        self.topo_graph = nx.DiGraph()
        self.datapaths = {}
        self.hosts = {}
        self.arp_table = {}

        # Telemetry caches updated by periodic stats replies
        self.port_stats = {}
        self.link_utilization = {}
        self.flow_stats = {}

        self.monitor_thread = hub.spawn(self._monitor_loop)
        self.logger.info("[CommonCore] Controller Initialized successfully.")

    @set_ev_cls(ofp_event.EventOFPSwitchFeatures, CONFIG_DISPATCHER)
    def switch_features_handler(self, ev):
        """Install priority-0 table-miss flow so unmatched packets go to the controller."""
        datapath = ev.msg.datapath
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        dpid = datapath.id

        self.datapaths[dpid] = datapath
        self.topo_graph.add_node(dpid)

        match = parser.OFPMatch()
        actions = [parser.OFPActionOutput(ofproto.OFPP_CONTROLLER, ofproto.OFPCML_NO_BUFFER)]
        self.add_flow(datapath, priority=0, match=match, actions=actions)
        self.logger.info(f"[C1] Switch S{dpid} connected. Table-miss entry installed.")

    def add_flow(self, datapath, priority, match, actions, buffer_id=None, idle_timeout=0, hard_timeout=0):
        """Send an OpenFlow 1.3 FlowMod with Apply-Actions instructions."""
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser

        inst = [parser.OFPInstructionActions(ofproto.OFPIT_APPLY_ACTIONS, actions)]
        if buffer_id is not None and buffer_id != ofproto.OFP_NO_BUFFER:
            mod = parser.OFPFlowMod(
                datapath=datapath, buffer_id=buffer_id, priority=priority,
                match=match, instructions=inst, idle_timeout=idle_timeout,
                hard_timeout=hard_timeout
            )
        else:
            mod = parser.OFPFlowMod(
                datapath=datapath, priority=priority, match=match,
                instructions=inst, idle_timeout=idle_timeout,
                hard_timeout=hard_timeout
            )
        datapath.send_msg(mod)

    @set_ev_cls(topo_event.EventSwitchEnter)
    def switch_enter_handler(self, ev):
        dpid = ev.switch.dp.id
        self.datapaths[dpid] = ev.switch.dp
        self.topo_graph.add_node(dpid)
        self.logger.info(f"[C2] Switch S{dpid} added to topology graph.")

    @set_ev_cls(topo_event.EventSwitchLeave)
    def switch_leave_handler(self, ev):
        dpid = ev.switch.dp.id
        if dpid in self.datapaths:
            del self.datapaths[dpid]
        if self.topo_graph.has_node(dpid):
            self.topo_graph.remove_node(dpid)
        self.logger.info(f"[C2] Switch S{dpid} removed from topology graph.")

    @set_ev_cls(topo_event.EventLinkAdd)
    def link_add_handler(self, ev):
        src = ev.link.src
        dst = ev.link.dst

        self.topo_graph.add_edge(src.dpid, dst.dpid, port=src.port_no)
        self.logger.info(f"[C2] Link added: S{src.dpid} (port {src.port_no}) -> S{dst.dpid}")

    @set_ev_cls(topo_event.EventLinkDelete)
    def link_delete_handler(self, ev):
        src = ev.link.src
        dst = ev.link.dst
        if self.topo_graph.has_edge(src.dpid, dst.dpid):
            self.topo_graph.remove_edge(src.dpid, dst.dpid)
        self.logger.info(f"[C2] Link removed: S{src.dpid} -> S{dst.dpid}")

    @set_ev_cls(ofp_event.EventOFPPacketIn, MAIN_DISPATCHER)
    def packet_in_handler(self, ev):
        msg = ev.msg
        datapath = msg.datapath
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        in_port = msg.match['in_port']

        pkt = packet.Packet(msg.data)
        eth = pkt.get_protocol(ethernet.ethernet)

        # Ignore LLDP frames used internally by Ryu topology discovery
        if not eth or eth.ethertype == ether_types.ETH_TYPE_LLDP:
            return

        src_mac = eth.src
        dst_mac = eth.dst
        dpid = datapath.id

        # Only learn host locations on edge ports, never on inter-switch links
        is_inter_switch = False
        for _, _, data in self.topo_graph.edges(dpid, data=True):
            if data.get('port') == in_port:
                is_inter_switch = True
                break

        if not is_inter_switch:
            self.hosts[src_mac] = (dpid, in_port)

        arp_pkt = pkt.get_protocol(arp.arp)
        if arp_pkt:
            self.arp_table[arp_pkt.src_ip] = src_mac
            self.hosts[arp_pkt.src_ip] = (dpid, in_port)
            self._handle_arp(datapath, in_port, pkt, arp_pkt)
            return

        ip_pkt = pkt.get_protocol(ipv4.ipv4)
        if ip_pkt:
            src_ip = ip_pkt.src
            dst_ip = ip_pkt.dst
            self.hosts[src_ip] = (dpid, in_port)

            if dst_ip in self.hosts:
                dst_dpid, dst_out_port = self.hosts[dst_ip]
                self._install_shortest_path(src_ip, dst_ip, dpid, dst_dpid, dst_out_port, msg)
                return

        actions = [parser.OFPActionOutput(ofproto.OFPP_FLOOD)]
        out = parser.OFPPacketOut(datapath=datapath, buffer_id=msg.buffer_id,
                                  in_port=in_port, actions=actions, data=msg.data)
        datapath.send_msg(out)

    def _handle_arp(self, datapath, in_port, pkt, arp_pkt):
        """Forward ARP directly when target is known, else flood edge ports only."""
        target_ip = arp_pkt.dst_ip
        if target_ip in self.hosts:

            dst_dpid, dst_port = self.hosts[target_ip]
            target_dp = self.datapaths.get(dst_dpid)
            if target_dp:
                actions = [target_dp.ofproto_parser.OFPActionOutput(dst_port)]
                out = target_dp.ofproto_parser.OFPPacketOut(
                    datapath=target_dp, buffer_id=target_dp.ofproto.OFP_NO_BUFFER,
                    in_port=target_dp.ofproto.OFPP_CONTROLLER, actions=actions, data=pkt.data
                )
                target_dp.send_msg(out)
                return

        # Edge-only flooding avoids broadcast loops across grid/redundant links

        for sw_dp in list(self.datapaths.values()):
            sw_parser = sw_dp.ofproto_parser
            for p in sw_dp.ports.values():
                if p.port_no <= sw_dp.ofproto.OFPP_MAX:
                    if sw_dp.id == datapath.id and p.port_no == in_port:
                        continue
                    is_switch_link = any(d.get('port') == p.port_no for _, _, d in self.topo_graph.edges(sw_dp.id, data=True))
                    if not is_switch_link:
                        actions = [sw_parser.OFPActionOutput(p.port_no)]
                        out = sw_parser.OFPPacketOut(
                            datapath=sw_dp,
                            buffer_id=sw_dp.ofproto.OFP_NO_BUFFER,
                            in_port=sw_dp.ofproto.OFPP_CONTROLLER,
                            actions=actions,
                            data=pkt.data
                        )
                        sw_dp.send_msg(out)

    def _install_shortest_path(self, src_ip, dst_ip, src_dpid, dst_dpid, dst_out_port, msg):
        """Compute hop-count shortest path and install destination-IP flow rules in reverse."""
        try:
            path = nx.shortest_path(self.topo_graph, source=src_dpid, target=dst_dpid)
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            self.logger.warning(f"[C3] No path found between S{src_dpid} and S{dst_dpid}")
            return

        self.logger.info(f"[C3] Routing {src_ip} -> {dst_ip} via path: {path}")

        for i in reversed(range(len(path))):
            current_dpid = path[i]
            dp = self.datapaths[current_dpid]
            parser = dp.ofproto_parser

            if i == len(path) - 1:

                out_port = dst_out_port
            else:
                next_dpid = path[i + 1]
                out_port = self.topo_graph[current_dpid][next_dpid]['port']

            match = parser.OFPMatch(eth_type=ether_types.ETH_TYPE_IP, ipv4_dst=dst_ip)
            actions = [parser.OFPActionOutput(out_port)]
            self.add_flow(dp, priority=10, match=match, actions=actions, idle_timeout=30)

        first_dp = self.datapaths[src_dpid]
        out_port = dst_out_port if len(path) == 1 else self.topo_graph[src_dpid][path[1]]['port']
        actions = [first_dp.ofproto_parser.OFPActionOutput(out_port)]
        out = first_dp.ofproto_parser.OFPPacketOut(
            datapath=first_dp, buffer_id=msg.buffer_id,
            in_port=msg.match['in_port'], actions=actions, data=msg.data
        )
        first_dp.send_msg(out)

    def _monitor_loop(self):
        """Periodically poll all connected switches for port and flow statistics."""
        while True:
            for dp in list(self.datapaths.values()):
                self._request_stats(dp)
            hub.sleep(POLL_INTERVAL)

    def _request_stats(self, datapath):
        parser = datapath.ofproto_parser

        req_port = parser.OFPPortStatsRequest(datapath, 0, datapath.ofproto.OFPP_ANY)
        datapath.send_msg(req_port)

        req_flow = parser.OFPFlowStatsRequest(datapath)
        datapath.send_msg(req_flow)

    @set_ev_cls(ofp_event.EventOFPPortStatsReply, MAIN_DISPATCHER)
    def port_stats_reply_handler(self, ev):
        """Compute per-link TX throughput and utilization % from consecutive byte deltas."""
        dpid = ev.msg.datapath.id
        now = time.time()

        for stat in ev.msg.body:
            port_no = stat.port_no
            if port_no > ev.msg.datapath.ofproto.OFPP_MAX:
                continue

            key = (dpid, port_no)
            if key in self.port_stats:
                prev = self.port_stats[key]
                delta_t = now - prev['time']
                delta_tx_bytes = stat.tx_bytes - prev['tx_bytes']

                if delta_t > 0:

                    rate_bps = (delta_tx_bytes * 8.0) / delta_t
                    utilization = (rate_bps / LINK_CAPACITY_BPS) * 100.0

                    for u, v, data in self.topo_graph.edges(dpid, data=True):
                        if data.get('port') == port_no:
                            self.link_utilization[f"S{u}->S{v}"] = {
                                "utilization_percent": round(max(0.0, utilization), 2),
                                "throughput_mbps": round(rate_bps / 10**6, 3),
                                "delta_tx_bytes": delta_tx_bytes
                            }

            self.port_stats[key] = {
                'tx_bytes': stat.tx_bytes,
                'rx_bytes': stat.rx_bytes,
                'time': now
            }

    @set_ev_cls(ofp_event.EventOFPFlowStatsReply, MAIN_DISPATCHER)
    def flow_stats_reply_handler(self, ev):
        dpid = ev.msg.datapath.id
        flows = []
        for stat in ev.msg.body:
            flows.append({
                'priority': stat.priority,
                'match': str(stat.match),
                'packet_count': stat.packet_count,
                'byte_count': stat.byte_count,
                'duration_sec': stat.duration_sec
            })
        self.flow_stats[f"S{dpid}"] = flows

class RestApiController(ControllerBase):
    """Lightweight read-only REST endpoints (/topology, /links, /flows)."""
    def __init__(self, req, link, data, **config):
        super(RestApiController, self).__init__(req, link, data, **config)
        self.app = data[REST_INSTANCE_NAME]

    @route('topology', '/topology', methods=['GET'])
    def get_topology(self, req, **kwargs):
        data = {
            'switches': list(self.app.datapaths.keys()),
            'links': [{'src': u, 'dst': v, 'port': d['port']} for u, v, d in self.app.topo_graph.edges(data=True)],
            'hosts': {str(k): {'switch': v[0], 'port': v[1]} for k, v in self.app.hosts.items()}
        }
        return Response(content_type='application/json', text=json.dumps(data, indent=2))

    @route('links', '/links', methods=['GET'])
    def get_links(self, req, **kwargs):
        return Response(content_type='application/json', text=json.dumps(self.app.link_utilization, indent=2))

    @route('flows', '/flows', methods=['GET'])
    def get_flows(self, req, **kwargs):
        return Response(content_type='application/json', text=json.dumps(self.app.flow_stats, indent=2))
