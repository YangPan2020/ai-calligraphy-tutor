"""Local Windows speech. Output follows the current Windows sound device."""
import base64
import os
import subprocess

SCRIPT = r"""
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Speech
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
    $voice = $synth.GetInstalledVoices() | Where-Object {
        $_.Enabled -and $_.VoiceInfo.Culture.Name -like 'zh-*'
    } | Select-Object -First 1
    if (!$voice) { throw 'No Chinese Windows desktop speech voice is installed.' }
    $synth.SelectVoice($voice.VoiceInfo.Name)
    $payload = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String([Console]::In.ReadToEnd()))
    $synth.Speak($payload)
} finally { $synth.Dispose() }
"""


def summary_for(report):
    value = (report.get("match_score") or {}).get("value")
    result = report.get("structured")
    if value is None and not result:
        return ""
    snippets = [f"当前练习，{report['character']}。"]
    if value is not None:
        snippets.append(f"临帖匹配，{value}分。")
    if result:
        if result["issues"]:
            snippets.append(result["issues"][0]["suggestion"])
        snippets.append(result["next_exercise"]["steps"][0])
    return " ".join(snippets)


def speak(message):
    shell = os.path.join(os.environ["SystemRoot"],"System32","WindowsPowerShell","v1.0","powershell.exe")
    encoded_script = base64.b64encode(SCRIPT.encode("utf-16le")).decode("ascii")
    encoded_text = base64.b64encode(message.encode("utf-8"))
    result = subprocess.run([shell,"-NoProfile","-NonInteractive","-EncodedCommand",encoded_script],
                            input=encoded_text,capture_output=True,timeout=50,
                            creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if result.returncode:
        raise RuntimeError("无法朗读。请检查 Windows 是否已安装可用的中文桌面语音。")
