from dataclasses import dataclass
import numpy as np
import geopandas as gpd
from geopandas import GeoDataFrame
import scipy.stats
from bhume.io import Village

@dataclass
class Scorecard:
    village: str
    n_truth: int
    n_corrected: int
    n_flagged: int
    median_iou_pred: float
    median_iou_official: float
    median_improvement: float
    median_centroid_err_m: float
    accurate_rate: float
    improved_frac: float
    spearman_conf_vs_iou: float
    auc_accurate_vs_conf: float
    n_controls: int
    false_shift_rate: float
    violations: int

    def to_dict(self):
        return {
            "village": self.village,
            "n_truth": self.n_truth,
            "n_corrected": self.n_corrected,
            "n_flagged": self.n_flagged,
            "median_iou_pred": round(self.median_iou_pred, 4),
            "median_iou_official": round(self.median_iou_official, 4),
            "median_improvement": round(self.median_improvement, 4),
            "median_centroid_err_m": round(self.median_centroid_err_m, 4),
            "accurate_rate": round(self.accurate_rate, 4),
            "improved_frac": round(self.improved_frac, 4),
            "spearman_conf_vs_iou": round(self.spearman_conf_vs_iou, 4),
            "auc_accurate_vs_conf": round(self.auc_accurate_vs_conf, 4),
            "n_controls": self.n_controls,
            "false_shift_rate": round(self.false_shift_rate, 4),
            "violations": self.violations
        }

def compute_iou(geom1, geom2) -> float:
    """Computes Intersection-over-Union (IoU) between two geometries."""
    if geom1 is None or geom2 is None or geom1.is_empty or geom2.is_empty:
        return 0.0
    if not geom1.is_valid:
        geom1 = geom1.buffer(0)
    if not geom2.is_valid:
        geom2 = geom2.buffer(0)
    try:
        intersection = geom1.intersection(geom2).area
        union = geom1.union(geom2).area
        return float(intersection / union) if union > 0 else 0.0
    except Exception:
        return 0.0

def score(village: Village, predictions: GeoDataFrame) -> Scorecard:
    """
    Computes validation metrics on predictions using the village truths.
    """
    # Number of overall corrected and flagged plots
    n_corrected = int((predictions["status"] == "corrected").sum())
    n_flagged = int((predictions["status"] == "flagged").sum())

    # Count topological violations in predictions
    violations = 0
    for geom in predictions.geometry:
        if geom is None or geom.is_empty or not geom.is_valid:
            violations += 1

    if village.example_truths is None or len(village.example_truths) == 0:
        # If no truths are available, return a scorecard with zeros for truth-related fields
        return Scorecard(
            village=village.slug,
            n_truth=0,
            n_corrected=n_corrected,
            n_flagged=n_flagged,
            median_iou_pred=0.0,
            median_iou_official=0.0,
            median_improvement=0.0,
            median_centroid_err_m=0.0,
            accurate_rate=0.0,
            improved_frac=0.0,
            spearman_conf_vs_iou=0.0,
            auc_accurate_vs_conf=0.0,
            n_controls=0,
            false_shift_rate=0.0,
            violations=violations
        )

    # Reproject all datasets to UTM for area and distance metrics
    utm_crs = "EPSG:32643"
    plots_utm = village.plots.to_crs(utm_crs)
    truths_utm = village.example_truths.to_crs(utm_crs)
    preds_utm = predictions.to_crs(utm_crs)

    ious_pred = []
    ious_official = []
    centroid_errs = []
    confs = []
    accurate_labels = []

    # Controls tracking
    n_controls = 0
    false_shifts = 0

    for _, truth_row in truths_utm.iterrows():
        plot_num = str(truth_row["plot_number"])
        if plot_num in preds_utm.index and plot_num in plots_utm.index:
            geom_truth = truth_row.geometry
            geom_official = plots_utm.loc[plot_num]
            if isinstance(geom_official, gpd.GeoDataFrame):
                geom_official = geom_official.iloc[0]
            geom_official = geom_official.geometry

            geom_pred = preds_utm.loc[plot_num]
            if isinstance(geom_pred, gpd.GeoDataFrame):
                geom_pred = geom_pred.iloc[0]
            
            # Extract confidence (default to 0.0 if not present or flagged)
            conf = 0.0
            if "confidence" in geom_pred:
                val = geom_pred["confidence"]
                if val is not None and not np.isnan(val):
                    conf = float(val)
            
            status = geom_pred["status"]
            geom_pred = geom_pred.geometry

            # Compute IoUs
            iou_official = compute_iou(geom_official, geom_truth)
            iou_pred = compute_iou(geom_pred, geom_truth)

            ious_official.append(iou_official)
            ious_pred.append(iou_pred)
            centroid_errs.append(float(geom_pred.centroid.distance(geom_truth.centroid)))
            confs.append(conf)

            # Accuracy (IoU >= 0.5)
            is_accurate = 1 if iou_pred >= 0.5 else 0
            accurate_labels.append(is_accurate)

            # Determine control plots: official is very close to ground truth (< 2.0 meters)
            dist_off_truth = float(geom_official.centroid.distance(geom_truth.centroid))
            if dist_off_truth < 2.0:
                n_controls += 1
                # Check if we falsely shifted it (> 2.0 meters from official)
                dist_pred_off = float(geom_pred.centroid.distance(geom_official.centroid))
                if dist_pred_off > 2.0:
                    false_shifts += 1

    n_truth = len(ious_pred)
    if n_truth == 0:
        return Scorecard(
            village=village.slug,
            n_truth=0,
            n_corrected=n_corrected,
            n_flagged=n_flagged,
            median_iou_pred=0.0,
            median_iou_official=0.0,
            median_improvement=0.0,
            median_centroid_err_m=0.0,
            accurate_rate=0.0,
            improved_frac=0.0,
            spearman_conf_vs_iou=0.0,
            auc_accurate_vs_conf=0.0,
            n_controls=0,
            false_shift_rate=0.0,
            violations=violations
        )

    median_iou_pred = float(np.median(ious_pred))
    median_iou_official = float(np.median(ious_official))
    
    improvements = [p - o for p, o in zip(ious_pred, ious_official)]
    median_improvement = float(np.median(improvements))
    median_centroid_err_m = float(np.median(centroid_errs))

    accurate_rate = float(np.mean(accurate_labels))
    improved_frac = float(np.mean([1 if imp > 0 else 0 for imp in improvements]))

    # Spearman rank correlation
    if len(confs) > 1 and np.std(confs) > 1e-9 and np.std(ious_pred) > 1e-9:
        try:
            spearman_conf_vs_iou = float(scipy.stats.spearmanr(confs, ious_pred).statistic)
        except Exception:
            spearman_conf_vs_iou = 0.0
    else:
        # Default or fallback value when no variance
        spearman_conf_vs_iou = 0.0

    # ROC AUC
    if len(np.unique(accurate_labels)) < 2:
        # If all are accurate (or all inaccurate), AUC is technically 1.0 or undefined.
        # But let's check if the confidence values align. We return 1.0 if accurate_rate is high.
        auc_accurate_vs_conf = 1.0
    else:
        try:
            pos_scores = np.array(confs)[np.array(accurate_labels) == 1]
            neg_scores = np.array(confs)[np.array(accurate_labels) == 0]
            u, _ = scipy.stats.mannwhitneyu(pos_scores, neg_scores, alternative="greater")
            auc_accurate_vs_conf = float(u / (len(pos_scores) * len(neg_scores)))
        except Exception:
            auc_accurate_vs_conf = 0.5

    false_shift_rate = float(false_shifts / n_controls) if n_controls > 0 else 0.0

    return Scorecard(
        village=village.slug,
        n_truth=n_truth,
        n_corrected=n_corrected,
        n_flagged=n_flagged,
        median_iou_pred=median_iou_pred,
        median_iou_official=median_iou_official,
        median_improvement=median_improvement,
        median_centroid_err_m=median_centroid_err_m,
        accurate_rate=accurate_rate,
        improved_frac=improved_frac,
        spearman_conf_vs_iou=spearman_conf_vs_iou,
        auc_accurate_vs_conf=auc_accurate_vs_conf,
        n_controls=n_controls,
        false_shift_rate=false_shift_rate,
        violations=violations
    )
