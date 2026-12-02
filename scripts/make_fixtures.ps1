# Generates spoken test audio with the built-in Windows voice (16 kHz mono PCM).
param([string]$Jsonl = "$PSScriptRoot\..\tests\fixtures\speech.jsonl",
      [string]$OutDir = "$PSScriptRoot\..\tests\fixtures\audio")
Add-Type -AssemblyName System.Speech
New-Item -ItemType Directory -Force $OutDir | Out-Null
$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
Get-Content $Jsonl | Where-Object { $_.Trim() } | ForEach-Object {
    $item = $_ | ConvertFrom-Json
    $synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
    $synth.Rate = 1
    $path = Join-Path $OutDir ($item.id + ".wav")
    $synth.SetOutputToWaveFile($path, $fmt)
    $synth.Speak($item.text)
    $synth.Dispose()
    Write-Output "wrote $path"
}
