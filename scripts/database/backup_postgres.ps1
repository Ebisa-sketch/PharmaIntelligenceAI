<#
.SYNOPSIS
    Creates a compressed PostgreSQL backup (.dump) with SHA-256 verification and optional retention pruning.
.DESCRIPTION
    Supports Docker Compose Postgres (`pharmaintelligence_db` container `db`) or direct pg_dump when -UseDocker:$false.
#>
param(
    [string]$OutputDir = "backups",
    [string]$PostgresUser = $(if ($env:POSTGRES_USER) { $env:POSTGRES_USER } else { "postgres" }),
    [string]$PostgresDb = $(if ($env:POSTGRES_DB) { $env:POSTGRES_DB } else { "pharmaintelligence_db" }),
    [string]$ComposeService = "db",
    [int]$RetentionDays = 14,
    [switch]$UseDirectPgDump
)

$ErrorActionPreference = "Stop"

New-Item -ItemType Directory -Path $OutputDir -Force | Out-Null
$timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$dumpFile = Join-Path $OutputDir "${PostgresDb}_${timestamp}.dump"
$hashFile = "${dumpFile}.sha256"

Write-Host "[backup] Starting backup of database '$PostgresDb' -> $dumpFile"

if ($UseDirectPgDump) {
    & pg_dump -U $PostgresUser -d $PostgresDb -Fc -f $dumpFile
    if ($LASTEXITCODE -ne 0) {
        if (Test-Path $dumpFile) { Remove-Item $dumpFile -Force }
        throw "PostgreSQL backup failed with exit code $LASTEXITCODE."
    }
} else {
    $containerDump = "/tmp/pharma_backup_${timestamp}.dump"
    & docker compose exec -T $ComposeService pg_dump -U $PostgresUser -d $PostgresDb -Fc -f $containerDump
    if ($LASTEXITCODE -ne 0) {
        throw "PostgreSQL pg_dump failed inside container with exit code $LASTEXITCODE."
    }
    try {
        & docker compose cp "${ComposeService}:${containerDump}" $dumpFile
        if ($LASTEXITCODE -ne 0) {
            if (Test-Path $dumpFile) { Remove-Item $dumpFile -Force }
            throw "docker compose cp failed with exit code $LASTEXITCODE."
        }
    } finally {
        & docker compose exec -T $ComposeService rm -f $containerDump | Out-Null
    }
}

$fileInfo = Get-Item $dumpFile
if ($fileInfo.Length -le 0) {
    Remove-Item $dumpFile -Force
    throw "Generated backup file '$dumpFile' is empty."
}

$sha256 = (Get-FileHash -Path $dumpFile -Algorithm SHA256).Hash
"$sha256  $($fileInfo.Name)" | Out-File -FilePath $hashFile -Encoding utf8

Write-Host "[backup] Completed: $($fileInfo.Length) bytes | SHA256=$sha256"

if ($RetentionDays -gt 0) {
    $cutoff = (Get-Date).AddDays(-$RetentionDays)
    Get-ChildItem -Path $OutputDir -Filter "${PostgresDb}_*.dump*" |
        Where-Object { $_.LastWriteTime -lt $cutoff } |
        Remove-Item -Force
}
