"""Remove the face from a head MRI/CT: HD-BET brain mask, then quickshear.

HD-BET (Isensee et al. 2019, Apache-2.0) predicts the brain mask; quickshear
(Schimke & Hale 2011, BSD) removes everything on the face side of a plane fitted
under the mask's convex hull, so the brain is untouched. A side-by-side picture of
the head's profile (maximum-intensity projection from the side) before and after
goes with every result, because a defacing has to be looked at.
"""

# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any, cast

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import nibabel as nib
import numpy as np

_predictors: dict[str, Any] = {}


def _predictor(device: str) -> Any:
    """HD-BET's nnU-Net predictor, loaded once per process (weights baked into the image)."""
    if device not in _predictors:
        import torch  # pyright: ignore[reportMissingImports]  # deface extra, image only
        from HD_BET.hd_bet_prediction import get_hdbet_predictor  # pyright: ignore[reportMissingImports]

        _predictors[device] = get_hdbet_predictor(
            use_tta=False, device=torch.device(device), verbose=False
        )
    return _predictors[device]


def default_device() -> str:
    """``cuda`` when a GPU is visible, else ``cpu``."""
    try:
        import torch  # pyright: ignore[reportMissingImports]  # deface extra, image only

        return "cuda" if torch.cuda.is_available() else "cpu"
    except ImportError:
        return "cpu"


def brain_mask(image_path: Path, mask_path: Path, device: str) -> Path:
    """Write HD-BET's brain mask for *image_path* to *mask_path*."""
    from HD_BET.hd_bet_prediction import hdbet_predict  # pyright: ignore[reportMissingImports]

    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "bet.nii.gz"
        hdbet_predict(
            str(image_path),
            str(out),
            _predictor(device),
            keep_brain_mask=True,
            compute_brain_extracted_image=False,
        )
        produced = [p for p in Path(tmp).iterdir() if p.name.endswith(".nii.gz")]
        mask_file = next(
            (p for p in produced if "mask" in p.name), produced[0] if produced else None
        )
        if mask_file is None:
            raise RuntimeError("HD-BET produced no brain mask")
        mask_path.parent.mkdir(parents=True, exist_ok=True)
        os.replace(mask_file, mask_path)
    return mask_path


def _side_view(img: nib.Nifti1Image) -> tuple[np.ndarray, float]:
    """Maximum-intensity projection seen from the side: face left, top up.

    The image is brought to RAS first, so the projection runs left-right whatever
    the stored orientation; the aspect ratio keeps anisotropic voxels to scale.
    """
    ras = cast("nib.Nifti1Image", nib.as_closest_canonical(img))
    data = np.asanyarray(ras.dataobj, dtype=np.float32)
    mip = np.max(data, axis=0)  # (A-P, I-S)
    view = np.flipud(mip.T)[:, ::-1]  # rows: superior → inferior; columns: anterior → posterior
    zooms = cast("tuple[float, ...]", ras.header.get_zooms())
    return view, float(zooms[2]) / float(zooms[1])


def qc_picture(before: nib.Nifti1Image, after: nib.Nifti1Image, out_png: Path) -> Path:
    """Side views before and after defacing, side by side."""
    a, aspect = _side_view(before)
    b, _ = _side_view(after)
    vmax = float(np.percentile(a[a > 0], 99.5)) if np.any(a > 0) else 1.0
    fig, axes = plt.subplots(1, 2, figsize=(9, 5))
    for ax, data, title in ((axes[0], a, "before"), (axes[1], b, "after defacing")):
        ax.imshow(data, cmap="gray", vmin=0, vmax=vmax, aspect=aspect)
        ax.set_title(title)
        ax.axis("off")
    fig.suptitle("Side view (maximum intensity): face to the left")
    fig.tight_layout()
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_png, dpi=110)
    plt.close(fig)
    return out_png


def _cross2d(a: Any, b: Any) -> Any:
    """Z component of the cross product of 2D vectors (what quickshear needs)."""
    a, b = np.asarray(a), np.asarray(b)
    return a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0]


def _quickshear(img: nib.Nifti1Image, mask: nib.Nifti1Image, buff: int) -> nib.Nifti1Image:
    """Quickshear 1.2 with numpy 2.

    Its convex-hull step calls ``numpy.cross`` on 2D vectors, which numpy 2
    refuses; the module's ``np`` is swapped for the duration of the call for one
    whose ``cross`` handles 2D vectors, and nothing else changes.
    """
    import types

    import quickshear as qs  # pyright: ignore[reportMissingImports]

    shim = types.SimpleNamespace(**{k: getattr(np, k) for k in dir(np) if not k.startswith("__")})
    shim.cross = _cross2d
    original = qs.np
    qs.np = shim  # pyright: ignore[reportAttributeAccessIssue]
    try:
        return cast("nib.Nifti1Image", qs.quickshear(img, mask, buff=buff))
    finally:
        qs.np = original


def deface_image(
    image_path: Path,
    output_path: Path,
    *,
    mask_path: Path | None = None,
    buffer_voxels: int = 10,
    device: str | None = None,
    qc_png: Path | None = None,
) -> dict[str, Any]:
    """Deface one 3D head image; returns paths and how much of the head was removed."""
    img = cast("nib.Nifti1Image", nib.load(image_path))
    if len(img.shape) != 3:
        raise ValueError(f"expected a 3D image, got shape {img.shape}")
    work = Path(tempfile.mkdtemp(prefix="deface-"))
    try:
        mask_file = mask_path or brain_mask(
            image_path, work / "mask.nii.gz", device or default_device()
        )
        mask_img = cast("nib.Nifti1Image", nib.load(mask_file))
        same_grid = mask_img.shape == img.shape and np.allclose(
            np.asarray(mask_img.affine), np.asarray(img.affine), atol=1e-3
        )
        if not same_grid:
            raise ValueError("the brain mask is not on the image's grid")
        defaced = _quickshear(img, mask_img, buffer_voxels)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        nib.save(defaced, output_path)
        before = np.asanyarray(img.dataobj)
        after = np.asanyarray(defaced.dataobj)
        removed = int(np.count_nonzero((before != 0) & (after == 0)))
        nonzero = int(np.count_nonzero(before))
        brain = np.asanyarray(mask_img.dataobj) > 0
        brain_kept = float(np.mean(after[brain] == before[brain])) if brain.any() else 1.0
        png = qc_picture(img, defaced, qc_png) if qc_png is not None else None
        return {
            "output_path": str(output_path),
            "qc_png": str(png) if png else None,
            "removed_fraction": round(removed / nonzero, 4) if nonzero else 0.0,
            "brain_voxels_unchanged": round(brain_kept, 4),
        }
    finally:
        for p in work.iterdir():
            p.unlink()
        work.rmdir()
