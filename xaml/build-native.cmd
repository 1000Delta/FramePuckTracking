@echo off
setlocal
call "%~1\VC\Auxiliary\Build\vcvars64.bat" >nul
if errorlevel 1 exit /b 1
cl /nologo /EHsc /std:c++17 /utf-8 /bigobj /O1 /MT /DUNICODE /D_UNICODE /DNOMINMAX /Ibuild /LD xaml\Host.cpp /Fobuild\Host.obj /Febuild\XamlHost.dll /link windowsapp.lib user32.lib
exit /b %errorlevel%
