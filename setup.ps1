#Requires -Version 7.0
param([string]$Python = "python")

$ErrorActionPreference = 'Stop'
$work = Join-Path (Split-Path $PSScriptRoot) '.agent_tmp'
$venv = Join-Path $work 'gnm_venv'
$interpreter = Join-Path $venv 'Scripts/python.exe'
$archive = Join-Path $work 'gnm.zip'
$revision = 'aa3c1150a8b0ab75304cd8784a840accb5a47f0c'
$sha = 'fdc8034f44e17190abd9e813f090327e6d79187f30c581c9c61bad97ddc38821'
$null = New-Item -ItemType Directory -Force -Path $work
if (-not (Test-Path -LiteralPath $interpreter)) {
    uv venv --python $Python $venv
    if ($LASTEXITCODE) { throw '创建 Python 环境失败' }
}
& $interpreter -c "import sys; sys.exit(sys.version_info[:2] != (3,12))"
if ($LASTEXITCODE) { throw '需要 Python 3.12，请通过 -Python 指定解释器' }
if (-not (Test-Path -LiteralPath $archive)) {
    Invoke-WebRequest "https://codeload.github.com/google/GNM/zip/$revision" -OutFile $archive
}
if ((Get-FileHash -LiteralPath $archive).Hash -ne $sha) {
    throw "Google GNM 源码校验失败，请检查 $archive"
}
$archiveUri = ([Uri]::new($archive)).AbsoluteUri
uv pip install --python $interpreter --link-mode copy -r "$PSScriptRoot/requirements.txt" "google-gnm[predict] @ $archiveUri"
if ($LASTEXITCODE) { throw '安装 GNM 依赖失败' }
uv pip check --python $interpreter
if ($LASTEXITCODE) { throw 'GNM 依赖检查失败' }
& $interpreter -c "import av, jax; from gnm.shape.conversion.openxr import openxr_conversion; from gnm.prediction.fitter import first_order_fitter"
if ($LASTEXITCODE) { throw 'GNM 组件加载失败' }
& $interpreter -X utf8 "$PSScriptRoot/scripts/models.py" (Join-Path $work 'gnm_models')
if ($LASTEXITCODE) { throw '模型下载或校验失败' }
Write-Host "GNM 环境和模型已就绪 $interpreter"
