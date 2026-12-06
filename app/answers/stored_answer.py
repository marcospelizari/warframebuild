"""One weapon's finished /builds answer, made by `wfb build-all` into the release (PLAN
G101 R6); the routes only read it."""

from dataclasses import dataclass
from pathlib import Path

from app.answers.builds_response import expand
from app.answers.melee_response import expand as expand_melee
from app.gamedata.release import AnswerKind, Release
from app.gamedata.store import GameData


@dataclass(frozen=True)
class Answers:
    img_dir: Path  # melee answers list the mod and arcane pictures found here

    def __call__(self, data: GameData, release: Release, kind: AnswerKind, slug: str) -> bytes:
        if kind == AnswerKind.MELEE:
            return expand_melee(data, release, slug, self.img_dir)
        return expand(data, release, slug)
