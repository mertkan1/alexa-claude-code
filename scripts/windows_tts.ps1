# Speaks text with an installed Windows voice and writes WAV files. Used by voice engine "windows".
# Argument: language tag, e.g. tr-TR (empty = the system default voice).
# Protocol: prints READY <voice name>; then for each input line "<base64 utf-8 text>|<output wav path>" prints OK or ERR.
param([string]$Language = "")
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis, ContentType = WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq "AsTask" -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
$asTask = $asTask.MakeGenericMethod([Windows.Media.SpeechSynthesis.SpeechSynthesisStream])
$s = New-Object Windows.Media.SpeechSynthesis.SpeechSynthesizer
if ($Language) {
  $v = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices | Where-Object { $_.Language -eq $Language } | Select-Object -First 1
  if (-not $v) { [Console]::Out.WriteLine("NOVOICE"); exit 1 }
  $s.Voice = $v
}
$s.Options.SpeakingRate = 0.95
[Console]::Out.WriteLine("READY " + $s.Voice.DisplayName); [Console]::Out.Flush()
while ($null -ne ($line = [Console]::In.ReadLine())) {
  try {
    $p = $line.Split("|", 2)
    $text = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($p[0]))
    $task = $asTask.Invoke($null, @($s.SynthesizeTextToStreamAsync($text)))
    $null = $task.Wait(20000)
    $in = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($task.Result)
    $out = [IO.File]::Create($p[1]); $in.CopyTo($out); $out.Close(); $in.Dispose()
    [Console]::Out.WriteLine("OK")
  } catch { [Console]::Out.WriteLine("ERR " + ($_.Exception.Message -replace "\s+", " ")) }
  [Console]::Out.Flush()
}
