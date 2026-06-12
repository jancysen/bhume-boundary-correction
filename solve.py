import argparse
import sys
from pathlib import Path
import numpy as np
import geopandas as gpd
from shapely.affinity import translate
import rasterio

from bhume.io import load, write_predictions
from bhume.geo import open_imagery, patch_for_plot, geom_to_imagery_crs
from bhume.baseline import global_median_shift
from bhume.score import score

def parse_args():
    parser = argparse.ArgumentParser(description="BhuMe Land Record Boundary Correction Solver")
    parser.add_argument("village_dir", type=str, help="Path to the village directory (e.g., data/34855_...)")
    return parser.parse_args()

def run_alignment_pipeline(village_dir_path: Path):
    print(f"=== Loading village data from {village_dir_path} ===")
    village = load(village_dir_path)
    print(f"Loaded {len(village.plots)} official plots.")
    if village.example_truths is not None:
        print(f"Loaded {len(village.example_truths)} ground truth plots for scoring.")

    # Reproject plots to UTM EPSG:32643
    utm_crs = "EPSG:32643"
    plots_utm = village.plots.to_crs(utm_crs)

    # Step 1: Global shift estimation
    print("\n--- Step 1: Global shift estimation ---")
    try:
        global_dx, global_dy, std_dx, std_dy = global_median_shift(village)
        print(f"Estimated global shift: dx={global_dx:.3f}m, dy={global_dy:.3f}m")
        print(f"Search radius std dev: std_dx={std_dx:.3f}m, std_dy={std_dy:.3f}m")
    except Exception as e:
        print(f"Warning: Could not calculate global shift from truths ({e}). Using fallback (0,0).")
        global_dx, global_dy, std_dx, std_dy = 0.0, 0.0, 10.0, 10.0

    # Open imagery reader
    imagery = open_imagery(village.imagery_path)

    # Build pyproj transformer for coordinate conversions in grid search
    import pyproj
    utm_to_3857 = pyproj.Transformer.from_crs(utm_crs, "EPSG:3857", always_xy=True)

    # Prepare outputs
    results = []

    print("\n--- Step 2: Per-plot constrained edge alignment ---")
    
    # Pre-import scipy functions
    from scipy.ndimage import gaussian_filter, sobel
    from rasterio.features import rasterize

    # Define the search grid relative to the global shift
    search_radius = 2.0 * max(std_dx, std_dy)
    # Step size of 2 meters
    du_grid = np.arange(-search_radius, search_radius + 1e-5, 2.0)
    dv_grid = np.arange(-search_radius, search_radius + 1e-5, 2.0)
    
    print(f"Grid search: radius = {search_radius:.2f}m, step = 2m. Total candidates = {len(du_grid) * len(dv_grid)}")

    for i, (plot_number, row) in enumerate(plots_utm.iterrows(), 1):
        if i % 10 == 0 or i == len(plots_utm):
            print(f"Processing plot {i}/{len(plots_utm)}: {plot_number}")

        official_geom_utm = row.geometry
        official_geom_4326 = village.plots.loc[plot_number].geometry
        if isinstance(official_geom_4326, gpd.GeoSeries):
            official_geom_4326 = official_geom_4326.iloc[0]

        # Pad 40-100m depending on plot size
        minx, miny, maxx, maxy = official_geom_utm.bounds
        plot_dim = max(maxx - minx, maxy - miny)
        pad_m = float(np.clip(plot_dim, 40.0, 100.0))

        # Reproject plot to imagery CRS (EPSG:3857) to extract patch
        official_geom_3857 = geom_to_imagery_crs(official_geom_4326, "EPSG:4326", "EPSG:3857")

        # Load imagery patch
        patch = patch_for_plot(official_geom_3857, imagery, pad_m)

        # Check if patch is valid (has pixels)
        if patch.image.size == 0:
            # Fallback if patch is empty
            results.append({
                "plot_number": plot_number,
                "status": "flagged",
                "confidence": None,
                "method_note": "Empty imagery patch",
                "geometry": official_geom_4326
            })
            continue

        # Convert RGB to grayscale if needed
        # patch.image shape is (bands, height, width)
        if patch.image.shape[0] >= 3:
            gray = 0.299 * patch.image[0] + 0.587 * patch.image[1] + 0.114 * patch.image[2]
        else:
            gray = patch.image[0].astype(float)

        # Apply Gaussian blur (sigma=1.2)
        blurred = gaussian_filter(gray, sigma=1.2)

        # Compute Sobel edge map
        sx = sobel(blurred, axis=0)
        sy = sobel(blurred, axis=1)
        edge_map = np.sqrt(sx**2 + sy**2)

        # Normalize edge map to 0-1
        edge_min, edge_max = edge_map.min(), edge_map.max()
        if edge_max - edge_min > 1e-8:
            edge_map = (edge_map - edge_min) / (edge_max - edge_min)
        else:
            edge_map = np.zeros_like(edge_map)

        # Rasterize official polygon boundary in image space
        boundary_geom_3857 = official_geom_3857.boundary
        out_shape = (patch.image.shape[1], patch.image.shape[2])
        
        boundary_mask = rasterize(
            [(boundary_geom_3857, 1)],
            out_shape=out_shape,
            transform=patch.transform,
            all_touched=False,
            fill=0,
            dtype=np.uint8
        )

        boundary_coords = np.argwhere(boundary_mask > 0)
        if len(boundary_coords) == 0:
            results.append({
                "plot_number": plot_number,
                "status": "flagged",
                "confidence": None,
                "method_note": "Boundary rasterization empty",
                "geometry": official_geom_4326
            })
            continue

        # Get centroid in UTM
        c_utm_x = official_geom_utm.centroid.x
        c_utm_y = official_geom_utm.centroid.y

        # Transform centroid to EPSG:3857
        c_3857_x, c_3857_y = utm_to_3857.transform(c_utm_x, c_utm_y)

        # Evaluate the baseline (0,0) shift
        # We need to find the pixel translation for (0,0) shift relative to official boundary
        # Since it is the official boundary, the shift is 0 pixels.
        baseline_score = float(np.mean(edge_map[boundary_coords[:, 0], boundary_coords[:, 1]]))

        best_score = -1.0
        best_dx_m = 0.0
        best_dy_m = 0.0
        scores_list = []

        # We can evaluate candidate shifts
        for du in du_grid:
            for dv in dv_grid:
                # The candidate shift in UTM meters:
                shift_x_m = global_dx + du
                shift_y_m = global_dy + dv

                # Project the shifted centroid to EPSG:3857
                shifted_3857_x, shifted_3857_y = utm_to_3857.transform(c_utm_x + shift_x_m, c_utm_y + shift_y_m)
                
                # Shift in EPSG:3857 meters relative to official centroid
                dx_3857 = shifted_3857_x - c_3857_x
                dy_3857 = shifted_3857_y - c_3857_y

                # Shift in pixels
                dx_px = dx_3857 / patch.transform.a
                dy_px = dy_3857 / patch.transform.e

                dy_px_int = int(round(dy_px))
                dx_px_int = int(round(dx_px))

                # Shift coordinates
                shifted_r = boundary_coords[:, 0] + dy_px_int
                shifted_c = boundary_coords[:, 1] + dx_px_int

                # Filter valid coordinates inside the patch
                valid = (shifted_r >= 0) & (shifted_r < edge_map.shape[0]) & \
                        (shifted_c >= 0) & (shifted_c < edge_map.shape[1])
                
                if np.sum(valid) > 0.5 * len(boundary_coords):
                    score_val = float(np.mean(edge_map[shifted_r[valid], shifted_c[valid]]))
                else:
                    score_val = 0.0

                scores_list.append(score_val)

                if score_val > best_score:
                    best_score = score_val
                    best_dx_m = shift_x_m
                    best_dy_m = shift_y_m

        score_std = float(np.std(scores_list)) if scores_list else 0.0

        # Step 3: Blending
        improvement = best_score - baseline_score
        if improvement > 0.02 and best_score > 0.05:
            final_dx = best_dx_m
            final_dy = best_dy_m
            method_note = f"Local refinement (dx={final_dx:.2f}m, dy={final_dy:.2f}m, imp={improvement:.3f})"
        else:
            final_dx = global_dx
            final_dy = global_dy
            method_note = f"Global shift fallback (dx={final_dx:.2f}m, dy={final_dy:.2f}m, imp={improvement:.3f})"

        # Step 4: Confidence scoring
        deviation = float(np.sqrt((final_dx - global_dx)**2 + (final_dy - global_dy)**2))
        plot_area_m2 = float(official_geom_utm.area)

        quality = float(np.clip(best_score / 0.22, 0.0, 1.0))
        clarity = float(np.clip(score_std / 0.025, 0.0, 1.0))
        consensus = float(np.exp(-deviation / 10.0))
        size_factor = float(np.clip(np.sqrt(plot_area_m2) / 100.0, 0.3, 1.0))

        confidence = 0.38 * quality + 0.27 * clarity + 0.25 * consensus + 0.10 * size_factor

        # Step 5: Flag decision
        if best_score < 0.015 and deviation > 30.0:
            status = "flagged"
            final_geom = official_geom_4326
            confidence = None
            method_note = f"Flagged: poor alignment score ({best_score:.3f}) and large shift deviation ({deviation:.2f}m)"
        else:
            status = "corrected"
            # Shift the geometry in UTM coordinates
            shifted_geom_utm = translate(official_geom_utm, xoff=final_dx, yoff=final_dy)
            # Reproject back to EPSG:4326
            final_geom = geom_to_imagery_crs(shifted_geom_utm, utm_crs, "EPSG:4326")

        results.append({
            "plot_number": plot_number,
            "status": status,
            "confidence": confidence,
            "method_note": method_note,
            "geometry": final_geom
        })

    # Close imagery resource
    imagery.close()

    # Create GeoDataFrame for predictions
    predictions = gpd.GeoDataFrame(results, crs="EPSG:4326")
    predictions.set_index("plot_number", drop=True, inplace=True)

    # Write predictions
    print(f"\nWriting predictions to predictions.geojson...")
    write_predictions(village_dir_path, predictions)
    print("Predictions saved successfully.")

    # Calculate scorecard if truths exist
    if village.example_truths is not None:
        print("\n=== Calculating Scorecard ===")
        scorecard = score(village, predictions)
        print("Scorecard results:")
        for key, value in scorecard.to_dict().items():
            print(f"  {key}: {value}")
        return scorecard
    return None

if __name__ == "__main__":
    args = parse_args()
    village_dir = Path(args.village_dir)
    if not village_dir.exists():
        print(f"Error: Directory {village_dir} does not exist.", file=sys.stderr)
        sys.exit(1)
    
    run_alignment_pipeline(village_dir)
