# ICS 4104: Distributed Systems - Assignment 1
# Load Balancer with Consistent Hashing
# Makefile for easy deployment and management

.PHONY: help setup build up down start stop restart status logs clean test \
        analysis perf-test docker-check docker-clean

SHELL := /bin/bash

help:
	@echo "╔══════════════════════════════════════════════════════════════╗"
	@echo "║   Distributed Systems - Load Balancer Project               ║"
	@echo "╠══════════════════════════════════════════════════════════════╣"
	@echo "║  Usage:                                                     ║"
	@echo "║  make setup       - Install prerequisites (Docker check)     ║"
	@echo "║  make build       - Build all Docker images                  ║"
	@echo "║  make up          - Deploy the full stack                   ║"
	@echo "║  make down        - Tear down all containers                ║"
	@echo "║  make start       - Start existing containers               ║"
	@echo "║  make stop        - Stop containers without removing        ║"
	@echo "║  make restart     - Restart all containers                  ║"
	@echo "║  make status      - Show container status                   ║"
	@echo "║  make logs        - Show load balancer logs                 ║"
	@echo "║  make clean       - Remove all containers, images, network  ║"
	@echo "║  make test        - Run unit tests                          ║"
	@echo "║  make analysis    - Run performance analysis (Task 4)       ║"
	@echo "║  make perf-test   - Quick performance test with curl        ║"
	@echo "║  make docker-check - Verify Docker installation             ║"
	@echo "║  make docker-clean - Remove unused Docker resources         ║"
	@echo "╚══════════════════════════════════════════════════════════════╝"

# ─── Docker Check ───────────────────────────────────────────────────────────
docker-check:
	@echo "Checking Docker installation..."
	@docker --version 2>/dev/null || (echo "ERROR: Docker not found. Please install Docker first." && exit 1)
	@docker-compose --version 2>/dev/null || docker compose version 2>/dev/null || \
		(echo "WARNING: docker-compose not found. Trying 'docker compose'..." || \
		echo "ERROR: docker-compose not found." && exit 1)
	@echo "Docker is ready."

# ─── Setup ──────────────────────────────────────────────────────────────────
setup: docker-check
	@echo "All prerequisites are satisfied."

# ─── Build ──────────────────────────────────────────────────────────────────
build: docker-check
	@echo "Building server image..."
	docker build -t ds-server:latest ./server
	@echo "Building load balancer image..."
	docker build -t ds-loadbalancer:latest ./loadbalancer
	@echo "Build complete."

# ─── Up / Down ──────────────────────────────────────────────────────────────
# Try docker compose first, fall back to docker-compose
DOCKER_COMPOSE = $(shell command -v docker-compose 2>/dev/null || echo "docker compose")

up: docker-check
	@echo "Deploying the load balancer stack..."
	$(DOCKER_COMPOSE) up -d
	@echo "Waiting for the load balancer to be ready..."
	@sleep 3
	@echo "Load balancer should be available at http://localhost:5000"
	@echo "Check 'make status' for container status."

down:
	@echo "Tearing down the stack..."
	$(DOCKER_COMPOSE) down --remove-orphans 2>/dev/null || true
	@echo "Stopping any remaining server containers..."
	-docker stop $$(docker ps --filter "network=ds_network" --filter "ancestor=ds-server:latest" --format "{{.ID}}") 2>/dev/null || true
	-docker rm $$(docker ps -a --filter "network=ds_network" --filter "ancestor=ds-server:latest" --format "{{.ID}}") 2>/dev/null || true
	@echo "Stack is down."

# ─── Start / Stop ──────────────────────────────────────────────────────────
start:
	@echo "Starting existing containers..."
	$(DOCKER_COMPOSE) start
	@echo "Containers started."

stop:
	@echo "Stopping containers..."
	$(DOCKER_COMPOSE) stop
	@echo "Containers stopped."

restart: stop start

# ─── Status ─────────────────────────────────────────────────────────────────
status:
	@echo "=== Container Status ==="
	@docker ps --filter "network=ds_network" --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}" 2>/dev/null || \
		echo "No containers running on ds_network."
	@echo ""
	@echo "=== All Containers ==="
	@docker ps -a --filter "network=ds_network" --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}" 2>/dev/null || \
		echo "No containers found."

logs:
	@echo "=== Load Balancer Logs ==="
	-docker logs loadbalancer 2>&1 | tail -50

clean:
	@echo "Cleaning up all project resources..."
	$(DOCKER_COMPOSE) down --remove-orphans --volumes 2>/dev/null || true
	-docker stop $$(docker ps -a --filter "ancestor=ds-server:latest" --format "{{.ID}}") 2>/dev/null || true
	-docker rm $$(docker ps -a --filter "ancestor=ds-server:latest" --format "{{.ID}}") 2>/dev/null || true
	-docker rmi ds-server:latest 2>/dev/null || true
	-docker rmi ds-loadbalancer:latest 2>/dev/null || true
	-docker network rm ds_network 2>/dev/null || true
	@echo "Cleanup complete."

docker-clean:
	@echo "Cleaning unused Docker resources..."
	docker system prune -f
	@echo "Done."

# ─── Tests ──────────────────────────────────────────────────────────────────
test:
	@echo "Running unit tests..."
	python -m pytest tests/ -v --tb=short 2>/dev/null || \
	python tests/test_consistent_hash.py
	@echo "Tests complete."

# ─── Analysis (Task 4) ─────────────────────────────────────────────────────
analysis:
	@echo "Running performance analysis (Task 4)..."
	python analysis/run_analysis.py
	@echo "Analysis complete. See README for results."

perf-test:
	@echo "Running quick performance test..."
	@echo "Testing /rep endpoint..."
	-curl -s http://localhost:5000/rep | python -m json.tool 2>/dev/null || echo "Load balancer not reachable."
	@echo ""
	@echo "Testing /home endpoint..."
	-for i in 1 2 3 4 5; do \
		echo "Request $$i: $$(curl -s http://localhost:5000/home)"; \
	done
	@echo "Done."

# ─── Meta ──────────────────────────────────────────────────────────────────
.DEFAULT_GOAL := help
