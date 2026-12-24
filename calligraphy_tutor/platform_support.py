"""OS integration for the desktop. Never invoke a shell with a user path."""
import os
from pathlib import Path
import subprocess
import sys

import cv2

IS_LINUX = sys.platform.startswith('linux')
IS_WINDOWS = sys.platform == 'win32'


def camera_backends(platform):
    if platform.startswith('linux'):
        return {'V4L2': cv2.CAP_V4L2}
    if platform == 'win32':
        return {'DSHOW': cv2.CAP_DSHOW, 'MSMF': cv2.CAP_MSMF}
    return {'OpenCV': cv2.CAP_ANY}


CAMERA_BACKENDS = camera_backends(sys.platform)


def choose_backend(mode, backends):
    if mode != '自动':
        return backends[mode], None
    codes = iter(backends.values())
    return next(codes), next(codes, None)


def video_indices(directory=Path('/dev')):
    """List device nodes without opening the camera. Some may be metadata only."""
    numbers = (path.name[5:] for path in directory.glob('video*'))
    return sorted((n for n in numbers if n.isdecimal()), key=int)


def open_local(path):
    path = Path(path).resolve(strict=True)
    if IS_WINDOWS:
        os.startfile(path)
    else:
        subprocess.Popen(['xdg-open', str(path)], stdin=subprocess.DEVNULL)
