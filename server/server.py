#!/usr/bin/env python3
"""
A simple web server for the load balancer assignment.
Handles GET/POST/DELETE with /home and /heartbeat endpoints.
"""

import os
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
import json


SERVER_ID = os.environ.get("SERVER_ID", "0")


class ServerHandler(BaseHTTPRequestHandler):
    """Handles HTTP requests for this server replica."""

    def _send_json_response(self, status_code: int, data: dict):
        """Sends a JSON response back to the client."""
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode("utf-8"))

    def _send_empty_response(self, status_code: int = 200):
        """Sends an empty response with just a status code."""
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(b"")

    def do_GET(self):
        """Handles GET requests — /home and /heartbeat."""
        parsed_path = self.path.rstrip("/")

        if parsed_path == "/home" or parsed_path == "" or parsed_path == "/":
            response = {
                "message": f"Hello from Server: {SERVER_ID}",
                "status": "successful",
            }
            self._send_json_response(200, response)

        elif parsed_path == "/heartbeat":
            self._send_empty_response(200)

        else:
            response = {
                "message": f"<Error> '{self.path}' endpoint does not exist in server replicas",
                "status": "failure",
            }
            self._send_json_response(400, response)

    def do_POST(self):
        """Handles POST requests — always returns 400."""
        response = {
            "message": f"<Error> '{self.path}' endpoint does not exist in server replicas",
            "status": "failure",
        }
        self._send_json_response(400, response)

    def do_DELETE(self):
        """Handles DELETE requests — always returns 400."""
        response = {
            "message": f"<Error> '{self.path}' endpoint does not exist in server replicas",
            "status": "failure",
        }
        self._send_json_response(400, response)

    def log_message(self, format, *args):
        """Adds server ID to log output."""
        sys.stderr.write(
            f"[Server {SERVER_ID}] {self.address_string()} - {format % args}\n"
        )


def run_server(host="0.0.0.0", port=5000):
    """Starts the HTTP server — runs forever until Ctrl+C."""
    server = HTTPServer((host, port), ServerHandler)
    print(f"[Server {SERVER_ID}] Starting on {host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print(f"[Server {SERVER_ID}] Shutting down...")
        server.server_close()


if __name__ == "__main__":
    run_server()