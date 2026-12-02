import json
from pathlib import Path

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
            },
            "tool": {},
        }
        self._typedb_available: bool | None = None
        self.load()

    def _merge_alias_file(self, path: Path) -> None:
        if not path.exists():
            return
        try:
            with open(path) as f:
                data = json.load(f)
            if not isinstance(data, dict):
                return
            for k, v in data.items():
                if not isinstance(v, dict):
                    continue
                bucket = self.aliases.setdefault(k, {})
                for alias_key, canonical_val in v.items():
                    if isinstance(alias_key, str) and isinstance(canonical_val, str):
                        bucket[alias_key.lower()] = canonical_val.lower()
        except Exception:
            _logger.debug("alias_file_load_failed", path=str(path), exc_info=True)

    def load(self) -> None:
        """Load bundled CTI aliases first, then overlay user-defined overrides."""
        self._merge_alias_file(_BUNDLED_ALIASES_PATH)
        self._merge_alias_file(self.alias_file)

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

        return entity_hyphenated
