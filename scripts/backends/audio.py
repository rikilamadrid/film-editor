"""Audio vocabulary shared by the independent adapters: one music envelope, the same on every backend."""

DUCK_ATTACK_S = 0.2     # the Kdenlive/MLT generator's long-standing defaults, now explicit for both backends
DUCK_RELEASE_S = 0.5


def music(row, clip_ids):
    """The music row with each duck as {under, amount_db, attack, release}. Canonical plans may say `db`;
    attack/release default to the shared values. A duck under an unknown clip is an error, never skipped."""
    out = dict(row)
    ducks = []
    for duck in row.get("duck", []):
        if duck.get("under") not in clip_ids:
            raise ValueError(f"music duck under {duck.get('under')!r}: no such clip")
        amount = duck.get("amount_db", duck.get("db"))
        if amount is None:
            raise ValueError(f"music duck under {duck['under']}: needs db")
        ducks.append({"under": duck["under"], "amount_db": amount, "attack": duck.get("attack", DUCK_ATTACK_S),
                      "release": duck.get("release", DUCK_RELEASE_S)})
    out["duck"] = ducks
    return out
