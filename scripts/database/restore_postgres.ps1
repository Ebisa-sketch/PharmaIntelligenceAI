<#
.SYNOPSIS
    Verifies checksum and restores a PostgreSQL backup (.dump), supporting scratch verification (-VerifyOnly).
#>
param(
    [Parameter(Mandatory = $true)]
    [string]$BackupFile,
    [string]$PostgresUser = $(if ($env:POSTGRES_USER) { $env:POSTGRES_USER } else { "postgres" }),
    [string]$PostgresDb = $(if ($env:POSTGRES_DB) { $env:POSTGRES_DB } else { "pharmaintelligence_db" }),
    [string]$ComposeService = "db",
    [switch]$VerifyOnly,
    [switch]$UseDirectPgRestore,
    [switch]$Force
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path $BackupFile)) {
    throw "Backup file not found: $BackupFile"
}

$hashFile = "${BackupFile}.sha256"
if (Test-Path $hashFile) {
    $expectedHash = ((Get-Content $hashFile -First 1) -split "\s+")[0].Trim().ToUpperInvariant()
    $actualHash = (Get-FileHash -Path $BackupFile -Algorithm SHA256).Hash.ToUpperInvariant()
    if ($expectedHash -ne $actualHash) {
        throw "Checksum mismatch for '$BackupFile': expected $expectedHash, got $actualHash."
    }
    Write-Host "[restore] SHA-256 checksum verified: $actualHash"
}

$targetDb = $PostgresDb
if ($VerifyOnly) {
    $targetDb = "${PostgresDb}_verify_$(Get-Date -Format 'yyyyMMddHHmmss')"
    Write-Host "[restore] Running non-destructive restore verification into temporary database '$targetDb'"
    if ($UseDirectPgRestore) {
        & psql -U $PostgresUser -d postgres -c "CREATE DATABASE $targetDb;"
    } else {
        & docker compose exec -T $ComposeService psql -U $PostgresUser -d postgres -c "CREATE DATABASE $targetDb;"
    }
    if ($LASTEXITCODE -ne 0) { throw "Failed to create temporary verification database '$targetDb'." }
} elseif (-not $Force) {
    throw "Pass -VerifyOnly to test restore safely, or -Force to overwrite '$PostgresDb'."
}

try {
    if ($UseDirectPgRestore) {
        & pg_restore -U $PostgresUser -d $targetDb --clean --if-exists $BackupFile
        if ($LASTEXITCODE -ne 0) { throw "pg_restore exited with code $LASTEXITCODE." }
    } else {
        $containerRestore = "/tmp/pharma_restore_$(Get-Date -Format 'yyyyMMddHHmmss').dump"
        & docker compose cp $BackupFile "${ComposeService}:${containerRestore}"
        if ($LASTEXITCODE -ne 0) { throw "docker compose cp failed with exit code $LASTEXITCODE." }
        try {
            & docker compose exec -T $ComposeService pg_restore -U $PostgresUser -d $targetDb --clean --if-exists $containerRestore
            if ($LASTEXITCODE -ne 0) { throw "pg_restore exited with code $LASTEXITCODE." }
        } finally {
            & docker compose exec -T $ComposeService rm -f $containerRestore | Out-Null
        }
    }

    $checkSql = "SELECT (SELECT COUNT(*) FROM users) AS users, (SELECT COUNT(*) FROM audit_logs) AS audit_logs;"
    if ($UseDirectPgRestore) {
        & psql -U $PostgresUser -d $targetDb -c $checkSql
    } else {
        & docker compose exec -T $ComposeService psql -U $PostgresUser -d $targetDb -c $checkSql
    }
    if ($LASTEXITCODE -ne 0) { throw "Post-restore health query failed with code $LASTEXITCODE." }
    Write-Host "[restore] Restore & table verification succeeded on '$targetDb'."
} finally {
    if ($VerifyOnly) {
        if ($UseDirectPgRestore) {
            & psql -U $PostgresUser -d postgres -c "DROP DATABASE IF EXISTS $targetDb;"
        } else {
            & docker compose exec -T $ComposeService psql -U $PostgresUser -d postgres -c "DROP DATABASE IF EXISTS $targetDb;"
        }
    }
}
