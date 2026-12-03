"""`wfb predict`: an in-game test prediction (TESTS)."""

import argparse
import sys

from app.cli.root import ROOT
from app.domain.enemies.combat import CAP_S
from app.pipeline import predict as gun
from app.pipeline import predict_melee


def predict(args: argparse.Namespace) -> int:
    from app.gamedata.store import load
    from app.optimize.fight.loadout import BuildError
    from app.pipeline.errors import RefreshError

    req = gun.Request(
        args.weapon,
        args.mod,
        args.exilus,
        args.arcane,
        args.perk,
        args.bonus,
        args.share,
        args.level,
        args.enemy,
        args.aura,
    )
    try:
        data = gun.at_level(
            load(ROOT / "gamedata"), ROOT / "cache/raw", ROOT / "reference", args.level
        )
        run = predict_melee.predict if predict_melee.is_melee(data, req.weapon) else gun.predict
        out = run(data, req)
    except BuildError as error:
        print(f"error: {error.message}", file=sys.stderr)
        return 1
    except (OSError, RefreshError) as error:  # cache/raw/ missing or unreadable
        print(f"error: {error} (run `wfb refresh` first)", file=sys.stderr)
        return 1
    print(f"{out.weapon}, {out.enemy} level {out.level}")
    for line in out.arsenal:
        print(f"  {line}")
    for ph in out.phases:
        if ph.ttk is not None:
            print(f"  {ph.name} [{ph.form}]: {ph.ttk:.2f} s")
        else:
            guess = f", ~{CAP_S / ph.removed:.0f} s if linear" if ph.removed > 0 else ""
            print(f"  {ph.name} [{ph.form}]: alive at {CAP_S:g} s, {ph.removed:.0%} removed{guess}")
    for line in out.details:
        print(f"  {line}")
    return 0
