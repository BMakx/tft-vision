"""Oznaczanie bohaterów na zrzutach. Boxy znajdują się same, Ty podajesz nazwy.

Wynik: labels/<zrzut>.txt w formacie YOLO i labels/classes.txt z nazwami klas.
"""
import json
import tkinter as tk
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageTk

import data
from reader import Reader, load_image
from units import BOARD, NAMES, find_units

ROOT = Path(__file__).parent
LABELS = ROOT / "labels"
CLASSES, SKIPPED = LABELS / "classes.txt", LABELS / "skipped.txt"
SCALE = 0.9
SIMILAR = 0.3  # powyżej tej odległości podpowiedzi bywały błędne

HELP = """Wpisz początek nazwy i Enter
Żółte = podpowiedź, sprawdź ją
Klik w box = wybór
Przeciągnięcie = nowy box
Prawy klik = usunięcie boxa
Enter bez tekstu = zapis (gdy wszystko nazwane)"""


def read_lines(path):
    return path.read_text(encoding="utf8").splitlines() if path.exists() else []


def load_classes(names):
    """Numer klasy to numer linii, więc nowe nazwy dopisujemy tylko na końcu."""
    classes = read_lines(CLASSES)
    classes += sorted(set(names) - set(classes))
    CLASSES.write_text("\n".join(classes) + "\n", encoding="utf8")
    return classes


def to_yolo(boxes, classes, width, height):
    return "".join(
        f"{classes.index(name)} {(x1 + x2) / 2 / width:.6f} {(y1 + y2) / 2 / height:.6f} "
        f"{(x2 - x1) / width:.6f} {(y2 - y1) / height:.6f}\n"
        for (x1, y1, x2, y2), name in boxes
    )


def from_yolo(text, classes, width, height):
    boxes = []
    for line in text.splitlines():
        index, cx, cy, w, h = line.split()
        cx, w, cy, h = float(cx) * width, float(w) * width, float(cy) * height, float(h) * height
        corners = (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
        boxes.append((tuple(round(v) for v in corners), classes[int(index)]))
    return boxes


def look(image, box):
    """Histogram kolorów ze środka boxa, bez paska itemów u góry."""
    x1, y1, x2, y2 = box
    crop = cv2.resize(image[y1:y2, x1:x2], (90, 100))[18:, 20:70]
    hist = cv2.calcHist([cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)], [0, 1, 2], None, [12, 4, 4], [0, 180, 0, 256, 0, 256])
    return cv2.normalize(hist, None, 1, 0, cv2.NORM_L1)


def suggest(hist, known):
    """Nazwa najbardziej podobnego oznaczonego bohatera albo None."""
    scored = [(cv2.compareHist(hist, other, cv2.HISTCMP_BHATTACHARYYA), name) for other, name in known]
    distance, name = min(scored, default=(1, None))
    return name if distance < SIMILAR else None


class Labeler:
    def __init__(self, root):
        self.root = root
        LABELS.mkdir(exist_ok=True)
        game = data.load()
        self.classes = load_classes(c["name"] for c in game["champions"].values())
        self.reader = Reader(game)
        # Podobieństwo kolorów myliło bohaterów, więc podpowiada tylko tych, których model jeszcze nie zna.
        self.trained = set(json.loads(NAMES.read_text(encoding="utf8"))) if NAMES.exists() else set()
        self.known = []
        for path in LABELS.glob("*.txt"):
            shot = ROOT / "screens" / f"{path.stem}.jpg"
            if shot.exists():
                image = load_image(shot)
                height, width = image.shape[:2]
                for box, name in from_yolo(path.read_text(), self.classes, width, height):
                    if name not in self.trained:
                        self.known.append((look(image, box), name))

        root.title("Oznaczanie bohaterów")
        x1, y1, x2, y2 = BOARD
        self.canvas = tk.Canvas(root, width=(x2 - x1) * SCALE, height=(y2 - y1) * SCALE, bg="black", cursor="crosshair")
        self.canvas.pack(side="left")
        side = tk.Frame(root, padx=10)
        side.pack(side="right", fill="y")
        self.status = tk.Label(side, font=("Segoe UI", 11), justify="left", wraplength=240)
        self.status.pack(pady=8)
        self.preview = tk.Label(side)
        self.preview.pack()
        self.query = tk.StringVar()
        self.query.trace_add("write", lambda *_: self.filter())
        self.entry = tk.Entry(side, textvariable=self.query, font=("Segoe UI", 15))
        self.entry.pack(fill="x", pady=8)
        self.listbox = tk.Listbox(side, font=("Segoe UI", 12), height=12, exportselection=False)
        self.listbox.pack(fill="x")
        tk.Button(side, text="Zapisz i dalej", command=self.save).pack(fill="x", pady=(8, 2))
        tk.Button(side, text="Pomiń zrzut", command=self.skip).pack(fill="x")
        tk.Label(side, text=HELP, justify="left", fg="gray").pack(pady=10)

        self.entry.bind("<Return>", self.enter)
        self.listbox.bind("<Double-Button-1>", self.enter)
        self.canvas.bind("<ButtonPress-1>", self.press)
        self.canvas.bind("<ButtonRelease-1>", self.release)
        self.canvas.bind("<Button-3>", self.remove)
        self.filter()
        done = {p.stem for p in LABELS.glob("*.txt")} | set(read_lines(SKIPPED))
        self.queue = iter([p for p in sorted((ROOT / "screens").glob("*.jpg")) if p.stem not in done])
        self.next()

    def next(self):
        """Następny zrzut z fazy zakupów, którego jeszcze nie oznaczono."""
        self.shot = None
        for path in self.queue:
            image = load_image(path)
            # None: zrzut właśnie jest zapisywany przez screenshot.py.
            found = find_units(image) if image is not None else []
            if found:
                self.shot, self.image = path, image
                break
        if not self.shot:
            self.boxes, self.current = [], None
            self.canvas.delete("all")
            self.preview.config(image="")
            self.status.config(text="Koniec. Nie ma więcej zrzutów z fazy zakupów.")
            return
        # Box to [współrzędne, nazwa, czy to tylko podpowiedź].
        self.boxes = []
        found.sort(key=lambda b: (b[1] // 60, b[0]))
        for box, (name, _) in zip(found, self.reader.heroes(self.image, found)):
            name = name or suggest(look(self.image, box), self.known)
            self.boxes.append([box, name, name is not None])
        x1, y1, x2, y2 = BOARD
        board = Image.fromarray(cv2.cvtColor(self.image[y1:y2, x1:x2], cv2.COLOR_BGR2RGB))
        self.photo = ImageTk.PhotoImage(board.resize((int((x2 - x1) * SCALE), int((y2 - y1) * SCALE))))
        self.select_unnamed()

    def select_unnamed(self):
        self.current = next((i for i, b in enumerate(self.boxes) if not b[1]), None)
        self.draw()

    def draw(self):
        if not self.shot:
            return
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, image=self.photo, anchor="nw")
        for i, (box, name, guess) in enumerate(self.boxes):
            x1, y1, x2, y2 = ((v - BOARD[k % 2]) * SCALE for k, v in enumerate(box))
            color = "red" if not name else "yellow" if guess else "lime"
            self.canvas.create_rectangle(x1, y1, x2, y2, outline=color, width=4 if i == self.current else 2)
            if name:
                label = self.canvas.create_text(x1 + 3, y2 - 2, text=name, anchor="sw", fill=color, font=("Segoe UI", 10, "bold"))
                self.canvas.tag_lower(self.canvas.create_rectangle(self.canvas.bbox(label), fill="black"), label)
        if self.current is None:
            self.preview.config(image="")
        else:
            x1, y1, x2, y2 = self.boxes[self.current][0]
            crop = Image.fromarray(cv2.cvtColor(self.image[y1:y2, x1:x2], cv2.COLOR_BGR2RGB))
            self.zoom = ImageTk.PhotoImage(crop.resize((216, 240)))
            self.preview.config(image=self.zoom)
        missing = sum(not b[1] for b in self.boxes)
        self.status.config(text=f"{self.shot.stem}\nBohaterów: {len(self.boxes)}, bez nazwy: {missing}")
        self.entry.focus_set()

    def filter(self):
        text = self.query.get().lower()
        # Najpierw nazwy zaczynające się od wpisanego tekstu, potem zawierające go.
        hits = sorted((c for c in self.classes if text in c.lower()), key=lambda c: (not c.lower().startswith(text), c))
        self.listbox.delete(0, "end")
        self.listbox.insert("end", *hits)
        if hits:
            self.listbox.selection_set(0)

    def enter(self, event):
        chosen = self.listbox.curselection()
        if event.widget is self.entry and not self.query.get():
            self.save()
        elif chosen and self.current is not None:
            self.boxes[self.current][1:] = [self.listbox.get(chosen[0]), False]
            self.query.set("")
            self.select_unnamed()

    def at(self, event):
        x, y = event.x / SCALE + BOARD[0], event.y / SCALE + BOARD[1]
        hits = (i for i, (b, *_) in enumerate(self.boxes) if b[0] <= x <= b[2] and b[1] <= y <= b[3])
        return int(x), int(y), next(hits, None)

    def press(self, event):
        self.start = self.at(event)

    def release(self, event):
        if not self.shot:
            return
        x1, y1, hit = self.start
        x2, y2, _ = self.at(event)
        x2, y2 = min(max(x2, BOARD[0]), BOARD[2]), min(max(y2, BOARD[1]), BOARD[3])
        if abs(x2 - x1) > 20 and abs(y2 - y1) > 20:
            self.boxes.append([(min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)), None, False])
            hit = len(self.boxes) - 1
        self.current = hit
        self.draw()

    def remove(self, event):
        hit = self.at(event)[2]
        if hit is not None:
            del self.boxes[hit]
            self.select_unnamed()

    def save(self):
        if not self.shot:
            return
        if not self.boxes or any(not b[1] for b in self.boxes):
            # Nieoznaczony bohater uczyłby model, że go tam nie ma.
            self.status.config(text="Najpierw nazwij wszystkie czerwone boxy, usuń je albo pomiń zrzut.")
            return
        height, width = self.image.shape[:2]
        named = [(box, name) for box, name, _ in self.boxes]
        (LABELS / f"{self.shot.stem}.txt").write_text(to_yolo(named, self.classes, width, height))
        self.known += [(look(self.image, box), name) for box, name in named if name not in self.trained]
        self.next()

    def skip(self):
        if self.shot:
            with SKIPPED.open("a", encoding="utf8") as file:
                file.write(self.shot.stem + "\n")
            self.next()


if __name__ == "__main__":
    root = tk.Tk()
    Labeler(root)
    root.mainloop()
