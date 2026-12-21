#!/usr/bin/env python3
"""Mininet 2x3 grid topology with redundant loops for Common Core validation."""

from mininet.topo import Topo
from mininet.net import Mininet
from mininet.node import RemoteController, OVSSwitch
from mininet.link import TCLink
from mininet.cli import CLI
from mininet.log import setLogLevel, info

class LabGridTopo(Topo):
    """Six OpenFlow 1.3 switches (s1-s6) in a 2x3 mesh with one host per switch."""

    def build(self):
        # Explicit hex DPIDs keep logs and REST output readable (1..6)
        switches = {}
        for i in range(1, 7):
            switches[f's{i}'] = self.addSwitch(
                f's{i}',
                protocols='OpenFlow13',
                dpid=f'{i:016x}'
            )

        hosts = {
            'h1': self.addHost('h1', ip='10.0.0.1/24', mac='00:00:00:00:00:01'),
            'h2': self.addHost('h2', ip='10.0.0.2/24', mac='00:00:00:00:00:02'),
            'h3': self.addHost('h3', ip='10.0.0.3/24', mac='00:00:00:00:00:03'),
            'h4': self.addHost('h4', ip='10.0.0.4/24', mac='00:00:00:00:00:04'),
            'h5': self.addHost('h5', ip='10.0.0.5/24', mac='00:00:00:00:00:05'),
            'h6': self.addHost('h6', ip='10.0.0.6/24', mac='00:00:00:00:00:06'),
        }

        self.addLink(hosts['h1'], switches['s1'])
        self.addLink(hosts['h2'], switches['s4'])
        self.addLink(hosts['h3'], switches['s2'])
        self.addLink(hosts['h4'], switches['s5'])
        self.addLink(hosts['h5'], switches['s3'])
        self.addLink(hosts['h6'], switches['s6'])

        # Horizontal links (100 Mbps, 2 ms delay)
        self.addLink(switches['s1'], switches['s2'], cls=TCLink, bw=100, delay='2ms')
        self.addLink(switches['s2'], switches['s3'], cls=TCLink, bw=100, delay='2ms')
        self.addLink(switches['s4'], switches['s5'], cls=TCLink, bw=100, delay='2ms')
        self.addLink(switches['s5'], switches['s6'], cls=TCLink, bw=100, delay='2ms')

        # Vertical links creating redundant cycles to test loop-free discovery
        self.addLink(switches['s1'], switches['s4'], cls=TCLink, bw=100, delay='2ms')
        self.addLink(switches['s2'], switches['s5'], cls=TCLink, bw=100, delay='2ms')
        self.addLink(switches['s3'], switches['s6'], cls=TCLink, bw=100, delay='2ms')

def run(controller_ip='127.0.0.1', controller_port=6653):
    """Launch Mininet attached to the external Ryu controller and open the CLI."""
    topo = LabGridTopo()
    net = Mininet(
        topo=topo,
        switch=OVSSwitch,
        controller=None,
        autoSetMacs=True,
        autoStaticArp=False
    )

    info(f'*** Connecting to Remote Controller at {controller_ip}:{controller_port}\n')
    c0 = net.addController(
        'c0',
        controller=RemoteController,
        ip=controller_ip,
        port=controller_port
    )

    net.start()
    info('*** Network started. Entering Mininet CLI.\n')
    info('*** Use "pingall" to test connectivity after controller discovers topology.\n')
    CLI(net)
    net.stop()

topos = {'labgrid': (lambda: LabGridTopo())}

if __name__ == '__main__':
    setLogLevel('info')
    import sys
    ctrl_ip = sys.argv[1] if len(sys.argv) > 1 else '127.0.0.1'
    ctrl_port = int(sys.argv[2]) if len(sys.argv) > 2 else 6653
    run(ctrl_ip, ctrl_port)
