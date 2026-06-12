from dataclasses import dataclass
from pathlib import Path
import rasterio
from rasterio.windows import Window
import pyproj
from shapely.geometry.base import BaseGeometry
from shapely.ops import transform as shapely_transform
import numpy as np

@dataclass
class Patch:
    image: np.ndarray          # array of shape (bands, height, width) or (height, width)
    transform: rasterio.transform.Affine
    bounds: tuple[float, float, float, float]  # (minx, miny, maxx, maxy) in imagery CRS
    window: Window

def open_imagery(path: Path) -> rasterio.DatasetReader:
    return rasterio.open(path)

def geom_to_imagery_crs(geom: BaseGeometry, src_crs, dst_crs) -> BaseGeometry:
    """Reprojects a shapely geometry from src_crs to dst_crs."""
    transformer = pyproj.Transformer.from_crs(src_crs, dst_crs, always_xy=True)
    return shapely_transform(transformer.transform, geom)

def patch_for_plot(plot_geom: BaseGeometry, imagery: rasterio.DatasetReader, pad_m: float) -> Patch:
    """
    Extracts a patch around the plot_geom (which must be in the imagery's CRS).
    Pads by pad_m on all sides.
    """
    minx, miny, maxx, maxy = plot_geom.bounds
    
    # Add padding in imagery CRS meters
    minx_pad = minx - pad_m
    miny_pad = miny - pad_m
    maxx_pad = maxx + pad_m
    maxy_pad = maxy + pad_m

    # Get the window corresponding to the padded bounds
    window = rasterio.windows.from_bounds(
        minx_pad, miny_pad, maxx_pad, maxy_pad, transform=imagery.transform
    )
    
    # Round to integer pixels to avoid sub-pixel misalignment
    window = window.round()
    
    # Intersect with the imagery boundaries to prevent reading outside the file
    img_window = Window(0, 0, imagery.width, imagery.height)
    window = window.intersection(img_window)

    # Read the image data
    image = imagery.read(window=window)

    # Get patch transform and bounds
    patch_transform = rasterio.windows.transform(window, imagery.transform)
    patch_bounds = rasterio.windows.bounds(window, imagery.transform)

    return Patch(
        image=image,
        transform=patch_transform,
        bounds=patch_bounds,
        window=window
    )

def lonlat_to_pixel(lon: float, lat: float, imagery: rasterio.DatasetReader) -> tuple[float, float]:
    """Converts (lon, lat) to (col, row) pixel coordinates in the imagery."""
    transformer = pyproj.Transformer.from_crs("EPSG:4326", imagery.crs, always_xy=True)
    x, y = transformer.transform(lon, lat)
    row, col = imagery.index(x, y)
    return float(col), float(row)

def pixel_to_lonlat(col: float, row: float, imagery: rasterio.DatasetReader) -> tuple[float, float]:
    """Converts (col, row) pixel coordinates in the imagery to (lon, lat)."""
    x, y = imagery.xy(row, col)
    transformer = pyproj.Transformer.from_crs(imagery.crs, "EPSG:4326", always_xy=True)
    lon, lat = transformer.transform(x, y)
    return lon, lat
