@echo off
rem Team 8 launcher. Usage: START.cmd <role>   roles: companion | coach | buyers | scout | carlos | nacho
rem Opens Claude in this folder (HappyRobot MCP works here), primed with the role's prompt.
set ROLE=%1
if "%ROLE%"=="" (
  echo Usage: START.cmd companion ^| coach ^| buyers ^| scout ^| carlos ^| nacho
  pause
  exit /b 1
)
set C=%~dp0
set C=%C:~0,-1%
cd /d "%C%"
git pull --rebase
where wt >nul 2>nul
if %errorlevel%==0 (
  wt -w 0 new-tab --title "T8 %ROLE%" -d "%C%" cmd /k claude "Read context/prompts/%ROLE%.md and do it now."
) else (
  start "T8 %ROLE%" /d "%C%" cmd /k claude "Read context/prompts/%ROLE%.md and do it now."
)
