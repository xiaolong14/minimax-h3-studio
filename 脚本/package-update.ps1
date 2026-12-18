#requires -Version 5.1
<#
.SYNOPSIS
    打包「次元创作 + H3 Studio」的代码与文档更新包。

.DESCRIPTION
    只收集运行所需源码、配置、文档和 H3 的 vendor 静态资源。
    主动排除 node_modules、Tela 安装包（resource）、.git、构建产物、
    运行数据、日志和素材库，避免更新包过重。

.PARAMETER OutputDir
    输出目录。默认放在 MimaxH3-Studio/dist-update。

.PARAMETER IncludeAssets
    额外包含 MimaxH3-Studio/素材（Logo、截图等）。默认不包含。

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\脚本\package-update.ps1

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\脚本\package-update.ps1 -IncludeAssets
#>
[CmdletBinding()]
param(
    [string]$OutputDir,
    [switch]$IncludeAssets
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

# ---------- 路径 ----------
$ScriptDir = if ($PSScriptRoot) { $PSScriptRoot } else { Split-Path -Parent $MyInvocation.MyCommand.Path }
$AssetRoot = Split-Path -Parent $ScriptDir
$CodeRoot = Join-Path $AssetRoot "代码"
$CanvasRoot = Join-Path $CodeRoot "infinite-canvas"
$DocsRoot = Join-Path $AssetRoot "文档"
$PackageRevision = "unknown"
if (Get-Command git -ErrorAction SilentlyContinue) {
    $GitRevision = & git -C $AssetRoot rev-parse --short HEAD 2>$null
    if ($LASTEXITCODE -eq 0 -and $GitRevision) {
        $PackageRevision = ([string]$GitRevision).Trim()
        $GitChanges = & git -C $AssetRoot status --porcelain --untracked-files=normal -- "代码" "文档" "README.md" 2>$null
        if ($LASTEXITCODE -eq 0 -and $GitChanges) {
            $PackageRevision += "-dirty"
        }
    }
}

if (-not (Test-Path -LiteralPath $CodeRoot)) {
    throw "找不到代码目录：$CodeRoot"
}
if (-not $OutputDir) {
    $OutputDir = Join-Path $AssetRoot "dist-update"
}

# ---------- 排除规则 ----------
# 这些目录/文件不进入更新包，避免把依赖、构建产物、缓存和密钥带上服务器。
# 注意：不要在全局排除 models、runtime、output、logs 这类名字——
# 源码里也有 services/api/models、plugin-sdk/src/runtime 等目录。
$ExcludePatterns = @(
    '(^|/)node_modules/',
    '(^|/)\.git/',
    '(^|/)dist/',
    '(^|/)build/',
    '(^|/)\.next/',
    '(^|/)\.turbo/',
    '(^|/)coverage/',
    '(^|/)\.cache/',
    '(^|/)__pycache__/',
    '(^|/)\.source/',
    '(^|/)\.venv/',
    '(^|/)venv/',
    '(^|/)public/sponsors/',
    '\.pyc$',
    '\.log$',
    '\.tmp$',
    '\.sqlite3(-.*)?$',
    '\.tsbuildinfo$',
    '(^|/)\.DS_Store$',
    '(^|/)Thumbs\.db$',
    '(^|/)\.env$',
    '(^|/)\.env\.local$',
    '(^|/)\.env\..*\.local$'
)

<#
.SYNOPSIS
    判断相对路径是否命中排除规则。
#>
function Test-ExcludedPath {
    param([string]$RelativePath)

    $normalized = $RelativePath -replace '\\', '/'
    foreach ($pattern in $ExcludePatterns) {
        if ($normalized -match $pattern) {
            return $true
        }
    }
    return $false
}

$Files = New-Object System.Collections.Generic.List[object]

<#
.SYNOPSIS
    把单个文件加入待打包列表。
#>
function Add-PackageFile {
    param(
        [string]$FullName,
        [string]$RelativePath
    )

    $item = Get-Item -LiteralPath $FullName
    $Files.Add([PSCustomObject]@{
        FullName     = $item.FullName
        RelativePath = ($RelativePath -replace '\\', '/')
        Length       = $item.Length
        LastWrite    = $item.LastWriteTime
    })
}

<#
.SYNOPSIS
    递归收集目录下的文件，并应用排除规则。
.DESCRIPTION
    使用显式栈遍历，遇到 node_modules、.git、resource 等目录时直接跳过，
    不再深入枚举，避免扫描数十万个依赖文件。
#>
function Add-PackageTree {
    param(
        [string]$Root,
        [string]$Prefix
    )

    if (-not (Test-Path -LiteralPath $Root)) {
        Write-Warning "跳过不存在的目录：$Root"
        return
    }

    $stack = New-Object System.Collections.Stack
    $stack.Push($Root)

    while ($stack.Count -gt 0) {
        $current = [string]$stack.Pop()

        foreach ($file in Get-ChildItem -LiteralPath $current -File -Force) {
            $relative = $file.FullName.Substring($Root.Length).TrimStart('\')
            $zipPath = if ($Prefix) { "$Prefix/$relative" } else { $relative }

            if (-not (Test-ExcludedPath $zipPath)) {
                Add-PackageFile -FullName $file.FullName -RelativePath $zipPath
            }
        }

        foreach ($dir in Get-ChildItem -LiteralPath $current -Directory -Force) {
            $relativeDir = $dir.FullName.Substring($Root.Length).TrimStart('\')
            $zipDir = if ($Prefix) { "$Prefix/$relativeDir/" } else { "$relativeDir/" }

            if (-not (Test-ExcludedPath $zipDir)) {
                $stack.Push($dir.FullName)
            }
        }
    }
}

# ---------- H3 Studio 源码 ----------
# 只收网页、服务端脚本和 vendor 静态资源；resource 与运行数据排除。
$StudioFiles = @(
    "index.html",
    "studio.css",
    "studio.js",
    "server.py",
    "bootstrap.py",
    "applog.py",
    "preflight.py",
    "inference_profiles.py",
    "video_api.py",
    "video_jobs.py",
    "portal.py",
    "doctor.sh",
    "start.sh"
)

foreach ($name in $StudioFiles) {
    $full = Join-Path $CodeRoot $name
    if (Test-Path -LiteralPath $full) {
        Add-PackageFile -FullName $full -RelativePath "代码/$name"
    }
    else {
        Write-Warning "缺少 H3 文件：$name"
    }
}

Add-PackageTree -Root (Join-Path $CodeRoot "vendor") -Prefix "代码/vendor"

$RequiredStudioFiles = $StudioFiles | ForEach-Object { "代码/$_" }
$MissingStudioFiles = $RequiredStudioFiles | Where-Object { $Files.RelativePath -notcontains $_ }
if ($MissingStudioFiles) {
    throw ("更新包缺少 H3 Studio 文件，已中止：`n{0}" -f ($MissingStudioFiles -join "`n"))
}

# ---------- 次元创作源码 ----------
if (Test-Path -LiteralPath $CanvasRoot) {
    $CanvasRootFiles = @(
        "package.json",
        "pnpm-lock.yaml",
        "pnpm-workspace.yaml",
        "eslint.config.mjs",
        "Dockerfile",
        "docker-compose.yml",
        "docker-compose.local.yml",
        "nginx.conf",
        "render.yaml",
        "vercel.json",
        "VERSION",
        "README.md",
        "CHANGELOG.md",
        "SECURITY.md",
        "LICENSE",
        "AGENTS.md",
        "skills-lock.json",
        ".dockerignore",
        ".gitignore"
    )

    foreach ($name in $CanvasRootFiles) {
        $full = Join-Path $CanvasRoot $name
        if (Test-Path -LiteralPath $full) {
            Add-PackageFile -FullName $full -RelativePath "代码/infinite-canvas/$name"
        }
    }

    # 这些目录包含源码与运行配置，node_modules、dist 等会在递归时被排除。
    $CanvasDirs = @("apps", "packages", "plugins", "agent-plugins", "scripts", ".agents")
    foreach ($dir in $CanvasDirs) {
        Add-PackageTree -Root (Join-Path $CanvasRoot $dir) -Prefix "代码/infinite-canvas/$dir"
    }

    if ($IncludeAssets) {
        Add-PackageTree -Root (Join-Path $CanvasRoot "assets") -Prefix "代码/infinite-canvas/assets"
    }
}
else {
    Write-Warning "找不到次元创作目录：$CanvasRoot"
}

# ---------- 文档 ----------
Add-PackageTree -Root $DocsRoot -Prefix "文档"

$Readme = Join-Path $AssetRoot "README.md"
if (Test-Path -LiteralPath $Readme) {
    Add-PackageFile -FullName $Readme -RelativePath "README.md"
}

if ($IncludeAssets) {
    Add-PackageTree -Root (Join-Path $AssetRoot "素材") -Prefix "素材"
}

# ---------- 安全检查 ----------
if ($Files.Count -eq 0) {
    throw "没有收集到任何文件，请检查目录结构。"
}

$Forbidden = $Files | Where-Object {
    $_.RelativePath -match '(^|/)(node_modules|resource|\.git)/'
}
if ($Forbidden) {
    throw "更新包中混入了应排除的文件：$($Forbidden[0].RelativePath)"
}

$TotalBytes = ($Files | Measure-Object -Property Length -Sum).Sum
if ($TotalBytes -gt 60MB) {
    Write-Warning ("更新包原始大小 {0:N1} MB，超过 60 MB，请确认没有误收大文件。" -f ($TotalBytes / 1MB))
}

# 关键源码防漏检查：这些目录名容易被“models / runtime”之类的排除规则误伤。
$RequiredCanvasFiles = @(
    "代码/infinite-canvas/packages/workbench/src/services/api/models/runtime.ts",
    "代码/infinite-canvas/packages/workbench/src/services/api/models/types.ts",
    "代码/infinite-canvas/packages/workbench/src/services/api/models/http.ts",
    "代码/infinite-canvas/packages/workbench/src/services/api/models/browser.ts",
    "代码/infinite-canvas/packages/workbench/src/services/api/models/observe.ts",
    "代码/infinite-canvas/packages/workbench/src/services/api/models/observe-text.ts",
    "代码/infinite-canvas/packages/plugin-sdk/src/runtime/index.ts",
    "代码/infinite-canvas/packages/server/src/models/channels.ts"
)
$MissingRequired = $RequiredCanvasFiles | Where-Object { -not ($Files.RelativePath -contains $_) }
if ($MissingRequired) {
    throw ("更新包缺少关键源码，已中止：`n{0}" -f ($MissingRequired -join "`n"))
}

# ---------- 生成 ZIP ----------
New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null
$Stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$ZipPath = Join-Path $OutputDir "次元创作-H3-代码更新-$PackageRevision-$Stamp.zip"
$ManifestPath = Join-Path $OutputDir "次元创作-H3-代码更新-$PackageRevision-$Stamp.txt"

Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem

<#
.SYNOPSIS
    生成更新包说明文本，便于上传前快速核对内容。
#>
function New-PackageManifest {
    param(
        [int]$FileCount,
        [long]$SourceBytes,
        [string[]]$TopLevel,
        [string]$Revision
    )

    $lines = New-Object System.Collections.Generic.List[string]
    $lines.Add("次元创作 · 代码与文档更新包")
    $lines.Add("源码版本：$Revision")
    $lines.Add("生成时间：$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')")
    $lines.Add("文件数量：$FileCount")
    $lines.Add("解压后大小：{0:N1} MB" -f ($SourceBytes / 1MB))
    $lines.Add("")
    $lines.Add("包含：")
    foreach ($item in $TopLevel) {
        $lines.Add("  - $item")
    }
    $lines.Add("")
    $lines.Add("已排除：")
    $lines.Add("  - node_modules（Node 依赖）")
    $lines.Add("  - resource（Tela 安装包与权重）")
    $lines.Add("  - .git、dist、build、缓存、日志、运行数据")
    $lines.Add("  - 素材、输出（除非使用 -IncludeAssets）")
    $lines.Add("")
    $lines.Add("上传后按部署文档安装依赖并重新构建：")
    $lines.Add("  pnpm install")
    $lines.Add("  pnpm build:cli")
    return ($lines -join [Environment]::NewLine)
}

$TopLevel = @(
    "代码/                 H3 Studio 与次元创作源码",
    "文档/                 部署与使用文档",
    "README.md             配套资产总说明"
)
if ($IncludeAssets) {
    $TopLevel += "素材/                 Logo、截图等设计素材"
}

$Manifest = New-PackageManifest -FileCount $Files.Count -SourceBytes $TotalBytes -TopLevel $TopLevel -Revision $PackageRevision

$Archive = [System.IO.Compression.ZipFile]::Open($ZipPath, [System.IO.Compression.ZipArchiveMode]::Create)
try {
    foreach ($file in $Files) {
        $entry = $Archive.CreateEntry($file.RelativePath, [System.IO.Compression.CompressionLevel]::Optimal)
        $entry.LastWriteTime = [DateTimeOffset]$file.LastWrite

        $entryStream = $entry.Open()
        try {
            $inputStream = [System.IO.File]::Open(
                $file.FullName,
                [System.IO.FileMode]::Open,
                [System.IO.FileAccess]::Read,
                [System.IO.FileShare]::Read
            )
            try {
                $inputStream.CopyTo($entryStream)
            }
            finally {
                $inputStream.Dispose()
            }
        }
        finally {
            $entryStream.Dispose()
        }
    }

    # 把说明文件也放进包里，解压后一眼能看到版本与构建命令。
    $manifestEntry = $Archive.CreateEntry("更新清单.txt", [System.IO.Compression.CompressionLevel]::Optimal)
    $manifestStream = $manifestEntry.Open()
    try {
        $writer = New-Object System.IO.StreamWriter(
            $manifestStream,
            (New-Object System.Text.UTF8Encoding($false))
        )
        try {
            $writer.Write($Manifest)
        }
        finally {
            $writer.Dispose()
        }
    }
    finally {
        $manifestStream.Dispose()
    }
}
finally {
    $Archive.Dispose()
}

# 外部说明文件使用 UTF-8 无 BOM，避免 Windows PowerShell 默认编码问题。
[System.IO.File]::WriteAllText(
    $ManifestPath,
    $Manifest,
    (New-Object System.Text.UTF8Encoding($false))
)

$RequiredArchivePaths = @($RequiredStudioFiles) + @(
    "代码/infinite-canvas/package.json",
    "代码/infinite-canvas/pnpm-lock.yaml"
)
$ArchiveCheck = [System.IO.Compression.ZipFile]::OpenRead($ZipPath)
try {
    $ArchivePaths = @($ArchiveCheck.Entries | ForEach-Object { $_.FullName })
    $MissingArchivePaths = $RequiredArchivePaths | Where-Object { $ArchivePaths -notcontains $_ }
    if ($MissingArchivePaths) {
        throw ("ZIP 缺少关键更新文件：`n{0}" -f ($MissingArchivePaths -join "`n"))
    }

    foreach ($entry in $ArchiveCheck.Entries) {
        $entryStream = $entry.Open()
        try {
            $entryStream.CopyTo([System.IO.Stream]::Null)
        }
        finally {
            $entryStream.Dispose()
        }
    }
}
finally {
    $ArchiveCheck.Dispose()
}

$ZipBytes = (Get-Item -LiteralPath $ZipPath).Length
$ZipSha256 = (Get-FileHash -LiteralPath $ZipPath -Algorithm SHA256).Hash.ToLowerInvariant()
[System.IO.File]::WriteAllText(
    $ManifestPath,
    $Manifest + [Environment]::NewLine + "ZIP SHA-256：$ZipSha256",
    (New-Object System.Text.UTF8Encoding($false))
)

Write-Host ""
Write-Host "更新包已生成" -ForegroundColor Green
Write-Host "  压缩包：$ZipPath"
Write-Host "  清单：  $ManifestPath"
Write-Host ("  文件数：{0}" -f $Files.Count)
Write-Host ("  原始：  {0:N1} MB" -f ($TotalBytes / 1MB))
Write-Host ("  压缩后：{0:N1} MB" -f ($ZipBytes / 1MB))
Write-Host "  SHA-256：$ZipSha256"
Write-Host ""
Write-Host "已排除 node_modules、resource、.git、构建产物、素材与运行数据。" -ForegroundColor DarkGray
