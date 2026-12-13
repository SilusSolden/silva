param([int]$Seconds = 5)

$ErrorActionPreference = "Continue"
$global:SilvaBleNames = New-Object System.Collections.Generic.List[string]

function Add-BleName([string]$name, [string]$id) {
    if ([string]::IsNullOrWhiteSpace($name)) { return }
    $clean = ($name -replace "[\r\n\t]+", " ").Trim()
    if (-not $clean) { return }
    $global:SilvaBleNames.Add(("{0}`t{1}" -f $clean, $id))
}

try {
    Get-PnpDevice -Class Bluetooth -ErrorAction SilentlyContinue | ForEach-Object {
        Add-BleName $_.FriendlyName $_.InstanceId
    }
} catch {}

try {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime | Out-Null
    $null = [Windows.Devices.Bluetooth.Advertisement.BluetoothLEAdvertisementWatcher, Windows.Devices.Bluetooth.Advertisement, ContentType = WindowsRuntime]
    $null = [Windows.Devices.Bluetooth.Advertisement.BluetoothLEScanningMode, Windows.Devices.Bluetooth.Advertisement, ContentType = WindowsRuntime]
    $watcher = [Windows.Devices.Bluetooth.Advertisement.BluetoothLEAdvertisementWatcher]::new()
    $watcher.ScanningMode = [Windows.Devices.Bluetooth.Advertisement.BluetoothLEScanningMode]::Active
    $global:SilvaBleBag = New-Object "System.Collections.Concurrent.ConcurrentDictionary[string,string]"
    $watcher.add_Received({
        param($sender, $event)
        try {
            $name = [string]$event.Advertisement.LocalName
            $id = [string]$event.BluetoothAddress
            if ($name) { $global:SilvaBleBag[$id] = $name }
        } catch {}
    })
    $watcher.Start()
    Start-Sleep -Seconds ([Math]::Max(1, $Seconds))
    $watcher.Stop()
    foreach ($key in @($global:SilvaBleBag.Keys)) {
        Add-BleName $global:SilvaBleBag[$key] $key
    }
} catch {
    Add-BleName "scan-error" $_.Exception.Message
}

$global:SilvaBleNames | Select-Object -Unique
