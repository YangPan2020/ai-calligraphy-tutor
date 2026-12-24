"""Install a user-local app menu item and, if enabled, an Ubuntu desktop shortcut."""
from pathlib import Path
import os
import subprocess
import sys


def desktop_entry(folder):
    # Desktop entry Exec quoting and general value escaping are separate layers.
    script = str(folder / 'start.sh')
    if '\n' in script or '\r' in script:
        raise ValueError('安装路径不能包含换行符')
    for char in ('\\', '"', '$', chr(96)):
        script = script.replace(char, '\\' + char)
    script = script.replace('%', '%%').replace('\\', '\\\\')
    return ('[Desktop Entry]\nType=Application\nName=AI 书法导师\n'
            f'Exec=/bin/bash "{script}"\n'
            'Icon=accessories-text-editor\nTerminal=false\nCategories=Education;\n')


def main():
    if not sys.platform.startswith('linux'):
        raise SystemExit('请在 Ubuntu 中安装快捷方式')
    project = Path(__file__).resolve().parents[1]
    data = Path(os.getenv('XDG_DATA_HOME') or Path.home()/'.local/share')
    destinations = [data / 'applications']
    try:
        name = subprocess.check_output(['xdg-user-dir','DESKTOP'], text=True).strip()
        desktop = Path(name)
        if desktop.is_absolute() and desktop != Path.home() and desktop.is_dir():
            destinations.append(desktop)
    except (OSError, subprocess.CalledProcessError):
        pass
    for folder in destinations:
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / 'ai-calligraphy-tutor.desktop'
        if path.is_symlink():
            raise SystemExit(f'跳过符号链接 {path}')
        path.write_text(desktop_entry(project), encoding='utf-8')
        path.chmod(0o755)
        print('已生成', path)


if __name__ == '__main__':
    main()
