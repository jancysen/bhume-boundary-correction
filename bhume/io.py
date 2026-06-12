import json
from dataclasses import dataclass
from pathlib import Path
import geopandas as gpd
from geopandas import GeoDataFrame

@dataclass
class Village:
    slug: str
    dir: Path
    plots: GeoDataFrame        # indexed by plot_number, EPSG:4326
    imagery_path: Path
    boundaries_path: Path | None
    example_truths: GeoDataFrame | None

def load(village_dir: Path) -> Village:
    village_dir = Path(village_dir)
    slug = village_dir.name

    # Load official plots
    input_path = village_dir / "input.geojson"
    if not input_path.exists():
        raise FileNotFoundError(f"Missing input.geojson in {village_dir}")
    
    plots = gpd.read_file(input_path)
    # Ensure plot_number exists and is string
    if "plot_number" not in plots.columns:
        raise ValueError("input.geojson must contain a 'plot_number' column")
    
    plots["plot_number"] = plots["plot_number"].astype(str)
    # Make sure CRS is EPSG:4326
    if plots.crs is None:
        plots.set_crs("EPSG:4326", inplace=True)
    elif plots.crs != "EPSG:4326":
        plots = plots.to_crs("EPSG:4326")
        
    plots.set_index("plot_number", drop=False, inplace=True)

    # Check for imagery
    imagery_path = village_dir / "imagery.tif"
    if not imagery_path.exists():
        raise FileNotFoundError(f"Missing imagery.tif in {village_dir}")

    # Check for optional boundaries
    boundaries_path = village_dir / "boundaries.tif"
    if not boundaries_path.exists():
        boundaries_path = None

    # Check for optional example truths
    truths_path = village_dir / "example_truths.geojson"
    if truths_path.exists():
        example_truths = gpd.read_file(truths_path)
        if example_truths.crs is None:
            example_truths.set_crs("EPSG:4326", inplace=True)
        elif example_truths.crs != "EPSG:4326":
            example_truths = example_truths.to_crs("EPSG:4326")
        if "plot_number" in example_truths.columns:
            example_truths["plot_number"] = example_truths["plot_number"].astype(str)
    else:
        example_truths = None

    return Village(
        slug=slug,
        dir=village_dir,
        plots=plots,
        imagery_path=imagery_path,
        boundaries_path=boundaries_path,
        example_truths=example_truths
    )

def write_predictions(village_dir: Path, predictions: GeoDataFrame) -> None:
    village_dir = Path(village_dir)
    output_path = village_dir / "predictions.geojson"
    # Ensure predictions are in EPSG:4326
    if predictions.crs != "EPSG:4326":
        predictions = predictions.to_crs("EPSG:4326")
    
    # Avoid Pandas index/column duplication error by clearing index name if it's already a column
    to_write = predictions.copy()
    if to_write.index.name == "plot_number":
        if "plot_number" in to_write.columns:
            to_write.index.name = None
        else:
            to_write = to_write.reset_index(drop=False)
            
    # Write to GeoJSON
    to_write.to_file(output_path, driver="GeoJSON")

def read_predictions(village_dir: Path) -> GeoDataFrame:
    village_dir = Path(village_dir)
    output_path = village_dir / "predictions.geojson"
    if not output_path.exists():
        raise FileNotFoundError(f"Predictions file not found at {output_path}")
    df = gpd.read_file(output_path)
    if "plot_number" in df.columns:
        df["plot_number"] = df["plot_number"].astype(str)
        df.set_index("plot_number", drop=False, inplace=True)
    return df
