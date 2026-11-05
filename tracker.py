"""Run ByteTrack on a small, single-sequence image folder."""
import argparse
import re
from pathlib import Path

import cv2
from ultralytics import YOLO


IMAGE_SUFFIXES = {".bmp", ".jpeg", ".jpg", ".png", ".tif", ".tiff"}
PROJECT_DIR = Path(__file__).resolve().parent

# Change WEIGHTS if your trained model is stored elsewhere.
SOURCE = Path(r"C:\dev\SENTINEL\sentinel_pseudoJULIEN_v3\images\test")
SEQUENCE_PREFIX = "MOT17_MOT17-02-SDP"
WEIGHTS = Path(r"C:\Users\anlep\Downloads\best (1).pt")
CLASSES = [0]
MAX_FRAMES = 100
TRACKER = "bytetrack.yaml"
OUTPUT = PROJECT_DIR / "runs" / "track_test" / "track.txt"
DEVICE = None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Teste YOLO + ByteTrack sur une séquence d'images."
    )
    parser.add_argument(
        "--source",
        type=Path,
        default=SOURCE,
        help="Dossier contenant les images d'une séquence, ou plusieurs séquences à filtrer avec --prefix.",
    )
    parser.add_argument(
        "--weights",
        type=Path,
        default=WEIGHTS,
        help="Poids YOLO (.pt).",
    )
    parser.add_argument(
        "--prefix",
        default=SEQUENCE_PREFIX,
        help="Préfixe de séquence à sélectionner, p. ex. CityFlow_S01_c003.",
    )
    parser.add_argument(
        "--max-frames",
        type=int,
        default=MAX_FRAMES,
        help="Nombre maximum d'images à traiter (défaut : 100 ; 0 = toutes).",
    )
    parser.add_argument(
        "--classes",
        type=int,
        nargs="+",
        default=CLASSES,
        help="Indices de classes à suivre, p. ex. 0 1 pour votre modèle Sentinel.",
    )
    parser.add_argument(
        "--tracker",
        default=TRACKER,
        help="Configuration Ultralytics du tracker (défaut : bytetrack.yaml).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=OUTPUT,
        help="Fichier de sortie au format MOT Challenge.",
    )
    parser.add_argument(
        "--device",
        default=DEVICE,
        help="Périphérique Ultralytics, p. ex. cpu ou 0. Par défaut : détection automatique.",
    )
    args = parser.parse_args()
    if args.max_frames < 0:
        parser.error("--max-frames doit être positif ou égal à 0.")
    return args


def collect_frames(source: Path, prefix: str | None, max_frames: int) -> list[Path]:
    if not source.is_dir():
        raise FileNotFoundError(f"Le dossier d'images n'existe pas : {source}")

    frames = sorted(
        path for path in source.iterdir()
        if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES
    )
    if prefix:
        frames = [path for path in frames if path.stem.startswith(prefix)]
    elif frames:
        sequence_prefixes = {
            re.sub(r"_\d+$", "", path.stem)
            for path in frames
        }
        if len(sequence_prefixes) > 1:
            examples = ", ".join(sorted(sequence_prefixes)[:5])
            raise ValueError(
                f"{source} contient plusieurs séquences ({examples}, ...). "
                "Précise --prefix pour n'en traiter qu'une."
            )

    if not frames:
        raise FileNotFoundError(
            f"Aucune image trouvée dans {source}"
            + (f" pour le préfixe {prefix!r}." if prefix else ".")
        )
    return frames[:max_frames] if max_frames else frames


def frame_number(path: Path, fallback: int) -> int:
    match = re.search(r"(\d+)$", path.stem)
    return int(match.group(1)) if match else fallback


def write_mot_line(
    frame_idx: int,
    track_id: int,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    confidence: float,
) -> str:
    """Format one MOT Challenge row (1-based frame, pixel xywh, 10 fields)."""
    return (
        f"{frame_idx},{track_id},{x1:.2f},{y1:.2f},"
        f"{x2 - x1:.2f},{y2 - y1:.2f},{confidence:.6f},-1,-1,-1"
    )


def run() -> None:
    args = parse_args()
    if not args.weights.is_file():
        raise FileNotFoundError(f"Poids du modèle introuvables : {args.weights}")

    frames = collect_frames(args.source, args.prefix, args.max_frames)
    print(f"{len(frames)} images sélectionnées depuis {args.source}")
    model = YOLO(str(args.weights))

    args.output.parent.mkdir(parents=True, exist_ok=True)
    visual_dir = args.output.parent / "frames"
    visual_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    visual_frames = []
    for fallback_idx, image_path in enumerate(frames, start=1):
        results = model.track(
            source=str(image_path),
            tracker=args.tracker,
            persist=True,
            classes=args.classes,
            device=args.device,
            verbose=False,
        )
        if not results:
            continue

        result = results[0]
        boxes = result.boxes
        image_idx = frame_number(image_path, fallback_idx)
        tracked_boxes = []
        if boxes is not None and boxes.id is not None:
            xyxy = boxes.xyxy.cpu().tolist()
            ids = boxes.id.int().cpu().tolist()
            confidences = boxes.conf.cpu().tolist()
            for box, track_id, confidence in zip(xyxy, ids, confidences):
                rows.append(write_mot_line(image_idx, track_id, *box, confidence))
                tracked_boxes.append((box, track_id))
        visual_frames.append((image_path, tracked_boxes))

    args.output.write_text("\n".join(rows) + ("\n" if rows else ""), encoding="utf-8")
    for image_path, tracked_boxes in visual_frames:
        image = cv2.imread(str(image_path))
        if image is None:
            raise OSError(f"Impossible de relire l'image : {image_path}")
        for box, track_id in tracked_boxes:
            x1, y1, x2, y2 = (int(round(value)) for value in box)
            cv2.rectangle(image, (x1, y1), (x2, y2), (0, 220, 240), 3)
            cv2.putText(
                image,
                f"ID {track_id}",
                (x1, max(y1 - 10, 25)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.8,
                (0, 220, 240),
                2,
            )
        visual_path = visual_dir / image_path.name
        if not cv2.imwrite(str(visual_path), image):
            raise OSError(f"Impossible d'enregistrer l'image annotée : {visual_path}")

    print(f"Résultat MOT : {args.output}")
    print(f"Images annotées (toutes les boîtes et IDs) : {visual_dir}")
    print(f"Boîtes suivies écrites : {len(rows)}")


if __name__ == "__main__":
    run()
