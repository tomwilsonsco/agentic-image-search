"""Settings that change what a search returns."""

from pydantic import BaseModel, ConfigDict, Field, model_validator

CRS = "EPSG:27700"
PIXEL_M = 10

# File band numbers. The files start at blue, so true colour is 3, 2, 1.
RGB_BANDS = (3, 2, 1)
BLUE_BAND = 1
GREEN_BAND = 2
SWIR1_BAND = 9


class SearchSettings(BaseModel):
    """Grid size, and the limits a cell must meet to pass.

    The limits are percentages of a cell, so what they allow scales with its
    area: 1% of a 1 km cell is 1 ha, and 1% of a 250 m cell is 0.06 ha.
    """

    model_config = ConfigDict(frozen=True)

    cell_size_m: int = Field(500, gt=0)
    # Cloud and cloud shadow together, from the archive's mask.
    max_cloud_pct: float = Field(1.0, ge=0, le=100)
    # A safety net for even cloud and fog that the mask misses. A cell also fails if
    # more than max_bright_pct of it has blue reflectance of at least
    # bright_blue_min and isn't snow. Limits: it can't see thin haze, and very
    # bright ground could fail.
    bright_blue_min: int = 300
    max_bright_pct: float = Field(25.0, ge=0, le=100)
    # A bright pixel is snow if (green - SWIR1) / (green + SWIR1) is above this, as
    # snow is dark in SWIR and most cloud isn't. Icy high cloud can look like snow.
    snow_ndsi_min: float = Field(0.4, ge=-1, le=1)
    # These bands are read from the overviews at this resolution, for speed.
    bright_res_m: int = Field(50, gt=0)

    # Picking dates. Dates tie if the cells they add differ by no more than
    # tie_pct of the cells still uncovered; the closest to the midpoint wins.
    tie_pct: float = Field(1.0, ge=0, le=100)
    # The least a date must add, as a percentage of the search area. 0 means any cell
    # is worth another date.
    min_gain_pct: float = Field(1.0, ge=0, le=100)
    # Cloud shadow and the edges of cloud are often this close to cloud. Where the
    # agent marks cloud, cells within this distance that the mask failed stay failed
    # unless it clears them by name. 0, the default, turns this off: in the agent eval
    # of 26 December 2026 it didn't help (see CLAUDE.md). 1000 is the value tried.
    cloud_ring_m: int = Field(0, ge=0)

    @model_validator(mode="after")
    def _sizes_divide(self):
        if self.bright_res_m % PIXEL_M:
            raise ValueError(f"bright_res_m must be a multiple of {PIXEL_M}")
        if self.cell_size_m % self.bright_res_m:
            raise ValueError(
                f"cell_size_m must be a multiple of bright_res_m ({self.bright_res_m})"
            )
        return self
