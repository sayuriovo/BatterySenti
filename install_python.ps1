# Downloads and installs Python 3.13 (64-bit) from python.org for the current Windows user only.
# Called by find_python.bat after the user agrees. No admin rights needed; PATH is not changed.
# Safety: the file must match the SHA-256 published on python.org AND carry a valid
# Python Software Foundation code signature, otherwise nothing is installed.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'   # the progress bar makes downloads very slow in Windows PowerShell 5

$Version = '3.13.17'
$Url     = "https://www.python.org/ftp/python/$Version/python-$Version-amd64.exe"
$Sha256  = '5DA012101BA2E17113A9A1CD901E9CE1441086F2B7ECB5DE06EC94163899A190'   # from python.org/downloads/release/python-31317/
$Target  = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python313\python.exe'
$Setup   = Join-Path $env:TEMP "python-$Version-amd64.exe"

try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Write-Host "Downloading Python $Version (about 29 MB) from python.org ..."
    Invoke-WebRequest -Uri $Url -OutFile $Setup -UseBasicParsing

    Write-Host 'Checking the download ...'
    $hash = (Get-FileHash -Path $Setup -Algorithm SHA256).Hash
    if ($hash -ne $Sha256) { throw "SHA-256 mismatch (got $hash). The file was not installed." }
    $sig = Get-AuthenticodeSignature -FilePath $Setup
    if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch 'Python Software Foundation') {
        throw "Code signature is not a valid Python Software Foundation signature ($($sig.Status)). The file was not installed."
    }

    Write-Host 'Installing (only for this Windows user, takes about a minute) ...'
    $installArgs = @('/quiet', 'InstallAllUsers=0', 'PrependPath=0', 'Include_launcher=0', 'Include_test=0',
              'Include_doc=0', 'Shortcuts=0', 'AssociateFiles=0')
    $p = Start-Process -FilePath $Setup -ArgumentList $installArgs -Wait -PassThru
    if ($p.ExitCode -ne 0) { throw "The Python installer exited with code $($p.ExitCode)." }
    if (-not (Test-Path $Target)) { throw "Python was installed but $Target was not found." }
    Write-Host "Python installed: $Target"
    exit 0
}
catch {
    Write-Host "[X] $($_.Exception.Message)"
    exit 1
}
finally {
    Remove-Item -Path $Setup -ErrorAction SilentlyContinue
}
