"""Offline speech with interruptible playback on Windows and Ubuntu."""
from .platform_support import IS_LINUX
import base64
import os
import subprocess
import time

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


def speak(message, *, cancel=None):
    if cancel is not None and cancel.is_set():
        return
    if IS_LINUX:
        command = ['espeak-ng', '-v', 'cmn', '-b', '1', '--stdin']
        encoded_text = message.encode('utf-8')
        failure = '无法朗读。请检查 espeak-ng 普通话语音和音频输出。'
    else:
        shell = os.path.join(os.environ["SystemRoot"],"System32","WindowsPowerShell","v1.0","powershell.exe")
        encoded_script = base64.b64encode(SCRIPT.encode("utf-16le")).decode("ascii")
        command = [shell,"-NoProfile","-NonInteractive","-EncodedCommand",encoded_script]
        encoded_text = base64.b64encode(message.encode("utf-8"))
        failure = '无法朗读。请检查 Windows 是否已安装可用的中文桌面语音。'
    with subprocess.Popen(command,
                          stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                          creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)) as process:
        deadline = time.monotonic() + 50
        try:
            process.stdin.write(encoded_text)
            process.stdin.close()
            while process.poll() is None:
                if cancel is not None and cancel.is_set():
                    return
                if time.monotonic() >= deadline:
                    raise TimeoutError("朗读超时")
                try:
                    process.wait(timeout=.1)
                except subprocess.TimeoutExpired:
                    pass
        finally:
            if process.poll() is None:
                process.terminate()
    if process.returncode:
        raise RuntimeError(failure)
