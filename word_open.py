"""Ouverture Word contrôlée sous la session Windows, sans modifier le document."""
import base64
import json
import os
import subprocess
from core import Error


SCRIPT = r'''
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = New-Object System.Text.UTF8Encoding($false)
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$word = $null
$document = $null
$opened = $false
$created = $false
try {
    $job = [Console]::In.ReadToEnd() | ConvertFrom-Json
    try { $word = [Runtime.InteropServices.Marshal]::GetActiveObject('Word.Application') }
    catch { $word = New-Object -ComObject Word.Application; $created = $true }
    foreach ($candidate in $word.Documents) {
        if ($candidate.FullName -ieq $job.location) { $document = $candidate; break }
    }
    $readOnly = $job.mode -eq 'read'
    if ($null -eq $document) {
        $security = $word.AutomationSecurity
        try {
            $word.AutomationSecurity = 3
            $document = $word.Documents.Open([string]$job.location, $false, $readOnly, $false)
            $opened = $true
        } finally { $word.AutomationSecurity = $security }
    }
    $valid = ($readOnly -and $document.ReadOnly) -or
             ($job.mode -eq 'comments' -and !$document.ReadOnly -and $document.ProtectionType -eq 1) -or
             ($job.mode -eq 'edit' -and !$document.ReadOnly -and $document.ProtectionType -eq -1)
    if (!$valid) {
        if ($opened) { $document.Close(0); $opened = $false }
        throw 'wrong_mode'
    }
    $word.Visible = $true
    $document.Activate()
    @{ok=$true} | ConvertTo-Json -Compress
} catch {
    if ($created -and $null -ne $word -and $word.Documents.Count -eq 0) { $word.Quit(0) }
    @{ok=$false} | ConvertTo-Json -Compress
    exit 1
} finally {
    if ($null -ne $document) { [void][Runtime.InteropServices.Marshal]::ReleaseComObject($document) }
    if ($null -ne $word) { [void][Runtime.InteropServices.Marshal]::ReleaseComObject($word) }
}
'''


def run_office(script, location, mode, runner=None):
    encoded = base64.b64encode(script.encode('utf-16-le')).decode('ascii')
    result = (runner or subprocess.run)(
        ['powershell.exe', '-NoProfile', '-NonInteractive', '-STA', '-EncodedCommand', encoded],
        input=json.dumps(dict(location=location,mode=mode),ensure_ascii=False).encode('utf-8'),
        capture_output=True,timeout=45,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    output = json.loads(result.stdout.decode('utf-8-sig').strip())
    if result.returncode or not isinstance(output, dict) or output.get('ok') is not True:
        raise ValueError('Ouverture refusée')


def open_word(location, mode, runner=None):
    if mode not in ('read', 'edit', 'comments'):
        raise Error('Mode d’ouverture Word invalide.')
    if runner is None and os.name != 'nt':
        raise Error('L’ouverture contrôlée nécessite Windows et Microsoft Word installé.')
    try:
        run_office(SCRIPT, location, mode, runner)
    except (OSError,ValueError,subprocess.TimeoutExpired):
        raise Error('Impossible d’ouvrir Word dans le mode prévu. Fermez ce document dans Word, puis rouvrez-le depuis le circuit. Vérifiez aussi que Microsoft Word est installé et que le partage est accessible.') from None
