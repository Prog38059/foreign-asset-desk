' ForeignAssetDesk Silent Background Launcher (NO CMD Window!)
' Usage:
'   Double-click Start_App_Silent.vbs          -> starts silently & opens browser
'   wscript Start_App_Silent.vbs /nobrowser    -> starts silently only (Task Scheduler)

Option Explicit

Dim fso, shell, appDir, port, dataRoot, openBrowser, i
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

appDir = fso.GetParentFolderName(WScript.ScriptFullName)
shell.CurrentDirectory = appDir

port = shell.ExpandEnvironmentStrings("%PORT%")
If port = "%PORT%" Or port = "" Then port = "8050"

dataRoot = shell.ExpandEnvironmentStrings("%FOREIGN_ASSET_DATA_ROOT%")
If dataRoot = "%FOREIGN_ASSET_DATA_ROOT%" Or dataRoot = "" Then
    dataRoot = fso.GetAbsolutePathName(appDir & "\..\ForeignAssetDesk_Data")
End If

Dim env
Set env = shell.Environment("PROCESS")
env("PORT") = port
env("FOREIGN_ASSET_DATA_ROOT") = dataRoot

openBrowser = True
For i = 0 To WScript.Arguments.Count - 1
    Dim arg
    arg = LCase(WScript.Arguments(i))
    If arg = "/nobrowser" Then
        openBrowser = False
    ElseIf Left(arg, 6) = "/port:" Then
        port = Mid(WScript.Arguments(i), 7)
        env("PORT") = port
    End If
Next

' Choose pythonw (preferred, no console) or fallback to python — NEVER chain with || (kills trigger respawn!)
Dim pyExe, rc
rc = shell.Run("cmd /c where pythonw >nul 2>&1", 0, True)
If rc = 0 Then
    pyExe = "pythonw"
Else
    pyExe = "python"
End If

shell.Run """" & pyExe & """ """ & appDir & "\run_server_hidden.py""", 0, False

If openBrowser Then
    WScript.Sleep 1800
    shell.Run "http://localhost:" & port, 1, False
End If
