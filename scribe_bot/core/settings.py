"""Where Scribe Bot keeps its data. Real data lives on the M14 under ~/scribe-bot-data (never in git)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

DEMO_MARKER = "DEMO_MODE"   # scribe_bot.demo_data writes this file into a demo data folder


@dataclass(frozen=True)
class Settings:
    data_dir: Path

    @property
    def db_path(self) -> Path:
        return self.data_dir / "scribe-bot.db"

    @property
    def jobs_dir(self) -> Path:
        """Each job's stage outputs are saved under jobs_dir/<job id>/."""
        return self.data_dir / "jobs"

    @property
    def demo(self) -> bool:
        """True for a Demo mode folder (made-up meetings, no worker): the app hides worker warnings there."""
        return (self.data_dir / DEMO_MARKER).is_file()


def load() -> Settings:
    """SCRIBE_BOT_DATA overrides the data folder (tests point it at a temp folder)."""
    return Settings(data_dir=Path(os.environ.get("SCRIBE_BOT_DATA", "~/scribe-bot-data")).expanduser())


def public_demo() -> bool:
    """The public web demo (scribe-bot-demo's index.py sets SCRIBE_BOT_PUBLIC_DEMO=1). Never set on the M14."""
    return os.environ.get("SCRIBE_BOT_PUBLIC_DEMO") == "1"


def machine_label(form: str = "the", demo: bool | None = None) -> str:
    """Second look (Brian, 2026-12-16): one label for the computer Scribe Bot runs on. The private app keeps "the M14";
    the public demo says "the home server", since a visitor doesn't know what an M14 is.
    form: "the" -> "the M14" / "the home server", "The" -> the same at the start of a sentence,
    "name" -> "M14" / "Home server" (a heading or a label on its own)."""
    demo = public_demo() if demo is None else demo
    if form == "name":
        return "Home server" if demo else "M14"
    return f"{form} {'home server' if demo else 'M14'}"


def demo_display(text, demo: bool | None = None):
    """Second look (Brian, 2026-12-16): on the public demo, every talk and recording title starts with "DEMO: " and every
    person ends with " (demo)". Those stay in the data (they mark it as made up) but aren't shown. Display only."""
    demo = public_demo() if demo is None else demo
    if not demo or not isinstance(text, str):
        return text
    return text.replace("DEMO: ", "").replace(" (demo)", "")
