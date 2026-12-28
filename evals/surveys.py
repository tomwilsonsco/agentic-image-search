"""Surveys kept on disk, so that repeated evals don't measure images again.

Only cell statistics are kept, not imagery. Delete `.cache/surveys` to start again.
"""

import hashlib
import pickle
from pathlib import Path

from image_search.archive import find_images, find_references
from image_search.stats import survey

CACHE = Path(__file__).parent.parent / ".cache" / "surveys"

# Change this when what is measured changes, so that old files aren't used.
_FORMAT = 4


def cached_survey(inputs, workers=4, cache=CACHE):
    grid, settings = inputs.grid, inputs.settings
    skipped = {}
    images = find_images(inputs.aoi, inputs.start, inputs.end, skipped=skipped)
    references = find_references(inputs.aoi, inputs.start, inputs.end)
    # The pass limits aren't in the key, as they don't change what is measured.
    key = repr(
        (
            _FORMAT,
            inputs.bounds,
            grid.cell_size,
            settings.bright_blue_min,
            settings.bright_res_m,
            settings.snow_ndsi_min,
            [i.id for i in images],
            [i.id for i in references],
        )
    )
    path = Path(cache) / f"{hashlib.sha256(key.encode()).hexdigest()[:20]}.pkl"
    if path.exists():
        result = pickle.loads(path.read_bytes())
    else:
        result = survey(images, grid, settings, workers, references)
        # A failed read may work next time, so don't keep the result.
        if not (result.failed or result.failed_references):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(pickle.dumps(result))
    # Found again each time, so not kept.
    result.failed |= skipped
    return result
