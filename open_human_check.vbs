Set shell = CreateObject("WScript.Shell")
Dim scriptPath
scriptPath = Replace(WScript.ScriptFullName, ".vbs", ".ps1")
shell.Run "powershell.exe -NoProfile -ExecutionPolicy Bypass -File """ & scriptPath & """", 0, False