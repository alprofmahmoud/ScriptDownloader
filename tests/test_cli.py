import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from scriptdownloader import __version__
from scriptdownloader.cli import completion, doctor, setup
from scriptdownloader.cli.handlers import preferences_from_args
from scriptdownloader.cli.main import main
from scriptdownloader.cli.parser import build_parser
from scriptdownloader.cli.spec import COMMANDS, COMMON_OPTIONS, spec_fingerprint, visible, walk
from scriptdownloader.constants import MOBILE_USER_AGENT

ROOT = Path(__file__).resolve().parent.parent


# ------------------------------------------------------------------- parser/spec
def parse(*argv):
    return build_parser().parse_args(list(argv))


def test_every_command_in_the_spec_parses_with_its_help():
    for path, _command in walk():
        with pytest.raises(SystemExit) as exit_info:
            build_parser().parse_args([*path, "--help"])
        assert exit_info.value.code == 0


def test_get_flags_and_defaults():
    args = parse("get", "https://x", "-q", "720p", "-o", "~/V", "-t", "-A", "--force")
    assert (args.url, args.quality, args.output) == ("https://x", "720p", "~/V")
    assert args.thumbnail and args.mobile_ua and args.force and not args.offline


def test_url_is_optional_so_it_can_be_asked_for_afterwards():
    assert parse("get", "-q", "best").url is None


def test_invalid_quality_is_rejected():
    with pytest.raises(SystemExit):
        parse("get", "-q", "ultra")


def test_history_subcommands():
    assert parse("history").subcommand is None
    assert parse("history", "redo", "12").id == 12
    assert parse("history", "list", "-s", "finished", "-n", "5").limit == 5
    with pytest.raises(SystemExit):
        parse("history", "rm", "abc")


def test_bare_history_accepts_the_list_options():
    args = parse("history", "-s", "finished", "--offline")
    assert args.subcommand is None and args.status == "finished" and args.offline


def test_playlist_range_options():
    args = parse("playlist", "-s", "2", "-e", "9")
    assert (args.start, args.end) == (2, 9)


def test_abbreviations_are_not_accepted():
    with pytest.raises(SystemExit):
        parse("get", "--qual", "best")


def test_preferences_from_args():
    prefs = preferences_from_args(parse("get", "-q", "720p", "-f", "137+140", "-A"))
    assert prefs.quality == "137+140"  # --format overrides --quality
    assert prefs.user_agent == MOBILE_USER_AGENT
    assert preferences_from_args(parse("get", "-U", "X/1", "-A")).user_agent == "X/1"


def test_feature_commands_parse():
    args = parse("season", "https://pl", "--duplicates", "skip", "-s", "2", "--show-name", "X")
    assert (args.duplicates, args.start, args.show_name) == ("skip", 2, "X")
    assert parse("channel", "--specials").specials and parse("channel").duplicates == "ask"
    args = parse("prepare", "--only", "1,3", "--chunk-min", "7.5", "--case", "keep", "--save-rules")
    assert (args.only, args.chunk_min, args.case, args.save_rules) == ("1,3", 7.5, "keep", True)
    with pytest.raises(SystemExit):
        parse("prepare", "--case", "shout")
    with pytest.raises(SystemExit):
        parse("season", "--thumbnail")


def test_version_flag(capsys):
    with pytest.raises(SystemExit):
        parse("--version")
    assert __version__ in capsys.readouterr().out


def test_no_command_prints_help(capsys):
    assert main([]) == 0
    assert "usage: sdv" in capsys.readouterr().out


def test_fingerprint_changes_with_spec():
    assert re.fullmatch(r"[0-9a-f]{12}", spec_fingerprint())


# ------------------------------------------------------------------- docs match
@pytest.mark.parametrize("doc", ["README.md", "SYSTEM_DESIGN.md"])
def test_docs_mention_every_command(doc):
    path = ROOT / doc
    if not path.exists():
        pytest.skip(f"{doc} not written yet")
    text = path.read_text(encoding="utf-8")
    missing = [c.name for c in visible(COMMANDS) if f"sdv {c.name}" not in text]
    assert not missing, f"{doc} does not document: {missing}"


def test_readme_documents_every_option():
    path = ROOT / "README.md"
    if not path.exists():
        pytest.skip("README.md not written yet")
    text = path.read_text(encoding="utf-8")
    flags = {option.long_flag for _p, c in walk() for option in c.options + COMMON_OPTIONS}
    missing = sorted(flag for flag in flags if flag not in text)
    assert not missing, f"README.md does not document: {missing}"


# --------------------------------------------------------------------- completion
BASH = shutil.which("bash")


def bash_complete(script: Path, line: str) -> list:
    harness = (
        'source "$1"; read -ra COMP_WORDS <<< "$2"; [[ "$2" == *" " ]] && COMP_WORDS+=(""); '
        "COMP_CWORD=$(( ${#COMP_WORDS[@]} - 1 )); COLUMNS=120; _sdv_complete; "
        'printf "%s\\n" "${COMPREPLY[@]}"'
    )
    result = subprocess.run([BASH, "-c", harness, "bash", str(script), line], capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    return [item.split("  -- ")[0].strip() for item in result.stdout.splitlines() if item.strip()]


@pytest.fixture
def bash_script(tmp_path):
    locations = tmp_path / "locations.txt"
    locations.write_text("/home/u/Videos\n/home/u/My Music\n")
    script = tmp_path / "sdv.bash"
    script.write_text(completion.generate("bash", locations))
    return script


@pytest.mark.skipif(BASH is None, reason="bash not available")
class TestBashCompletion:
    def test_script_is_valid_bash(self, bash_script):
        assert subprocess.run([BASH, "-n", str(bash_script)]).returncode == 0

    def test_lists_commands(self, bash_script):
        names = bash_complete(bash_script, "sdv ")
        assert names == [c.name for c in visible(COMMANDS)]
        assert "__complete" not in names

    def test_completes_command_prefix(self, bash_script):
        assert bash_complete(bash_script, "sdv pl") == ["playlist"]

    def test_option_names_and_descriptions(self, bash_script):
        assert bash_complete(bash_script, "sdv get --qu") == ["--quality"]
        flags = bash_complete(bash_script, "sdv get -")
        assert {"-q", "--quality", "--output", "--offline", "--force"} <= set(flags)
        raw = subprocess.run(
            [BASH, "-c", 'source "$1"; COMP_WORDS=(sdv get -); COMP_CWORD=2; _sdv_complete; printf "%s\\n" "${COMPREPLY[@]}"', "b", str(bash_script)],
            capture_output=True, text=True,
        ).stdout
        assert "--quality" in raw and "-- Quality preset" in raw

    def test_option_values_with_descriptions(self, bash_script):
        assert bash_complete(bash_script, "sdv get -q ") == ["best", "720p", "480p", "audio"]
        assert bash_complete(bash_script, "sdv history list --status ") == [
            "incomplete", "finished", "error", "downloading", "all"]

    def test_saved_locations_are_offered(self, bash_script):
        values = bash_complete(bash_script, "sdv get -o ")
        assert "/home/u/Videos" in values and "/home/u/My Music" in values

    def test_values_are_skipped_when_finding_the_command(self, bash_script):
        # "720p" is the value of -q, so the next word is still `get`'s first positional (the URL).
        assert bash_complete(bash_script, "sdv get -q 720p ") == []
        assert "--output" in bash_complete(bash_script, "sdv get -q 720p --o")

    def test_nested_subcommands(self, bash_script):
        assert bash_complete(bash_script, "sdv history ") == ["list", "redo", "rm", "sync", "export"]
        assert "--limit" in bash_complete(bash_script, "sdv history list --l")

    def test_bare_history_offers_list_options(self, bash_script):
        assert "--status" in bash_complete(bash_script, "sdv history --st")
        assert "finished" in bash_complete(bash_script, "sdv history -s ")

    def test_feature_commands_are_completed_like_core_ones(self, bash_script):
        assert bash_complete(bash_script, "sdv pre") == ["prepare"]
        assert bash_complete(bash_script, "sdv se") == ["series", "setup", "season"]
        assert bash_complete(bash_script, "sdv prepare --case ") == ["lower", "keep"]
        assert bash_complete(bash_script, "sdv prepare --lecture-prefix ") == ["strip", "keep"]
        assert bash_complete(bash_script, "sdv channel --duplicates ") == ["ask", "skip", "download"]
        assert "/home/u/Videos" in bash_complete(bash_script, "sdv prepare -o ")
        assert "--save-rules" in bash_complete(bash_script, "sdv prepare --s")
        assert "--thumbnail" not in bash_complete(bash_script, "sdv season --")

    def test_positional_choices(self, bash_script):
        assert bash_complete(bash_script, "sdv completion ") == ["bash", "zsh", "fish", "install", "uninstall"]


def test_all_three_shells_generate_with_the_same_fingerprint():
    for shell in ("bash", "zsh", "fish"):
        script = completion.generate(shell, Path("/tmp/loc.txt"))
        assert completion.parse_spec_hash(script) == spec_fingerprint()
        assert "__complete\n" not in script and "'__complete:" not in script
    with pytest.raises(ValueError):
        completion.generate("tcsh")


def test_zsh_root_specs_use_no_brace_expansion_inside_quotes():
    # Regression: '(- : *){-h,--help}[...]' made `_arguments` fail with
    # "invalid argument" because zsh does not brace-expand inside quotes.
    script = completion.generate("zsh", Path("/tmp/loc.txt"))
    for line in script.splitlines():
        if line.strip().startswith("'(- : *)"):
            assert "{" not in line and "}" not in line, line
    for flag in ("-h", "--help", "-V", "--version"):
        assert f"'(- : *){flag}[" in script


def test_descriptions_are_cleaned_for_shell_quoting():
    assert completion.clean("a [b] c: it's \"x\" $y") == "a (b) c - it’s x y"


# ---------------------------------------------------------------------- setup
@pytest.fixture
def home(tmp_path):
    path = tmp_path / "home"
    path.mkdir()
    return path


def test_install_completion_is_idempotent_and_reversible(home, settings):
    (home / ".bashrc").write_text("export FOO=1\n")
    first = setup.install_completion(["bash"], settings, home)
    again = setup.install_completion(["bash"], settings, home)
    rc = (home / ".bashrc").read_text()
    assert rc.count("# >>> sdv (completion) >>>") == 1 and "export FOO=1" in rc
    assert any("already configured" in line for line in again) and any("updated" in line for line in first)
    assert setup.completion_status("bash", home) == spec_fingerprint()

    setup.uninstall_completion(["bash"], home)
    assert not setup.completion_script_path("bash", home).exists()
    assert (home / ".bashrc").read_text().strip() == "export FOO=1"


def test_install_completion_for_every_shell(home, settings):
    setup.install_completion(["bash", "zsh", "fish"], settings, home)
    assert setup.completion_script_path("zsh", home).read_text().startswith("#compdef sdv")
    assert "fpath" in (home / ".zshrc").read_text()
    assert setup.completion_script_path("fish", home).exists()


def test_install_without_touching_rc_files(home, settings):
    setup.install_completion(["bash"], settings, home, modify_rc=False)
    assert not (home / ".bashrc").exists()


def test_blocks_roundtrip(tmp_path):
    rc = tmp_path / "rc"
    assert setup.upsert_block(rc, "x", "one") is True
    assert setup.upsert_block(rc, "x", "one") is False
    assert setup.upsert_block(rc, "x", "two") is True
    assert rc.read_text().count("two") == 1 and "one" not in rc.read_text()
    assert setup.remove_block(rc, "x") is True and setup.has_block(rc, "x") is False


def test_launcher_link_and_path(home, tmp_path):
    source = tmp_path / "venv" / "bin" / "sdv"
    source.parent.mkdir(parents=True)
    source.write_text("#!/bin/sh\n")
    bin_dir = home / ".local" / "bin"
    assert "linked" in setup.link_launcher(bin_dir, source)
    assert "already linked" in setup.link_launcher(bin_dir, source)
    assert (bin_dir / "sdv").resolve() == source.resolve()

    messages = setup.ensure_path(bin_dir, ["bash"], home, {"PATH": "/usr/bin"})
    assert "PATH" in (home / ".bashrc").read_text() and "added" in messages[0]
    assert "already set" in setup.ensure_path(bin_dir, ["bash"], home, {"PATH": "/usr/bin"})[0]
    assert "already on PATH" in setup.ensure_path(bin_dir, ["bash"], home, {"PATH": f"/usr/bin:{bin_dir}"})[0]

    assert "removed" in setup.unlink_launcher(bin_dir)
    assert setup.remove_path(["bash"], home)


def test_real_file_is_never_replaced_by_the_launcher(home, tmp_path):
    bin_dir = home / "bin"
    bin_dir.mkdir()
    (bin_dir / "sdv").write_text("mine")
    source = tmp_path / "sdv"
    source.write_text("x")
    assert setup.link_launcher(bin_dir, source).startswith("✘")
    assert (bin_dir / "sdv").read_text() == "mine"


def test_detect_shell_and_default_bin_dir(home):
    assert setup.detect_shell({"SHELL": "/usr/bin/zsh"}) == "zsh"
    assert setup.detect_shell({"SHELL": "/bin/dash"}) == "bash"
    assert setup.default_bin_dir({}, home) == home / ".local" / "bin"
    termux = home / "usr"
    (termux / "bin").mkdir(parents=True)
    assert setup.default_bin_dir({"PREFIX": str(termux).replace("usr", "com.termux/usr")}, home) == home / ".local" / "bin"


def test_complete_ids_helper(settings, capsys):
    settings.ensure_dirs()
    settings.history_file.write_text(json.dumps([
        {"id": 3, "video_title": "Hello", "url": "u"}, {"id": 4, "playlist_title": "PL"}]))
    setup.run_complete(SimpleNamespace(what="ids"), settings)
    assert capsys.readouterr().out.splitlines() == ["3\tHello", "4\tPL"]


# ----------------------------------------------------------------------- doctor
def test_doctor_runs_offline_and_reports(settings, home, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(home))
    code = doctor.run(SimpleNamespace(offline=True, fix=False), settings)
    out = capsys.readouterr().out
    assert "sdv doctor" in out and "Data folder" in out and "Tab completion" in out
    assert code in (0, 1)


def test_doctor_flags_loose_credentials_and_fix_repairs_them(settings, home, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(home))
    settings.env_file.write_text("SUPABASE_URL=https://x\nSUPABASE_KEY=k\n")
    settings.env_file.chmod(0o644)
    checks = doctor.check_cloud(settings, offline=True)
    assert any(c.status == doctor.WARN and "readable by other users" in c.detail for c in checks)
    doctor.run(SimpleNamespace(offline=True, fix=True), settings)
    assert settings.env_file.stat().st_mode & 0o077 == 0
    assert setup.completion_status(setup.detect_shell(), home) == spec_fingerprint()


def test_doctor_detects_stale_completion(settings, home):
    shell = "bash"
    script = setup.completion_script_path(shell, home)
    script.parent.mkdir(parents=True)
    script.write_text("# sdv-completion-spec: 000000000000\n")
    check = doctor.check_completion(settings, shell, home)
    assert check.status == doctor.WARN and "out of date" in check.detail and check.fix


def test_doctor_corrupt_history_is_a_failure(settings):
    settings.ensure_dirs()
    settings.history_file.write_text("{oops")
    results = doctor.check_data_dir(settings)
    assert any(c.status == doctor.FAIL and c.name == "History file" for c in results)


def test_main_entry_via_python_dash_m():
    result = subprocess.run([sys.executable, "-m", "scriptdownloader", "--version"],
                            capture_output=True, text=True, cwd=ROOT, env={**os.environ, "PYTHONPATH": str(ROOT / "tests") + os.pathsep + str(ROOT)})
    assert result.returncode == 0 and __version__ in result.stdout


def test_user_errors_exit_one_without_traceback(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("SDV_DATA_DIR", str(tmp_path / "data"))
    code = main(["history", "redo", "999", "--offline", "-y"])
    out = capsys.readouterr().out
    assert code == 1 and "No history entry with ID 999" in out and "Traceback" not in out
