@echo off
rem project-setup v0.3.0
rem Called (call "%~dp0find-node.cmd") by bin\brain.cmd. Sets NODE to a node.exe even when node is
rem not on PATH. Order: PATH, %NVM_SYMLINK%, the newest version in %NVM_HOME% or
rem %LOCALAPPDATA%\nvm, %ProgramFiles%\nodejs. NODE stays undefined when none is found.
set "NODE="
for /f "delims=" %%i in ('where node 2^>nul') do if not defined NODE set "NODE=%%i"
if not defined NODE if defined NVM_SYMLINK if exist "%NVM_SYMLINK%\node.exe" set "NODE=%NVM_SYMLINK%\node.exe"
if not defined NODE if defined NVM_HOME call :newest "%NVM_HOME%"
if not defined NODE if defined LOCALAPPDATA call :newest "%LOCALAPPDATA%\nvm"
if not defined NODE if exist "%ProgramFiles%\nodejs\node.exe" set "NODE=%ProgramFiles%\nodejs\node.exe"
set "PS_BEST="
set "PS_BESTKEY="
set "PS_KEY="
set "PS_VMA="
set "PS_VMI="
set "PS_VPA="
exit /b 0

:newest
rem Newest by number (v22.24.0 > v9.11.2), not by text order: each part of vX.Y.Z is padded to
rem 6 digits and the largest key wins.
set "PS_BEST="
set "PS_BESTKEY="
for /f "delims=" %%d in ('dir /b /ad "%~1\v*" 2^>nul') do if exist "%~1\%%d\node.exe" call :consider "%~1" "%%d"
if defined PS_BEST set "NODE=%PS_BEST%"
exit /b 0

:consider
set "PS_VMA=" & set "PS_VMI=" & set "PS_VPA="
for /f "tokens=1-3 delims=v." %%a in ("%~2") do (
  set "PS_VMA=%%a"
  set "PS_VMI=%%b"
  set "PS_VPA=%%c"
)
set "PS_VMA=000000%PS_VMA%"
set "PS_VMI=000000%PS_VMI%"
set "PS_VPA=000000%PS_VPA%"
set "PS_KEY=%PS_VMA:~-6%%PS_VMI:~-6%%PS_VPA:~-6%"
if defined PS_BESTKEY if not "%PS_KEY%" GTR "%PS_BESTKEY%" exit /b 0
set "PS_BESTKEY=%PS_KEY%"
set "PS_BEST=%~1\%~2\node.exe"
exit /b 0
