' Run a command with no window at all, for Task Scheduler.
' Windows Terminal, the default console on Windows 11, ignores PowerShell's
' -WindowStyle Hidden, so tasks started that way still open a window.
'
'   wscript.exe run-hidden.vbs <program> [arguments...]
'
' Arguments that contain spaces are quoted again here. It waits for the command and
' returns its exit code, so Task Scheduler sees the task as running until the command ends
' (a task that ends early kills the programs it started) and can restart it on failure.
Dim cmd, i, a, rc
cmd = ""
For i = 0 To WScript.Arguments.Count - 1
  a = WScript.Arguments(i)
  If InStr(a, " ") > 0 Then a = Chr(34) & a & Chr(34)
  cmd = cmd & " " & a
Next
rc = CreateObject("WScript.Shell").Run(Trim(cmd), 0, True)
WScript.Quit rc
