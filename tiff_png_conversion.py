import os
import glob
import shutil
import subprocess
import numpy as np
import rasterio
from rasterio.enums import Resampling
from PIL import Image

# -----------------------------------------------------------------------------
# CONFIGURATION
# -----------------------------------------------------------------------------
INPUT_DIR = r"Z:\OCC_Map_Maker\HARAMP2024_orthomosaics"
LOCAL_PNG_DIR = os.path.join(INPUT_DIR, "Orthomosaic_DEM_png")
GCS_DEST_URI = ("gs://nmfs-dev-uc1-pifsc/Optical/PHOTOMOSAIC (1)/HARAMP/fixed_sites_orthos_png/"
)

# Max pixel dimension (width or height) for fast browser previews (~1-3 MB per PNG)
MAX_DIM = 6144


def convert_tifs_to_pngs():
    os.makedirs(LOCAL_PNG_DIR, exist_ok=True)
    tif_files = sorted(glob.glob(os.path.join(INPUT_DIR, "*.tif")))

    if not tif_files:
        print(f"No .tif files found in {INPUT_DIR}")
        return []

    print(f"Found {len(tif_files)} .tif files. Starting conversion...\n")
    created_files = []

    for tif_path in tif_files:
        # Keep exact original stem and change extension to .png
        # e.g., OCC-FFS-002_mos.tif -> OCC-FFS-002_mos.png
        stem = os.path.splitext(os.path.basename(tif_path))[0]
        out_filename = f"{stem}.png"
        out_path = os.path.join(LOCAL_PNG_DIR, out_filename)

        print(f"Converting {os.path.basename(tif_path)} -> {out_filename} ...")

        with rasterio.open(tif_path) as src:
            scale = min(MAX_DIM / src.width, MAX_DIM / src.height, 1.0)
            new_w = max(1, int(src.width * scale))
            new_h = max(1, int(src.height * scale))

            # Preserve alpha transparency if 4 bands exist, otherwise use RGB
            bands = [1, 2, 3, 4] if src.count >= 4 else [1, 2, 3]
            data = src.read(
                bands,
                out_shape=(len(bands), new_h, new_w),
                resampling=Resampling.bilinear,
            )

            # Handle non-8-bit rasters cleanly if any exist
            if data.dtype != np.uint8:
                max_val = np.nanmax(data)
                if max_val > 0:
                    data = (data / max_val * 255).clip(0, 255).astype(np.uint8)
                else:
                    data = data.astype(np.uint8)

            img_array = np.transpose(data, (1, 2, 0))
            mode = "RGBA" if len(bands) == 4 else "RGB"
            Image.fromarray(img_array, mode=mode).save(out_path, optimize=True)
            created_files.append(out_path)
            print(f"  Saved ({new_w}x{new_h} px)")

    return created_files


def upload_to_gcs(png_files):
    if not png_files:
        return

    gsutil_bin = shutil.which("gsutil") or shutil.which("gsutil.cmd")
    if not gsutil_bin:
        raise RuntimeError(
            "gsutil was not found on your PATH. Make sure Google Cloud SDK is installed "
            "and VS Code has been restarted."
        )

    print(f"\nUploading {len(png_files)} PNGs to {GCS_DEST_URI} ...")
    cmd = [
        gsutil_bin,
        "-m",
        "-h", "Content-Type:image/png",
        "cp",
        os.path.join(LOCAL_PNG_DIR, "*.png"),
        GCS_DEST_URI,
    ]
    subprocess.run(cmd, check=True)
    print("\nUpload complete!")


if __name__ == "__main__":
    converted = convert_tifs_to_pngs()
    upload_to_gcs(converted)