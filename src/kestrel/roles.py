"""Kestrel's desktop roles follow the file manager chosen in the desktop's settings (KDE's
default applications, GNOME's…): when Kestrel opens folders, it also answers FileManager1
requests (Firefox's "Show in folder") and the other applications' file dialogs (the portal's
file chooser); when another file manager is chosen, all of it goes back to the desktop.

There is no switch in Kestrel for it. A systemd user path unit (kestrel-roles.path) watches
mimeapps.list and the menu entries, so the change applies at once even when Kestrel is not
running: it starts ``kestrel --sync-roles``, or, once Kestrel is gone (uninstalled by another
tool), gives everything back and removes itself."""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess

from . import fm1, portal

UNIT = "kestrel-roles"


def wanted() -> bool | None:
    """True if Kestrel opens folders, False if another file manager does or Kestrel has no
    menu entry, None when nothing is set (the roles are left as they are)."""
    if not fm1.desktop_id():
        return False
    choice = fm1.folder_choice()
    return True if choice == "kestrel" else False if choice == "other" else None


def apply(settings, cmd: list[str], env: dict, restart_now: bool = True, unset: bool | None = None) -> bool:
    """Bring the roles in line with the desktop's choice; returns whether Kestrel holds them.
    With nothing set, ``unset`` decides (Kestrel's own install or uninstall), else the roles
    stay as they were. Idempotent: the portal is restarted only if its configuration changed."""
    want = wanted()
    if want is None:
        want = settings.value(fm1.SETTING, False, bool) if unset is None else unset
    if want:
        fm1.write_service_file(cmd, env)   # an updated AppImage has another file name
    else:
        fm1.drop_stale_service()
    try:
        if want:
            changed = portal.resume(cmd, env)
            if not portal.enabled():
                changed = portal.set_enabled(True, cmd, env) or changed
        else:
            changed = portal.enabled() and portal.set_enabled(False, cmd, env)
    except OSError:
        changed = False
    settings.setValue(fm1.SETTING, want)
    settings.setValue(portal.SETTING, want)
    if changed:
        if restart_now:
            portal.restart_portal()
        else:
            portal.restart_portal_later()
    fm1.note_choice()   # done: the running Kestrel's own watch has nothing more to follow
    return want


# the watch ---------------------------------------------------------------------------------

def _config_home() -> str:
    return os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")


def _data_home() -> str:
    return os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")


def unit_dir() -> str:
    return os.path.join(_config_home(), "systemd", "user")


def script_file() -> str:
    """Next to the units: an AppImage manager uninstalling Kestrel deletes its data folders
    (Shelly removes ~/.local/share/Kestrel), and the script must still run to clean up."""
    return os.path.join(unit_dir(), UNIT + ".sh")


def _systemctl(*args) -> bool:
    """systemctl --user …; nothing in the test suites, which run in the user's session."""
    if os.environ.get("KESTREL_NO_PORTAL_RESTART") or not shutil.which("systemctl"):
        return False
    try:
        return subprocess.run(["systemctl", "--user", *args], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _unit_value(path: str) -> str:
    """A path in a unit file: systemd reads % as a specifier and the line unquoted."""
    return path.replace("%", "%%")


def _texts(cmd: list[str], env: dict) -> dict[str, str]:
    parts = list(cmd)
    if env.get("PYTHONPATH") and not env.get("APPIMAGE"):
        probe = os.path.join(env["PYTHONPATH"].split(os.pathsep)[0], "kestrel", "__init__.py")
        parts = ["/usr/bin/env", "PYTHONPATH=" + env["PYTHONPATH"]] + parts
    else:
        probe = cmd[0]
    q = shlex.quote
    entry = desktop_entry() or os.path.join(_data_home(), "applications", "kestrel.desktop")
    units = [os.path.join(unit_dir(), UNIT + ext) for ext in (".path", ".service")]
    script = f"""#!/bin/sh
# Written by Kestrel: the file manager chosen in the desktop's settings decides whether Kestrel
# also serves "Show in folder" and the other applications' file dialogs.
# the menu entry's program first: an AppImage manager updating Kestrel may rename the file
desktop={q(entry)}
if [ -f "$desktop" ]; then
    line=$(sed -n 's/^Exec=//p' "$desktop" | head -n 1 | sed 's/ *%[A-Za-z]//g')
    eval "set -- $line"
    if [ -n "$1" ] && command -v "$1" >/dev/null 2>&1; then exec "$@" --sync-roles; fi
fi
if [ -e {q(probe)} ]; then exec {" ".join(q(p) for p in parts)} --sync-roles; fi
# Kestrel is gone (uninstalled by another tool): everything back to the desktop, stop watching
if grep -q '^{portal.MARK}' {q(portal.conf_file())} 2>/dev/null; then {portal._heal_script()} fi
rm -f {q(fm1.service_file())}
systemctl --user disable {UNIT}.path
rm -f {" ".join(q(u) for u in units)} "$0"
systemctl --user daemon-reload
"""
    watched = [os.path.join(_config_home(), "mimeapps.list"), os.path.join(_data_home(), "applications")]
    path_unit = ("[Unit]\nDescription=Kestrel follows the file manager chosen in the desktop's settings\n\n"
                 "[Path]\n" + "".join(f"PathChanged={_unit_value(w)}\n" for w in watched) +
                 f"Unit={UNIT}.service\n\n[Install]\nWantedBy=default.target\n")
    service = (f"[Unit]\nDescription=Kestrel follows the file manager chosen in the desktop's settings\n\n"
               f"[Service]\nType=oneshot\nExecStart=/bin/sh \"{_unit_value(script_file())}\"\n")
    return {script_file(): script, units[0]: path_unit, units[1]: service}


def desktop_entry() -> str | None:
    """The path of Kestrel's menu entry (its own install's or an AppImage manager's)."""
    did = fm1.desktop_id()
    if not did:
        return None
    dirs = [_data_home()] + (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
    for d in dirs:
        path = os.path.join(d, "applications", did)
        if os.path.isfile(path):
            return path
    return None


def ensure_watch(cmd: list[str], env: dict) -> bool:
    """Install (or refresh) the watch, for an installed Kestrel (a menu entry exists); True if
    something changed. Run in the background: systemctl takes some time."""
    if not fm1.desktop_id() or "\n" in "".join(cmd) or '"' in script_file():
        return False
    changed = False
    for path, text in _texts(cmd, env).items():
        try:
            if open(path, encoding="utf-8").read() == text:
                continue
        except OSError:
            pass
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(path + ".tmp", path)
        changed = True
    if changed:
        _systemctl("daemon-reload")
        _systemctl("enable", "--now", UNIT + ".path")
    return changed


def remove_watch():
    """Stop watching (Kestrel uninstalled)."""
    _systemctl("disable", "--now", UNIT + ".path")
    for path in [os.path.join(unit_dir(), UNIT + ext) for ext in (".path", ".service")] + [script_file()]:
        try:
            os.remove(path)
        except OSError:
            pass
    _systemctl("daemon-reload")


def settings_command() -> list[str] | None:
    """The desktop's own page for choosing the default applications, if known."""
    desktops = (os.environ.get("XDG_CURRENT_DESKTOP") or "").lower().split(":")
    if "kde" in desktops:
        for c in (["systemsettings", "kcm_componentchooser"], ["kcmshell6", "kcm_componentchooser"],
                  ["kcmshell5", "componentchooser"]):
            if shutil.which(c[0]):
                return c
    if "gnome" in desktops and shutil.which("gnome-control-center"):
        return ["gnome-control-center", "default-apps"]
    return None


def handler_name() -> str:
    """The name of the application that opens folders now ("" if unknown)."""
    did = fm1.folder_handler()
    if not did:
        return ""
    dirs = [_data_home()] + (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
    for d in dirs:
        try:
            for ln in open(os.path.join(d, "applications", did), encoding="utf-8"):
                if ln.startswith("Name="):
                    return ln[5:].strip()
        except OSError:
            continue
    return did.removesuffix(".desktop")
