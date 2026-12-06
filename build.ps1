# 打包脚本：用发布版 spec 直接输出到统一交付目录「交付\<版本号>\图片转SVG.exe」
# 用法： powershell -ExecutionPolicy Bypass -File build.ps1 [-Python "C:\path\python.exe"]
#
# 固定交付结构（用户 2026-11-15 约定：按版本号一个个建文件夹，不用再询问）：
#   F:\DSH-Work\workspace\交付\v7.17.1-保真线\图片转SVG.exe        <- 保真线（fusion，不牺牲细节）
#   F:\DSH-Work\workspace\交付\v7.18.1-舍弃细节线\图片转SVG.exe    <- 舍弃细节线（silky，合并小色块换顺滑）
# 目录名 = core.APP_VERSION + "-" + core.BUILD_LINE_TAG（保真线 / 舍弃细节线），
# 两条产品线一眼能区分；打包后另存一份「图片转SVG-<版本>-<产品线>.exe」便于外发。
# 版本号唯一来源是 core.APP_VERSION；每个版本一个文件夹，互不覆盖。
# 注意：传 .spec 给 PyInstaller 时不能带 --specpath。
param(
    [string]$Python = ""
)

$ErrorActionPreference = "Stop"

function Test-PyUsable([string]$exe) {
    # 必须有 tkinter：v7.17.11 的 exe 就是因为打包用的 Python 缺 _tkinter.pyd，
    # 双击直接 "No module named 'tkinter'"（--cli 不导入 gui.py，冒烟测不出来）。
    if (-not $exe) { return $false }
    try {
        $out = & $exe -c "import tkinter,sys;print(sys.version.split()[0])" 2>&1
        return ($LASTEXITCODE -eq 0)
    } catch { return $false }
}

if (-not $Python) {
    # 优先级说明（v7.17.13 定）：
    #   1) .venv312 —— 专为打包建的干净 3.12 环境（numpy/cv2/onnxruntime 齐全，
    #      onnxruntime 是纯 CPU 版）。PATH 里的 python 是 WorkBuddy 内置 3.13，
    #      没有 tkinter，绝对不能用。
    #   2) .dsh runtime 3.12 —— 也能用，但它的 onnxruntime 被 onnxruntime-directml
    #      覆盖过（带 DirectML.dll，包体多 16MB），仅作兜底。
    $root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
    $cands = @(
        $env:IMG2SVG_BUILD_PY,
        (Join-Path $root ".venv312\Scripts\python.exe"),
        (Join-Path $env:USERPROFILE ".dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"),
        "python"
    )
    foreach ($c in $cands) {
        if ($c -and (Test-PyUsable $c)) { $Python = $c; break }
    }
    if (-not $Python) {
        throw "找不到带 tkinter 的 Python。请用 -Python 指定，或设环境变量 IMG2SVG_BUILD_PY。"
    }
    "打包解释器: $Python"
} elseif (-not (Test-PyUsable $Python)) {
    throw "指定的 Python 无法 import tkinter：$Python（打出来的 exe 会启动即崩）"
}
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = Split-Path -Parent $here
Push-Location $here
try {
    # 从源码读版本号（纯文本解析，不启动 Python，避免依赖加载失败）
    $hit = Select-String -Path (Join-Path $here "core.py") `
        -Pattern '^APP_VERSION\s*=\s*"([^"]+)"' | Select-Object -First 1
    if (-not $hit) { throw "无法从 core.py 读取 APP_VERSION" }
    $ver = $hit.Matches[0].Groups[1].Value

    # 产品线标签（保真线 / 舍弃细节线）：可读不到，读不到就退回纯版本号目录
    $tagHit = Select-String -Path (Join-Path $here "core.py") `
        -Pattern '^BUILD_LINE_TAG\s*=\s*"([^"]+)"' | Select-Object -First 1
    $tag = ""
    if ($tagHit) { $tag = $tagHit.Matches[0].Groups[1].Value }
    if ($tag) {
        $folder = $ver + "-" + $tag
    } else {
        $folder = $ver
    }

    $dist = Join-Path $root ("交付\" + $folder)
    New-Item -ItemType Directory -Force -Path $dist | Out-Null
    $spec = Join-Path $root "_dev\build_spec\图片转SVG-发布版.spec"
    "交付目录: $dist  (版本 $ver / 产品线 $(if ($tag) { $tag } else { '未标注' }))"
    "发布 spec: $spec"

    & $Python -m PyInstaller --noconfirm --clean `
        --distpath "$dist" `
        --workpath "$here\build" `
        "$spec"

    $exePath = Join-Path $dist "图片转SVG.exe"
    if (Test-Path $exePath) {
        $exe = Get-Item $exePath
        "已生成: {0}  ({1:N1} MB)" -f $exe.FullName, ($exe.Length / 1MB)
        # 交付文件名一律带版本号（用户 2026-11-17 约定）；目录名已含产品线，文件名不再重复
        $tagged = Join-Path $dist ("图片转SVG-" + $ver + ".exe")
        Move-Item -LiteralPath $exePath -Destination $tagged -Force
        "交付文件: $tagged"
        # v8.7.0: 参数说明书也放一份到交付目录（文件名带版本号），
        # exe 内部另有一份内置的，双击菜单即可直接打开。
        $doc = Join-Path $root "参数说明书-通俗版.md"
        if (Test-Path -LiteralPath $doc) {
            $docTagged = Join-Path $dist ("参数说明书-通俗版-" + $ver + ".md")
            Copy-Item -LiteralPath $doc -Destination $docTagged -Force
            "交付说明: $docTagged"
        }
    } else {
        throw "打包失败：未找到 $exePath"
    }
} finally {
    Pop-Location
}
