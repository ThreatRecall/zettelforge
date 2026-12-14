import json
import re
from functools import cache
from pathlib import Path

from zettelforge.cti_vocabulary import alias_target
from zettelforge.log import get_logger

_logger = get_logger("zettelforge.alias_resolver")

# TypeDB entity type mapping (same as typedb_client.py)
_TYPEDB_TYPE_MAP = {
    "actor": "threat-actor",
    "intrusion_set": "threat-actor",
    "threat_actor": "threat-actor",
    "tool": "tool",
    "malware": "malware",
}

_LOCAL_BUCKET_MAP = {
    "intrusion_set": "actor",
    "threat_actor": "actor",
    "malware": "tool",
}

_BUNDLED_ALIASES_PATH = Path(__file__).resolve().parent / "data" / "cti_aliases.json"
_NUMBERED_GROUP = re.compile(r"(apt|unc|ta|fin|temp)[\s-]*(\d+)", re.IGNORECASE)


def _read_aliases(path: Path) -> dict[str, dict[str, str]]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        _logger.debug("alias_file_load_failed", path=str(path), exc_info=True)
        return {}
    if not isinstance(data, dict):
        return {}
    return {
        bucket: {
            name.lower(): value.lower()
            for name, value in entries.items()
            if isinstance(value, str) and name.strip() and value.strip()
        }
        for bucket, entries in data.items()
        if isinstance(entries, dict)
    }


@cache
def _bundled_aliases() -> dict[str, dict[str, str]]:
    return _read_aliases(_BUNDLED_ALIASES_PATH)


@cache
def _persisted_titles(bucket: str) -> dict[str, str]:
    """Keep the existing key when a taxonomy chooses the reverse direction."""
    local = _bundled_aliases().get(bucket, {})
    candidates: dict[str, set[str]] = {}
    for alias, canonical in local.items():
        for term in (alias, canonical):
            title = alias_target(bucket, term)
            if title:
                candidates.setdefault(title, set()).add(canonical)
    return {k: next(iter(v)) for k, v in candidates.items() if len(v) == 1}


def bundled_mention_patterns() -> dict[str, re.Pattern[str]]:
    """Compile literal alias and canonical names into the CTI extraction buckets."""
    names: dict[str, set[str]] = {"actor": set(), "intrusion_set": set(), "tool": set()}
    for bucket in ("actor", "tool"):
        for alias, canonical in _bundled_aliases().get(bucket, {}).items():
            target = bucket
            if bucket == "actor" and _NUMBERED_GROUP.fullmatch(canonical):
                target = "intrusion_set"
            for name in (alias, canonical):
                if _NUMBERED_GROUP.fullmatch(name):
                    # Numeric groups already have a dedicated extractor.
                    continue
                names[target].add(r"[\s-]+".join(map(re.escape, re.split(r"[\s-]+", name))))
    return {
        bucket: re.compile(
            r"(?<!\w)(?:" + "|".join(sorted(values, key=len, reverse=True)) + r")(?!\w)",
            re.IGNORECASE,
        )
        for bucket, values in names.items()
        if values
    }


def _escape_typeql_string(value: str) -> str:
    """Escape a string literal for safe interpolation inside TypeQL double quotes."""
    cleaned = "".join(ch for ch in value if ch >= " " and ch != "\x7f")
    return cleaned.replace("\\", "\\\\").replace('"', '\\"')


class AliasResolver:
    """Resolves entity aliases to their canonical names.

    Tries TypeDB alias-of relations first (if available), then falls back
    to the bundled MITRE/MISP CTI alias table merged underneath any user
    overrides in ``~/.amem/entity_aliases.json``.
    """

    def __init__(self, alias_file: str | Path | None = None) -> None:
        from zettelforge.memory_store import get_default_data_dir

        resolved_path = (
            Path(alias_file)
            if alias_file is not None
            else get_default_data_dir() / "entity_aliases.json"
        )
        self.alias_file: Path = resolved_path

        # Minimal fallback in case bundled data file is unavailable
        self.aliases: dict[str, dict[str, str]] = {
            "actor": {
                "fancy bear": "apt28",
                "fancy-bear": "apt28",
                "pawn storm": "apt28",
                "pawn-storm": "apt28",
                "cozy bear": "apt29",
                "cozy-bear": "apt29",
                "comment crew": "apt1",
                "comment panda": "apt1",
                "pla unit 61398": "apt1",
                "gothic panda": "apt3",
                "buckeye": "apt3",
                "stone panda": "apt10",
                "menu pass": "apt10",
                "menupass": "apt10",
                "red apollo": "apt10",
                "deputy dog": "apt17",
                "emissary panda": "apt27",
                "luckymouse": "apt27",
                "lucky mouse": "apt27",
                "iron tiger": "apt27",
                "naikon": "apt30",
                "zirconium": "apt31",
                "judgment panda": "apt31",
                "hafnium": "apt40",
                "temp.periscope": "apt40",
                "leviathan": "apt40",
                "gingham typhoon": "apt40",
                "double dragon": "apt41",
                "wicked panda": "apt41",
                "barium": "apt41",
                "brass typhoon": "apt41",
                "winnti": "apt41",
                "bronze president": "mustang panda",
                "reddelta": "mustang panda",
                "red delta": "mustang panda",
                "ta416": "mustang panda",
                "earth preta": "mustang panda",
            },
            "tool": {},
        }
        self._typedb_available: bool | None = None
        self.load()

    def load(self) -> None:
        """Load bundled CTI aliases first, then overlay user-defined overrides."""
        for data in (_bundled_aliases(), _read_aliases(self.alias_file)):
            for bucket, entries in data.items():
                self.aliases.setdefault(bucket, {}).update(entries)

    def resolve_for_index(self, entity_type: str, entity: str) -> str:
        """Use the extractor's hyphenated spelling for indexed multiword names."""
        if entity_type in ("actor", "threat_actor", "intrusion_set"):
            numbered = _NUMBERED_GROUP.fullmatch(entity.strip())
            if numbered:
                entity = "".join(numbered.groups())
        canonical = self.resolve(entity_type, entity)
        if entity_type in _TYPEDB_TYPE_MAP:
            return canonical.lower().replace(" ", "-")
        return canonical

    def _try_typedb_resolve(self, entity_type: str, entity_lower: str) -> str | None:
        """Query TypeDB for alias-of relation. Returns canonical name or None."""
        if self._typedb_available is False:
            return None

        typedb_type = _TYPEDB_TYPE_MAP.get(entity_type)
        if not typedb_type:
            return None

        try:
            from zettelforge.knowledge_graph import get_knowledge_graph

            kg = get_knowledge_graph()

            # Only use TypeDB if it's the TypeDB client
            if not hasattr(kg, "_driver") or kg._driver is None:
                self._typedb_available = False
                return None

            from typedb.driver import TransactionType

            safe_entity = _escape_typeql_string(entity_lower)
            database = getattr(kg, "database", "zettelforge")
            tx = kg._driver.transaction(database, TransactionType.READ)
            rows = list(
                tx.query(
                    f'match $a isa {typedb_type}, has name "{safe_entity}"; '
                    f"(canonical: $c, aliased: $a) isa alias-of; "
                    f"$c has name $n; select $n;"
                ).resolve()
            )
            tx.close()

            if rows:
                # Extract name from Attribute(name: "apt28")
                raw = str(rows[0].get("n"))
                name = raw.split(": ")[1].strip('")')
                self._typedb_available = True
                return name

            self._typedb_available = True
            return None
        except Exception:
            _logger.warning("typedb_unavailable", exc_info=True)
            self._typedb_available = False
            return None

    def resolve(self, entity_type: str, entity: str) -> str:
        entity_lower = entity.lower().replace("-", " ").strip()
        entity_hyphenated = entity.lower().strip()

        # Try TypeDB first
        canonical = self._try_typedb_resolve(entity_type, entity_lower)
        if canonical:
            return canonical

        # Also try with hyphens (TypeDB stores both forms)
        if entity_hyphenated != entity_lower:
            canonical = self._try_typedb_resolve(entity_type, entity_hyphenated)
            if canonical:
                return canonical

        # Fallback to local aliases (exact bucket first, then mapped bucket)
        bucket_name = (
            entity_type
            if entity_type in self.aliases
            else _LOCAL_BUCKET_MAP.get(entity_type, entity_type)
        )
        mapping = self.aliases.get(bucket_name, {})
        if entity_lower in mapping:
            return mapping[entity_lower]
        if entity_hyphenated in mapping:
            return mapping[entity_hyphenated]

        family = _LOCAL_BUCKET_MAP.get(entity_type, entity_type)
        if family in {"actor", "tool"}:
            title = alias_target(family, entity_lower)
            if title:
                local = self.aliases.get(family, {})
                persisted = _persisted_titles(family).get(title, title)
                return local.get(title, local.get(title.replace("-", " "), persisted))

        return entity_hyphenated
