<#
  Sentinel Vision - installation automatique et lancement, en une commande.

  Depuis n'importe ou :
      powershell -ExecutionPolicy Bypass -File "C:\...\sentinel_demo\lancer.ps1"
  ou double-clic sur lancer.cmd.

  1er lancement : trouve Python 3.12 (l'installe avec winget si absent), cree sentinel_demo\.venv, installe PyTorch
  (version CUDA si une carte NVIDIA est presente, sinon CPU), les dependances et la version d'Ultralytics demandee
  par le paquet de modeles. Lancements suivants : verification rapide puis demarrage direct.

  Options :
      -Reinstaller     supprime et recree le venv
      -InstallSeule    installe sans lancer le logiciel
      -Cpu             force PyTorch CPU
      -Console         garde la console ouverte (messages du logiciel visibles)
  Tout autre argument est passe au logiciel (ex. : --url http://..., --pack C:\...\paquet.zip).
#>
[CmdletBinding()]
param(
    [switch]$Reinstaller,
    [switch]$InstallSeule,
    [switch]$Cpu,
    [switch]$Console,
    [Parameter(ValueFromRemainingArguments = $true)][string[]]$ArgsLogiciel
)

$ErrorActionPreference = "Continue"                # codes de retour verifies a la main (PowerShell 5.1)
$App    = $PSScriptRoot                                   # ...\sentinel_demo
$Parent = Split-Path $App -Parent                         # python -m sentinel_demo se lance depuis le parent
$Venv   = Join-Path $App ".venv"
$Py     = Join-Path $Venv "Scripts\python.exe"
$Marque = Join-Path $Venv ".sentinel_installe"
$Req    = Join-Path $App "requirements.txt"
$TorchCuda = "https://download.pytorch.org/whl/cu130"     # pilote NVIDIA recent (>= 580)
$TorchCpu  = "https://download.pytorch.org/whl/cpu"

function Etape($txt) { Write-Host "`n==> $txt" -ForegroundColor Cyan }
function Ok($txt)    { Write-Host "    $txt" -ForegroundColor Green }
function Avert($txt) { Write-Host "    $txt" -ForegroundColor Yellow }
function Echec($txt) {
    Write-Host "`nERREUR : $txt" -ForegroundColor Red
    if ($Host.Name -eq "ConsoleHost" -and -not $env:SENTINEL_SANS_PAUSE) { Read-Host "Appuyez sur Entree pour fermer" | Out-Null }
    exit 1
}
function Run($exe, [string[]]$a) {
    # 3 essais : un antivirus peut verrouiller un fichier un instant pendant l'installation (WinError 32)
    for ($i = 1; $i -le 3; $i++) {
        & $exe @a
        if ($LASTEXITCODE -eq 0) { return }
        if ($i -lt 3) { Avert "Echec (essai $i/3), nouvel essai dans 3 s..."; Start-Sleep -Seconds 3 }
    }
    throw "commande echouee ($LASTEXITCODE) : $exe $($a -join ' ')"
}

# ------------------------------------------------------------------ une seule installation a la fois
$Verrou = New-Object System.Threading.Mutex($false, "Local\SentinelVisionInstallation")
$aLeVerrou = $false
try { $aLeVerrou = $Verrou.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $aLeVerrou = $true }
if (-not $aLeVerrou) {
    Avert "Une installation est deja en cours dans une autre fenetre : attente de la fin..."
    try { [void]$Verrou.WaitOne() } catch [System.Threading.AbandonedMutexException] {}
    $aLeVerrou = $true
}

# ------------------------------------------------------------------ Python 3.10 a 3.12
function Trouver-Python {
    foreach ($v in "3.12", "3.11", "3.10") {
        if (Get-Command py -ErrorAction SilentlyContinue) {
            $p = & py "-$v" -c "import sys; print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $p) { return $p.Trim() }
        }
        $chemin = Join-Path $env:LOCALAPPDATA ("Programs\Python\Python" + $v.Replace(".", "") + "\python.exe")
        if (Test-Path $chemin) { return $chemin }
    }
    return $null
}

# ------------------------------------------------------------------ venv
if ($Reinstaller -and (Test-Path $Venv)) {
    Etape "Suppression de l'ancien environnement"
    Remove-Item -Recurse -Force $Venv -ErrorAction Stop
}
$venvOk = $false
if (Test-Path $Py) {
    & $Py -c "import sys; assert (3, 10) <= sys.version_info[:2] <= (3, 12)" 2>$null
    $venvOk = ($LASTEXITCODE -eq 0)
    if (-not $venvOk) { Avert "Environnement existant invalide : il est recree."; Remove-Item -Recurse -Force $Venv }
}

if (-not $venvOk) {
    Etape "Recherche de Python 3.12"
    $base = Trouver-Python
    if (-not $base) {
        if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
            Echec "Python 3.12 introuvable. Installez-le depuis https://www.python.org/downloads/ puis relancez."
        }
        Avert "Python 3.12 absent : installation avec winget..."
        & winget install --id Python.Python.3.12 -e --scope user --accept-package-agreements --accept-source-agreements
        $base = Trouver-Python
        if (-not $base) { Echec "Installation de Python 3.12 non trouvee. Relancez une nouvelle fenetre PowerShell." }
    }
    Ok $base
    Etape "Creation de l'environnement $Venv"
    try { Run $base @("-m", "venv", $Venv) } catch { Echec $_ }
    if (Test-Path $Marque) { Remove-Item $Marque }
}

# ------------------------------------------------------------------ version d'Ultralytics demandee par le paquet
$codeManifest = @'
import json, pathlib, sys, zipfile
app = pathlib.Path(sys.argv[1])
zips = sorted(app.glob("sentinel_demo_pack*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
v = ""
for z in zips:
    try:
        with zipfile.ZipFile(z) as f:
            n = next(x for x in f.namelist() if x.endswith("manifest.json"))
            v = json.loads(f.read(n)).get("environnement_creation", {}).get("ultralytics", "") or ""
        break
    except Exception:
        pass
if not v:
    for m in app.glob("sentinel_demo_pack*/**/manifest.json"):
        v = json.loads(m.read_text(encoding="utf-8")).get("environnement_creation", {}).get("ultralytics", "") or ""
        break
print(v)
'@
$ultra = ""
$tmpPy = Join-Path $env:TEMP "sentinel_manifest.py"     # fichier : evite les problemes de guillemets de PowerShell 5.1
Set-Content -Path $tmpPy -Value $codeManifest -Encoding ASCII
try { $ultra = (& $Py $tmpPy $App 2>$null | Select-Object -Last 1) } catch {}
Remove-Item $tmpPy -ErrorAction SilentlyContinue
if ($ultra) { $ultra = $ultra.Trim() }

$gpu = (-not $Cpu) -and [bool](Get-Command nvidia-smi -ErrorAction SilentlyContinue)
$variante = if ($gpu) { "cuda" } else { "cpu" }
$empreinte = "$((Get-FileHash $Req -Algorithm SHA256).Hash)|$variante|$ultra"

# ------------------------------------------------------------------ installation (seulement si necessaire)
$aJour = (Test-Path $Marque) -and ((Get-Content $Marque -Raw).Trim() -eq $empreinte)
if ($aJour) {
    & $Py -c "import torch, PySide6, ultralytics, cv2" 2>$null
    $aJour = ($LASTEXITCODE -eq 0)
}

if (-not $aJour) {
    try {
        Etape "Mise a jour de pip"
        Run $Py @("-m", "pip", "install", "--upgrade", "pip", "--disable-pip-version-check", "-q")

        $torchVoulu = if ($gpu) { "cuda" } else { "cpu" }
        & $Py -c "import torch, sys; sys.exit(0 if (torch.version.cuda is not None) == ('$torchVoulu' == 'cuda') else 1)" 2>$null
        if ($LASTEXITCODE -ne 0) {
            if ($gpu) {
                Etape "Installation de PyTorch CUDA (carte NVIDIA detectee, ~3 Go, patience)"
                try {
                    Run $Py @("-m", "pip", "install", "--upgrade", "--force-reinstall", "torch", "torchvision", "--index-url", $TorchCuda)
                } catch {
                    Avert "PyTorch CUDA indisponible : installation de la version CPU."
                    $gpu = $false; $variante = "cpu"
                    $empreinte = "$((Get-FileHash $Req -Algorithm SHA256).Hash)|cpu|$ultra"
                    Run $Py @("-m", "pip", "install", "--upgrade", "--force-reinstall", "torch", "torchvision", "--index-url", $TorchCpu)
                }
            } else {
                Etape "Installation de PyTorch CPU (pas de carte NVIDIA detectee)"
                Run $Py @("-m", "pip", "install", "--upgrade", "--force-reinstall", "torch", "torchvision", "--index-url", $TorchCpu)
            }
        } else { Ok "PyTorch deja installe" }

        Etape "Installation des dependances"
        Run $Py @("-m", "pip", "install", "-r", $Req, "--disable-pip-version-check")
        if ($ultra) {
            Etape "Ultralytics $ultra (version du paquet de modeles)"
            Run $Py @("-m", "pip", "install", "ultralytics==$ultra", "--disable-pip-version-check", "-q")
        }
        Set-Content -Path $Marque -Value $empreinte -Encoding ASCII
    } catch { Echec "Installation impossible : $_`nRelancez avec -Reinstaller si le probleme persiste." }
}

$info = & $Py -c "import torch; print(('GPU : ' + torch.cuda.get_device_name(0)) if torch.cuda.is_available() else 'CPU (pas de GPU utilisable)')" 2>$null
Ok "Environnement pret - $info"

if (-not (Get-ChildItem -Path $App -Filter "sentinel_demo_pack*" -ErrorAction SilentlyContinue)) {
    Avert "Aucun paquet sentinel_demo_pack_*.zip dans $App : le logiciel demandera de le choisir."
}

if ($InstallSeule) { exit 0 }

# ------------------------------------------------------------------ lancement
if ($aLeVerrou) { $Verrou.ReleaseMutex(); $aLeVerrou = $false }

Etape "Lancement de Sentinel Vision"
$Pyw = Join-Path $Venv "Scripts\pythonw.exe"
if ($Console -or -not (Test-Path $Pyw)) {
    # mode console : les messages restent visibles ici
    Push-Location $Parent
    try {
        & $Py -m sentinel_demo @ArgsLogiciel
        $code = $LASTEXITCODE
    } finally { Pop-Location }
    if ($code -ne 0) { Echec "Le logiciel s'est arrete avec le code $code (voir les messages ci-dessus)." }
} else {
    # sans console : cette fenetre se ferme, les erreurs de demarrage s'affichent dans l'ecran de chargement
    $a = @("-m", "sentinel_demo") + @($ArgsLogiciel | Where-Object { $_ } | ForEach-Object { '"' + $_ + '"' })
    Start-Process -FilePath $Pyw -ArgumentList $a -WorkingDirectory $Parent
    Ok "Logiciel demarre."
}
