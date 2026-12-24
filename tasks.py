"""Functional requirements copied from the owner's issues #1, #3 and #6.

Delivery and tooling instructions in those issues are left out on purpose.
"""

TASKS = {
    1: {
        "module": "ipv4_validator",
        "spec": """Implement a production-quality IPv4 address validator in Python.
- Create ipv4_validator.py with is_valid_ipv4(value) returning a boolean.
- Accept valid IPv4 addresses using ASCII decimal digits.
- Reject invalid octet values and leading zeros.
- Reject Unicode digits, whitespace and control characters.
- Reject non-string inputs.
- Reject excessively long inputs without raising exceptions.
- Use only Python standard library dependencies.
""",
    },
    3: {
        "module": "cidr_validator",
        "spec": """Implement cidr_validator.py with is_valid_prefix_length(value)
that validates IPv4 CIDR prefix lengths.
- Accept integers from 0 to 32 inclusive.
- Reject negative integers and integers above 32.
- Reject boolean values.
- Reject strings, floats, None and other non-integer inputs.
- Always return a boolean.
- Use only Python standard library dependencies.
""",
    },
    6: {
        "module": "subnet_overlap",
        "spec": """Implement subnet_overlap.py, which determines whether two IPv4
networks overlap: networks_overlap(network_a, network_b) -> bool
1. Accept two IPv4 network strings in CIDR notation.
2. Return True when both networks share at least one IPv4 address.
3. Return False when the networks are disjoint.
4. Identical networks must return True.
5. A network fully contained within another network must return True.
6. Adjacent networks must return False.
7. Support prefix lengths from 0 to 32 inclusive.
8. Reject network addresses containing host bits.
9. Reject malformed IPv4 addresses.
10. Reject IPv6 addresses.
11. Reject leading zeros in IPv4 octets and multi-digit prefix lengths.
12. Reject non-ASCII digits.
13. Reject whitespace and control characters.
14. Reject missing prefix lengths, dotted netmasks and wildcard masks.
15. Reject all inputs whose exact type is not str.
16. Invalid inputs must return False.
17. Always return a Python boolean.
18. Never expose an exception to the caller for invalid input.
19. Avoid enumerating individual IP addresses.
20. Reject excessively long input efficiently.
Examples:
192.168.1.0/24 and 192.168.1.128/25 = True
192.168.1.0/24 and 192.168.2.0/24 = False
10.0.0.0/8 and 10.1.0.0/16 = True
10.0.0.0/25 and 10.0.0.128/25 = False
0.0.0.0/0 and 192.168.1.0/24 = True
192.168.1.1/32 and 192.168.1.1/32 = True
192.168.1.1/24 and 192.168.1.0/24 = False
Python standard library only; the ipaddress module is permitted.
Use type annotations and clear documentation.
""",
    },
}
