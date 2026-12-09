import argparse
import csv
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image


BASE_DIR = Path(__file__).resolve().parents[1]
DEFAULT_INDEX = BASE_DIR / "_data" / "2024_site_orthomosaic_index.csv"
GCS_ORTHO_ROOT = (
    "gs://nmfs_odp_pifsc/PIFSC/ESD/ARP/Fixed_Sites_Projects/"
    "occ_map_maker/HARAMP24/Orthomosaic_DEM"
)
GCS_PREVIEW_ROOT = f"{GCS_ORTHO_ROOT}/previews"
PREVIEW_SIZE = (2400, 2400)
GCLOUD = shutil.which("gcloud.cmd") or shutil.which("gcloud")


def run_gcloud(*args, capture_output=False):
    if not GCLOUD:
        raise RuntimeError(
            "Could not find gcloud. Install the Google Cloud SDK and ensure "
            "gcloud is on PATH."
        )

    command = [GCLOUD, *args]
    if GCLOUD.lower().endswith((".cmd", ".bat")):
        command = [
            shutil.which("cmd.exe") or "cmd.exe",
            "/d",
            "/c",
            "call",
            *command,
        ]
    return subprocess.run(
        command,
        capture_output=capture_output,
        text=True,
        check=False,
    )


def gcloud_copy(source, destination, no_clobber=False):
    args = ["storage", "cp"]
    if no_clobber:
        args.append("--no-clobber")
    result = run_gcloud(*args, source, str(destination), capture_output=True)
    if result.returncode:
        message = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(f"gcloud storage cp failed: {message}")


def read_orthomosaics(index_path, requested_site):
    if not index_path.is_file():
        raise FileNotFoundError(f"Orthomosaic index not found: {index_path}")

    rows = []
    with index_path.open(newline="", encoding="utf-8-sig") as index_file:
        for row in csv.DictReader(index_file):
            site_id = (row.get("OCC_SITEID") or "").strip().upper()
            filename = (row.get("ORTHO_FILENAME") or "").strip()
            if not site_id or not filename or Path(filename).name != filename:
                continue
            if requested_site and site_id != requested_site:
                continue
            rows.append((site_id, filename))

    if requested_site and not rows:
        raise ValueError(f"No orthomosaic is indexed for site {requested_site}.")
    if not rows:
        raise ValueError("No valid orthomosaics were found in the index.")
    return rows


def create_preview(source_path, preview_path):
    Image.MAX_IMAGE_PIXELS = None
    with Image.open(source_path) as image:
        image.thumbnail(PREVIEW_SIZE, Image.Resampling.LANCZOS)
        image.convert("RGB").save(preview_path, format="PNG", optimize=True)


def main():
    parser = argparse.ArgumentParser(
        description="Convert GCS orthomosaic TIFFs to PNG previews and upload them."
    )
    parser.add_argument("--index", type=Path, default=DEFAULT_INDEX)
    parser.add_argument("--site-id", help="Process one site first as a test.")
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Replace preview PNGs that already exist in GCS.",
    )
    args = parser.parse_args()
    requested_site = args.site_id.strip().upper() if args.site_id else None

    try:
        rows = read_orthomosaics(args.index, requested_site)
        with tempfile.TemporaryDirectory(prefix="orthomosaic-previews-") as temp_dir:
            temp_path = Path(temp_dir)
            upload_plan = []

            for site_id, filename in rows:
                source_path = temp_path / filename
                preview_path = temp_path / f"{site_id}.png"
                source_uri = f"{GCS_ORTHO_ROOT}/{filename}"

                print(f"Downloading {filename} from GCS...")
                gcloud_copy(source_uri, source_path)
                print(f"Creating preview for {site_id}...")
                create_preview(source_path, preview_path)
                source_path.unlink()
                upload_plan.append(
                    (preview_path, f"{GCS_PREVIEW_ROOT}/{site_id}.png")
                )

            print("PNG previews ready to upload:")
            for _, destination in upload_plan:
                print(f"  {destination}")

            if input("Type UPLOAD to write these previews to GCS: ").strip() != "UPLOAD":
                print("Upload cancelled; no GCS objects were changed.")
                return 0

            for preview_path, destination in upload_plan:
                print(f"Uploading {preview_path.name}...")
                gcloud_copy(
                    str(preview_path),
                    destination,
                    no_clobber=not args.overwrite,
                )

        print(f"Uploaded {len(upload_plan)} preview(s) to {GCS_PREVIEW_ROOT}.")
        return 0
    except (OSError, RuntimeError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())