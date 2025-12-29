$ErrorActionPreference = "Stop"

$PROJECT_DIR = "C:\betbot\betbot"
$PYTHON = "python"
$SCRIPT = "$PROJECT_DIR\ingest\odds.py"
$LOG_DIR = "$PROJECT_DIR\logs"

if (!(Test-Path $LOG_DIR)) {
    New-Item -ItemType Directory -Path $LOG_DIR | Out-Null
}

$LOG_FILE = "$LOG_DIR\odds_runner.log"
$STAMP = (Get-Date).ToString("yyyy-MM-dd HH:mm:ss")

Add-Content -Path $LOG_FILE -Value "----- $STAMP -----"

Push-Location $PROJECT_DIR
try {
    & $PYTHON $SCRIPT --books draftkings,fanduel,betmgm,caesars *>> $LOG_FILE
} finally {
    Pop-Location
}
