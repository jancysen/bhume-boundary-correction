import numpy as np
import geopandas as gpd
from bhume.io import Village

def global_median_shift(village: Village) -> tuple[float, float, float, float]:
    """
    Computes global shift (median dx, median dy) and std(dx), std(dy) in UTM (EPSG:32643).
    Returns (global_dx, global_dy, std_dx, std_dy).
    """
    if village.example_truths is None or len(village.example_truths) == 0:
        raise ValueError("Cannot estimate global shift: village.example_truths is missing or empty")

    # Reproject both to UTM
    plots_utm = village.plots.to_crs("EPSG:32643")
    truths_utm = village.example_truths.to_crs("EPSG:32643")

    dxs = []
    dys = []

    for _, truth_row in truths_utm.iterrows():
        plot_num = str(truth_row["plot_number"])
        if plot_num in plots_utm.index:
            official_row = plots_utm.loc[plot_num]
            # Handle possible duplicate rows in index
            if isinstance(official_row, gpd.GeoDataFrame):
                official_row = official_row.iloc[0]
            
            truth_centroid = truth_row.geometry.centroid
            official_centroid = official_row.geometry.centroid
            
            dx = truth_centroid.x - official_centroid.x
            dy = truth_centroid.y - official_centroid.y
            
            dxs.append(dx)
            dys.append(dy)

    if not dxs:
        raise ValueError("No matching plot numbers found between plots and example_truths")

    global_dx = float(np.median(dxs))
    global_dy = float(np.median(dys))
    std_dx = float(np.std(dxs))
    std_dy = float(np.std(dys))

    return global_dx, global_dy, std_dx, std_dy
