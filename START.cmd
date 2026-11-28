@echo off
rem Team 8 launcher. Usage: START.cmd <role>   roles: coach | buyers | carlos | nacho
rem Opens Claude in this folder (HappyRobot MCP works here), primed with the role's prompt, plus the leaderboard.
set ROLE=%1
if "%ROLE%"=="" (
  echo Usage: START.cmd coach ^| buyers ^| carlos ^| nacho
  exit /b 1
)
set C=%~dp0
cd /d "%C%"
git pull --rebase
start "" https://claude-hackathon-leaderboard.happyrobot.dev/
where wt >nul 2>nul
if %errorlevel%==0 (
  wt -w 0 new-tab --title "T8 %ROLE%" -d "%C%" cmd /k claude "Read context/prompts/%ROLE%.md and do it now."
) else (
  start "T8 %ROLE%" cmd /k claude "Read context/prompts/%ROLE%.md and do it now."
)
