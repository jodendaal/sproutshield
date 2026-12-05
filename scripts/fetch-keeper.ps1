# Download Lighthouse Keeper model files on Windows.
# The model is Apache 2.0: https://huggingface.co/Prosperitytech/lighthouse-keeper
param(
    [string]$OutputDir = "$PSScriptRoot\..\keeper"
)

$ErrorActionPreference = "Stop"
$Repo = "Prosperitytech/lighthouse-keeper"
$ToxicRepo = "minuva/MiniLMv2-toxic-jigsaw-onnx"

New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null

Write-Host "Downloading Lighthouse Keeper into $OutputDir..."

Invoke-WebRequest -Uri "https://huggingface.co/$Repo/resolve/main/keeper.onnx" -OutFile "$OutputDir\keeper.onnx" -UseBasicParsing
Invoke-WebRequest -Uri "https://huggingface.co/$Repo/resolve/main/keeper.spm" -OutFile "$OutputDir\keeper.spm" -UseBasicParsing

@"
{
  "name": "lighthouse-keeper",
  "version": "0.3",
  "minRisk": 0.8
}
"@ | Set-Content -Path "$OutputDir\keeper.json" -Encoding UTF8

Write-Host "Downloading MiniLMv2-toxic-jigsaw-onnx (Apache 2.0) into $OutputDir..."
Invoke-WebRequest -Uri "https://huggingface.co/$ToxicRepo/resolve/main/model_optimized_quantized.onnx" -OutFile "$OutputDir\toxic.onnx" -UseBasicParsing
Invoke-WebRequest -Uri "https://huggingface.co/$ToxicRepo/resolve/main/vocab.txt" -OutFile "$OutputDir\toxic-vocab.txt" -UseBasicParsing

$KeeperV1Src = Join-Path $PSScriptRoot "..\models\keeper-v1.onnx"
if (Test-Path $KeeperV1Src) {
    Write-Host "Copying optional SproutShield Keeper v1.0 into $OutputDir..."
    Copy-Item $KeeperV1Src "$OutputDir\keeper-v1.onnx" -Force
    $KeeperV1Meta = Join-Path $PSScriptRoot "..\models\keeper-v1.json"
    if (Test-Path $KeeperV1Meta) {
        Copy-Item $KeeperV1Meta "$OutputDir\keeper-v1.json" -Force
    }
}

Write-Host "Done. Files:"
Get-ChildItem "$OutputDir\keeper*", "$OutputDir\toxic*" | Select-Object Name, Length
