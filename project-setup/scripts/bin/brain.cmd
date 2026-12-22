@echo off
rem project-setup v0.3.0
rem Launcher for cmd.exe / PowerShell when node is not on PATH:
rem   tools\project-setup\bin\brain.cmd <command> [args]
rem gate, tokens, install-hooks and install-skill run their own script; anything else goes to
rem brain.mjs (build, check, where, stale, impact, touched, version).
setlocal
set "PS_HERE=%~dp0"
set "NODE="
if exist "%PS_HERE%..\hooks\find-node.cmd" (
  call "%PS_HERE%..\hooks\find-node.cmd"
) else (
  echo brain: hooks\find-node.cmd is missing ^(incomplete copy of the scripts^). 1>&2
)
if not defined NODE (
  echo brain: node not found ^(Node 18 or newer is required; see hooks\find-node.cmd^). 1>&2
  exit /b 127
)
set "PS_SCRIPT=brain.mjs"
if /i "%~1"=="gate" set "PS_SCRIPT=gate.mjs"
if /i "%~1"=="tokens" set "PS_SCRIPT=tokens.mjs"
if /i "%~1"=="install-hooks" set "PS_SCRIPT=install-hooks.mjs"
if /i "%~1"=="install-skill" set "PS_SCRIPT=install-skill.mjs"
if "%PS_SCRIPT%"=="brain.mjs" goto run
set "PS_ARGS="
shift /1
:collect
if "%~1"=="" goto runshifted
set PS_ARGS=%PS_ARGS% %1
shift /1
goto collect
:runshifted
"%NODE%" "%PS_HERE%..\%PS_SCRIPT%" %PS_ARGS%
exit /b %errorlevel%
:run
"%NODE%" "%PS_HERE%..\%PS_SCRIPT%" %*
exit /b %errorlevel%
