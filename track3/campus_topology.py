#!/usr/bin/env python3
"""Three-tier HNU smart campus Mininet topology with OVS linux-htb queues."""

from mininet.topo import Topo
from mininet.net import Mininet
from mininet.node import RemoteController, OVSSwitch
from mininet.link import TCLink
from mininet.cli import CLI
from mininet.log import setLogLevel, info

class CampusSmartTopo(Topo):
    """Builds 2 core, 3 distribution, 6 access switches and 21 slice hosts (incl. guest1)."""

    def build(self):
        info('*** Creating Campus Core Layer (2 Switches)\n')
        c1 = self.addSwitch('c1', protocols='OpenFlow13', dpid='0000000000000001')
        c2 = self.addSwitch('c2', protocols='OpenFlow13', dpid='0000000000000002')

        info('*** Creating Campus Distribution Layer (3 Building Switches)\n')
        d1 = self.addSwitch('d1', protocols='OpenFlow13', dpid='0000000000000011')
        d2 = self.addSwitch('d2', protocols='OpenFlow13', dpid='0000000000000012')
        d3 = self.addSwitch('d3', protocols='OpenFlow13', dpid='0000000000000013')

        info('*** Creating Campus Access Layer (6 Switches)\n')
        a1 = self.addSwitch('a1', protocols='OpenFlow13', dpid='0000000000000021')
        a2 = self.addSwitch('a2', protocols='OpenFlow13', dpid='0000000000000022')
        a3 = self.addSwitch('a3', protocols='OpenFlow13', dpid='0000000000000023')
        a4 = self.addSwitch('a4', protocols='OpenFlow13', dpid='0000000000000024')
        a5 = self.addSwitch('a5', protocols='OpenFlow13', dpid='0000000000000025')
        a6 = self.addSwitch('a6', protocols='OpenFlow13', dpid='0000000000000026')

        self.addLink(c1, c2, cls=TCLink, bw=1000, delay='1ms')

        for dist_sw in [d1, d2, d3]:
            self.addLink(c1, dist_sw, cls=TCLink, bw=500, delay='1ms')
            self.addLink(c2, dist_sw, cls=TCLink, bw=500, delay='1ms')

        self.addLink(d1, a1, cls=TCLink, bw=100, delay='2ms')
        self.addLink(d1, a2, cls=TCLink, bw=100, delay='2ms')

        self.addLink(d2, a3, cls=TCLink, bw=100, delay='2ms')
        self.addLink(d2, a4, cls=TCLink, bw=100, delay='2ms')

        self.addLink(d3, a5, cls=TCLink, bw=100, delay='2ms')
        self.addLink(d3, a6, cls=TCLink, bw=100, delay='2ms')

        info('*** Adding Hosts across 5 Network Slices (20 Hosts)\n')

        h_srv_admin = self.addHost('srv_admin', ip='10.0.10.1/24', defaultRoute='dev srv_admin-eth0', mac='00:00:10:00:00:01')
        h_srv_web   = self.addHost('srv_web',   ip='10.0.10.2/24', defaultRoute='dev srv_web-eth0', mac='00:00:10:00:00:02')
        h_srv_db    = self.addHost('srv_db',    ip='10.0.10.3/24', defaultRoute='dev srv_db-eth0', mac='00:00:10:00:00:03')
        for h in [h_srv_admin, h_srv_web, h_srv_db]:
            self.addLink(h, a4, cls=TCLink, bw=100, delay='1ms')

        h_stf_dean  = self.addHost('stf_dean',  ip='10.0.20.1/24', defaultRoute='dev stf_dean-eth0', mac='00:00:20:00:00:01')
        h_stf_prof1 = self.addHost('stf_prof1', ip='10.0.20.2/24', defaultRoute='dev stf_prof1-eth0', mac='00:00:20:00:00:02')
        h_stf_prof2 = self.addHost('stf_prof2', ip='10.0.20.3/24', defaultRoute='dev stf_prof2-eth0', mac='00:00:20:00:00:03')
        h_stf_admin = self.addHost('stf_admin', ip='10.0.20.4/24', defaultRoute='dev stf_admin-eth0', mac='00:00:20:00:00:04')
        for h in [h_stf_dean, h_stf_prof1, h_stf_prof2, h_stf_admin]:
            self.addLink(h, a3, cls=TCLink, bw=100, delay='1ms')

        h_stud1 = self.addHost('stud1', ip='10.0.30.1/24', defaultRoute='dev stud1-eth0', mac='00:00:30:00:00:01')
        h_stud2 = self.addHost('stud2', ip='10.0.30.2/24', defaultRoute='dev stud2-eth0', mac='00:00:30:00:00:02')
        h_stud3 = self.addHost('stud3', ip='10.0.30.3/24', defaultRoute='dev stud3-eth0', mac='00:00:30:00:00:03')
        h_stud4 = self.addHost('stud4', ip='10.0.30.4/24', defaultRoute='dev stud4-eth0', mac='00:00:30:00:00:04')
        h_stud5 = self.addHost('stud5', ip='10.0.30.5/24', defaultRoute='dev stud5-eth0', mac='00:00:30:00:00:05')
        for h in [h_stud1, h_stud2, h_stud3, h_stud4, h_stud5]:
            self.addLink(h, a5, cls=TCLink, bw=100, delay='1ms')

        h_lab1 = self.addHost('lab1', ip='10.0.40.1/24', defaultRoute='dev lab1-eth0', mac='00:00:40:00:00:01')
        h_lab2 = self.addHost('lab2', ip='10.0.40.2/24', defaultRoute='dev lab2-eth0', mac='00:00:40:00:00:02')
        h_lab3 = self.addHost('lab3', ip='10.0.40.3/24', defaultRoute='dev lab3-eth0', mac='00:00:40:00:00:03')
        h_lab4 = self.addHost('lab4', ip='10.0.40.4/24', defaultRoute='dev lab4-eth0', mac='00:00:40:00:00:04')
        for h in [h_lab1, h_lab2, h_lab3, h_lab4]:
            self.addLink(h, a1, cls=TCLink, bw=100, delay='1ms')

        h_cam_lab  = self.addHost('cam_lab',  ip='10.0.50.1/24', defaultRoute='dev cam_lab-eth0', mac='00:00:50:00:00:01')
        h_cam_bldg = self.addHost('cam_bldg', ip='10.0.50.2/24', defaultRoute='dev cam_bldg-eth0', mac='00:00:50:00:00:02')
        self.addLink(h_cam_lab, a2, cls=TCLink, bw=100, delay='1ms')
        self.addLink(h_cam_bldg, a2, cls=TCLink, bw=100, delay='1ms')

        h_cam_gate = self.addHost('cam_gate', ip='10.0.50.3/24', defaultRoute='dev cam_gate-eth0', mac='00:00:50:00:00:03')
        h_cam_hall = self.addHost('cam_hall', ip='10.0.50.4/24', defaultRoute='dev cam_hall-eth0', mac='00:00:50:00:00:04')
        self.addLink(h_cam_gate, a6, cls=TCLink, bw=100, delay='1ms')
        self.addLink(h_cam_hall, a6, cls=TCLink, bw=100, delay='1ms')

        # Restricted Guest slice host attached to a5 port 7 (preserves stud1..stud5 on ports 2..6)
        h_guest1 = self.addHost('guest1', ip='10.0.60.1/24', defaultRoute='dev guest1-eth0', mac='00:00:60:00:00:01')
        self.addLink(h_guest1, a5, cls=TCLink, bw=100, delay='1ms')

def configure_ovs_queues(net):
    """Replace Mininet's root TCLink qdisc with active OVS linux-htb priority queues."""
    import subprocess
    info('*** Configuring OVS linux-htb Queues (Q1: Staff Priority, Q2: Labs/Students, Q3: Cameras/Guest 5M)...\n')

    for sw in net.switches:
        for intf in sw.intfList():
            if intf.name != 'lo' and intf.name != sw.name:
                subprocess.run(['ovs-vsctl', 'clear', 'Port', intf.name, 'qos'],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(['ovs-vsctl', '--', '--all', 'destroy', 'QoS', '--', '--all', 'destroy', 'Queue'],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    for sw in net.switches:
        if sw.name.startswith(('a', 'd')):
            for intf in sw.intfList():
                if intf.name != 'lo' and intf.name != sw.name:
                    # Remove TCLink's root htb/netem qdisc so ovs-vswitchd can attach linux-htb at tc root
                    subprocess.run(['tc', 'qdisc', 'del', 'dev', intf.name, 'root'],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    cmd = [
                        'ovs-vsctl', '--', 'set', 'Port', intf.name, 'qos=@newqos',
                        '--', '--id=@newqos', 'create', 'QoS', 'type=linux-htb',
                        'other-config:max-rate=100000000',
                        'queues:1=@q1', 'queues:2=@q2', 'queues:3=@q3',
                        '--', '--id=@q1', 'create', 'Queue',
                        'other-config:min-rate=50000000', 'other-config:max-rate=100000000', 'other-config:priority=1',
                        '--', '--id=@q2', 'create', 'Queue',
                        'other-config:min-rate=10000000', 'other-config:max-rate=30000000', 'other-config:priority=5',
                        '--', '--id=@q3', 'create', 'Queue',
                        'other-config:max-rate=5000000', 'other-config:priority=10'
                    ]
                    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def run(controller_ip='127.0.0.1', controller_port=6653):
    """Start the Mininet campus network, host default routes, and OVS queues."""
    topo = CampusSmartTopo()
    net = Mininet(
        topo=topo,
        switch=OVSSwitch,
        controller=None,
        autoSetMacs=True,
        autoStaticArp=True
    )

    info(f'*** Connecting to Track 3 Campus SDN Controller at {controller_ip}:{controller_port}\n')
    c0 = net.addController('c0', controller=RemoteController, ip=controller_ip, port=controller_port)

    net.start()

    # Assign per-host default route so inter-subnet packets reach the OpenFlow switch
    for h in net.hosts:
        h.cmd(f'ip route replace default dev {h.defaultIntf().name}')

    configure_ovs_queues(net)

    info('*** Campus Topology running with 11 Switches and 21 Hosts across 6 Slices (incl. Guest).\n')
    info('*** Inter-slice routing enabled via SDN controller.\n')
    CLI(net)
    net.stop()

topos = {'campustopo': (lambda: CampusSmartTopo())}

if __name__ == '__main__':
    setLogLevel('info')
    import sys
    ctrl_ip = sys.argv[1] if len(sys.argv) > 1 else '127.0.0.1'
    ctrl_port = int(sys.argv[2]) if len(sys.argv) > 2 else 6653
    run(ctrl_ip, ctrl_port)
