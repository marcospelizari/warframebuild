from pathlib import Path

import pytest

from app.pipeline import stored
from app.pipeline.errors import RefreshError


def test_a_build_file_in_an_older_format_stops_the_run_plainly(tmp_path: Path) -> None:
    """A release from before G146 stores riven rolls as `text`; build-all names the file and
    the release to move instead of a raw validation error."""
    release = tmp_path / "abc123"
    (release / "builds").mkdir(parents=True)
    (release / "builds" / "lex.json").write_text('{"weapon": "Lex"}')
    with pytest.raises(RefreshError, match=r"lex\.json: not in this code's build format.*abc123"):
        stored.read(release, "lex")
