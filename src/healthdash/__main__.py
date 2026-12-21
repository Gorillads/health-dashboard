"""`python -m healthdash ...` runs the same CLI as `hd` (used by the autostart shortcut)."""

from healthdash.cli import app

app(prog_name="hd")
