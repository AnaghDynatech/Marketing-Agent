# Opens an interactive psql shell against the local database, using the
# connection details already stored in backend/.env (DATABASE_URL), so you
# never have to type or see the password.
$ErrorActionPreference = "Stop"

$backendDir = Join-Path $PSScriptRoot ".."
$envPath = Join-Path $backendDir ".env"
$line = Get-Content $envPath | Where-Object { $_ -match '^DATABASE_URL=' } | Select-Object -First 1

if ($line -notmatch 'postgresql\+psycopg://([^:]+):([^@]+)@([^:]+):(\d+)/(.+)$') {
    Write-Error "Could not parse DATABASE_URL in $envPath"
    exit 1
}

$dbUser = $Matches[1]
$dbPass = [System.Uri]::UnescapeDataString($Matches[2])
$dbHost = $Matches[3]
$dbPort = $Matches[4]
$dbName = $Matches[5]

$env:PGPASSWORD = $dbPass
& (Join-Path $backendDir "pg\bin\psql.exe") -h $dbHost -p $dbPort -U $dbUser -d $dbName
