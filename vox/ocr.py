"""Windows' built-in text recognition (Windows.Media.Ocr) — reads text from a screenshot on this computer.

Used as a fallback when Gemini can't be reached, so "read this window / snip" still works (the text is then
summarized by Groq). Nothing is installed: it runs through Windows PowerShell's WinRT bridge.
"""
import logging
import os
import subprocess
import tempfile

log = logging.getLogger("vox")

_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, $type) { $t = $asTask.MakeGenericMethod($type).Invoke($null, @($op)); $t.Wait(-1) | Out-Null; $t.Result }
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($args[0])) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($engine -eq $null) { exit 3 }
$result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$result.Lines | ForEach-Object { $_.Text }
"""


def read_text(png_bytes, timeout=25):
    """Text found in a PNG screenshot ('' if none / OCR unavailable). Runs fully offline."""
    tmp = tempfile.mkdtemp(prefix="vox_ocr_")
    img, ps1 = os.path.join(tmp, "shot.png"), os.path.join(tmp, "ocr.ps1")
    try:
        with open(img, "wb") as f:
            f.write(png_bytes)
        with open(ps1, "w", encoding="utf-8-sig") as f:
            f.write(_SCRIPT)
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps1, img],
                           capture_output=True, timeout=timeout, creationflags=subprocess.CREATE_NO_WINDOW)
        if r.returncode != 0:
            log.warning("ocr failed (%s): %s", r.returncode, r.stderr.decode("utf-8", "replace")[:300])
            return ""
        return r.stdout.decode("utf-8", "replace").strip()
    except Exception as e:
        log.warning("ocr error: %s", e)
        return ""
    finally:
        for p in (img, ps1):
            try:
                os.remove(p)
            except OSError:
                pass
        try:
            os.rmdir(tmp)
        except OSError:
            pass
