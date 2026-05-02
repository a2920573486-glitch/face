Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
Dim projectRoot
projectRoot = fso.GetParentFolderName(WScript.ScriptFullName)
Dim shortcutPath
shortcutPath = shell.SpecialFolders("Desktop") & "\human_check_app.lnk"
Set shortcut = shell.CreateShortcut(shortcutPath)
shortcut.TargetPath = "wscript.exe"
shortcut.Arguments = """" & fso.BuildPath(projectRoot, "open_human_check.vbs") & """"
shortcut.WorkingDirectory = projectRoot
shortcut.WindowStyle = 7
shortcut.IconLocation = fso.BuildPath(projectRoot, "data\runtime\human_check.ico") & ",0"
shortcut.Description = "Human Check"
shortcut.Save
