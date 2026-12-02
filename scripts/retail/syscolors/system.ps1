# What the runner itself says about system colors, with no browser. Prints one JSON document.
$ErrorActionPreference = 'Continue'
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class SysColors {
  [DllImport("user32.dll")] public static extern uint GetSysColor(int index);
}
'@
function Hex($v) { '{0:X2}{1:X2}{2:X2}' -f ($v -band 255), (($v -shr 8) -band 255), (($v -shr 16) -band 255) }
$names = @{ 0='COLOR_SCROLLBAR'; 1='COLOR_BACKGROUND'; 2='COLOR_ACTIVECAPTION'; 3='COLOR_INACTIVECAPTION'; 4='COLOR_MENU';
  5='COLOR_WINDOW'; 6='COLOR_WINDOWFRAME'; 7='COLOR_MENUTEXT'; 8='COLOR_WINDOWTEXT'; 9='COLOR_CAPTIONTEXT';
  10='COLOR_ACTIVEBORDER'; 11='COLOR_INACTIVEBORDER'; 12='COLOR_APPWORKSPACE'; 13='COLOR_HIGHLIGHT';
  14='COLOR_HIGHLIGHTTEXT'; 15='COLOR_BTNFACE'; 16='COLOR_BTNSHADOW'; 17='COLOR_GRAYTEXT'; 18='COLOR_BTNTEXT';
  19='COLOR_INACTIVECAPTIONTEXT'; 20='COLOR_BTNHIGHLIGHT'; 21='COLOR_3DDKSHADOW'; 22='COLOR_3DLIGHT';
  23='COLOR_INFOTEXT'; 24='COLOR_INFOBK'; 26='COLOR_HOTLIGHT'; 27='COLOR_GRADIENTACTIVECAPTION';
  28='COLOR_GRADIENTINACTIVECAPTION'; 29='COLOR_MENUHILIGHT'; 30='COLOR_MENUBAR' }
$sys = [ordered]@{}
foreach ($i in ($names.Keys | Sort-Object)) {
  $v = [SysColors]::GetSysColor([int]$i)
  $sys[$names[$i]] = [ordered]@{ index = [int]$i; colorref = [uint32]$v; rgb_hex = (Hex $v);
    r = [int]($v -band 255); g = [int](($v -shr 8) -band 255); b = [int](($v -shr 16) -band 255) }
}

function RegValues($path) {
  $o = [ordered]@{}
  try {
    $item = Get-Item -LiteralPath $path -ErrorAction Stop
    foreach ($n in ($item.GetValueNames() | Sort-Object)) {
      $v = $item.GetValue($n)
      if ($v -is [byte[]]) { $v = ($v | ForEach-Object { '{0:x2}' -f $_ }) -join '' }
      $o[$n] = $v
    }
  } catch { $o['__error'] = $_.Exception.Message }
  return $o
}

$aero = 'C:\Windows\Resources\Themes\aero.theme'
$themeInfo = [ordered]@{ path = $aero; exists = (Test-Path $aero) }
if ($themeInfo.exists) {
  $themeInfo.sha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath $aero).Hash.ToLower()
  $themeInfo.bytes = (Get-Item $aero).Length
  $themeInfo.colorization_lines = @(Select-String -LiteralPath $aero -Pattern 'Colorization' | ForEach-Object { $_.Line })
}
$themes = @()
if (Test-Path 'C:\Windows\Resources\Themes') {
  $themes = @(Get-ChildItem 'C:\Windows\Resources\Themes' -Filter *.theme | ForEach-Object {
    [ordered]@{ name = $_.Name; sha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath $_.FullName).Hash.ToLower();
      colorization = @(Select-String -LiteralPath $_.FullName -Pattern 'Colorization' | ForEach-Object { $_.Line }) } })
}

$os = Get-CimInstance Win32_OperatingSystem
$cv = Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion'
$doc = [ordered]@{
  os = [ordered]@{ caption = $os.Caption; version = $os.Version; build_number = $os.BuildNumber;
    os_architecture = $os.OSArchitecture; ubr = $cv.UBR; display_version = $cv.DisplayVersion;
    installation_type = $cv.InstallationType; edition_id = $cv.EditionID; product_name = $cv.ProductName;
    current_build = $cv.CurrentBuild; build_lab_ex = $cv.BuildLabEx; os_sku = $os.OperatingSystemSKU;
    product_type = $os.ProductType; processor_architecture = $env:PROCESSOR_ARCHITECTURE;
    image_version = $env:ImageVersion; image_os = $env:ImageOS }
  getsyscolor = $sys
  hku_default_control_panel_colors = RegValues 'Registry::HKEY_USERS\.DEFAULT\Control Panel\Colors'
  hkcu_control_panel_colors = RegValues 'HKCU:\Control Panel\Colors'
  hkcu_dwm = RegValues 'HKCU:\Software\Microsoft\Windows\DWM'
  hkcu_explorer_accent = RegValues 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\Accent'
  hkcu_personalize = RegValues 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize'
  hkcu_themes = RegValues 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Themes'
  aero_theme = $themeInfo
  themes_dir = $themes
}
$doc | ConvertTo-Json -Depth 8
