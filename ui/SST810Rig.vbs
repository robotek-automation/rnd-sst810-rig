' SST810Rig.vbs -- what the shortcut runs. No console: AppWindow.ps1 starts the server hidden
' (SST810Rig.bat /serve), opens the page in a window of its own, and stops the server when that
' window is closed. SST810Rig.bat still works on its own, with a console.
Set fso = CreateObject("Scripting.FileSystemObject")
here = fso.GetParentFolderName(WScript.ScriptFullName)
aw = here & "\AppWindow.ps1"
cmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & aw & """" & _
      " -Name ""SST810 Rig"" -Port 8096 -ReadyPath /api/status -Width 1500 -Height 950" & _
      " -ServerBat """ & here & "\SST810Rig.bat"""
CreateObject("WScript.Shell").Run cmd, 0, False
