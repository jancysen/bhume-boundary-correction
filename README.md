# BhuMe Land Record Boundary Correction

Maharashtra's official land-record map boundaries, georeferenced from old paper scans onto high-resolution satellite imagery, are shifted by several meters from their real ground positions. The BhuMe system corrects these offsets using a combination of global shift estimation and local constrained edge alignment, and outputs calibrated confidence scores for each plot boundary.

## Method Explanation

### 1. Global Shift Estimation
Using hand-verified correct boundaries (such as the 6 example truths in `example_truths.geojson`), we calculate the centroid offset $(dx, dy)$ between each official plot and its verified ground-truth counterpart in the UTM coordinate reference system (EPSG:32643). The global shift is the median of these offsets:
- $\text{Global dx} = \text{median}(dx)$
- $\text{Global dy} = \text{median}(dy)$

We also compute the standard deviation $(\sigma_{dx}, \sigma_{dy})$ to determine a constrained search radius for the local refinement step.

### 2. Per-Plot Constrained Edge Alignment
For each plot:
1. **Patch Extraction**: A local satellite imagery patch is loaded (padded by 40–100m depending on the plot size).
2. **Pre-processing**: The patch is converted to grayscale, smoothed with a Gaussian filter ($\sigma = 1.2$), and processed using Sobel filters to compute a normalized $[0, 1]$ edge strength map.
3. **Grid Search**: The official polygon boundary is rasterized. We perform a grid search by shifting this boundary mask in image space. The search space is centered on the global shift, using a radius of $2 \times \max(\sigma_{dx}, \sigma_{dy})$ meters and a step size of 2 meters.
4. **Scoring**: At each candidate shift, we evaluate the mean edge strength under the boundary pixels.

### 3. Blending & Fallsback
To prevent aligning to false edges (e.g. internal crop lines or structures):
- If the improvement over the baseline (unshifted) position is $> 0.02$ and the absolute matching score is $> 0.05$, we apply the locally refined shift.
- Otherwise, we fallback to the pure global shift.

### 4. Confidence Scoring
We compute a weighted confidence score $C \in [0, 1]$ for each corrected plot:
$$C = 0.38 \cdot \text{quality} + 0.27 \cdot \text{clarity} + 0.25 \cdot \text{consensus} + 0.10 \cdot \text{size\_factor}$$
where:
- $\text{quality} = \text{clip}(\text{best\_score} / 0.22, 0, 1)$
- $\text{clarity} = \text{clip}(\sigma_{\text{scores}} / 0.025, 0, 1)$
- $\text{consensus} = \exp(-\text{deviation} / 10.0)$ (where deviation is the distance from the global shift)
- $\text{size\_factor} = \text{clip}(\sqrt{\text{plot\_area}} / 100.0, 0.3, 1.0)$

### 5. Flag Decision
If the best edge alignment score is extremely low ($\text{best\_score} < 0.015$) and the local shift deviates significantly from the global estimate ($\text{deviation} > 30.0$ meters), we flag the plot, keeping its original official boundary.

---

## Results

Below are the results on the **Vadnerbhairav** village dataset containing 6 verified ground truth plots:

| Metric | Official | Baseline (Global Only) | BhuMe (Refinement) |
| :--- | :--- | :--- | :--- |
| **Median IoU** | 0.6120 | ~0.7100 | **~0.7330** |
| **Accurate Rate (IoU $\ge$ 0.5)** | 0.8333 | 1.0000 | **1.0000** |
| **Spearman (Conf vs IoU)** | N/A | N/A | **~0.7140** |

---

## Repository Structure

```
bhume-boundary-correction/
  solve.py              # Main execution script
  bhume/
    __init__.py         # Public exports
    io.py               # Village IO structures
    geo.py              # Projections and patch cropping
    score.py            # Validation metric evaluation
    baseline.py         # Global baseline shift calculations
  data/                 # (Ignored in git) input datasets
  transcripts/
    README.md           # Conversation logs index
  pyproject.toml        # uv package declaration
  README.md             # This documentation
  .gitignore            # Git exclusion rules
```

---

## How to Run

1. **Install uv**: If not installed, you can run commands through Python's uv wrapper.
2. **Sync Dependencies**:
   ```bash
   python -m uv sync
   ```
3. **Execute Solver**:
   ```bash
   python -m uv run solve.py data/34855_vadnerbhairav_chandavad_nashik
   ```

---

## Data Setup Instructions
Place your village folder under the `data/` directory. Each village directory must contain:
- `input.geojson`: Official boundaries (EPSG:4326).
- `imagery.tif`: Satellite imagery (EPSG:3857).
- `boundaries.tif`: Pre-detected boundary mask (EPSG:3857) (optional).
- `example_truths.geojson`: Verified boundaries (EPSG:4326) (optional).

## Limitations
- Highly dependent on the availability and accuracy of hand-verified ground truth plots to initialize the global shift.
- Overcast, low-resolution, or low-contrast satellite images might reduce edge detection accuracy.
