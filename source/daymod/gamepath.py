"""Find the Deadlock install.

Order: the DEADLOCK_DIR environment variable (your ...\\steamapps\\common\\Deadlock folder), then every Steam
library listed in Steam's libraryfolders.vdf, then the default Steam folder. In each library the game folder's
name comes from Steam's appmanifest_1422450.acf (installdir); older installs use "Project8Staging", not "Deadlock".
"""
import os
import re

DEFAULT_STEAM = r'C:\Program Files (x86)\Steam'
APP_ID = 1422450
FOLDER_NAMES = ('Deadlock', 'Project8Staging')   # older installs kept the playtest folder name


def steam_dir():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Valve\Steam') as k:
            return os.path.normpath(winreg.QueryValueEx(k, 'SteamPath')[0])
    except (ImportError, OSError):
        return DEFAULT_STEAM


def _libraries(steam):
    libs = [steam]
    try:
        text = open(os.path.join(steam, 'steamapps', 'libraryfolders.vdf'), encoding='utf-8', errors='replace').read()
    except OSError:
        return libs
    libs += [os.path.normpath(m.replace('\\\\', '\\')) for m in re.findall(r'"path"\s+"([^"]+)"', text)]
    return libs


def _folder_names(lib):
    """game folder names to try in a library: Steam's installdir for Deadlock first, then the known names"""
    names = []
    try:
        text = open(os.path.join(lib, 'steamapps', 'appmanifest_%d.acf' % APP_ID), encoding='utf-8', errors='replace').read()
        names += re.findall(r'"installdir"\s+"([^"]+)"', text)
    except OSError:
        pass
    return names + [n for n in FOLDER_NAMES if n not in names]


def deadlock_dir():
    env = os.environ.get('DEADLOCK_DIR')
    if env:
        if os.path.isfile(os.path.join(env, 'game', 'citadel', 'gameinfo.gi')):
            return os.path.normpath(env)
        raise SystemExit('DEADLOCK_DIR=%s is not a Deadlock folder (no game\\citadel\\gameinfo.gi)' % env)
    for lib in _libraries(steam_dir()) + [DEFAULT_STEAM]:
        for name in _folder_names(lib):
            d = os.path.join(lib, 'steamapps', 'common', name)
            if os.path.isfile(os.path.join(d, 'game', 'citadel', 'gameinfo.gi')):
                return os.path.normpath(d)
    raise SystemExit('Deadlock not found. Set DEADLOCK_DIR to your ...\\steamapps\\common\\Deadlock folder.')


def citadel():
    """...\\Deadlock\\game\\citadel"""
    return os.path.join(deadlock_dir(), 'game', 'citadel')


if __name__ == '__main__':
    print(citadel())
