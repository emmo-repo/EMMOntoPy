"""Tab completion for ontokit.

The completion script is generated from the argparse parser with
[shtab](https://github.com/iterative/shtab).  It is static shell code, so
completion is instant.  Rerun `ontokit --install-completion` after
upgrading ontokit to pick up new subcommands and options.

Registration:

- bash: The script is written to the bash-completion user directory, from
  where bash-completion loads it on demand.
- zsh: The script is written to `~/.zfunc/_ontokit` and a block adding
  `~/.zfunc` to `fpath` is added to `~/.zshrc`.
- fish: The script is written to `~/.config/fish/completions/`.
"""

import argparse
import os
import re
from pathlib import Path

SHELLS = ("bash", "zsh", "fish")

# Argument metavars that are completed as directories or files
DIRECTORY_METAVARS = ("PATH", "DIR")
FILE_METAVARS = ("FILE", "ONTOLOGY", "CONTEXT")

# Files indicating that bash-completion is installed
BASH_COMPLETION_FILES = (
    "/usr/share/bash-completion/bash_completion",
    "/usr/local/share/bash-completion/bash_completion",
    "/opt/homebrew/share/bash-completion/bash_completion",
    "/etc/bash_completion",
)

ZSHRC_BEGIN = "# >>> ontokit completion >>>"
ZSHRC_END = "# <<< ontokit completion <<<"


def _shtab():
    """Import and return shtab."""
    try:
        import shtab  # pylint: disable=import-outside-toplevel
    except ImportError as exc:
        raise RuntimeError(
            "Tab completion requires shtab.  Install it with `pip install "
            '"EMMOntoPy[ontokit]"` or `pip install shtab`.'
        ) from exc
    return shtab


def _home():
    """Return the home directory."""
    return Path(os.environ.get("HOME") or Path.home())


def detect_shell():
    """Return the name of the user's shell from $SHELL."""
    shell = Path(os.environ.get("SHELL", "")).name
    if shell not in SHELLS:
        raise ValueError(
            f"Cannot detect a supported shell from SHELL={shell!r}.  "
            f"Please specify one of: {', '.join(SHELLS)}"
        )
    return shell


def completion_file(shell, prog="ontokit"):
    """Return path to the completion file for `shell`."""
    home = _home()
    if shell == "bash":
        userdir = os.environ.get("BASH_COMPLETION_USER_DIR")
        if not userdir:
            datadir = os.environ.get("XDG_DATA_HOME") or home / ".local/share"
            userdir = Path(datadir) / "bash-completion"
        return Path(userdir) / "completions" / prog
    if shell == "zsh":
        return home / ".zfunc" / f"_{prog}"
    if shell == "fish":
        confdir = os.environ.get("XDG_CONFIG_HOME") or home / ".config"
        return Path(confdir) / "fish" / "completions" / f"{prog}.fish"
    raise ValueError(f"Unsupported shell: {shell!r}")


def _zshrc():
    """Return path to ~/.zshrc."""
    return Path(os.environ.get("ZDOTDIR") or _home()) / ".zshrc"


def _remove_zshrc_block(text):
    """Return `text` with the ontokit completion block removed."""
    pattern = re.escape(ZSHRC_BEGIN) + r".*?" + re.escape(ZSHRC_END) + r"\n?"
    return re.sub(pattern, "", text, flags=re.DOTALL)


def annotate_paths(parser):
    """Let arguments with a file or directory metavar complete paths.

    Applies to `parser` and all its subparsers.
    """
    shtab = _shtab()
    for action in parser._actions:  # pylint: disable=protected-access
        if isinstance(action.choices, dict):  # subcommands
            for subparser in action.choices.values():
                annotate_paths(subparser)
        elif action.metavar in DIRECTORY_METAVARS:
            action.complete = shtab.DIRECTORY
        elif action.metavar in FILE_METAVARS:
            action.complete = shtab.FILE


def completion_script(parser, shell):
    """Return the completion script for `shell`."""
    shtab = _shtab()
    annotate_paths(parser)
    return shtab.complete(parser, shell=shell)  # nosec B604


def install_completion(parser, shell=None):
    """Install tab completion for `shell` and return the installed file."""
    shell = shell or detect_shell()
    path = completion_file(shell, parser.prog)
    script = completion_script(parser, shell)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(script, encoding="utf-8")
    print(f"Installed {shell} completion in {path}")

    if shell == "bash" and not any(
        Path(p).exists() for p in BASH_COMPLETION_FILES
    ):
        print(
            "Warning: bash-completion does not seem to be installed.  "
            f"Install it, or add `source {path}` to ~/.bashrc."
        )
    if shell == "zsh":
        zshrc = _zshrc()
        text = zshrc.read_text(encoding="utf-8") if zshrc.exists() else ""
        if ZSHRC_BEGIN not in text:
            block = (
                f"{ZSHRC_BEGIN}\n"
                f"fpath=({path.parent} $fpath)\n"
                "autoload -Uz compinit && compinit\n"
                f"{ZSHRC_END}\n"
            )
            sep = "\n" if text and not text.endswith("\n") else ""
            zshrc.write_text(text + sep + block, encoding="utf-8")
            print(f"Added {path.parent} to fpath in {zshrc}")
    print("Start a new shell to enable it.")
    return path


def uninstall_completion(parser, shell=None):
    """Uninstall tab completion for `shell`."""
    shell = shell or detect_shell()
    path = completion_file(shell, parser.prog)
    if path.exists():
        path.unlink()
        print(f"Removed {path}")
    else:
        print(f"No {shell} completion installed in {path}")
    if shell == "zsh":
        zshrc = _zshrc()
        if zshrc.exists():
            text = zshrc.read_text(encoding="utf-8")
            if ZSHRC_BEGIN in text:
                zshrc.write_text(_remove_zshrc_block(text), encoding="utf-8")
                print(f"Removed ontokit completion block from {zshrc}")


class _CompletionAction(argparse.Action):
    """Argparse action that runs `func(parser, shell)` and exits.

    Like `--help`, it takes effect without a subcommand.
    """

    def __init__(self, *args, func=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.func = func

    def __call__(self, parser, namespace, values, option_string=None):
        try:
            self.func(parser, values)
        except (RuntimeError, ValueError, OSError) as exc:
            parser.exit(1, f"{exc.__class__.__name__}: {exc}\n")
        parser.exit()


def _print_completion(parser, shell):
    """Print the completion script for `shell`."""
    print(completion_script(parser, shell or detect_shell()))


def completion_arguments(parser):
    """Add tab-completion options to the main ontokit parser."""
    kwargs = {"nargs": "?", "choices": SHELLS, "metavar": "SHELL"}
    shells = "|".join(SHELLS)
    parser.add_argument(
        "--install-completion",
        action=_CompletionAction,
        func=install_completion,
        help=(
            f"Install tab completion for SHELL ({shells}) and exit.  "
            "Default: the current shell.  Rerun after upgrading ontokit."
        ),
        **kwargs,
    )
    parser.add_argument(
        "--uninstall-completion",
        action=_CompletionAction,
        func=uninstall_completion,
        help=f"Uninstall tab completion for SHELL ({shells}) and exit.",
        **kwargs,
    )
    parser.add_argument(
        "--print-completion",
        action=_CompletionAction,
        func=_print_completion,
        help=(
            f"Print the completion script for SHELL ({shells}) and exit.  "
            "For custom setups."
        ),
        **kwargs,
    )
