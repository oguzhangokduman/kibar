param([int]$Hwnd, [string]$Do = "list", [int]$Index = -1, [double]$Percent = -1)
# Probe UIA ScrollPattern on a window (background, no focus). list = enumerate scrollable elements;
# scroll = SetScrollPercent on element #Index of that list.
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$root = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]$Hwnd)
$cond = New-Object System.Windows.Automation.PropertyCondition ([System.Windows.Automation.AutomationElement]::IsScrollPatternAvailableProperty), $true
$all = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cond)
$i = 0
foreach ($e in $all) {
  $p = $e.GetCurrentPattern([System.Windows.Automation.ScrollPattern]::Pattern)
  $c = $p.Current
  if ($Do -eq "list") {
    "{0} | {1} | '{2}' | vscrollable={3} v%={4:N1} viewsize={5:N1}" -f $i, $e.Current.ControlType.ProgrammaticName, $e.Current.Name, $c.VerticallyScrollable, $c.VerticalScrollPercent, $c.VerticalViewSize
  } elseif ($i -eq $Index) {
    "before v%={0:N1}" -f $c.VerticalScrollPercent
    $p.SetScrollPercent(-1, $Percent)
    Start-Sleep -Milliseconds 400
    "after  v%={0:N1}" -f $p.Current.VerticalScrollPercent
  }
  $i++
}
