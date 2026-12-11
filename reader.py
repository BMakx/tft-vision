"""Czyta stan gry ze zrzutu ekranu: etap, level, złoto, sklep, traity, itemy oraz Twoich bohaterów."""
import difflib
import logging
import re

import cv2
import numpy as np
from rapidocr import RapidOCR

from data import DATA
from units import BENCH_Y, MODEL, Recognizer, crop, find_units

# shortcut: współrzędne dla 1920x1080 i domyślnej skali HUD, przy innej rozdzielczości trzeba je przeskalować
LEVEL = (340, 882, 412, 910)
GOLD = (1012, 884, 1065, 913)
# W etapie 1 numer rundy stoi bardziej w prawo, bo rund jest mniej.
STAGES = [(755, 4, 815, 32), (800, 4, 860, 32)]
SHOP_X, SHOP_STEP = 551, 202
TRAIT_Y, TRAIT_STEP, TRAIT_ROWS = 264, 53, 9
TRAIT_MORE = (68, 744, 106, 774)
ITEM_Y, ITEM_STEP, ITEM_SLOTS = 260, 54, 10

logging.disable(logging.INFO)


def plain(text):
    # OCR myli duże I z małym l, więc oba sprowadzamy do tego samego znaku.
    return re.sub(r"[^a-z0-9&/]", "", text.lower()).replace("i", "l")


class Reader:
    def __init__(self, game):
        # Jeden wątek: odczyt trwa 0,3 s dłużej, ale nie zabiera procesora grze.
        self.ocr = RapidOCR(params={"EngineConfig.onnxruntime.intra_op_num_threads": 1})
        cv2.setNumThreads(1)
        self.champions = {plain(c["name"]): c["name"] for c in game["champions"].values() if c["traits"]}
        self.champions["akall"] = "Akali"
        # Bez wytrenowanego modelu reszta odczytu działa normalnie.
        self.recognize = Recognizer() if MODEL.exists() else lambda crops: [None] * len(crops)
        self.traits = {plain(t): t for t in game["traits"]}
        self.icons, self.worn_icons = {}, {}
        for path in (DATA / "items").glob("*.png"):
            icon = cv2.imread(str(path))
            # Jednolita ikona (zaślepka) pasowałaby do wszystkiego.
            if icon.std() < 8:
                continue
            self.icons[path.stem] = cv2.resize(icon, (38, 38), interpolation=cv2.INTER_AREA)[5:33, 5:33]
            # Artefakty i radianty mają w grze grubszą ramkę, więc ich obrazek jest mniejszy.
            self.worn_icons[path.stem] = [cv2.resize(icon, (n, n), interpolation=cv2.INTER_AREA)[2:-2, 2:-2] for n in (24, 20)]

    def text(self, image, box):
        x1, y1, x2, y2 = box
        result = self.ocr(image[y1:y2, x1:x2], use_det=False, use_cls=False, use_rec=True)
        return result.txts[0] if result.txts else ""

    def number(self, image, box):
        digits = re.findall(r"\d+", self.text(image, box))
        return int(digits[-1]) if digits else None

    def level(self, image):
        # Bez napisu "Lvl." to cyfra z dymka albo tła karuzeli, a nie level.
        found = re.match(r"Lvl\D*(\d+)", self.text(image, LEVEL))
        return int(found[1]) if found else None

    def stage(self, image):
        found = (re.fullmatch(r"\d-\d", self.text(image, box)) for box in STAGES)
        return next((m[0] for m in found if m), None)

    def match(self, text, names):
        found = difflib.get_close_matches(plain(text), names, 1, 0.75)
        return names[found[0]] if found else None

    def shop(self, image):
        cards = []
        for i in range(5):
            x = SHOP_X + SHOP_STEP * i
            name = self.match(self.text(image, (x, 1044, x + 145, 1074)), self.champions)
            if name == "Akali":
                traits = [self.text(image, (x + 30, y, x + 180, y + 24)) for y in (961, 987, 1013)]
                name = "Akali K/DA" if "K/DA" in traits else "Akali True Damage"
            cards.append(name)
        return cards

    def trait_counts(self, image):
        """Zwraca liczniki i informację, czy widać całą listę (dymek itemu lub "3+" mogą coś ukrywać)."""
        counts, last = {}, -1
        for i in range(TRAIT_ROWS):
            y = TRAIT_Y + TRAIT_STEP * i
            trait = self.match(re.sub(r"^\d+\s*", "", self.text(image, (108, y, 300, y + 26))), self.traits)
            if not trait:
                continue
            last = i
            # Nieaktywny trait ma "1/2" pod nazwą (OCR czasem czyta "112"), aktywny osobną cyfrę po lewej.
            inactive = re.fullmatch(r"(\d)[/1]\d", self.text(image, (108, y + 19, 160, y + 41)))
            count = inactive[1] if inactive else self.text(image, (110, y + 8, 131, y + 32)).replace("I", "1")
            counts[trait] = int(count) if count.isdecimal() else None
        complete = len(counts) == last + 1 and "+" not in self.text(image, TRAIT_MORE)
        return counts, complete

    def item(self, slot, icons):
        scores = {k: cv2.matchTemplate(slot, icon, cv2.TM_CCOEFF_NORMED).max() for k, icon in icons.items()}
        best = max(scores, key=scores.get)
        return best if scores[best] > 0.8 else None

    def items(self, image):
        found = []
        for i in range(ITEM_SLOTS):
            y = ITEM_Y + ITEM_STEP * i
            slot = image[y : y + 47, 9:56]
            if slot[10:37, 10:37].std() < 8:
                continue
            if item := self.item(slot, self.icons):
                found.append(item)
        return found

    def worn_by(self, image, box):
        """Itemy bohatera z podanego boxa."""
        x, y, _, _ = box
        return [item for i in range(3) if (item := self.worn(image, x + 16 + 26 * i, y + 17))]

    def worn(self, image, x, y):
        """Item o środku ikony w (x, y), z luzem 2 px. Szukanie po większym polu myliło itemy z tłem."""
        scores = {}
        for name, icons in self.worn_icons.items():
            for icon in icons:
                n = len(icon) // 2 + 2
                score = cv2.matchTemplate(image[y - n : y + n, x - n : x + n], icon, cv2.TM_CCOEFF_NORMED).max()
                scores[name] = max(score, scores.get(name, 0))
        best = max(scores, key=scores.get)
        return best if scores[best] > 0.71 else None

    def heroes(self, image, boxes):
        """Para (nazwa albo None, itemy) dla każdego boxa."""
        items = [self.worn_by(image, box) for box in boxes]
        return list(zip(self.recognize([crop(image, box, len(worn)) for box, worn in zip(boxes, items)]), items))

    def units(self, image):
        """Twoi bohaterowie: najpierw plansza, potem ławka. None, gdy ich nie widać (np. walka)."""
        boxes = sorted(find_units(image), key=lambda box: (box[1] > BENCH_Y, box[0]))
        # Przy przejściu do walki plansza znika wcześniej niż ławka bohaterów.
        if all(y > BENCH_Y for _, y, _, _ in boxes):
            return None
        heroes = zip(self.heroes(image, boxes), boxes)
        return [{"name": name, "items": items, "bench": box[1] > BENCH_Y} for (name, items), box in heroes]

    def read(self, image):
        """image: obraz BGR (numpy) 1920x1080."""
        traits, complete = self.trait_counts(image)
        return {
            "stage": self.stage(image),
            "level": self.level(image),
            "gold": self.number(image, GOLD),
            "shop": self.shop(image),
            "traits": traits,
            "traits_complete": complete,
            "items": self.items(image),
            "units": self.units(image),
        }


def load_image(path):
    # cv2.imread nie radzi sobie ze ścieżkami z polskimi znakami.
    return cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
