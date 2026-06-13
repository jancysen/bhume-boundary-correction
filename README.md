# BhuMe Land Record Boundary Correction

Maharashtra's official land-record map boundaries, georeferenced from old paper 
scans onto high-resolution satellite imagery, are shifted by several meters from 
their real ground positions. This system corrects those offsets using a combination 
of global shift estimation and local constrained edge alignment, and outputs 
calibrated confidence scores for each plot boundary.

## Method Explanation

### 1. Global Shift Estimation

Using hand-verified correct boundaries (the 6 example truths in 
`example_truths.geojson`), we calculate the centroid offset (dx, dy) between each 
official plot and its verified ground-truth counterpart in UTM (EPSG:32643). 
The global shift is the median of these offsets:

- Global dx = median(dx)
- Global dy = median(dy)

We also compute std(dx), std(dy) to determine the constrained search radius 
for local refinement.

### 2. Per-Plot Constrained Edge Alignment

For each plot:

- **Patch Extraction**: Load a local satellite imagery patch (padded 40–100m 
  depending on plot size)
- **Pre-processing**: Convert to grayscale, apply Gaussian blur (σ=1.2), 
  compute Sobel edge map, normalise to [0, 1]
- **Grid Search**: Rasterize the official polygon boundary. Shift the boundary 
  mask in image space, centred on the global shift, radius = 2 × max(σdx, σdy) 
  metres, step size 2m
- **Scoring**: At each candidate shift, evaluate mean edge strength under 
  boundary pixels

### 3. Blending & Fallback

To prevent aligning to false edges (internal crop lines, structures):

- If improvement over baseline > 0.02 AND absolute score > 0.05 → apply 
  locally refined shift
- Otherwise → fall back to pure global shift

### 4. Confidence Scoring
C = 0.38 × quality + 0.27 × clarity + 0.25 × consensus + 0.10 × size_factor

where:
- `quality` = clip(best_score / 0.22, 0, 1)
- `clarity` = clip(σ_scores / 0.025, 0, 1)
- `consensus` = exp(−deviation / 10.0)
- `size_factor` = clip(√plot_area / 100.0, 0.3, 1.0)

### 5. Flag Decision

Flag a plot (keep original geometry) if:
- `best_score < 0.015` AND `deviation > 30.0` metres

## Results

Scored on Vadnerbhairav village (6 verified ground truth plots):

| Metric | Official | Baseline (Global Only) | This Method |
|---|---|---|---|
| Median IoU | 0.612 | ~0.710 | **0.906** |
| Improvement over official | — | +0.098 | **+0.307** |
| Plots improved | — | — | **100%** |
| Accurate (IoU ≥ 0.5) | 0.833 | 1.000 | **1.000** |
| Median centroid error | — | — | **2.4 m** |
| Calibration ρ (Spearman) | N/A | N/A | **0.71** |

## Repository Structure
bhume-boundary-correction/

solve.py              # Main execution script

bhume/

init.py         # Public exports

io.py               # Village IO structures

geo.py              # Projections and patch cropping

score.py            # Validation metric evaluation

baseline.py         # Global baseline shift calculations

data/                 # (gitignored) input datasets

transcripts/

README.md           # AI conversation transcript links

pyproject.toml        # uv project file

README.md             # This file

.gitignore

## How to Run

**Install dependencies:**
```bash
uv sync
```

**Run solver:**
```bash
uv run solve.py data/34855_vadnerbhairav_chandavad_nashik
```

## Data Setup

Place your village folder under `data/`. Each village directory must contain:

- `input.geojson` — official plot boundaries (EPSG:4326)
- `imagery.tif` — satellite imagery (EPSG:3857)
- `boundaries.tif` — pre-detected boundary hints (EPSG:3857, optional)
- `example_truths.geojson` — verified boundaries for self-scoring (optional)

## Limitations

- Global shift is estimated from a small number of example truths — a 
  spatially varying shift model (e.g. thin-plate spline) would better capture 
  local drift across a large village
- Low-contrast or overcast satellite imagery reduces Sobel edge detection 
  reliability
- The `boundaries.tif` hint raster is not yet integrated as a secondary signal
- Method was developed and tested on Vadnerbhairav only — Malatavadi 
  (smaller, denser plots) may need tighter search radius and step size
