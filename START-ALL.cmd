@echo off
rem Team 8: open several primed Claude sessions at once, each in its own tab.
rem   START-ALL.cmd                    -> companion buyers scout   (Simeon; the coach tab is already running)
rem   START-ALL.cmd carlos scout       -> any list of roles: companion coach buyers scout carlos nacho
set C=%~dp0
set C=%C:~0,-1%
cd /d "%C%"
git pull --rebase
set ROLES=%*
if "%ROLES%"=="" set ROLES=companion buyers scout
for %%R in (%ROLES%) do call :open %%R
exit /b 0

:open
where wt >nul 2>nul
if %errorlevel%==0 (
  wt -w 0 new-tab --title "T8 %1" -d "%C%" cmd /k claude "Read context/prompts/%1.md and do it now."
) else (
  start "T8 %1" /d "%C%" cmd /k claude "Read context/prompts/%1.md and do it now."
)
timeout /t 2 >nul
exit /b 0
