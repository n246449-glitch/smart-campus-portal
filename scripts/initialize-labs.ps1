param([securestring] $ExistingDatabasePassword)

$ErrorActionPreference = 'Stop'
$environmentFile = Join-Path (Split-Path -Parent $PSScriptRoot) '.env'

if (Test-Path -LiteralPath $environmentFile) {
    Write-Output 'The existing .env was kept.'
    exit
}

$generator = [Security.Cryptography.RandomNumberGenerator]::Create()
try {
    $bytes = [byte[]]::new(32)
    $generator.GetBytes($bytes)
    $secret = [BitConverter]::ToString($bytes).Replace('-', '').ToLowerInvariant()
    $generator.GetBytes($bytes)
    $password = [BitConverter]::ToString($bytes).Replace('-', '').ToLowerInvariant()
    $generator.GetBytes($bytes)
    $databasePassword = [BitConverter]::ToString($bytes).Replace('-', '').ToLowerInvariant()
    if ($ExistingDatabasePassword) {
        $databasePassword = [System.Net.NetworkCredential]::new('', $ExistingDatabasePassword).Password
        if ($databasePassword -match '[\r\n]') { throw 'The PostgreSQL password must be a single line.' }
    }
    $databasePassword = $databasePassword.Replace("'", "\'")
    $contents = "SECRET_KEY=$secret`nADMIN_PASSWORD=$password`nPOSTGRES_PASSWORD='$databasePassword'`n"
    New-Item -ItemType File -Path $environmentFile -Value $contents -ErrorAction Stop | Out-Null
    Write-Output 'Created a local .env with credentials for Flask, the admin and PostgreSQL.'
}
finally {
    $generator.Dispose()
}
