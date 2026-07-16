param()

$ErrorActionPreference = 'Stop'

Write-Host 'Checking Docker installation...'
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw 'Docker is not installed or not on PATH. Install Docker Desktop, then open it once so it can finish setting up.'
}

function Start-DockerDesktop {
    $dockerDesktopCandidates = @(
        "$env:ProgramFiles\Docker\Docker\Docker Desktop.exe",
        "$env:ProgramFiles(x86)\Docker\Docker\Docker Desktop.exe"
    )

    foreach ($candidate in $dockerDesktopCandidates) {
        if (Test-Path $candidate) {
            Start-Process $candidate | Out-Null
            return $true
        }
    }

    if (Get-Service com.docker.service -ErrorAction SilentlyContinue) {
        Start-Service com.docker.service
        return $true
    }

    return $false
}

try {
    docker --version | Out-Null
} catch {
    Write-Host 'Docker is installed but not responding. Attempting to start Docker Desktop...'
    if (-not (Start-DockerDesktop)) {
        throw 'Docker Desktop was not found in the standard install locations. Install or repair Docker Desktop, then retry.'
    }

    $ready = $false
    for ($attempt = 1; $attempt -le 30; $attempt++) {
        Start-Sleep -Seconds 2
        try {
            docker version | Out-Null
            $ready = $true
            break
        } catch {
            continue
        }
    }

    if (-not $ready) {
        throw 'Docker Desktop was started, but Docker still is not responding. Wait for it to finish starting, then rerun the script.'
    }
}

$composeCommand = $null

if (Get-Command docker -ErrorAction SilentlyContinue) {
    try {
        docker compose version | Out-Null
        $composeCommand = @('docker', 'compose')
    } catch {
        $composeCommand = $null
    }
}

if (-not $composeCommand) {
    if (Get-Command docker-compose -ErrorAction SilentlyContinue) {
        $composeCommand = @('docker-compose')
    }
}

if (-not $composeCommand) {
    throw 'Neither `docker compose` nor `docker-compose` is available.'
}

Write-Host 'Building server image...'
docker build -t ds-server:latest ./server

Write-Host 'Building load balancer image...'
docker build -t ds-loadbalancer:latest ./loadbalancer

Write-Host 'Starting the stack...'
if ($composeCommand.Length -eq 2) {
    & $composeCommand[0] $composeCommand[1] up -d
} else {
    & $composeCommand[0] up -d
}

Start-Sleep -Seconds 3
Write-Host 'Load balancer should be available at http://localhost:5000'