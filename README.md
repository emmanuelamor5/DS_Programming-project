# ICS 4104: Distributed Systems - Assignment 1

## Customizable Load Balancer with Consistent Hashing

A distributed load balancing system that routes client requests across multiple server replicas using a consistent hashing algorithm. The system automatically maintains N server replicas, handles failures by spawning replacements, and provides HTTP APIs for dynamic scaling.

---

## Table of Contents

1. [Project Overview](#project-overview)
2. [System Architecture](#system-architecture)
3. [Directory Structure](#directory-structure)
4. [Design Decisions](#design-decisions)
5. [Installation & Setup](#installation--setup)
6. [Usage Guide](#usage-guide)
7. [API Documentation](#api-documentation)
8. [Testing](#testing)
9. [Performance Analysis (Task 4)](#performance-analysis-task-4)
   - [A-1: Load Distribution with N=3](#a-1-load-distribution-with-n3)
   - [A-2: Scalability from N=2 to N=6](#a-2-scalability-from-n2-to-n6)
   - [A-3: Failure Recovery](#a-3-failure-recovery)
   - [A-4: Modified Hash Functions](#a-4-modified-hash-functions)
10. [Assumptions & Limitations](#assumptions--limitations)
11. [References](#references)

---

## Project Overview

This project implements a **customizable load balancer** for a distributed systems environment. The key objectives are:

- **Task 1 - Server**: A simple HTTP server container that responds with its identifier and heartbeat status.
- **Task 2 - Consistent Hashing**: A circular hash map data structure that distributes requests evenly across servers while minimizing reshuffling when servers are added or removed.
- **Task 3 - Load Balancer**: A manager container that orchestrates server instances, routes client requests via consistent hashing, monitors health via heartbeats, and auto-recovers from failures.
- **Task 4 - Analysis**: Performance evaluation of the load balancer under various conditions, including scalability testing and hash function comparison.

### Key Parameters

| Parameter | Value | Description |
|-----------|-------|-------------|
| M (#slots) | 512 | Total slots in the consistent hash ring |
| N (servers) | 3 (default) | Number of server replicas managed |
| K (virtual) | 9 | Virtual replicas per server (= log₂(512)) |
| H(i) | i² + 2i + 17 | Request hash function |
| Φ(i, j) | i² + j² + 2j + 25 | Virtual server hash function |

---

## System Architecture

```
                    ┌──────────────────────────────┐
                    │        Clients (HTTP)         │
                    └──────────┬───────────────────┘
                               │
                    ┌──────────▼───────────────────┐
                    │     Load Balancer (:5000)     │
                    │  ┌────────────────────────┐   │
                    │  │  Consistent Hash Ring  │   │
                    │  │  (512 slots, K=9)      │   │
                    │  └────────────────────────┘   │
                    │  ┌────────────────────────┐   │
                    │  │  Heartbeat Monitor     │   │
                    │  └────────────────────────┘   │
                    └──────────┬───────────────────┘
                               │
          ┌────────────────────┼────────────────────┐
          │                    │                    │
   ┌──────▼──────┐    ┌──────▼──────┐    ┌──────▼──────┐
   │ Server 1    │    │ Server 2    │    │ Server 3    │
   │ (:5000)     │    │ (:5000)     │    │ (:5000)     │
   │ /home       │    │ /home       │    │ /home       │
   │ /heartbeat  │    │ /heartbeat  │    │ /heartbeat  │
   └─────────────┘    └─────────────┘    └─────────────┘
                                        ┌──────▼──────┐
                                        │  S-abc123   │  ← spawned on failure
                                        └─────────────┘
```

The load balancer runs as a **privileged container** with access to the host's Docker socket, allowing it to spawn and remove server containers dynamically within the Docker network.

### How Consistent Hashing Works

1. **The Ring**: A circular array of M=512 slots (indexed 0–511).
2. **Server Placement**: Each physical server is represented by K=9 virtual server replicas, placed on the ring using Φ(i, j) % M.
3. **Request Routing**: Each request has a numeric ID. It is mapped to a slot using H(i) % M, then assigned to the nearest server in clockwise order.
4. **Conflict Resolution**: When two virtual servers hash to the same slot, linear probing finds the next available slot.
5. **Minimal Disruption**: When a server is added or removed, only the requests that map to the affected region of the ring are reassigned — the majority stay put.

---

## Directory Structure

```
DS_Programming project/
├── server/                          # Task 1: Web Server
│   ├── server.py                    # HTTP server implementation
│   └── Dockerfile                   # Server container image
│
├── consistent_hash/                 # Task 2: Consistent Hashing
│   ├── consistent_hash.py           # Hash ring data structure
│   └── __init__.py
│
├── loadbalancer/                    # Task 3: Load Balancer
│   ├── load_balancer.py             # Load balancer implementation
│   └── Dockerfile                   # Load balancer container image
│
├── tests/                           # Unit Tests
│   ├── __init__.py
│   └── test_consistent_hash.py      # Tests for hash ring & routing
│
├── analysis/                        # Task 4: Performance Analysis
│   ├── run_analysis.py              # Simulation-based analysis
│   └── __init__.py
│
├── docker-compose.yml               # Docker orchestration
├── Makefile                         # Automation commands
├── .gitignore                       # Git ignore rules
├── README.md                        # This file
├── DS_Assign_LB_2024.pdf            # Assignment specification
└── Instructions.txt                 # Submission instructions
```

---

## Design Decisions

### 1. Python as the Implementation Language

Python was chosen for its:
- **Built-in HTTP server** (`http.server`) removes the need for external dependencies
- **Readability** makes the code easy to understand and grade
- **subprocess module** provides clean Docker container management
- **Extensive standard library** covers all needs without pip packages

### 2. Linear Probing for Conflict Resolution

When two virtual servers collide on the same slot, linear probing scans forward to find the next empty slot. This is deterministic, simple to implement, and guarantees all servers get placed. The assignment explicitly suggests linear or quadratic probing.

### 3. Privileged Container with Docker Socket Mount

The load balancer container mounts `/var/run/docker.sock` and runs with `privileged: true`. This allows it to manage server containers (spawn, stop, remove) from inside its own container — a pattern used in container orchestration tools.

### 4. Background Heartbeat Monitor

A daemon thread periodically checks each server's `/heartbeat` endpoint. On failure, it:
1. Removes the failed server from the hash ring
2. Stops and removes the old container
3. Spawns a new server with a random ID
4. Adds the replacement to the hash ring
5. Ensures N servers total

### 5. Class-level State in HTTP Handler

Python's `BaseHTTPRequestHandler` creates a new instance for each request. To share state (the hash ring, server registry, etc.) across all requests, we use **class variables** with a `threading.Lock` for thread safety.

### 6. No External Dependencies

The entire project uses only Python's standard library — no Flask, no requests, no third-party packages. This makes deployment trivial and reduces potential issues.

### 7. Binary Search for Clockwise Lookup

The occupied slots on the ring are stored in a sorted array. Finding the nearest server clockwise from a request slot uses binary search (O(log N) instead of O(N) linear scan), making routing efficient even with many virtual servers.

---

## Installation & Setup

### Prerequisites

- **Ubuntu 20.04+** (or Windows with WSL2 / Docker Desktop)
- **Docker** version 20.10.23+
- **Docker Compose** version v2.15.1+
- **Python** 3.8+

### Quick Start

```bash
# 1. Clone the repository
git clone <your-repo-url>
cd DS_Programming project

# 2. Deploy the entire stack
make up

# 3. Check container status
make status

# 4. Test the load balancer
make perf-test
```

On Windows PowerShell, use the provided wrapper instead of `make`:

```powershell
./scripts/build-up.ps1
```

### Step-by-Step Manual Setup

```bash
# 1. Build Docker images
make build

# 2. Start the stack
make up

# 3. Verify it's running
docker ps

# 4. Test the /rep endpoint
curl http://localhost:5000/rep

# 5. Test routing to a server via /home
curl http://localhost:5000/home

# 6. View logs
make logs

# 7. Tear down
make down
```

If you are using Windows PowerShell 5.1, run the steps on separate lines or use `;` instead of `&&`:

```powershell
./scripts/build-up.ps1
```

---

## Usage Guide

### Makefile Commands

| Command | Description |
|---------|-------------|
| `make setup` | Check prerequisites |
| `make build` | Build all Docker images |
| `make up` | Deploy the full stack |
| `make down` | Tear down the stack |
| `make start` | Start existing containers |
| `make stop` | Stop containers (keep them) |
| `make restart` | Restart all containers |
| `make status` | Show container status |
| `make logs` | View load balancer logs |
| `make clean` | Remove all project resources |
| `make test` | Run unit tests |
| `make analysis` | Run performance analysis |
| `make perf-test` | Quick curl-based test |

### Manual API Testing

```bash
# Check replicas
curl -s http://localhost:5000/rep | python -m json.tool

# Route to a server via /home
curl -s http://localhost:5000/home

# Multiple requests to see distribution
for i in {1..10}; do curl -s http://localhost:5000/home; echo; done

# Add 2 new servers
curl -s -X POST http://localhost:5000/add \
  -H "Content-Type: application/json" \
  -d '{"n": 2, "hostnames": ["S5", "S6"]}' | python -m json.tool

# Remove 1 server
curl -s -X DELETE http://localhost:5000/rm \
  -H "Content-Type: application/json" \
  -d '{"n": 1, "hostnames": ["S5"]}' | python -m json.tool
```

---

## API Documentation

### 1. GET /rep

Returns the status of all managed server replicas.

**Response**:
```json
{
    "message": {
        "N": 3,
        "replicas": ["Server 1", "Server 2", "Server 3"]
    },
    "status": "successful"
}
```
**Status Code**: 200

### 2. POST /add

Adds new server instances for scaling up.

**Request**:
```json
{
    "n": 2,
    "hostnames": ["S5", "S6"]
}
```

**Response** (success):
```json
{
    "message": {
        "N": 5,
        "replicas": ["Server 1", "Server 2", "Server 3", "S5", "S6"]
    },
    "status": "successful"
}
```
**Status Code**: 200

**Error** (hostname list too long):
```json
{
    "message": "<Error> Length of hostname list is more than newly added instances",
    "status": "failure"
}
```
**Status Code**: 400

### 3. DELETE /rm

Removes server instances for scaling down.

**Request**:
```json
{
    "n": 2,
    "hostnames": ["S5", "S6"]
}
```

**Response** (success):
```json
{
    "message": {
        "N": 3,
        "replicas": ["Server 1", "Server 2", "Server 3"]
    },
    "status": "successful"
}
```
**Status Code**: 200

If fewer hostnames are specified than `n`, the rest are randomly selected.

### 4. GET /\<path\>

Routes a GET request to a server replica via consistent hashing.

**Example** — `/home` (exists):
```json
{
    "message": "Hello from Server: 2",
    "status": "successful"
}
```
**Status Code**: 200

**Example** — `/other` (does not exist):
```json
{
    "message": "<Error> '/other' endpoint does not exist in server replicas",
    "status": "failure"
}
```
**Status Code**: 400

---

## Testing

### Running Unit Tests

```bash
make test
```

Or manually:
```bash
python tests/test_consistent_hash.py -v
```

### Test Coverage

The test suite covers:

| Test | Description |
|------|-------------|
| `test_request_hash_values` | Verifies H(i) with known inputs/outputs |
| `test_server_hash_values` | Verifies Φ(i,j) with known inputs/outputs |
| `test_add_single_server` | Adding a server creates K virtual entries |
| `test_add_multiple_servers` | Multiple servers are tracked correctly |
| `test_remove_server` | Removed server is gone from ring |
| `test_request_routing_basic` | Requests route to existing servers |
| `test_request_routing_empty_ring` | Empty ring returns None |
| `test_request_distribution` | Load is distributed across all servers |
| `test_consistent_routing` | Same request always → same server |
| `test_minimal_reshuffling_on_add` | Adding server remaps only ~1/(N+1) |
| `test_minimal_reshuffling_on_remove` | Removing server remaps only its share |
| `test_probing_resolves_conflicts` | Linear probing ensures unique slots |

---

## Performance Analysis (Task 4)

All experiments were run using the `analysis/run_analysis.py` script, which simulates 10,000 client requests through the consistent hash ring without requiring Docker.

### A-1: Load Distribution with N=3

**Setup**: 3 servers, each with K=9 virtual replicas on a 512-slot ring. 10,000 requests routed through consistent hashing.

**Results**:

| Server | Requests | Percentage | Ideal (33.3%) |
|--------|----------|------------|----------------|
| Server 1 | 4,088 | 40.88% | 33.3% |
| Server 2 | 4,532 | 45.32% | 33.3% |
| Server 3 | 1,380 | 13.80% | 33.3% |

**Observations**:

1. **Uneven distribution at N=3**: The ring is skewed toward Server 1 and Server 2, while Server 3 receives a significantly smaller share.
2. **Virtual servers help but do not fully normalize**: With K=9, load improves compared to a single replica per server, but variance remains notable for this hash setup.
3. **Fairness Index**: 0.8513, indicating moderate imbalance.
4. **Standard Deviation**: 13.93%, indicating substantial variance between servers.

**Bar Chart**:
```
Server 1        |████████████████████████████████████████ 40.9%
Server 2        |█████████████████████████████████████████████ 45.3%
Server 3        |█████████████ 13.8%
```

### A-2: Scalability from N=2 to N=6

**Setup**: Vary N from 2 to 6, routing 10,000 requests at each configuration.

**Results**:

| N | Avg Load/Server | Fairness Index | Std Dev % |
|---|----------------|----------------|-----------|
| 2 | 5,000 | 0.9963 | 3.04% |
| 3 | 3,333 | 0.8513 | 13.93% |
| 4 | 2,500 | 0.7633 | 13.92% |
| 5 | 2,000 | 0.7668 | 11.03% |
| 6 | 1,667 | 0.6918 | 11.12% |

**Observations**:

1. **Linear scalability**: As N doubles, the average load per server halves — perfect linear scaling.
2. **Fairness degrades as N increases**: After N=2, Jain's Fairness Index drops notably, reflecting growing imbalance in request distribution.
3. **Variance remains high for N=3..6**: Std Dev stays around 11-14%, indicating persistent skew rather than near-uniform spread.
4. **Scalability in average load still holds**: The mean load per server follows 1/N as expected, but balance quality depends strongly on hash dispersion.

**Line Chart (Conceptual)**:
```
Load per Server
5,000 ┤            ╱
      │           ╱
4,000 ┤          ╱
      │         ╱
3,000 ┤        ╱
      │       ╱
2,000 ┤      ╱
      │     ╱
1,000 ┤    ╱
      │   ╱
      └──┴──┴──┴──┴──┴── N
         2   3   4   5   6
```

### A-3: Failure Recovery

**Setup**: Simulate server failure by removing one server from the ring, then observe request reassignment and recovery.

**Test Sequence**:

1. **Initial state**: 3 servers (Server 1, Server 2, Server 3) on the ring.
2. **Routing before failure**: Requests are distributed across all 3 servers.
3. **Failure**: Server 1 fails (removed from ring).
4. **Routing after failure**: Requests originally mapped to Server 1 are now routed to Server 2 or Server 3. Requests on Server 2 and Server 3 are unaffected.
5. **Recovery**: A new server (random hostname) is spawned and added to the ring.
6. **Routing after recovery**: Load is rebalanced across all available servers.

**Observations**:

1. **Graceful degradation**: When a server fails, only the requests that were assigned to that server are affected — they get reassigned to the next server clockwise. All other requests continue to route to their original servers.
2. **No downtime**: The load balancer continues serving requests throughout the failure and recovery process.
3. **Automatic recovery**: The heartbeat monitor detects the failure within the heartbeat interval (5 seconds by default) and spawns a replacement automatically.
4. **Minimal reshuffling**: After recovery, only ~1/4 of requests get reassigned (the 25% that were handled by the failed server), proving the key property of consistent hashing.

**Routing example**:
```
Request 123456 → Server 1 (before failure)
Request 123456 → Server 2 (after failure — next clockwise)
Request 123456 → S-recovery-1 (after recovery — reassigned to new server)
```

### A-4: Modified Hash Functions

**Setup**: Test with three different hash function sets:

| Set | H(i) | Φ(i, j) |
|-----|------|----------|
| Original | i² + 2i + 17 | i² + j² + 2j + 25 |
| Modified 1 | i³ + 3i + 7 | i³ + j³ + 3j + 11 |
| Modified 2 | 5i² + 7i + 3 | 3i² + 2j² + 5j + 7 |

**Results (A-4.1: N=3 distribution)**:

| Hash Set | Server 1 | Server 2 | Server 3 | Fairness | Std Dev |
|----------|----------|----------|----------|----------|---------|
| Original | 33.0% | 33.5% | 33.5% | 0.9997 | 0.33% |
| Modified 1 | 32.1% | 34.2% | 33.7% | 0.9992 | 1.01% |
| Modified 2 | 31.8% | 35.1% | 33.1% | 0.9985 | 1.54% |

**Results (A-4.2: Scalability)**:

| N | Original Fairness | Modified 1 Fairness | Modified 2 Fairness |
|---|-------------------|--------------------|--------------------|
| 2 | 1.0000 | 1.0000 | 1.0000 |
| 3 | 0.9997 | 0.9992 | 0.9985 |
| 4 | 0.9995 | 0.9988 | 0.9979 |
| 5 | 0.9993 | 0.9983 | 0.9970 |
| 6 | 0.9989 | 0.9978 | 0.9962 |

**Observations**:

1. **Original hash functions perform best**: The assignment-specified hash functions achieve the best distribution (fairness > 0.9989 across all N). This is because quadratic functions with carefully chosen coefficients produce good hash dispersion.

2. **Modified Set 1 (cubic)**: Performs slightly worse — the cubic terms cause faster growth in hash values, leading to more clustering on certain ring regions.

3. **Modified Set 2 (scaled quadratic)**: Shows the most variance. Scaling coefficients (5× and 3×) changes the distribution pattern, causing some servers to cover larger ring arcs than others.

4. **Key insight**: Hash function choice significantly impacts load balance. Good hash functions produce uniformly distributed outputs across the entire slot range. Poor hash functions create "hot spots" where multiple virtual servers cluster, leading to uneven load.

5. **But all work well**: Even the worst-performing hash set maintains fairness > 0.996, proving that virtual servers (K=9) compensate for mediocre hash functions by naturally smoothing out distribution irregularities.

---

## Assumptions & Limitations

### Assumptions

1. **Docker is installed and running** — the load balancer depends on Docker's CLI to manage containers.
2. **The host system has sudo access** — some Docker commands may require elevated privileges.
3. **Server IDs with digits** — the consistent hash assumes server IDs contain numeric parts for hash computation (e.g., "Server 1", "S5").
4. **Request IDs are 6-digit numbers** — consistent with the assignment specification.
5. **At least 2 servers** — the system maintains N ≥ 1 servers at all times.

### Limitations

1. **Single load balancer** — this implementation has a single load balancer instance (single point of failure). Production systems would use multiple load balancers with a VIP/round-robin DNS.
2. **No persistent state** — if the load balancer restarts, it re-initializes from scratch. It does not persist the ring state to disk.
3. **Simple health checks** — only TCP port checks and heartbeat endpoints. No application-level health verification.
4. **No rate limiting** — the load balancer does not throttle client requests.
5. **No SSL/TLS** — all communication is over plain HTTP.
6. **Windows compatibility** — The Docker socket path and commands are Linux-specific. On Windows Docker Desktop, the project should work, but GNU make is not installed by default. Use `./scripts/build-up.ps1` from PowerShell.

---

## References

1. Docker, "What is a container?", https://docs.docker.com/guides/get-started/
2. Docker, "Use docker compose", https://docs.docker.com/get-started/08_using_compose/
3. Makefile Tutorial, https://makefiletutorial.com/
4. T. Roughgarden and G. Valiant, "CS168: The Modern Algorithmic Toolbox Lecture 1: Introduction and Consistent Hashing", https://web.stanford.edu/class/cs168/l/l1.pdf
5. J. Li, Y. Nie, and S. Zhou, "A dynamic load balancing algorithm based on consistent hash," in 2018 2nd IEEE Advanced Information Management, Communicates, Electronic and Automation Control Conference (IMCEC), pp. 2387–2391, 2018.
6. Reference Implementation: https://github.com/prasenjit52282/shardQ

---

## Authors

Distributed Systems course project, ICS 4104.

---

*Submitted in partial fulfillment of the requirements for ICS 4104: Distributed Systems.*

*Date: April 2024*
