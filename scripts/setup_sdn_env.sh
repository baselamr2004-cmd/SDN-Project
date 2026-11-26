#!/usr/bin/env bash

set -e

echo "=== [1/6] Updating APT Package Lists ==="
sudo apt-get update -y

echo "=== [2/6] Installing Essential Networking & System Tools ==="
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y \
    curl \
    wget \
    git \
    net-tools \
    iproute2 \
    iputils-ping \
    iperf3 \
    tcpdump \
    tshark \
    wireshark \
    hping3 \
    openvswitch-switch \
    mininet \
    python3 \
    python3-pip \
    python3-dev \
    python3-venv \
    gcc \
    libffi-dev \
    libssl-dev \
    libxml2-dev \
    libxslt1-dev \
    zlib1g-dev

echo "=== [3/6] Starting Open vSwitch Service ==="
sudo systemctl enable openvswitch-switch
sudo systemctl restart openvswitch-switch
sudo ovs-vsctl show

echo "=== [4/6] Creating Python SDN Virtual Environment ==="
SDN_VENV_DIR="$HOME/sdn-venv"
if [ ! -d "$SDN_VENV_DIR" ]; then
    python3 -m venv "$SDN_VENV_DIR"
fi

source "$SDN_VENV_DIR/bin/activate"
pip install --upgrade pip setuptools wheel

PYTHON_VERSION=$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
echo "Detected Python version: $PYTHON_VERSION"

pip install networkx matplotlib flask requests pyyaml scikit-learn paho-mqtt

if (( $(echo "$PYTHON_VERSION < 3.10" | bc -l 2>/dev/null || [ "$PYTHON_VERSION" = "3.8" ] || [ "$PYTHON_VERSION" = "3.9" ]) )); then
    echo "Python < 3.10 detected: Installing Ryu directly..."
    pip install eventlet==0.30.2 greenlet==1.1.2
    pip install ryu
else
    echo "Python >= 3.10 detected (Ubuntu 24.04): Installing OS-Ken (Official modern Ryu fork approved in project doc)..."
    pip install os-ken
    if [ ! -f "$SDN_VENV_DIR/bin/ryu-manager" ]; then
        ln -s "$SDN_VENV_DIR/bin/osken-manager" "$SDN_VENV_DIR/bin/ryu-manager"
    fi
fi

echo "=== [5/6] Setting Up Permissions & Aliases ==="
sudo usermod -a -G wireshark "$USER" 2>/dev/null || true

if ! grep -q "source $SDN_VENV_DIR/bin/activate" "$HOME/.bashrc"; then
    echo "" >> "$HOME/.bashrc"
    echo "# SDN Virtual Environment" >> "$HOME/.bashrc"
    echo "alias sdn-env='source $SDN_VENV_DIR/bin/activate'" >> "$HOME/.bashrc"
fi

echo "=== [6/6] Verifying Mininet & OpenFlow Setup ==="
echo "Running quick Mininet sanity test..."
sudo mn --test pingall

echo "=================================================================="
echo " SDN Environment Setup Successfully Completed! "
echo " Virtual environment: $SDN_VENV_DIR"
echo " Run 'source ~/sdn-venv/bin/activate' or 'sdn-env' to activate."
echo "=================================================================="
