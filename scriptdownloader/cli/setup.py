"""``sdv setup`` / ``sdv completion``: link the launcher, fix PATH, install tab completion.

Everything that edits a shell startup file does so inside a clearly marked block
(``# >>> sdv (name) >>>`` ... ``# <<< sdv (name) <<<``), so it is idempotent and
can be removed cleanly by ``sdv setup --uninstall``.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path
from typing import List, Mapping, Optional, Sequence

from ..config import Settings
from ..errors import InputError
from . import completion
from .spec import SHELLS

BLOCK_START = "# >>> sdv ({name}) >>>"
BLOCK_END = "# <<< sdv ({name}) <<<"


# ------------------------------------------------------------------ shell info
def detect_shell(environ: Optional[Mapping[str, str]] = None) -> str:
    environ = os.environ if environ is None else environ
    name = Path(environ.get("SHELL", "")).name
    return name if name in SHELLS else "bash"


def expand_shells(requested: Optional[str], environ: Optional[Mapping[str, str]] = None) -> List[str]:
    if requested == "all":
        return list(SHELLS)
    return [requested or detect_shell(environ)]


def completion_script_path(shell: str, home: Path) -> Path:
    return {
        "bash": home / ".local" / "share" / "bash-completion" / "completions" / "sdv",
        "zsh": home / ".zfunc" / "_sdv",
        "fish": home / ".config" / "fish" / "completions" / "sdv.fish",
    }[shell]


def rc_file(shell: str, home: Path) -> Optional[Path]:
    return {"bash": home / ".bashrc", "zsh": home / ".zshrc"}.get(shell)


def _shell_path(path: Path, home: Path) -> str:
    """``/home/me/x`` -> ``$HOME/x`` so the rc block survives a renamed home."""
    try:
        return "$HOME/" + path.relative_to(home).as_posix()
    except ValueError:
        return str(path)


# ------------------------------------------------------------------ rc blocks
def upsert_block(path: Path, name: str, body: str) -> bool:
    """Insert or replace a marked block. Returns ``True`` if the file changed."""
    start, end = BLOCK_START.format(name=name), BLOCK_END.format(name=name)
    block = f"{start}\n{body.rstrip()}\n{end}\n"
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    if start in text and end in text:
        head, rest = text.split(start, 1)
        _, tail = rest.split(end, 1)
        new_text = head + block + tail.lstrip("\n")
    else:
        separator = "" if not text or text.endswith("\n") else "\n"
        new_text = f"{text}{separator}\n{block}" if text else block
    if new_text == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(new_text, encoding="utf-8")
    return True


def remove_block(path: Path, name: str) -> bool:
    if not path.exists():
        return False
    start, end = BLOCK_START.format(name=name), BLOCK_END.format(name=name)
    text = path.read_text(encoding="utf-8")
    if start not in text or end not in text:
        return False
    head, rest = text.split(start, 1)
    _, tail = rest.split(end, 1)
    path.write_text(head.rstrip("\n") + ("\n" if head.strip() else "") + tail.lstrip("\n"), encoding="utf-8")
    return True


def has_block(path: Optional[Path], name: str) -> bool:
    if path is None or not path.exists():
        return False
    text = path.read_text(encoding="utf-8")
    return BLOCK_START.format(name=name) in text and BLOCK_END.format(name=name) in text


def _completion_block(shell: str, script: Path, home: Path) -> str:
    shell_script = _shell_path(script, home)
    if shell == "bash":
        return f'if [ -r "{shell_script}" ]; then . "{shell_script}"; fi'
    return (  # zsh
        'fpath=("$HOME/.zfunc" $fpath)\n'
        "autoload -Uz compinit\n"
        "if (( $+functions[compdef] )); then\n"
        "    autoload -Uz _sdv && compdef _sdv sdv\n"
        "else\n"
        "    compinit\n"
        "fi"
    )


# ----------------------------------------------------------------- completion
def install_completion(
    shells: Sequence[str], settings: Settings, home: Path, *, modify_rc: bool = True
) -> List[str]:
    messages = []
    for shell in shells:
        script = completion_script_path(shell, home)
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text(completion.generate(shell, settings.locations_file), encoding="utf-8")
        messages.append(f"✔ {shell}: completion script written to {script}")
        rc = rc_file(shell, home)
        if rc and modify_rc:
            changed = upsert_block(rc, "completion", _completion_block(shell, script, home))
            messages.append(f"✔ {shell}: {'updated' if changed else 'already configured in'} {rc}")
        if shell == "fish":
            messages.append("✔ fish: completions are loaded automatically")
    return messages


def uninstall_completion(shells: Sequence[str], home: Path) -> List[str]:
    messages = []
    for shell in shells:
        script = completion_script_path(shell, home)
        if script.exists():
            script.unlink()
            messages.append(f"✔ {shell}: removed {script}")
        rc = rc_file(shell, home)
        if rc and remove_block(rc, "completion"):
            messages.append(f"✔ {shell}: removed the completion block from {rc}")
    return messages or ["Nothing to remove."]


def completion_status(shell: str, home: Path) -> Optional[str]:
    """Hash stamped into the installed script, or ``None`` if it is not installed."""
    script = completion_script_path(shell, home)
    if not script.exists():
        return None
    return completion.parse_spec_hash(script.read_text(encoding="utf-8")) or ""


# ------------------------------------------------------------------- launcher
def default_bin_dir(environ: Optional[Mapping[str, str]] = None, home: Optional[Path] = None) -> Path:
    environ = os.environ if environ is None else environ
    home = home or Path.home()
    prefix = environ.get("PREFIX", "")
    if "com.termux" in prefix and Path(prefix, "bin").is_dir():
        return Path(prefix) / "bin"  # already on PATH inside Termux
    return home / ".local" / "bin"


def find_launcher_source() -> Path:
    candidate = Path(sys.executable).parent / "sdv"
    if candidate.exists():
        return candidate
    found = shutil.which("sdv")
    if found:
        return Path(found)
    raise InputError("Cannot find the installed `sdv` executable. Install the package first (./install.sh).")


def link_launcher(bin_dir: Path, source: Path) -> str:
    bin_dir.mkdir(parents=True, exist_ok=True)
    target = bin_dir / "sdv"
    if target.is_symlink() or target.exists():
        if target.resolve() == source.resolve():
            return f"✔ launcher already linked: {target}"
        if not target.is_symlink():
            return f"✘ {target} exists and is not a symlink — left untouched"
        target.unlink()
    target.symlink_to(source)
    return f"✔ launcher linked: {target} -> {source}"


def unlink_launcher(bin_dir: Path) -> str:
    target = bin_dir / "sdv"
    if target.is_symlink():
        target.unlink()
        return f"✔ removed {target}"
    return f"- no launcher symlink at {target}"


def _on_path(directory: Path, environ: Mapping[str, str]) -> bool:
    return str(directory) in environ.get("PATH", "").split(os.pathsep)


def ensure_path(
    bin_dir: Path, shells: Sequence[str], home: Path, environ: Mapping[str, str], *, modify_rc: bool = True
) -> List[str]:
    if _on_path(bin_dir, environ):
        return [f"✔ {bin_dir} is already on PATH"]
    if not modify_rc:
        return [f"! {bin_dir} is not on PATH — add it to your shell startup file"]
    messages = []
    shell_dir = _shell_path(bin_dir, home)
    body = f'case ":$PATH:" in *":{shell_dir}:"*) ;; *) export PATH="{shell_dir}:$PATH" ;; esac'
    for shell in shells:
        rc = rc_file(shell, home)
        if rc:
            target, changed = rc, upsert_block(rc, "path", body)
        elif shell == "fish":
            target = home / ".config" / "fish" / "conf.d" / "sdv.fish"
            changed = upsert_block(target, "path", f'contains "{bin_dir}" $PATH; or set -gx PATH "{bin_dir}" $PATH')
        else:
            continue
        verb = "added" if changed else "already set"
        messages.append(f"✔ {shell}: {verb} — {bin_dir} on PATH via {target}")
    return messages


def remove_path(shells: Sequence[str], home: Path) -> List[str]:
    messages = []
    for shell in shells:
        rc = rc_file(shell, home) or home / ".config" / "fish" / "conf.d" / "sdv.fish"
        if remove_block(rc, "path"):
            messages.append(f"✔ {shell}: removed the PATH block from {rc}")
    return messages


# ---------------------------------------------------------------- entry points
def run_setup(args, settings: Settings) -> int:
    home = Path.home()
    shells = expand_shells(args.shell)
    bin_dir = Path(args.bin_dir).expanduser() if args.bin_dir else default_bin_dir()

    if args.uninstall:
        lines = [unlink_launcher(bin_dir)]
        lines += uninstall_completion(shells, home) + remove_path(shells, home)
        print("\n".join(lines))
        print("\nYour history and downloads were not touched.")
        return 0

    lines = [link_launcher(bin_dir, find_launcher_source())]
    lines += ensure_path(bin_dir, shells, home, os.environ, modify_rc=not args.no_modify_rc)
    if not args.no_completion:
        lines += install_completion(shells, settings, home, modify_rc=not args.no_modify_rc)
    print("\n".join(lines))
    print("\nOpen a new terminal (or run `exec $SHELL`) and try:  sdv <Tab>")
    print("Check everything with:  sdv doctor")
    return 1 if any(line.startswith("✘") for line in lines) else 0


def run_completion(args, settings: Settings) -> int:
    action = args.action
    if action in SHELLS:
        sys.stdout.write(completion.generate(action, settings.locations_file))
        return 0
    shells = expand_shells(args.shell)
    home = Path.home()
    if action == "install":
        print("\n".join(install_completion(shells, settings, home)))
        print("\nOpen a new terminal (or run `exec $SHELL`) to activate it.")
    else:
        print("\n".join(uninstall_completion(shells, home)))
    return 0


def run_complete(args, settings: Settings) -> int:
    """Hidden helper used by the completion scripts: ``id<TAB>title`` per line."""
    if args.what != "ids":
        return 1
    try:
        entries = json.loads(settings.history_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    for entry in entries if isinstance(entries, list) else []:
        title = entry.get("video_title") or entry.get("playlist_title") or entry.get("url") or entry.get("playlist_url") or ""
        print(f"{entry.get('id')}\t{str(title)[:60]}")
    return 0
