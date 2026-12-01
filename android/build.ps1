# 手工构建 APK（不依赖 Gradle / Android Studio）
#
# 需要: JDK 21 (已在) + Android SDK 的 platform-tools / build-tools / platforms
# 产物: android/build/RhythmHID.apk

$ErrorActionPreference = 'Continue'
$SDK  = "C:\Android\sdk"
$BT   = Join-Path $SDK "build-tools\35.0.0"
$JAR  = Join-Path $SDK "platforms\android-34\android.jar"
$ROOT = $PSScriptRoot
$BUILD = Join-Path $ROOT "build"

foreach ($p in @($JAR, (Join-Path $BT "aapt2.exe"), (Join-Path $BT "d8.bat"),
                 (Join-Path $BT "zipalign.exe"), (Join-Path $BT "apksigner.bat"))) {
    if (-not (Test-Path $p)) { throw "缺少 SDK 组件: $p" }
}

Write-Host "==> 清理"
if (Test-Path $BUILD) { Remove-Item $BUILD -Recurse -Force }
New-Item -ItemType Directory -Path "$BUILD\classes", "$BUILD\dex" -Force | Out-Null

Write-Host "==> 编译 Java"
$srcs = Get-ChildItem -Path "$ROOT\src" -Recurse -Filter *.java | ForEach-Object { $_.FullName }
if (-not $srcs) { throw "找不到 Java 源文件" }
# 注意：不能用 -bootclasspath android.jar —— android.jar 里没有 LambdaMetafactory，
# 用 --release 8 + -classpath 让 lambda 从 JDK 的 ct.sym 解析（d8 会做脱糖）。
& javac -nowarn --release 8 -classpath $JAR -d "$BUILD\classes" @srcs 2>&1 |
    Where-Object { $_ -notmatch 'deprecat|过时' } | ForEach-Object { Write-Host "   $_" }
if ($LASTEXITCODE -ne 0) { throw "javac 失败" }

Write-Host "==> 打包 class"
& jar cf "$BUILD\classes.jar" -C "$BUILD\classes" .
if ($LASTEXITCODE -ne 0) { throw "jar 失败" }

Write-Host "==> dex"
& "$BT\d8.bat" --lib $JAR --min-api 28 --output "$BUILD\dex" @(Get-ChildItem "$BUILD\classes" -Recurse -Filter *.class | ForEach-Object { $_.FullName }) 2>&1 |
    ForEach-Object { Write-Host "   $_" }
if (-not (Test-Path "$BUILD\dex\classes.dex")) { throw "d8 未生成 classes.dex" }

Write-Host "==> aapt2 link"
& "$BT\aapt2.exe" link -o "$BUILD\base.apk" `
    --manifest "$ROOT\AndroidManifest.xml" `
    -I $JAR --min-sdk-version 28 --target-sdk-version 33 `
    --version-code 1 --version-name 1.0 2>&1 | ForEach-Object { Write-Host "   $_" }
if (-not (Test-Path "$BUILD\base.apk")) { throw "aapt2 link 失败" }

Write-Host "==> 加入 classes.dex"
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [System.IO.Compression.ZipFile]::Open("$BUILD\base.apk", 'Update')
try {
    $entry = $zip.GetEntry("classes.dex")
    if ($entry) { $entry.Delete() }
    [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
        $zip, "$BUILD\dex\classes.dex", "classes.dex") | Out-Null
} finally { $zip.Dispose() }

Write-Host "==> zipalign"
& "$BT\zipalign.exe" -f 4 "$BUILD\base.apk" "$BUILD\aligned.apk"
if ($LASTEXITCODE -ne 0) { throw "zipalign 失败" }

Write-Host "==> 签名"
$ks = Join-Path $ROOT "debug.keystore"
if (-not (Test-Path $ks)) {
    & keytool -genkeypair -v -keystore $ks -storepass android -keypass android `
        -alias androiddebugkey -keyalg RSA -keysize 2048 -validity 10000 `
        -dname "CN=Android Debug,O=Android,C=US" 2>&1 | Out-Null
}
& "$BT\apksigner.bat" sign --ks $ks --ks-pass pass:android --key-pass pass:android `
    --out "$BUILD\RhythmHID.apk" "$BUILD\aligned.apk" 2>&1 | ForEach-Object { Write-Host "   $_" }
if (-not (Test-Path "$BUILD\RhythmHID.apk")) { throw "签名失败" }

& "$BT\apksigner.bat" verify --print-certs "$BUILD\RhythmHID.apk" 2>&1 | Select-Object -First 3 |
    ForEach-Object { Write-Host "   $_" }

$size = [math]::Round((Get-Item "$BUILD\RhythmHID.apk").Length / 1KB, 1)
Write-Host ""
Write-Host "构建完成: $BUILD\RhythmHID.apk  ($size KB)" -ForegroundColor Green


