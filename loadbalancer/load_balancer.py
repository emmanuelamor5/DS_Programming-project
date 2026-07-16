#!/usr/bin/env python3
"""
ICS 4104: Distributed Systems - Assignment 1
Task 3: Load Balancer

The load balancer manages N server containers using a consistent hash ring.
It exposes HTTP endpoints for configuration and status checking, routes client
requests to the appropriate server, and maintains N replicas even in case of failure.

Endpoints:
    GET  /rep       - Returns status of managed replicas
    POST /add       - Adds new server instances
    DELETE /rm      - Removes server instances
    GET  /<path>    - Routes to a server replica via consistent hashing
"""

import os
import sys
import json
import random
import string
import threading
import time
import subprocess
import socket
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from consistent_hash.consistent_hash import ConsistentHashRing, DEFAULT_NUM_SLOTS, DEFAULT_K


DEFAULT_N: int = int(os.environ.get("N", "3"))
LOAD_BALANCER_PORT: int = int(os.environ.get("LB_PORT", "5000"))
HEARTBEAT_INTERVAL: int = int(os.environ.get("HEARTBEAT_INTERVAL", "5"))
HEARTBEAT_TIMEOUT: int = int(os.environ.get("HEARTBEAT_TIMEOUT", "2"))
DOCKER_NETWORK: str = os.environ.get("DOCKER_NETWORK", "ds_network")
SERVER_IMAGE: str = os.environ.get("SERVER_IMAGE", "ds-server:latest")


class ServerManager:
    """
    Manages Docker containers for server replicas.
    Handles spawning, removing, and health-checking containers.
    """

    def __init__(self, network: str = DOCKER_NETWORK, image: str = SERVER_IMAGE):
        self.network = network
        self.image = image
        self.containers: Dict[str, str] = {}

    @staticmethod
    def _docker_safe_name(name: str) -> str:
        """Convert an arbitrary server ID into a Docker-safe container name."""
        safe = []
        for ch in name.lower():
            if ch.isalnum() or ch in {"-", "_", "."}:
                safe.append(ch)
            else:
                safe.append("-")
        result = "".join(safe).strip("-")
        while "--" in result:
            result = result.replace("--", "-")
        return result or "server"

    def _run_docker_command(self, cmd: List[str]) -> Tuple[bool, str]:
        """Run a docker command and return (success, output)."""
        try:
            result = subprocess.run(
                cmd, capture_output=True, text=True, timeout=30
            )
            if result.returncode == 0:
                return True, result.stdout.strip()
            else:
                return False, result.stderr.strip()
        except subprocess.TimeoutExpired:
            return False, "Docker command timed out"
        except FileNotFoundError:
            return False, "Docker not found. Is Docker installed?"
        except Exception as e:
            return False, str(e)

    def spawn_container(self, server_id: str) -> bool:
        """
        Spawn a new Docker container for the given server_id.

        The container hostname (and container name) is set to a sanitized version of server_id.
        The SERVER_ID environment variable is set inside the container.
        The container is attached to the internal docker network.
        """
        container_name = self._docker_safe_name(server_id)

        success, output = self._run_docker_command(
            ["docker", "ps", "-a", "--filter", f"name=^{container_name}$",
             "--format", "{{.Names}}"]
        )
        if success and container_name in output:
            self._run_docker_command(["docker", "start", container_name])
            self.containers[server_id] = container_name
            print(f"[ServerManager] Container '{container_name}' already exists. Started it.")
            return True

        cmd = [
            "docker", "run",
            "--name", container_name,
            "--network", self.network,
            "--network-alias", container_name,
            "-e", f"SERVER_ID={server_id}",
            "-d",
            self.image
        ]

        success, output = self._run_docker_command(cmd)
        if success:
            self.containers[server_id] = container_name
            print(f"[ServerManager] Spawned container '{container_name}' (ID: {output[:12]})")
            return True
        else:
            print(f"[ServerManager] Failed to spawn container '{container_name}': {output}")
            return False

    def remove_container(self, server_id: str) -> bool:
        """Stop and remove a container by server_id."""
        container_name = self.containers.get(server_id, server_id)

        success_stop, output_stop = self._run_docker_command(
            ["docker", "stop", container_name]
        )

        success_rm, output_rm = self._run_docker_command(
            ["docker", "rm", container_name]
        )

        if server_id in self.containers:
            del self.containers[server_id]

        if success_stop or success_rm:
            print(f"[ServerManager] Removed container '{container_name}'")
            return True
        else:
            print(f"[ServerManager] Warning: Could not fully remove '{container_name}': {output_rm}")
            return False

    def check_heartbeat(self, server_id: str) -> bool:
        """
        Check if a server container is healthy via its /heartbeat endpoint.
        Uses the container hostname within the Docker network.
        """
        container_name = self.containers.get(server_id)
        if not container_name:
            return False

        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(HEARTBEAT_TIMEOUT)
            result = sock.connect_ex((container_name, 5000))
            sock.close()
            return result == 0
        except Exception:
            return False

    def get_container_name(self, server_id: str) -> Optional[str]:
        """Get the container name for a server_id."""
        return self.containers.get(server_id)

    def get_all_container_names(self) -> List[str]:
        """Get all container names."""
        return list(self.containers.values())

    def cleanup_all(self) -> None:
        """Stop and remove all managed containers."""
        for server_id in list(self.containers.keys()):
            self.remove_container(server_id)


class LoadBalancer(BaseHTTPRequestHandler):
    """
    HTTP request handler for the load balancer.
    Routes requests, manages server replicas, and handles failures.
    """

    hash_ring: ConsistentHashRing = ConsistentHashRing(
        num_slots=DEFAULT_NUM_SLOTS,
        num_virtual=DEFAULT_K
    )
    server_manager: ServerManager = ServerManager()
    server_id_to_hostname: Dict[str, str] = {}
    hostname_to_server_id: Dict[str, str] = {}
    lock: threading.Lock = threading.Lock()
    running: bool = True

    heartbeat_thread: Optional[threading.Thread] = None

    @classmethod
    def initialize(cls, num_initial_servers: int = DEFAULT_N):
        """Initialize the load balancer with N server containers."""
        print(f"[LoadBalancer] Initializing with {num_initial_servers} servers...")
        for i in range(1, num_initial_servers + 1):
            server_id = f"Server {i}"
            success = cls.server_manager.spawn_container(server_id)
            if success:
                cls.hash_ring.add_server(server_id)
                hostname = cls.server_manager.get_container_name(server_id) or server_id
                cls.server_id_to_hostname[server_id] = hostname
                cls.hostname_to_server_id[hostname] = server_id

        cls._start_heartbeat_monitor()

        print(f"[LoadBalancer] Initialized with {len(cls.server_id_to_hostname)} replicas.")
        ring_state = cls.hash_ring.get_ring_state()
        print(f"[LoadBalancer] Ring state: {ring_state['occupied_slots']} slots occupied "
              f"by {len(ring_state['servers'])} servers")

    @classmethod
    def _start_heartbeat_monitor(cls):
        """Start a background thread to monitor server heartbeats."""
        def monitor():
            while cls.running:
                time.sleep(HEARTBEAT_INTERVAL)
                with cls.lock:
                    failed_servers = []
                    for server_id in list(cls.server_id_to_hostname.keys()):
                        alive = cls.server_manager.check_heartbeat(server_id)
                        if not alive:
                            print(f"[HeartbeatMonitor] Server '{server_id}' FAILED heartbeat!")
                            failed_servers.append(server_id)

                    for server_id in failed_servers:
                        cls._handle_server_failure(server_id)

        cls.heartbeat_thread = threading.Thread(target=monitor, daemon=True)
        cls.heartbeat_thread.start()
        print(f"[LoadBalancer] Heartbeat monitor started (interval={HEARTBEAT_INTERVAL}s).")

    @classmethod
    def _handle_server_failure(cls, failed_server_id: str):
        """
        Handle a server failure by removing it from the ring and spawning a replacement.
        """
        print(f"[LoadBalancer] Handling failure of '{failed_server_id}'...")

        cls.hash_ring.remove_server(failed_server_id)

        hostname = cls.server_id_to_hostname.pop(failed_server_id, None)
        if hostname:
            cls.hostname_to_server_id.pop(hostname, None)

        cls.server_manager.remove_container(failed_server_id)

        new_server_id = cls._generate_random_server_id()
        print(f"[LoadBalancer] Spawning replacement server '{new_server_id}'...")

        success = cls.server_manager.spawn_container(new_server_id)
        if success:
            cls.hash_ring.add_server(new_server_id)
            hostname = cls.server_manager.get_container_name(new_server_id) or new_server_id
            cls.server_id_to_hostname[new_server_id] = hostname
            cls.hostname_to_server_id[hostname] = new_server_id
            print(f"[LoadBalancer] Replacement server '{new_server_id}' spawned and added to ring.")

            cls._ensure_n_servers()

    @classmethod
    def _ensure_n_servers(cls):
        """Ensure we have exactly the expected number of servers (N)."""
        expected_n = int(os.environ.get("N", str(DEFAULT_N)))
        current_count = len(cls.server_id_to_hostname)
        if current_count < expected_n:
            needed = expected_n - current_count
            print(f"[LoadBalancer] Need {needed} more server(s) to reach N={expected_n}.")
            for _ in range(needed):
                new_id = cls._generate_random_server_id()
                success = cls.server_manager.spawn_container(new_id)
                if success:
                    cls.hash_ring.add_server(new_id)
                    hostname = cls.server_manager.get_container_name(new_id) or new_id
                    cls.server_id_to_hostname[new_id] = hostname
                    cls.hostname_to_server_id[hostname] = new_id

    @staticmethod
    def _generate_random_server_id(length: int = 6) -> str:
        """Generate a random server ID (hostname) of alphanumeric characters."""
        suffix = ''.join(random.choices(string.ascii_lowercase + string.digits, k=length))
        return f"S-{suffix}"

    def _send_json_response(self, status_code: int, data: dict):
        """Send a JSON response."""
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode("utf-8"))

    def _send_error_response(self, status_code: int, message: str):
        """Send an error JSON response."""
        self._send_json_response(status_code, {
            "message": f"<Error> {message}",
            "status": "failure",
        })

    def _read_payload(self) -> Optional[Dict]:
        """Read and parse the JSON payload from the request body."""
        content_length = int(self.headers.get("Content-Length", 0))
        if content_length == 0:
            return None
        try:
            body = self.rfile.read(content_length)
            return json.loads(body.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            return None

    def do_GET(self):
        """Handle GET requests to the load balancer."""
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")

        with LoadBalancer.lock:
            if path == "/rep":
                self._handle_get_rep()
            elif path.startswith("/"):
                self._handle_routed_get(path)

    def do_POST(self):
        """Handle POST requests to the load balancer."""
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")

        with LoadBalancer.lock:
            if path == "/add":
                self._handle_add()
            else:
                self._send_error_response(400, f"'{path}' endpoint does not exist")

    def do_DELETE(self):
        """Handle DELETE requests to the load balancer."""
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")

        with LoadBalancer.lock:
            if path == "/rm":
                self._handle_rm()
            else:
                self._send_error_response(400, f"'{path}' endpoint does not exist")

    def _handle_get_rep(self):
        """
        GET /rep - Return the status of replicas.
        """
        replicas = list(LoadBalancer.server_id_to_hostname.keys())
        response = {
            "message": {
                "N": len(replicas),
                "replicas": replicas,
            },
            "status": "successful",
        }
        self._send_json_response(200, response)

    def _handle_add(self):
        """
        POST /add - Add new server instances.

        Expected JSON payload:
        {
            "n": <number_of_instances>,
            "hostnames": ["optional", "list", "of", "hostnames"]
        }

        Hostnames list must be <= n. If shorter or empty, random names are generated.
        """
        payload = self._read_payload()
        if not payload or "n" not in payload:
            self._send_error_response(400, "Invalid payload. 'n' field is required.")
            return

        n = payload["n"]
        hostnames = payload.get("hostnames", [])

        if not isinstance(n, int) or n <= 0:
            self._send_error_response(400, "'n' must be a positive integer.")
            return

        if len(hostnames) > n:
            self._send_error_response(
                400, "Length of hostname list is more than newly added instances"
            )
            return

        while len(hostnames) < n:
            new_host = LoadBalancer._generate_random_server_id()
            hostnames.append(new_host)

        added_servers = []
        for hostname in hostnames:
            if hostname in LoadBalancer.hostname_to_server_id:
                print(f"[LoadBalancer] Hostname '{hostname}' already exists. Skipping.")
                continue

            server_id = hostname
            success = LoadBalancer.server_manager.spawn_container(server_id)
            if success:
                LoadBalancer.hash_ring.add_server(server_id)
                container_name = LoadBalancer.server_manager.get_container_name(server_id) or hostname
                LoadBalancer.server_id_to_hostname[server_id] = container_name
                LoadBalancer.hostname_to_server_id[container_name] = server_id
                added_servers.append(server_id)
                print(f"[LoadBalancer] Added server '{server_id}'")

        all_replicas = list(LoadBalancer.server_id_to_hostname.keys())
        response = {
            "message": {
                "N": len(all_replicas),
                "replicas": all_replicas,
            },
            "status": "successful",
        }
        self._send_json_response(200, response)

    def _handle_rm(self):
        """
        DELETE /rm - Remove server instances.

        Expected JSON payload:
        {
            "n": <number_of_instances_to_remove>,
            "hostnames": ["optional", "list", "of", "hostnames"]
        }

        Hostnames list must be <= n. If shorter or empty, random servers are selected.
        """
        payload = self._read_payload()
        if not payload or "n" not in payload:
            self._send_error_response(400, "Invalid payload. 'n' field is required.")
            return

        n = payload["n"]
        hostnames = payload.get("hostnames", [])

        if not isinstance(n, int) or n <= 0:
            self._send_error_response(400, "'n' must be a positive integer.")
            return

        if len(hostnames) > n:
            self._send_error_response(
                400, "Length of hostname list is more than removable instances"
            )
            return

        available = list(LoadBalancer.server_id_to_hostname.keys())
        if n > len(available):
            self._send_error_response(
                400, f"Not enough replicas to remove. Available: {len(available)}, Requested: {n}"
            )
            return

        to_remove = set()

        for hostname in hostnames:
            if hostname in LoadBalancer.hostname_to_server_id:
                server_id = LoadBalancer.hostname_to_server_id[hostname]
                to_remove.add(server_id)

        remaining_servers = [s for s in available if s not in to_remove]
        needed = n - len(to_remove)
        if needed > 0:
            to_remove.update(random.sample(remaining_servers, min(needed, len(remaining_servers))))

        removed_servers = []
        for server_id in to_remove:
            hostname = LoadBalancer.server_id_to_hostname.get(server_id, server_id)

            LoadBalancer.hash_ring.remove_server(server_id)

            LoadBalancer.server_manager.remove_container(server_id)

            LoadBalancer.server_id_to_hostname.pop(server_id, None)
            LoadBalancer.hostname_to_server_id.pop(hostname, None)
            removed_servers.append(server_id)
            print(f"[LoadBalancer] Removed server '{server_id}'")

        # Build remaining replica list
        all_replicas = list(LoadBalancer.server_id_to_hostname.keys())
        response = {
            "message": {
                "N": len(all_replicas),
                "replicas": all_replicas,
            },
            "status": "successful",
        }
        self._send_json_response(200, response)

    def _handle_routed_get(self, path: str):
        """
        Route a GET request to a server replica via consistent hashing.

        The path is used to generate a consistent request ID for routing.
        """
        if not LoadBalancer.server_id_to_hostname:
            self._send_error_response(503, "No server replicas available")
            return

        # Generate a deterministic request ID from the path
        # Using a simple hash for reproducibility
        request_id = self._path_to_request_id(path)

        # Get the target server from the consistent hash ring
        target_server_id = LoadBalancer.hash_ring.get_server_for_request(request_id)

        if not target_server_id:
            self._send_error_response(503, "No server replicas available")
            return

        hostname = LoadBalancer.server_id_to_hostname.get(target_server_id)
        if not hostname:
            self._send_error_response(500, f"Server '{target_server_id}' not found in container registry")
            return

        # Forward the request to the target server
        try:
            self._forward_request(hostname, 5000, path)
        except Exception as e:
            print(f"[LoadBalancer] Error forwarding to '{hostname}': {e}")
            self._send_error_response(502, f"Failed to reach server '{target_server_id}'")

    def _forward_request(self, host: str, port: int, path: str):
        """
        Forward an HTTP GET request to the target server and relay the response.

        Uses raw socket communication to avoid external dependencies.
        """
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(5)
            sock.connect((host, port))

            # Build HTTP GET request
            request_line = f"GET {path} HTTP/1.1\r\n"
            headers = (
                f"Host: {host}:{port}\r\n"
                f"Connection: close\r\n"
                f"\r\n"
            )
            sock.sendall((request_line + headers).encode("utf-8"))

            # Read the response
            response = b""
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                response += chunk

            sock.close()

            # Parse the response (split headers and body)
            response_str = response.decode("utf-8", errors="replace")

            # Forward the status code and body to the original client
            # Extract status code from first line
            first_line_end = response_str.find("\r\n")
            first_line = response_str[:first_line_end]
            parts = first_line.split(" ")
            if len(parts) >= 2:
                try:
                    status_code = int(parts[1])
                except ValueError:
                    status_code = 500
            else:
                status_code = 500

            # Find the body (after double CRLF)
            body_start = response_str.find("\r\n\r\n")
            if body_start != -1:
                body = response_str[body_start + 4:]
            else:
                body = ""

            # Try to parse as JSON to forward properly
            try:
                body_json = json.loads(body)
                self._send_json_response(status_code, body_json)
            except (json.JSONDecodeError, ValueError):
                # Send as raw text
                self.send_response(status_code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(response)

        except socket.timeout:
            raise ConnectionError(f"Connection to {host}:{port} timed out")
        except ConnectionRefusedError:
            raise ConnectionError(f"Connection to {host}:{port} refused")

    def _path_to_request_id(self, path: str) -> int:
        """
        Convert a URL path to a numeric request ID for consistent hashing.

        Uses a simple hash to produce a 6-digit-like number from the path.
        """
        # Use Python's built-in hash for deterministic mapping
        h = 0
        for ch in path:
            h = (h * 31 + ord(ch)) & 0xFFFFFFFF
        # Ensure it's positive and in a reasonable range (6-digit like)
        return (h % 900000) + 100000

    def log_message(self, format, *args):
        """Override for cleaner load balancer logs."""
        sys.stderr.write(f"[LoadBalancer] {self.address_string()} - {format % args}\n")


def start_load_balancer(host="0.0.0.0", port=5000, num_initial_servers=DEFAULT_N):
    """Initialize and start the load balancer HTTP server."""
    # Ensure Docker network exists
    _ensure_docker_network(DOCKER_NETWORK)

    # Build the server image if needed
    _ensure_server_image()

    # Initialize the load balancer with N servers
    LoadBalancer.initialize(num_initial_servers)

    # Start the HTTP server
    server = HTTPServer((host, port), LoadBalancer)
    print(f"[LoadBalancer] Starting HTTP server on {host}:{port}")
    print(f"[LoadBalancer] Endpoints:")
    print(f"  GET  /rep     - Show replica status")
    print(f"  POST /add     - Add server instances")
    print(f"  DELETE /rm    - Remove server instances")
    print(f"  GET  /<path>  - Route to server via consistent hashing")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[LoadBalancer] Shutting down...")
        LoadBalancer.running = False
        LoadBalancer.server_manager.cleanup_all()
        server.server_close()
        print("[LoadBalancer] Cleanup complete.")


def _ensure_docker_network(network_name: str):
    """Ensure the Docker network exists; create it if not."""
    try:
        result = subprocess.run(
            ["docker", "network", "ls", "--filter", f"name=^{network_name}$",
             "--format", "{{.Name}}"],
            capture_output=True, text=True, timeout=10
        )
        if network_name not in result.stdout:
            print(f"[Setup] Creating Docker network '{network_name}'...")
            subprocess.run(
                ["docker", "network", "create", network_name],
                capture_output=True, text=True, timeout=10
            )
            print(f"[Setup] Docker network '{network_name}' created.")
        else:
            print(f"[Setup] Docker network '{network_name}' already exists.")
    except Exception as e:
        print(f"[Setup] Warning: Could not ensure Docker network: {e}")


def _ensure_server_image():
    """Build the server Docker image if it doesn't exist."""
    try:
        result = subprocess.run(
            ["docker", "images", "--filter", f"reference={SERVER_IMAGE}",
             "--format", "{{.Repository}}:{{.Tag}}"],
            capture_output=True, text=True, timeout=10
        )
        if SERVER_IMAGE not in result.stdout:
            server_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "server")
            print(f"[Setup] Building server image '{SERVER_IMAGE}' from {server_dir}...")
            subprocess.run(
                ["docker", "build", "-t", SERVER_IMAGE, server_dir],
                capture_output=True, text=True, timeout=120
            )
            print(f"[Setup] Server image '{SERVER_IMAGE}' built.")
        else:
            print(f"[Setup] Server image '{SERVER_IMAGE}' already exists.")
    except Exception as e:
        print(f"[Setup] Warning: Could not ensure server image: {e}")


if __name__ == "__main__":
    start_load_balancer()
