# Makes Noelle load changed code without restarting.
Add-Type -Namespace N -Name W4 -MemberDefinition '[DllImport("user32.dll",CharSet=CharSet.Unicode)] public static extern IntPtr FindWindow(string c,IntPtr t); [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h,uint m,IntPtr a,IntPtr b);'
$window = [N.W4]::FindWindow("NoelleTray", [IntPtr]::Zero)
if ($window -eq [IntPtr]::Zero) { "Noelle isn't running."; exit 1 }
[void][N.W4]::PostMessage($window, 0x8002, [IntPtr]::Zero, [IntPtr]::Zero)
