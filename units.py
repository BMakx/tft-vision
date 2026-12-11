"""Znajduje bohaterów na planszy i ławce po paskach HP i rozpoznaje ich na wycinkach."""
import json

import cv2
import numpy as np
import onnxruntime

from data import DATA

MODEL, NAMES = DATA / "units.onnx", DATA / "units.json"
SIZE, GRAY = 128, (104, 116, 124)
# Niżej model zaczyna brać bohaterów, których nie zna, za znanych.
SURE = 0.7

# Obszar planszy i ławki, bez HUD-u. shortcut: współrzędne dla 1920x1080
BOARD = (330, 60, 1600, 860)
BENCH_Y = 660


def bars(image, low, high):
    """Środki pasków HP w podanym zakresie kolorów BGR: lista (x, y, szerokość)."""
    x1, y1, x2, y2 = BOARD
    mask = cv2.inRange(image[y1:y2, x1:x2], low, high)
    # Pasek jest pocięty pionowymi kreskami co kilkaset HP, sklejamy go w jedną całość.
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((1, 5), np.uint8))
    found = []
    for x, y, w, h, area in cv2.connectedComponentsWithStats(mask)[2][1:]:
        if 2 <= h <= 6 and 8 <= w <= 72 and area > 0.7 * w * h:
            found.append((int(x1 + x + w / 2), int(y1 + y), int(w)))
    return found


def find_units(image):
    """Boxy (x1, y1, x2, y2) Twoich jednostek, albo pusta lista podczas walki."""
    green = bars(image, (0, 170, 0), (110, 255, 110))
    red = bars(image, (0, 0, 120), (55, 60, 190))
    # Przed walką wszystkie paski są pełne. Czerwone też mogą być, bo potwory stoją na planszy już w fazie zakupów.
    # W pierwszej chwili walki też są pełne, ale paski ławki już zniknęły.
    if any(w < 61 for _, _, w in green + red) or (red and all(y < BENCH_Y for _, y, _ in green)):
        return []
    return [(x - 45, y + 6, x + 45, y + 106) for x, y, _ in green]


def strip(count):
    """Miejsce, które na wycinku zajmuje dana liczba itemów."""
    return 0, 0, round((9 + 26 * count) * SIZE / 100), round(36 * SIZE / 110)


def crop(image, box, items):
    """Wycinek bohatera z zasłoniętymi itemami, żeby model nie uczył się itemów zamiast postaci."""
    x, y, _, _ = box
    part = cv2.resize(image[max(y, 0) : y + 110, max(x - 5, 0) : x + 95], (SIZE, SIZE), interpolation=cv2.INTER_AREA)
    if items:
        x1, y1, x2, y2 = strip(items)
        cv2.rectangle(part, (x1, y1), (x2, y2), GRAY, -1)
    return part


def covered(part):
    """Czy wycinek zasłania dymek z opisem: ma ponad 45% ciemnych, szarych pikseli, a najciemniejsi bohaterowie do 24%."""
    body = part[40:].astype(int)
    return ((body.max(2) < 45) & (body.max(2) - body.min(2) < 22)).mean() > 0.35


class Recognizer:
    """Model z train.py. Działa na procesorze, żeby nie zabierać karty graficznej grze."""

    def __init__(self):
        self.names = json.loads(NAMES.read_text(encoding="utf8"))
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 1
        self.session = onnxruntime.InferenceSession(MODEL, options, providers=["CPUExecutionProvider"])

    def __call__(self, crops):
        """Nazwa bohatera na każdym wycinku albo None, gdy model nie jest pewny lub go nie widać."""
        if not crops:
            return []
        images = np.stack(crops)[:, :, :, ::-1].astype(np.float32) / 255
        images = (images - np.float32([0.485, 0.456, 0.406])) / np.float32([0.229, 0.224, 0.225])
        chances = self.session.run(None, {"images": images.transpose(0, 3, 1, 2)})[0]
        return [
            self.names[row.argmax()] if row.max() >= SURE and not covered(part) else None for row, part in zip(chances, crops)
        ]
