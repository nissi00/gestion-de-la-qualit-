"""Ouverture des classeurs du circuit sous la session Excel de l'utilisateur."""
import os
import subprocess

from core import Error
from word_open import run_office

SCRIPT = r'''
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = New-Object System.Text.UTF8Encoding($false)
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$excel = $null
$book = $null
$created = $false
$opened = $false
try {
    $job = [Console]::In.ReadToEnd() | ConvertFrom-Json
    try { $excel = [Runtime.InteropServices.Marshal]::GetActiveObject('Excel.Application') }
    catch { $excel = New-Object -ComObject Excel.Application; $created = $true }
    foreach ($candidate in $excel.Workbooks) {
        if ($candidate.FullName -ieq $job.location) { $book = $candidate; break }
    }
    $read = $job.mode -eq 'read'
    if ($null -eq $book) {
        $security = $excel.AutomationSecurity
        $alerts = $excel.DisplayAlerts
        try {
            $excel.AutomationSecurity = 3
            $excel.DisplayAlerts = $false
            $book = $excel.Workbooks.Open([string]$job.location, 0, $read)
            $opened = $true
        } finally {
            $excel.DisplayAlerts = $alerts
            $excel.AutomationSecurity = $security
        }
    }
    if ($read -ne [bool]$book.ReadOnly) { throw 'wrong_mode' }
    if ($job.mode -eq 'comments') {
        if (!$book.ProtectStructure) { throw 'unprotected_book' }
        foreach ($sheet in $book.Worksheets) {
            if (!$sheet.ProtectContents -or !$sheet.ProtectDrawingObjects) { throw 'unprotected_sheet' }
        }
    }
    $excel.Visible = $true
    $book.Activate()
    @{ok=$true} | ConvertTo-Json -Compress
} catch {
    if ($opened -and $null -ne $book) { $book.Close($false) }
    if ($created -and $null -ne $excel -and $excel.Workbooks.Count -eq 0) { $excel.Quit() }
    @{ok=$false} | ConvertTo-Json -Compress
    exit 1
} finally {
    if ($null -ne $book) { [void][Runtime.InteropServices.Marshal]::ReleaseComObject($book) }
    if ($null -ne $excel) { [void][Runtime.InteropServices.Marshal]::ReleaseComObject($excel) }
}
'''


def open_excel(location, mode, runner=None):
    if mode not in ('read', 'comments'):
        raise Error('Mode d’ouverture Excel invalide.')
    if runner is None and os.name != 'nt':
        raise Error('L’ouverture contrôlée nécessite Windows et Microsoft Excel installé.')
    try:
        run_office(SCRIPT, location, mode, runner)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        raise Error(
            'Impossible d’ouvrir Excel dans le mode prévu. Fermez le classeur dans Excel et '
            'rouvrez-le depuis le circuit. Vérifiez que Microsoft Excel est installé et que le Commun est accessible.'
        ) from None
