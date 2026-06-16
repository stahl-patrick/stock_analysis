from __future__ import annotations

from pathlib import Path

import edgar


def configure_edgar_storage(
    identity: str,
    local_storage_path: Path | str,
    allow_network_fallback: bool = True,
) -> Path:
    storage_path = Path(local_storage_path).expanduser()
    storage_path.mkdir(parents=True, exist_ok=True)

    edgar.set_identity(identity)
    edgar.use_local_storage(storage_path, allow_network_fallback=allow_network_fallback)
    return storage_path