#!/usr/bin/env python3
"""Unit tests for Track 3 static YAML policy validator (policy_validator.py).

Run: python3 -m unittest tests/test_policy_validator.py -v
"""

import os
import sys
import unittest
import yaml

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TRACK3_DIR = os.path.join(REPO_ROOT, "track3")
if TRACK3_DIR not in sys.path:
    sys.path.insert(0, TRACK3_DIR)

from policy_validator import validate_policies


class TestPolicyValidator(unittest.TestCase):
    """Verify valid campus policy acceptance and synthetic conflict detection."""

    def test_valid_campus_policy_yaml(self):
        """Default track3/campus_policy.yaml must pass with 0 errors and 0 warnings."""
        policy_path = os.path.join(TRACK3_DIR, "campus_policy.yaml")
        with open(policy_path, "r", encoding="utf-8") as f:
            policy_data = yaml.safe_load(f)

        result = validate_policies(policy_data)
        self.assertTrue(result["valid"], f"Expected valid policy, got: {result['issues']}")
        self.assertEqual(result["error_count"], 0)
        self.assertEqual(result["warning_count"], 0)
        self.assertEqual(result["checked_slices"], 6)
        self.assertEqual(result["checked_rules"], 13)

    def test_detects_overlapping_subnets(self):
        """Overlapping CIDR subnets between two slices must raise an error."""
        bad_policy = {
            "slices": {
                "staff": {"id": 1, "queue_id": 1, "subnet": "10.0.10.0/24", "bandwidth_mbps": 50},
                "guest": {"id": 2, "queue_id": 3, "subnet": "10.0.10.128/25", "bandwidth_mbps": 2},
            },
            "access_policies": [],
            "time_based_rules": {},
        }
        result = validate_policies(bad_policy)
        issue_types = [i["type"] for i in result["issues"]]
        self.assertFalse(result["valid"])
        self.assertIn("overlapping_subnet", issue_types)

    def test_detects_contradictory_acl_rules(self):
        """Two rules with the same (from, to) pair and opposite actions must error."""
        bad_policy = {
            "slices": {
                "students": {"id": 1, "queue_id": 2, "subnet": "10.0.30.0/24", "bandwidth_mbps": 10},
                "servers": {"id": 2, "queue_id": 1, "subnet": "10.0.10.0/24", "bandwidth_mbps": 100},
            },
            "access_policies": [
                {"from": "students", "to": "servers", "action": "allow"},
                {"from": "students", "to": "servers", "action": "block"},
            ],
            "time_based_rules": {},
        }
        result = validate_policies(bad_policy)
        issue_types = [i["type"] for i in result["issues"]]
        self.assertFalse(result["valid"])
        self.assertIn("contradictory_policy", issue_types)

    def test_detects_redundant_exception(self):
        """An exception matching its parent rule action must emit a warning."""
        bad_policy = {
            "slices": {
                "students": {"id": 1, "queue_id": 2, "subnet": "10.0.30.0/24", "bandwidth_mbps": 10},
                "servers": {"id": 2, "queue_id": 1, "subnet": "10.0.10.0/24", "bandwidth_mbps": 100},
            },
            "access_policies": [
                {
                    "from": "students",
                    "to": "servers",
                    "action": "block",
                    "exceptions": [{"dst_ip": "10.0.10.2", "action": "block"}],
                }
            ],
            "time_based_rules": {},
        }
        result = validate_policies(bad_policy)
        issue_types = [i["type"] for i in result["issues"]]
        self.assertTrue(result["valid"])
        self.assertGreaterEqual(result["warning_count"], 1)
        self.assertIn("redundant_exception", issue_types)

    def test_detects_undefined_exam_mode_target(self):
        """exam_mode.target_slice pointing to a missing slice must raise an error."""
        bad_policy = {
            "slices": {
                "staff": {"id": 1, "queue_id": 1, "subnet": "10.0.20.0/24", "bandwidth_mbps": 50},
            },
            "access_policies": [],
            "time_based_rules": {
                "exam_mode": {"target_slice": "nonexistent_labs", "action": "block_external", "active": False}
            },
        }
        result = validate_policies(bad_policy)
        issue_types = [i["type"] for i in result["issues"]]
        self.assertFalse(result["valid"])
        self.assertIn("undefined_exam_target", issue_types)


if __name__ == "__main__":
    unittest.main(verbosity=2)
