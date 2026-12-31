<#
.SYNOPSIS
    Optional one-time helper to allow office staff PCs on the PRIVATE LAN
    to reach ForeignAssetDesk on TCP port 8050.
.NOTES
    Run PowerShell as Administrator ONLY on the host PC if staff PCs cannot
    connect to http://<HOST-PC-IP>:8050. Never opens Public Wi-Fi access.
#>
param(
    [int]$Port = 8050
)

$RuleName = "ForeignAssetDesk LAN (TCP $Port)"
$existing = Get-NetFirewallRule -DisplayName $RuleName -ErrorAction SilentlyContinue
if ($existing) {
    Write-Host "Firewall rule already exists: $RuleName" -ForegroundColor Green
    exit 0
}

New-NetFirewallRule `
    -DisplayName $RuleName `
    -Direction Inbound `
    -Action Allow `
    -Protocol TCP `
    -LocalPort $Port `
    -Profile Private | Out-Null

Write-Host "Created Private-network inbound rule: $RuleName" -ForegroundColor Green
Write-Host "Share http://<THIS-PC-IPv4>:$Port with office staff on the same LAN."
