#!/usr/bin/env python3
"""Static validator and conflict detector for Track 3 YAML campus policies."""

import ipaddress


def validate_policies(policy_data):
    """Validate slice definitions, ACL rules, exceptions, and time-based rules.

    Returns a structured dictionary containing validation status, counts, and
    detailed conflict/warning entries suitable for logging or REST responses.
    """
    issues = []
    slices = policy_data.get('slices', {}) if isinstance(policy_data, dict) else {}
    policies = policy_data.get('access_policies', []) if isinstance(policy_data, dict) else []
    time_rules = policy_data.get('time_based_rules', {}) if isinstance(policy_data, dict) else {}

    seen_ids = {}
    slice_nets = {}

    for name, cfg in slices.items():
        sid = cfg.get('id')
        bw = cfg.get('bandwidth_mbps', 0)
        qid = cfg.get('queue_id')
        subnet_str = cfg.get('subnet', '')

        if sid in seen_ids:
            issues.append({
                'severity': 'error',
                'type': 'duplicate_slice_id',
                'message': f"Slice '{name}' reuses meter/slice id {sid} already assigned to '{seen_ids[sid]}'.",
            })
        elif sid is not None:
            seen_ids[sid] = name

        if not isinstance(bw, (int, float)) or bw <= 0:
            issues.append({
                'severity': 'error',
                'type': 'invalid_bandwidth',
                'message': f"Slice '{name}' has invalid bandwidth_mbps={bw} (must be > 0).",
            })

        if qid not in (1, 2, 3):
            issues.append({
                'severity': 'warning',
                'type': 'unknown_queue_id',
                'message': f"Slice '{name}' uses queue_id={qid} outside configured OVS queues (1..3).",
            })

        try:
            net = ipaddress.ip_network(subnet_str, strict=False)
            for other_name, other_net in slice_nets.items():
                if net.overlaps(other_net):
                    issues.append({
                        'severity': 'error',
                        'type': 'overlapping_subnet',
                        'message': f"Subnet {net} for slice '{name}' overlaps {other_net} ('{other_name}').",
                    })
            slice_nets[name] = net
        except ValueError:
            issues.append({
                'severity': 'error',
                'type': 'invalid_subnet',
                'message': f"Slice '{name}' defines an invalid CIDR subnet '{subnet_str}'.",
            })

    seen_pairs = {}
    for idx, rule in enumerate(policies):
        src = rule.get('from')
        dst = rule.get('to')
        action = rule.get('action')

        if src not in slices:
            issues.append({
                'severity': 'error',
                'type': 'undefined_slice',
                'message': f"Policy #{idx + 1} references undefined source slice '{src}'.",
            })
        if dst not in slices:
            issues.append({
                'severity': 'error',
                'type': 'undefined_slice',
                'message': f"Policy #{idx + 1} references undefined destination slice '{dst}'.",
            })
        if action not in ('allow', 'block'):
            issues.append({
                'severity': 'error',
                'type': 'invalid_action',
                'message': f"Policy #{idx + 1} ({src} -> {dst}) has invalid action '{action}'.",
            })

        pair = (src, dst)
        if pair in seen_pairs:
            prev_action = seen_pairs[pair]
            conflict_type = 'contradictory_policy' if prev_action != action else 'duplicate_policy'
            severity = 'error' if prev_action != action else 'warning'
            issues.append({
                'severity': severity,
                'type': conflict_type,
                'message': f"Policy {src} -> {dst} has {conflict_type}: '{prev_action}' vs '{action}'.",
            })
        else:
            seen_pairs[pair] = action

        for exc in rule.get('exceptions', []) or []:
            exc_ip_str = exc.get('dst_ip')
            exc_action = exc.get('action')
            if exc_action == action:
                issues.append({
                    'severity': 'warning',
                    'type': 'redundant_exception',
                    'message': f"Exception {src} -> {exc_ip_str} ({exc_action}) matches parent rule action.",
                })
            if dst in slice_nets and exc_ip_str:
                try:
                    if ipaddress.ip_address(exc_ip_str) not in slice_nets[dst]:
                        issues.append({
                            'severity': 'warning',
                            'type': 'exception_out_of_subnet',
                            'message': f"Exception IP {exc_ip_str} is outside destination slice '{dst}' ({slice_nets[dst]}).",
                        })
                except ValueError:
                    issues.append({
                        'severity': 'error',
                        'type': 'invalid_exception_ip',
                        'message': f"Exception in {src} -> {dst} has invalid IP '{exc_ip_str}'.",
                    })

    exam_cfg = time_rules.get('exam_mode', {}) if isinstance(time_rules, dict) else {}
    target = exam_cfg.get('target_slice')
    if target and target not in slices:
        issues.append({
            'severity': 'error',
            'type': 'undefined_exam_target',
            'message': f"exam_mode.target_slice '{target}' is not defined in slices.",
        })

    errors = sum(1 for i in issues if i['severity'] == 'error')
    warnings = sum(1 for i in issues if i['severity'] == 'warning')
    return {
        'valid': errors == 0,
        'error_count': errors,
        'warning_count': warnings,
        'checked_slices': len(slices),
        'checked_rules': len(policies),
        'issues': issues,
    }


if __name__ == '__main__':
    import json
    import os
    import yaml

    cfg_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'campus_policy.yaml')
    with open(cfg_path, 'r') as f:
        data = yaml.safe_load(f)
    print(json.dumps(validate_policies(data), indent=2))
