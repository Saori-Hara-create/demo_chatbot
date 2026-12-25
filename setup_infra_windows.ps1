# Tải tự động 3 máy chủ portable chính thức (PostgreSQL 16.6 + Qdrant v1.21 + Redis 8.12) cho Windows (không cần Docker)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$infra = Join-Path $env:USERPROFILE ".ictu_chatbot_infra\bin"
New-Item -ItemType Directory -Force -Path $infra | Out-Null

if (-not (Test-Path "$infra\qdrant\qdrant.exe")) {
    Write-Host "1/3 Dang tai Qdrant v1.21.0..."
    Invoke-WebRequest -Uri "https://github.com/qdrant/qdrant/releases/download/v1.21.0/qdrant-x86_64-pc-windows-msvc.zip" -OutFile "$infra\qdrant.zip"
    Expand-Archive "$infra\qdrant.zip" -DestinationPath "$infra\qdrant" -Force
    Remove-Item "$infra\qdrant.zip" -Force
}
if (-not (Test-Path "$infra\redis\redis-server.exe")) {
    Write-Host "2/3 Dang tai Redis 8.12.2..."
    Invoke-WebRequest -Uri "https://github.com/redis-windows/redis-windows/releases/download/8.12.2/Redis-8.12.2-Windows-x64-msys2.zip" -OutFile "$infra\redis.zip"
    New-Item -ItemType Directory -Force -Path "$infra\redis_tmp" | Out-Null
    Expand-Archive "$infra\redis.zip" -DestinationPath "$infra\redis_tmp" -Force
    $rdir = Get-ChildItem "$infra\redis_tmp" -Directory | Select-Object -First 1
    if ($rdir) { Move-Item $rdir.FullName "$infra\redis" -Force; Remove-Item "$infra\redis_tmp" -Recurse -Force }
    else { Move-Item "$infra\redis_tmp" "$infra\redis" -Force }
    Remove-Item "$infra\redis.zip" -Force
}
if (-not (Test-Path "$infra\pgsql\bin\postgres.exe")) {
    Write-Host "3/3 Dang tai PostgreSQL 16.6 Windows x64 portable (~22 MB)..."
    $jar = "$infra\pg16.jar"
    Invoke-WebRequest -Uri "https://repo1.maven.org/maven2/io/zonky/test/postgres/embedded-postgres-binaries-windows-amd64/16.6.0/embedded-postgres-binaries-windows-amd64-16.6.0.jar" -OutFile $jar
    py -c "import zipfile, tarfile, lzma, os; p=r'$infra'; z=zipfile.ZipFile(os.path.join(p,'pg16.jar')); txz=[n for n in z.namelist() if n.endswith('.txz')][0]; os.makedirs(os.path.join(p,'pgsql'), exist_ok=True); tarfile.open(fileobj=lzma.open(z.open(txz)), mode='r|*').extractall(os.path.join(p,'pgsql'))"
    Remove-Item $jar -Force
}
Write-Host "Hoan tat! Chay 'python main.py' de khoi dong PostgreSQL 16 + Qdrant + Redis + 6 Microservices."
