#!/usr/bin/env python3
"""
ICS 4104: Distributed Systems - Assignment 1
Task 2: Consistent Hashing Implementation

Implements a consistent hash map using a circular data structure.
Supports request mapping, virtual server placement, and dynamic server addition/removal.

Hash Functions:
    H(i) = i^2 + 2i + 17       (for request mapping)
    Φ(i, j) = i^2 + j^2 + 2j + 25   (for virtual server mapping, i=server_id, j=replica_id)

Parameters:
    M = 512 (total slots in hash ring)
    K = 9   (virtual servers per physical server, log2(512))
"""

import hashlib
from typing import Dict, List, Optional, Tuple, Callable


DEFAULT_NUM_SLOTS: int = 512
DEFAULT_K: int = 9


def request_hash_function(request_id: int) -> int:
    """
    H(i) = i^2 + 2i + 17
    Maps a client request ID to a slot on the ring.
    """
    return (request_id * request_id) + (2 * request_id) + 17


def server_hash_function(server_id: int, virtual_replica_id: int) -> int:
    """
    Φ(i, j) = i^2 + j^2 + 2j + 25
    Maps a virtual server (server_id=i, replica_id=j) to a slot on the ring.
    """
    return (server_id * server_id) + (virtual_replica_id * virtual_replica_id) + (2 * virtual_replica_id) + 25


class ConsistentHashRing:
    """
    A circular consistent hash map for distributing requests across servers.

    The ring has M slots (0 to M-1). Servers are placed on the ring via virtual
    server replicas. Requests are assigned to the nearest server in clockwise order.
    """

    def __init__(
        self,
        num_slots: int = DEFAULT_NUM_SLOTS,
        num_virtual: int = DEFAULT_K,
        request_hash: Callable[[int], int] = request_hash_function,
        server_hash: Callable[[int, int], int] = server_hash_function,
    ):
        """
        Initialize the consistent hash ring.

        Args:
            num_slots: Total number of slots on the ring (M).
            num_virtual: Number of virtual replicas per physical server (K).
            request_hash: Hash function for mapping requests to slots.
            server_hash: Hash function for mapping virtual servers to slots.
        """
        self.num_slots: int = num_slots
        self.num_virtual: int = num_virtual
        self.request_hash: Callable = request_hash
        self.server_hash: Callable = server_hash

        self.ring: Dict[int, str] = {}

        self.server_entries: Dict[str, List[Tuple[int, int]]] = {}

        self._sorted_slots: List[int] = []

        print(f"[ConsistentHash] Initialized ring with {num_slots} slots, {num_virtual} virtual servers per node")

    def _probing(self, slot: int, server_id: str, virtual_id: int) -> int:
        """
        Linear probing to find the next available slot if a conflict occurs.

        When two virtual servers hash to the same slot, we linearly scan
        forward to find an unoccupied slot.
        """
        original_slot = slot
        while slot in self.ring and self.ring[slot] != server_id:
            slot = (slot + 1) % self.num_slots
            if slot == original_slot:
                raise RuntimeError(
                    f"[ConsistentHash] Ring is full! Cannot place more servers."
                )
        return slot

    def add_server(self, server_id: str) -> None:
        """
        Add a physical server to the ring with K virtual replicas.

        Args:
            server_id: Unique identifier for the server (e.g., "Server 1", "S5").
        """
        if server_id in self.server_entries:
            print(f"[ConsistentHash] Server '{server_id}' already exists. Skipping.")
            return

        entries: List[Tuple[int, int]] = []

        numeric_id = int(hashlib.md5(server_id.encode()).hexdigest(), 16)

        for j in range(self.num_virtual):
            raw_slot = self.server_hash(numeric_id, j)
            slot = raw_slot % self.num_slots

            final_slot = self._probing(slot, server_id, j)

            self.ring[final_slot] = server_id
            entries.append((final_slot, j))

            print(f"[ConsistentHash]  Placed virtual server S({server_id},{j}) at slot {final_slot}")

        self.server_entries[server_id] = entries
        self._rebuild_sorted_slots()
        print(f"[ConsistentHash] Server '{server_id}' added with {self.num_virtual} virtual replicas.")

    def remove_server(self, server_id: str) -> None:
        """
        Remove a physical server and all its virtual replicas from the ring.

        Args:
            server_id: Unique identifier of the server to remove.
        """
        if server_id not in self.server_entries:
            print(f"[ConsistentHash] Server '{server_id}' not found. Skipping removal.")
            return

        entries = self.server_entries.pop(server_id)
        for slot, _ in entries:
            if slot in self.ring and self.ring[slot] == server_id:
                del self.ring[slot]

        self._rebuild_sorted_slots()
        print(f"[ConsistentHash] Server '{server_id}' removed with {len(entries)} virtual replicas.")

    def get_server_for_request(self, request_id: int) -> Optional[str]:
        """
        Route a request to the appropriate server using consistent hashing.

        The request is mapped to a slot on the ring, then we find the nearest
        server in clockwise order.

        Args:
            request_id: Unique numeric ID for the client request.

        Returns:
            The server_id string that should handle this request, or None if no servers exist.
        """
        if not self._sorted_slots:
            return None

        raw_slot = self.request_hash(request_id)
        slot = raw_slot % self.num_slots

        idx = self._binary_search_clockwise(slot)

        target_slot = self._sorted_slots[idx]
        server_id = self.ring.get(target_slot)

        print(f"[ConsistentHash] Request {request_id} (slot {slot}) -> Server '{server_id}' (slot {target_slot})")
        return server_id

    def _binary_search_clockwise(self, slot: int) -> int:
        """
        Binary search for the first occupied slot >= given slot (clockwise).
        Returns the index in _sorted_slots. Wraps around if needed.
        """
        if not self._sorted_slots:
            return -1

        lo, hi = 0, len(self._sorted_slots) - 1
        while lo <= hi:
            mid = (lo + hi) // 2
            if self._sorted_slots[mid] < slot:
                lo = mid + 1
            else:
                hi = mid - 1

        if lo >= len(self._sorted_slots):
            lo = 0

        return lo

    def _rebuild_sorted_slots(self) -> None:
        """Rebuild the sorted list of occupied slots (for binary search)."""
        self._sorted_slots = sorted(self.ring.keys())

    def get_all_servers(self) -> List[str]:
        """Return a list of all physical servers on the ring."""
        return list(self.server_entries.keys())

    def get_server_load_distribution(self) -> Dict[str, int]:
        """
        Get the number of virtual replicas (a proxy for load distribution)
        for each physical server on the ring.
        """
        distribution: Dict[str, int] = {}
        for slot, server_id in self.ring.items():
            distribution[server_id] = distribution.get(server_id, 0) + 1
        return distribution

    def _extract_numeric_id(self, server_id: str) -> int:
        """
        Extract a numeric identifier from a server ID string.
        Handles formats like "Server 1", "S5", "10", etc.
        """
        digits = ""
        for ch in server_id:
            if ch.isdigit():
                digits += ch
        if digits:
            return int(digits)
        return int(hashlib.md5(server_id.encode()).hexdigest()[:8], 16)

    def get_ring_state(self) -> Dict:
        """Return the full state of the ring for debugging/analysis."""
        return {
            "num_slots": self.num_slots,
            "num_virtual": self.num_virtual,
            "occupied_slots": len(self.ring),
            "servers": list(self.server_entries.keys()),
            "server_virtual_counts": self.get_server_load_distribution(),
            "ring": {str(k): v for k, v in sorted(self.ring.items())},
        }

    def clear(self) -> None:
        """Clear all servers from the ring."""
        self.ring.clear()
        self.server_entries.clear()
        self._sorted_slots = []
        print("[ConsistentHash] Ring cleared.")
