import pytest

from app.domain.damage.damage_type import DamageType
from app.domain.mods.archon_shards import ArchonShards, PerShard, Shard, ShardBuff
from app.domain.mods.effects import Effect, Stat
from app.domain.weapons.kinds import ModCategory

SRC = ["Archon_Shard:1"]
TABLE = ArchonShards(
    buffs={
        Shard.CRIMSON: [
            ShardBuff(
                weapons=[ModCategory.PRIMARY],
                effect=Effect(stat=Stat.STATUS_CHANCE, value=0.25),
                tauforged=0.375,
                source=SRC,
            )
        ],
        Shard.AZURE: [],
        Shard.TOPAZ: [
            ShardBuff(
                weapons=[ModCategory.SECONDARY],
                effect=Effect(stat=Stat.CRITICAL_CHANCE, value=0.5),
                tauforged=0.75,
                at_cap="at its cap",
                needs_status=DamageType.HEAT,
                source=SRC,
            )
        ],
        Shard.VIOLET: [
            ShardBuff(
                weapons=[ModCategory.PRIMARY],
                effect=Effect(stat=Stat.ELEMENT, value=0.3, damage_type=DamageType.ELECTRICITY),
                tauforged=0.45,
                per_shard=PerShard(
                    colors=[Shard.CRIMSON, Shard.AZURE, Shard.VIOLET], value=0.1, tauforged=0.15
                ),
                source=SRC,
            )
        ],
    }
)


def test_violet_counts_itself_and_the_listed_colours() -> None:
    """Saved Archon_Shard:388: +10% per Crimson, Azure or Violet shard equipped."""
    chosen = [Shard.VIOLET, Shard.AZURE, Shard.TOPAZ]
    [electricity] = TABLE.effects(chosen, ModCategory.PRIMARY, tauforged=False)
    assert electricity.value == pytest.approx(0.3 + 2 * 0.1)
    [tau] = TABLE.effects(chosen, ModCategory.PRIMARY, tauforged=True)
    assert tau.value == pytest.approx(0.45 + 2 * 0.15)


def test_buffs_apply_to_their_weapon_slot_only() -> None:
    assert [e.stat for e in TABLE.effects([Shard.CRIMSON], ModCategory.PRIMARY, False)] == [
        Stat.STATUS_CHANCE
    ]
    assert TABLE.effects([Shard.CRIMSON], ModCategory.SECONDARY, False) == []


def test_candidates_include_colours_counted_by_a_buff() -> None:
    assert TABLE.candidates(ModCategory.PRIMARY) == [Shard.CRIMSON, Shard.AZURE, Shard.VIOLET]
    assert TABLE.candidates(ModCategory.SECONDARY, {DamageType.HEAT}) == [Shard.TOPAZ]


def test_conditions_of_buffs_counted_at_cap_once() -> None:
    heat = {DamageType.HEAT}
    assert TABLE.conditions([Shard.TOPAZ, Shard.TOPAZ], ModCategory.SECONDARY, heat) == [
        "at its cap"
    ]
    assert TABLE.conditions([Shard.TOPAZ], ModCategory.PRIMARY, heat) == []


def test_a_buff_needing_a_status_counts_only_when_the_gun_applies_it() -> None:
    """PLAN G91: Topaz needs kills on enemies with Heat; without Heat it gives nothing."""
    assert TABLE.effects([Shard.TOPAZ], ModCategory.SECONDARY, False) == []
    assert TABLE.candidates(ModCategory.SECONDARY) == []
    [crit] = TABLE.effects([Shard.TOPAZ], ModCategory.SECONDARY, False, {DamageType.HEAT})
    assert crit.value == 0.5
