"""Launch Windows Camera and locate photos created during the current capture."""
import ctypes
import os
from pathlib import Path
import subprocess
from uuid import UUID

CAMERA_APP = r"shell:AppsFolder\Microsoft.WindowsCamera_8wekyb3d8bbwe!App"
CAMERA_ROLL = UUID("AB5FB87B-7CE2-4F83-915D-550846C9537B")
PHOTO_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp"}


def camera_roll():
    folder_id = (ctypes.c_ubyte * 16).from_buffer_copy(CAMERA_ROLL.bytes_le)
    pointer = ctypes.c_void_p()
    shell = ctypes.windll.shell32
    try:
        result = shell.SHGetKnownFolderPath(ctypes.byref(folder_id), 0, None, ctypes.byref(pointer))
        if result == 0 and pointer.value:
            return Path(ctypes.wstring_at(pointer))
    finally:
        if pointer.value:
            ctypes.windll.ole32.CoTaskMemFree(pointer)
    return Path.home() / "Pictures" / "Camera Roll"


def launch_camera():
    subprocess.Popen([str(Path(os.environ["SystemRoot"]) / "explorer.exe"), CAMERA_APP])


def photo_snapshot(folder):
    try:
        candidates = list(folder.iterdir())
    except FileNotFoundError:
        return {}
    photos = {}
    for path in candidates:
        if path.suffix.lower() not in PHOTO_SUFFIXES or not path.is_file():
            continue
        try:
            info = path.stat()
            if info.st_size:
                photos[path] = (info.st_mtime_ns, info.st_size)
        except FileNotFoundError:
            continue
    return photos


def new_photos(folder, previous):
    current = photo_snapshot(folder)
    return sorted((path for path, stamp in current.items() if path not in previous),
                  key=lambda path: (current[path][0], path.name), reverse=True)
