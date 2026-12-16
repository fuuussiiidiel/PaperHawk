"""Hilfsfunktionen für OIDs."""


def normalize_oid(oid: str) -> str:
    """Entfernt führende/abschließende Punkte und Leerzeichen ("".1.3.6.1." -> "1.3.6.1")."""
    return oid.strip().strip(".")


def oid_key(oid: str) -> tuple[int, ...]:
    """Sortierschlüssel für die lexikografische OID-Reihenfolge (1.3.6.1.2 < 1.3.6.1.10)."""
    return tuple(int(part) for part in normalize_oid(oid).split(".") if part)


def is_under(oid: str, root: str) -> bool:
    """True, wenn `oid` unterhalb von `root` liegt (oder gleich ist)."""
    oid, root = normalize_oid(oid), normalize_oid(root)
    return oid == root or oid.startswith(root + ".")


def suffix(oid: str, root: str) -> str:
    """Index-Anteil einer OID unterhalb von `root` ("1.3.6.1.2.1.43.11.1.1.9.1.2" -> "1.2")."""
    oid, root = normalize_oid(oid), normalize_oid(root)
    return oid[len(root) + 1 :] if oid != root else ""
