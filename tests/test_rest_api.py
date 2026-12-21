#!/usr/bin/env python3
"""Smoke-test client for the Common Core REST API endpoints (/topology, /links, /flows)."""

import sys
import time
import requests
import json

CONTROLLER_URL = "http://127.0.0.1:8080"

def test_endpoints():
    """Query each read-only Common Core endpoint and pretty-print its JSON payload."""
    print("=== Testing SDN Controller REST API ===")

    try:
        r = requests.get(f"{CONTROLLER_URL}/topology", timeout=5)
        print("\n[GET /topology]:")
        print(json.dumps(r.json(), indent=2))
    except Exception as e:
        print(f"Error connecting to /topology: {e}")

    try:
        r = requests.get(f"{CONTROLLER_URL}/links", timeout=5)
        print("\n[GET /links] (Live Link Utilization):")
        print(json.dumps(r.json(), indent=2))
    except Exception as e:
        print(f"Error connecting to /links: {e}")

    try:
        r = requests.get(f"{CONTROLLER_URL}/flows", timeout=5)
        print("\n[GET /flows] (Active Flow Rules):")
        print(json.dumps(r.json(), indent=2))
    except Exception as e:
        print(f"Error connecting to /flows: {e}")

if __name__ == '__main__':
    if len(sys.argv) > 1:
        CONTROLLER_URL = sys.argv[1]
    test_endpoints()
