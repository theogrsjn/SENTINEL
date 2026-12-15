<#
  Construit les deux exe de Sentinel Vision :
    1. l'application (dossier autonome : Python, PyTorch, Qt) dans sentinel_demo\dist\SentinelVision,
       publiee ensuite sur le serveur de fichiers (serveur_fichiers\publier.py) ;
    2. le LANCEUR, un seul fichier dist\SentinelVision.exe (quelques Mo) : c'est le seul a distribuer.
       Il cree C:\SentinelVision, telecharge l'application depuis https://sentinnel.corextension.fr puis la lance ;
       l'application telecharge a son tour le paquet de modeles et les videos de demo a la demande.

      powershell -ExecutionPolicy Bypass -File .\sentinel_demo\construire_exe.ps1            (les deux)
      powershell -ExecutionPolicy Bypass -File .\sentinel_demo\construire_exe.ps1 -Lanceur   (lanceur seul)
      ... -Publier : prepare aussi serveur_fichiers\donnees (application, lanceur, paquet, index.json).
  Le lanceur se met a jour tout seul : apres une modification de lanceur.py, augmenter VERSION_LANCEUR,
  puis -Lanceur -Publier et recopier donnees\ sur le serveur. Plus besoin de redistribuer l'exe.

      powershell -ExecutionPolicy Bypass -File .\sentinel_demo\construire_exe.ps1
  ou double-clic sur « Construire l'exe.bat ».

  Le dossier dist\SentinelVision se copie tel quel sur un autre PC Windows 64 bits (pas besoin de Python).
  Pour le GPU, le PC cible doit seulement avoir un pilote NVIDIA recent ; sinon l'analyse tourne sur le processeur.
#>
param([switch]$Lanceur, [switch]$Publier)
$ErrorActionPreference = "Continue"
$App    = $PSScriptRoot
$Parent = Split-Path $App -Parent
$Py     = Join-Path $App ".venv\Scripts\python.exe"
$Exe    = Join-Path $App "exe"
$Dist   = Join-Path $App "dist"
# dossier de travail propre à cette construction, hors du dépôt (rien d'autre ne peut l'effacer en cours de route :
# antivirus, synchronisation, autre construction lancée en parallèle…)
$Work   = Join-Path $env:TEMP ("sentinel_build_" + $PID)
New-Item -ItemType Directory -Force -Path $Work | Out-Null
Remove-Item -Recurse -Force (Join-Path $App "build_exe") -ErrorAction SilentlyContinue
$Sortie = Join-Path $Dist "SentinelVision"

function Etape($t) { Write-Host "`n==> $t" -ForegroundColor Cyan }
function Echec($t) {
    Write-Host "`nERREUR : $t" -ForegroundColor Red
    if ($Host.Name -eq "ConsoleHost" -and -not $env:SENTINEL_SANS_PAUSE) { Read-Host "Appuyez sur Entree pour fermer" | Out-Null }
    exit 1
}

Etape "Environnement Python (installation si besoin)"
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $App "lancer.ps1") -InstallSeule
if ($LASTEXITCODE -ne 0 -or -not (Test-Path $Py)) { Echec "environnement .venv indisponible." }

Etape "PyInstaller"
& $Py -m pip install --upgrade pyinstaller pyinstaller-hooks-contrib --disable-pip-version-check -q
if ($LASTEXITCODE -ne 0) { Echec "installation de PyInstaller impossible." }

Etape "Icone"
$codeIcone = @'
import os, sys
sys.path.insert(0, sys.argv[2])   # dossier parent de sentinel_demo
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtWidgets import QApplication
app = QApplication([])
from sentinel_demo.app import _icon
_icon().pixmap(256, 256).save(sys.argv[1], "ICO")
'@
$tmp = Join-Path $env:TEMP "sentinel_icone.py"
Set-Content -Path $tmp -Value $codeIcone -Encoding ASCII
Push-Location $Parent
& $Py $tmp (Join-Path $Exe "sentinel.ico") $Parent 2>$null
Pop-Location
Remove-Item $tmp -ErrorAction SilentlyContinue
if (-not (Test-Path (Join-Path $Exe "sentinel.ico"))) { Write-Host "    (icone par defaut)" -ForegroundColor Yellow }

function Construire-Lanceur {
    Etape "Lanceur : un seul SentinelVision.exe"
    Push-Location $Parent
    & $Py -m PyInstaller --noconfirm --clean --log-level WARN --distpath $Dist --workpath (Join-Path $Work "lanceur") (Join-Path $App "lanceur\SentinelVision.spec")
    $c = $LASTEXITCODE
    Pop-Location
    if ($c -ne 0 -or -not (Test-Path (Join-Path $Dist "SentinelVision.exe"))) { Echec "construction du lanceur impossible (code $c)." }
    $mo = (Get-Item (Join-Path $Dist "SentinelVision.exe")).Length / 1MB
    Write-Host ("    {0}  ({1:N0} Mo) : le seul fichier a distribuer" -f (Join-Path $Dist "SentinelVision.exe"), $mo) -ForegroundColor Green
}
if ($Lanceur) {
    Construire-Lanceur
    if ($Publier) {
        Etape "Publication du lanceur (serveur_fichiers\donnees\lanceur) : les lanceurs installes se mettront a jour seuls"
        & $Py (Join-Path $Parent "serveur_fichiers\publier.py")
        if ($LASTEXITCODE -ne 0) { Echec "publication impossible." }
    }
    Remove-Item -Recurse -Force $Work -ErrorAction SilentlyContinue
    if ($Host.Name -eq "ConsoleHost" -and -not $env:SENTINEL_SANS_PAUSE) { Read-Host "Appuyez sur Entree pour fermer" | Out-Null }
    exit 0
}

Etape "Construction de l'exe (10 a 20 min, plusieurs Go : patience)"
if (Test-Path $Sortie) { Remove-Item -Recurse -Force $Sortie -ErrorAction SilentlyContinue }
Push-Location $Parent
& $Py -m PyInstaller --noconfirm --clean --log-level WARN --distpath $Dist --workpath $Work (Join-Path $Exe "SentinelVision.spec")
$code = $LASTEXITCODE
Pop-Location
if ($code -ne 0 -or -not (Test-Path (Join-Path $Sortie "SentinelVision.exe"))) { Echec "PyInstaller a echoue (code $code)." }

@"
Sentinel Vision - application (installee par le lanceur)
========================================================

Ce dossier est publie sur le serveur de fichiers (serveur_fichiers\publier.py) ; le lanceur SentinelVision.exe
l'installe dans C:\SentinelVision\application\<version>.
- Paquet de modeles et videos de demo : telecharges a la demande dans C:\SentinelVision\paquets
- Donnees (historique, photos, reglages, journaux) : C:\SentinelVision\donnees
"@ | Set-Content -Path (Join-Path $Sortie "LISEZMOI.txt") -Encoding UTF8

$taille = (Get-ChildItem $Sortie -Recurse -File | Measure-Object Length -Sum).Sum / 1GB
Etape ("Application : {0}  ({1:N1} Go)" -f $Sortie, $taille)
Construire-Lanceur

if ($Publier) {
    Etape "Preparation du dossier a servir (serveur_fichiers\donnees)"
    & $Py (Join-Path $Parent "serveur_fichiers\publier.py")
    if ($LASTEXITCODE -ne 0) { Echec "publication impossible." }
}
Remove-Item -Recurse -Force $Work -ErrorAction SilentlyContinue
if ($Host.Name -eq "ConsoleHost" -and -not $env:SENTINEL_SANS_PAUSE) { Read-Host "Appuyez sur Entree pour fermer" | Out-Null }
