#!/usr/bin/env python3
"""ICS 4104: Distributed Systems - Assignment 1
Task 4: Performance Analysis

This script runs the analysis experiments described in the assignment:
A-1: Launch 10000 async requests on N=3 servers and report request counts per server
A-2: Increment N from 2 to 6, launch 10000 requests each, report average load
A-3: Test all endpoints and show failure recovery (best-effort; simulated)
A-4: Modify hash functions and repeat A-1 and A-2

Notes:
- This script is simulation-based (no Docker required).
- It *will* print to the terminal when run.
"""

from __future__ import annotations

import os
import math
import random
import sys
from collections import defaultdict
from typing import Callable, Dict, List, Optional

# Allow importing the project package from repo root
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from consistent_hash.consistent_hash import (
    ConsistentHashRing,
    DEFAULT_K,
    DEFAULT_NUM_SLOTS,
    request_hash_function as original_request_hash,
    server_hash_function as original_server_hash,
)


# ─── Helper Functions ──────────────────────────────────────────────────────

def generate_request_ids(count: int, seed: int = 42) -> List[int]:
    """Generate a list of unique request IDs simulating client requests."""
    rng = random.Random(seed)
    ids = set()
    while len(ids) < count:
        ids.add(rng.randint(100000, 999999))
    return list(ids)


def run_load_test(
    num_servers: int,
    num_requests: int,
    ring: ConsistentHashRing,
    request_ids: List[int],
) -> Dict[str, int]:
    """Route requests through the ring and return server_id -> request_count."""
    distribution: Dict[str, int] = defaultdict(int)

    for req_id in request_ids[:num_requests]:
        server = ring.get_server_for_request(req_id)
        if server is not None:
            distribution[server] += 1

    return dict(distribution)


def _stddev(counts: List[int], total: int) -> float:
    """Standard deviation of load percentages."""
    if not counts or total == 0:
        return 0.0
    ideal = total / len(counts)
    variance = sum((c - ideal) ** 2 for c in counts) / len(counts)
    return math.sqrt(variance) / total * 100


def _fairness_index(counts: List[int]) -> float:
    """Jain's Fairness Index (0..1, 1 = perfectly fair)."""
    if not counts:
        return 0.0
    sum_c = sum(counts)
    sum_sq = sum(c * c for c in counts)
    n = len(counts)
    if sum_sq == 0:
        return 1.0
    return (sum_c**2) / (n * sum_sq)


def print_distribution(dist: Dict[str, int], total: int, label: str = "") -> None:
    """Pretty-print the load distribution."""
    if label:
        print(f"\n{'='*60}\n  {label}\n{'='*60}")

    servers = sorted(dist.keys())
    if not servers:
        print("No servers in distribution.")
        return

    print(f"{'Server':<20} {'Requests':<12} {'Percentage':<12} {'Ideal %':<12}")
    print("-" * 56)
    ideal_pct = 100.0 / len(servers)

    for s in servers:
        pct = (dist[s] / total) * 100
        bar = "#" * int(pct / 2)
        print(f"{s:<20} {dist[s]:<12} {pct:>6.2f}%{'':>4} {ideal_pct:>5.1f}%  {bar}")

    print(f"\n{'TOTAL':<20} {total:<12} {100.0:<12}")
    print(f"  Std Dev: {_stddev(list(dist.values()), total):.2f}%")
    print(f"  Fairness Index: {_fairness_index(list(dist.values())):.4f}")


def print_bar_summary(dist: Dict[str, int], total: int) -> None:
    print("\nBar Chart (% of total requests per server):")
    print("-" * 40)
    for s in sorted(dist.keys()):
        pct = (dist[s] / total) * 100
        bar = "█" * int(pct)
        print(f"  {s:<15} |{bar} {pct:.1f}%")


# ─── Modified Hash Functions (for A-4) ─────────────────────────────────────

# We keep the function signatures compatible with ConsistentHashRing:
#   request_hash(i) -> int
#   server_hash(server_id_num, replica_id) -> int


def modified_request_hash_1(i: int) -> int:
    """Alternative request hash: H(i) = i^3 + 3i + 7"""
    return (i * i * i) + (3 * i) + 7


def modified_server_hash_1(i: int, j: int) -> int:
    """Alternative server hash: Φ(i,j) = i^3 + j^3 + 3j + 11"""
    return (i * i * i) + (j * j * j) + (3 * j) + 11


def modified_request_hash_2(i: int) -> int:
    """Alternative request hash: H(i) = 5i^2 + 7i + 3"""
    return (5 * i * i) + (7 * i) + 3


def modified_server_hash_2(i: int, j: int) -> int:
    """Alternative server hash: Φ(i,j) = 3i^2 + 2j^2 + 5j + 7"""
    return (3 * i * i) + (2 * j * j) + (5 * j) + 7


# ─── Experiments ───────────────────────────────────────────────────────────

def experiment_a1(num_requests: int = 10000, num_servers: int = 3) -> Dict[str, int]:
    print("\n" + "█" * 60)
    print(f"  EXPERIMENT A-1: Load Distribution with N={num_servers} Servers")
    print(f"  Sending {num_requests:,} requests to {num_servers} server replicas")
    print("█" * 60)

    ring = ConsistentHashRing(num_slots=DEFAULT_NUM_SLOTS, num_virtual=DEFAULT_K)
    for i in range(1, num_servers + 1):
        ring.add_server(f"Server {i}")

    request_ids = generate_request_ids(num_requests, seed=42)
    dist = run_load_test(num_servers, num_requests, ring, request_ids)
    print_distribution(dist, num_requests, "Distribution with Original Hash Functions")
    print_bar_summary(dist, num_requests)
    return dist


def experiment_a2(num_requests: int = 10000, min_n: int = 2, max_n: int = 6) -> Dict[int, Dict[str, int]]:
    print("\n" + "█" * 60)
    print(f"  EXPERIMENT A-2: Average Load as N Increases ({min_n}..{max_n})")
    print(f"  Sending {num_requests:,} requests for each N")
    print("█" * 60)

    results: Dict[int, Dict[str, int]] = {}

    request_ids = generate_request_ids(num_requests, seed=42)  # keep stable

    for n in range(min_n, max_n + 1):
        ring = ConsistentHashRing(num_slots=DEFAULT_NUM_SLOTS, num_virtual=DEFAULT_K)
        for i in range(1, n + 1):
            ring.add_server(f"Server {i}")

        dist = run_load_test(n, num_requests, ring, request_ids)
        results[n] = dist

        # Compute average load per server (in requests)
        avg_load = sum(dist.values()) / n if n else 0
        print(f"\n  N={n}: avg load per server = {avg_load:.2f} requests")
        print_distribution(dist, num_requests, f"Distribution for N={n}")

    return results


def experiment_a3(num_requests: int = 10000) -> None:
    """Best-effort failure recovery simulation.

    Since this assignment mentions endpoints/failure recovery (likely for the Docker LB
    version), here we simulate a server crash by removing a server from the ring and
    re-running the same workload.
    """
    print("\n" + "█" * 60)
    print("  EXPERIMENT A-3: Failure Recovery (Simulated) ")
    print(f"  Baseline: N=3, {num_requests:,} requests")
    print("█" * 60)

    ring = ConsistentHashRing(num_slots=DEFAULT_NUM_SLOTS, num_virtual=DEFAULT_K)
    for i in range(1, 4):
        ring.add_server(f"Server {i}")

    request_ids = generate_request_ids(num_requests, seed=42)

    before = run_load_test(3, num_requests, ring, request_ids)
    print_distribution(before, num_requests, "Before failure")

    # Simulate failure of Server 2
    print("\n  Simulating failure: removing 'Server 2' from the ring...")
    ring.remove_server("Server 2")

    after = run_load_test(2, num_requests, ring, request_ids)
    print_distribution(after, num_requests, "After failure (Server 2 removed)")


def experiment_a4(num_requests: int = 10000) -> None:
    print("\n" + "█" * 60)
    print("  EXPERIMENT A-4: Modify Hash Functions and Repeat A-1/A-2")
    print(f"  Requests per run: {num_requests:,}")
    print("█" * 60)

    for idx, (rq, sv) in enumerate(
        [
            (modified_request_hash_1, modified_server_hash_1),
            (modified_request_hash_2, modified_server_hash_2),
        ],
        start=1,
    ):
        print(f"\n  ===== Hash Set {idx} =====")
        # A-1 like run (N=3)
        ring = ConsistentHashRing(
            num_slots=DEFAULT_NUM_SLOTS,
            num_virtual=DEFAULT_K,
            request_hash=rq,
            server_hash=sv,
        )
        for i in range(1, 4):
            ring.add_server(f"Server {i}")

        request_ids = generate_request_ids(num_requests, seed=42)
        dist = run_load_test(3, num_requests, ring, request_ids)
        print_distribution(dist, num_requests, f"A-1 with Modified Hash Set {idx}")

        # A-2 like run (N=2..6)
        for n in range(2, 7):
            ring_n = ConsistentHashRing(
                num_slots=DEFAULT_NUM_SLOTS,
                num_virtual=DEFAULT_K,
                request_hash=rq,
                server_hash=sv,
            )
            for i in range(1, n + 1):
                ring_n.add_server(f"Server {i}")

            dist_n = run_load_test(n, num_requests, ring_n, request_ids)
            avg_load = sum(dist_n.values()) / n
            print(f"    N={n}: avg load = {avg_load:.2f} (Hash Set {idx})")


# ─── Main ──────────────────────────────────────────────────────────────────


def main() -> None:
    print("Starting run_analysis.py...")
    # Default run: do everything in order.
    experiment_a1()
    experiment_a2()
    experiment_a3()
    experiment_a4()
    print("\nDone.")


if __name__ == "__main__":
    main()

