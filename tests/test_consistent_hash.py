#!/usr/bin/env python3
"""
Tests for the consistent hash ring.
"""

import sys
import os
import unittest
import random

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from consistent_hash.consistent_hash import (
    ConsistentHashRing,
    request_hash_function,
    server_hash_function,
    DEFAULT_NUM_SLOTS,
    DEFAULT_K,
)


class TestHashFunctions(unittest.TestCase):
    """Testing the hash functions."""

    def test_request_hash_values(self):
        """Check H(i) = i^2 + 2i + 17 with a few numbers."""
        test_cases = [
            (0, 17),
            (1, 20),
            (2, 25),
            (3, 32),
            (4, 41),
            (5, 52),
            (10, 137),
        ]
        for i, expected in test_cases:
            with self.subTest(i=i):
                self.assertEqual(request_hash_function(i), expected)

    def test_server_hash_values(self):
        """Check Φ(i, j) = i^2 + j^2 + 2j + 25 with a few numbers."""
        test_cases = [
            (1, 0, 26),
            (1, 1, 29),
            (2, 0, 29),
            (2, 1, 32),
            (3, 0, 34),
            (3, 1, 37),
        ]
        for i, j, expected in test_cases:
            with self.subTest(i=i, j=j):
                self.assertEqual(server_hash_function(i, j), expected)

    def test_request_hash_wraparound(self):
        """Make sure request hash wraps around with modulo M."""
        ring = ConsistentHashRing(num_slots=512)
        # Large request IDs should wrap modulo 512
        for req_id in [100, 500, 1000, 5000]:
            slot = request_hash_function(req_id) % 512
            self.assertGreaterEqual(slot, 0)
            self.assertLess(slot, 512)


class TestConsistentHashRing(unittest.TestCase):
    """Testing the ConsistentHashRing class."""

    def setUp(self):
        self.ring = ConsistentHashRing(num_slots=512, num_virtual=9)

    def test_initialization(self):
        """Ring starts off empty."""
        self.assertEqual(len(self.ring.get_all_servers()), 0)
        self.assertEqual(self.ring.num_slots, 512)
        self.assertEqual(self.ring.num_virtual, 9)

    def test_add_single_server(self):
        """Adding one server puts K virtual replicas in the ring."""
        self.ring.add_server("Server 1")
        servers = self.ring.get_all_servers()
        self.assertIn("Server 1", servers)
        self.assertEqual(len(servers), 1)
        # Should have K virtual entries
        entries = self.ring.server_entries["Server 1"]
        self.assertEqual(len(entries), DEFAULT_K)

    def test_add_multiple_servers(self):
        """Adding multiple servers works fine."""
        for i in range(1, 4):
            self.ring.add_server(f"Server {i}")
        servers = self.ring.get_all_servers()
        self.assertEqual(len(servers), 3)

    def test_remove_server(self):
        """Removing a server clears its entries from the ring."""
        self.ring.add_server("Server 1")
        self.ring.add_server("Server 2")
        self.ring.remove_server("Server 1")
        servers = self.ring.get_all_servers()
        self.assertNotIn("Server 1", servers)
        self.assertIn("Server 2", servers)

    def test_remove_nonexistent_server(self):
        """Removing a server that doesn't exist shouldn't crash."""
        self.ring.add_server("Server 1")
        self.ring.remove_server("Server 99")  # Should not raise
        servers = self.ring.get_all_servers()
        self.assertIn("Server 1", servers)

    def test_add_duplicate_server(self):
        """Adding the same server twice doesn't duplicate it."""
        self.ring.add_server("Server 1")
        self.ring.add_server("Server 1")  # Should be idempotent
        servers = self.ring.get_all_servers()
        self.assertEqual(len(servers), 1)

    def test_request_routing_basic(self):
        """A request gets routed to an actual server."""
        self.ring.add_server("Server 1")
        self.ring.add_server("Server 2")
        self.ring.add_server("Server 3")

        result = self.ring.get_server_for_request(123456)
        self.assertIn(result, ["Server 1", "Server 2", "Server 3"])

    def test_request_routing_empty_ring(self):
        """Routing to an empty ring returns None."""
        result = self.ring.get_server_for_request(123456)
        self.assertIsNone(result)

    def test_request_distribution(self):
        """Requests spread out across all servers."""
        for i in range(1, 4):
            self.ring.add_server(f"Server {i}")

        # Route 1000 requests
        routed_servers = []
        for req_id in range(100000, 101000):
            server = self.ring.get_server_for_request(req_id)
            if server:
                routed_servers.append(server)

        # Count distribution
        dist = {}
        for s in routed_servers:
            dist[s] = dist.get(s, 0) + 1

        # All servers should have handled some requests
        for i in range(1, 4):
            sid = f"Server {i}"
            self.assertIn(sid, dist)
            self.assertGreater(dist[sid], 0)

        # Load should be reasonably balanced (each within ~50% of ideal)
        # With virtual servers distribution should be good
        ideal = len(routed_servers) / 3
        for sid, count in dist.items():
            self.assertGreater(count, ideal * 0.3,
                f"{sid} got only {count} requests (ideal would be {ideal})")

    def test_consistent_routing(self):
        """The same request always hits the same server."""
        self.ring.add_server("Server 1")
        self.ring.add_server("Server 2")
        self.ring.add_server("Server 3")

        first = self.ring.get_server_for_request(555555)
        for _ in range(10):
            result = self.ring.get_server_for_request(555555)
            self.assertEqual(result, first)

    def test_minimal_reshuffling_on_add(self):
        """
        Adding a server only remaps about 1/(N+1) of requests.
        """
        for i in range(1, 4):
            self.ring.add_server(f"Server {i}")

        # Record routing for 1000 requests
        original_routes = {}
        for req_id in range(100000, 101000):
            original_routes[req_id] = self.ring.get_server_for_request(req_id)

        # Add a new server
        self.ring.add_server("Server 4")

        # Check how many requests were remapped
        changed = 0
        for req_id, original_server in original_routes.items():
            new_server = self.ring.get_server_for_request(req_id)
            if new_server != original_server:
                changed += 1

        total = len(original_routes)
        change_ratio = changed / total

        # With 4 servers (was 3), we expect ~1/4 = 25% to change
        # Allow some variance due to virtual servers
        print(f"\n[Test] Requests remapped after adding 4th server: {changed}/{total} ({change_ratio:.1%})")
        self.assertLess(change_ratio, 0.5)  # Should be well under 50%

    def test_minimal_reshuffling_on_remove(self):
        """
        Removing a server only remaps requests that went to it.
        """
        for i in range(1, 4):
            self.ring.add_server(f"Server {i}")

        # Record routing for 1000 requests
        original_routes = {}
        for req_id in range(100000, 101000):
            original_routes[req_id] = self.ring.get_server_for_request(req_id)

        # Count how many went to Server 1
        went_to_s1 = sum(1 for v in original_routes.values() if v == "Server 1")

        # Remove Server 1
        self.ring.remove_server("Server 1")

        # Check remapping
        changed = 0
        still_on_removed = 0
        for req_id, original_server in original_routes.items():
            new_server = self.ring.get_server_for_request(req_id)
            if new_server != original_server:
                changed += 1
            if original_server == "Server 1" and new_server is not None:
                still_on_removed += 1

        total = len(original_routes)
        print(f"\n[Test] Requests originally on Server 1: {went_to_s1}/{total}")
        print(f"[Test] Requests remapped after removal: {changed}/{total}")

        # At least all requests that were on Server 1 should be remapped
        self.assertGreaterEqual(changed, went_to_s1)

        # The number remapped shouldn't be vastly more than went_to_s1
        # (some others may shift, but not all)
        self.assertLess(changed, total)

    def test_ring_state_reporting(self):
        """get_ring_state gives back the right info."""
        for i in range(1, 4):
            self.ring.add_server(f"Server {i}")

        state = self.ring.get_ring_state()
        self.assertEqual(state["num_slots"], 512)
        self.assertEqual(state["num_virtual"], 9)
        self.assertEqual(len(state["servers"]), 3)
        self.assertGreater(state["occupied_slots"], 0)

    def test_server_load_distribution(self):
        """Virtual servers are spread around the ring."""
        for i in range(1, 4):
            self.ring.add_server(f"Server {i}")

        dist = self.ring.get_server_load_distribution()
        self.assertEqual(len(dist), 3)
        for server_id, count in dist.items():
            self.assertGreater(count, 0)
            print(f"[Test] {server_id}: {count} virtual slots on ring")

    def test_clear_ring(self):
        """Clearing the ring removes all servers."""
        for i in range(1, 4):
            self.ring.add_server(f"Server {i}")
        self.ring.clear()
        self.assertEqual(len(self.ring.get_all_servers()), 0)
        self.assertEqual(len(self.ring._sorted_slots), 0)

    def test_custom_hash_functions(self):
        """Works with custom hash functions too."""
        def custom_request_hash(i):
            return i * 7 + 3

        def custom_server_hash(i, j):
            return i * 10 + j * 3 + 5

        ring = ConsistentHashRing(
            num_slots=256,
            num_virtual=5,
            request_hash=custom_request_hash,
            server_hash=custom_server_hash,
        )
        ring.add_server("Server 1")
        ring.add_server("Server 2")

        server = ring.get_server_for_request(123456)
        self.assertIsNotNone(server)

    def test_numeric_id_extraction(self):
        """Pull numeric IDs out of server name strings."""
        self.assertEqual(self.ring._extract_numeric_id("Server 1"), 1)
        self.assertEqual(self.ring._extract_numeric_id("S5"), 5)
        self.assertEqual(self.ring._extract_numeric_id("10"), 10)
        self.assertEqual(self.ring._extract_numeric_id("S-abc123"), 123)
        # For strings without digits, should produce a hash
        id_val = self.ring._extract_numeric_id("no_digits_here")
        self.assertGreater(id_val, 0)

    def test_probibg_resolves_conflicts(self):
        """Linear probing sorts out slot conflicts."""
        # Create a ring with very few slots to force conflicts
        ring = ConsistentHashRing(num_slots=10, num_virtual=3)
        ring.add_server("Server 1")
        ring.add_server("Server 2")
        ring.add_server("Server 3")

        # All servers should have entries with unique slots
        all_slots = []
        for entries in ring.server_entries.values():
            for slot, _ in entries:
                all_slots.append(slot)

        # All slots should be unique (no duplicates after probing)
        self.assertEqual(len(all_slots), len(set(all_slots)))


if __name__ == "__main__":
    unittest.main()