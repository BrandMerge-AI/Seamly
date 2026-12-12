$ErrorActionPreference = "Stop"

# Grab the real Python 3.12 path from .venv if present, else fall back to python on PATH
if (Test-Path ".venv\pyvenv.cfg") {
    $PyHome = (Select-String -Path ".venv\pyvenv.cfg" -Pattern "^home\s*=\s*(.+)$").Matches.Groups[1].Value.Trim()
    $PyExe = Join-Path $PyHome "python.exe"
} else {
    $PyExe = (Get-Command python).Source
}
Write-Host "Using Python: $PyExe" -ForegroundColor Green

$BaseDir = "video-engine"
$TorchIndex = "https://download.pytorch.org/whl/cu124"

New-Item -ItemType Directory -Force -Path `
    "$BaseDir\envs", `
    "$BaseDir\weights", `
    "$BaseDir\bin", `
    "$BaseDir\workers" | Out-Null

Write-Host "=== 1/4: Installing Grounded-SAM 2 (venv_sam2) ===" -ForegroundColor Cyan
& $PyExe -m venv "$BaseDir\envs\venv_sam2"
& "$BaseDir\envs\venv_sam2\Scripts\python.exe" -m pip install --upgrade pip
& "$BaseDir\envs\venv_sam2\Scripts\python.exe" -m pip install torch torchvision --index-url $TorchIndex
& "$BaseDir\envs\venv_sam2\Scripts\python.exe" -m pip install transformers opencv-python pillow numpy
# shallow clone (full clones get reset mid-transfer); skip the optional CUDA ext (fails to build on Windows)
$Sam2Src = Join-Path $env:TEMP "sam2src"
if (Test-Path $Sam2Src) { Remove-Item -Recurse -Force $Sam2Src }
git clone --depth 1 https://github.com/facebookresearch/sam2.git $Sam2Src
$env:SAM2_BUILD_CUDA = "0"
& "$BaseDir\envs\venv_sam2\Scripts\python.exe" -m pip install $Sam2Src
Remove-Item Env:SAM2_BUILD_CUDA
curl.exe -L -C - --retry 10 -o "$BaseDir\weights\sam2.1_hiera_small.pt" `
    "https://dl.fbaipublicfiles.com/segment_anything_2/092824/sam2.1_hiera_small.pt"
# GroundingDINO (text -> box) as a local folder, so the worker never needs the network
$Dino = "$BaseDir\weights\grounding-dino-tiny"
New-Item -ItemType Directory -Force -Path $Dino | Out-Null
foreach ($f in "config.json", "preprocessor_config.json", "tokenizer_config.json", "tokenizer.json",
               "special_tokens_map.json", "added_tokens.json", "vocab.txt", "model.safetensors") {
    curl.exe -L -C - --retry 10 -o "$Dino\$f" "https://huggingface.co/IDEA-Research/grounding-dino-tiny/resolve/main/$f"
}

Write-Host "=== 2/4: Installing CoTracker3 (venv_cotracker) ===" -ForegroundColor Cyan
& $PyExe -m venv "$BaseDir\envs\venv_cotracker"
& "$BaseDir\envs\venv_cotracker\Scripts\python.exe" -m pip install --upgrade pip
& "$BaseDir\envs\venv_cotracker\Scripts\python.exe" -m pip install torch torchvision --index-url $TorchIndex
& "$BaseDir\envs\venv_cotracker\Scripts\python.exe" -m pip install opencv-python einops timm
& "$BaseDir\envs\venv_cotracker\Scripts\python.exe" -m pip install git+https://github.com/facebookresearch/co-tracker.git
curl.exe -L -C - --retry 10 -o "$BaseDir\weights\cotracker3_offline.pth" `
    "https://huggingface.co/facebook/cotracker3/resolve/main/scaled_offline.pth"

Write-Host "=== 3/4: Installing Real-ESRGAN 2x via Spandrel (venv_esrgan) ===" -ForegroundColor Cyan
& $PyExe -m venv "$BaseDir\envs\venv_esrgan"
& "$BaseDir\envs\venv_esrgan\Scripts\python.exe" -m pip install --upgrade pip
& "$BaseDir\envs\venv_esrgan\Scripts\python.exe" -m pip install torch torchvision --index-url $TorchIndex
& "$BaseDir\envs\venv_esrgan\Scripts\python.exe" -m pip install spandrel opencv-python numpy
curl.exe -L -o "$BaseDir\weights\RealESRGAN_x2plus.pth" `
    "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.1/RealESRGAN_x2plus.pth"

Write-Host "=== 4/4: RIFE Binary ===" -ForegroundColor Cyan
$RifeDir = "$BaseDir\bin\rife-ncnn-vulkan"
if (-not (Test-Path "$RifeDir\rife-ncnn-vulkan.exe")) {
    $RifeZip = Join-Path $env:TEMP "rife-ncnn-vulkan-windows.zip"
    $RifeTmp = Join-Path $env:TEMP "rife_extract"
    curl.exe -L -C - --retry 10 -o $RifeZip `
        "https://github.com/nihui/rife-ncnn-vulkan/releases/download/20221029/rife-ncnn-vulkan-20221029-windows.zip"
    if (Test-Path $RifeTmp) { Remove-Item -Recurse -Force $RifeTmp }
    Expand-Archive -Path $RifeZip -DestinationPath $RifeTmp -Force
    New-Item -ItemType Directory -Force -Path $RifeDir | Out-Null
    Copy-Item -Recurse -Force "$RifeTmp\rife-ncnn-vulkan-20221029-windows\*" $RifeDir
}
Write-Host "All model environments, weights, and RIFE are installed." -ForegroundColor Green