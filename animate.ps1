#Requires -Version 7.0
[CmdletBinding(DefaultParameterSetName='Video')]
param(
    [Parameter(Mandatory, ParameterSetName='Video')][string]$Video,
    [Parameter(Mandatory, ParameterSetName='Capture')][string]$Capture,
    [Parameter(Mandatory)][string]$Output,
    [ValidateSet('head','template','body')][string]$Target = 'head',
    [Parameter(ParameterSetName='Video')][ValidateRange(1,2147483647)][int]$MaxFrames,
    [int]$StartFrame = 1,
    [ValidateRange(1,1000)][double]$Fps = 24,
    [string]$Hython = 'C:\Program Files\Side Effects Software\Houdini 22.0.508\bin\hython.exe'
)

$ErrorActionPreference = 'Stop'
$work = Join-Path (Split-Path $PSScriptRoot) '.agent_tmp'
$python = Join-Path $work 'gnm_venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw "请先运行 $PSScriptRoot/setup.ps1" }
if (-not (Test-Path -LiteralPath $Hython -PathType Leaf)) { throw "找不到 hython，请指定 -Hython 路径 $Hython" }
$dest = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Output)
if (Test-Path -LiteralPath $dest) { throw "输出目录已存在 $dest" }
$captureFile = Join-Path $dest 'capture.npz'
$rig = Join-Path $dest $Target
$hip = Join-Path $dest 'GNM_Face.hip'
$old = @{}
foreach ($key in 'PYTHONPATH','GNM_CACHE_DIR','PYTHONUTF8','OPENBLAS_NUM_THREADS') {
    $old[$key] = [Environment]::GetEnvironmentVariable($key)
}
try {
    $env:PYTHONPATH = $PSScriptRoot
    $env:GNM_CACHE_DIR = Join-Path $work 'gnm_models'
    $env:PYTHONUTF8 = '1'
    $env:OPENBLAS_NUM_THREADS = '2'
    if ($PSCmdlet.ParameterSetName -eq 'Video') {
        $options = @()
        if ($PSBoundParameters.ContainsKey('MaxFrames')) { $options = @('--max-frames', $MaxFrames) }
        & $python -u -m gnm_face capture $Video $captureFile @options
        if ($LASTEXITCODE) { throw '视频面捕失败' }
    } else {
        $captureFile = (Resolve-Path -LiteralPath $Capture).Path
    }
    & $python -u -m gnm_face prepare $captureFile $rig --target $Target
    if ($LASTEXITCODE) { throw "生成角色失败，保留捕捉文件 $captureFile" }
    & $Hython "$PSScriptRoot/scripts/build_scene.py" $rig $hip --start-frame $StartFrame --fps $Fps
    if ($LASTEXITCODE) { throw "生成 HIP 失败，保留角色目录 $rig" }
    Write-Host "动画场景 $hip"
} finally {
    foreach ($entry in $old.GetEnumerator()) {
        [Environment]::SetEnvironmentVariable($entry.Key, $entry.Value)
    }
}
