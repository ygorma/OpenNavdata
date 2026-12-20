$ErrorActionPreference = 'Stop'
$key = Read-Host 'API-Key'
$pass = Read-Host 'API-Pass' -AsSecureString
$plain = [Net.NetworkCredential]::new('', $pass).Password
ConvertTo-SecureString "${key}:$plain" -AsPlainText -Force |
    ConvertFrom-SecureString | Set-Content -LiteralPath "$PSScriptRoot\.aiskey" -Encoding ascii
