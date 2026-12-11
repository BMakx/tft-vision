"""Uczy model rozpoznawać bohaterów na wycinkach z oznaczonych zrzutów.

uv run --group train python train.py
Bierze oznaczone zrzuty ze screens/, a gdy ich nie ma, gotowe wycinki z baza/.
Wynik: dataset/{train,val,test,unknown}/<bohater>/*.png oraz data/units.onnx i data/units.json
"""
import json
import random
import shutil
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
import torch
from PIL import Image, ImageDraw
from torch import nn
from torch.utils.data import DataLoader, WeightedRandomSampler
from torchvision import models, transforms
from torchvision.datasets import ImageFolder

from data import load
from label import CLASSES, LABELS, from_yolo, read_lines
from reader import Reader, load_image
from units import BOARD, GRAY, MODEL, NAMES, SIZE, Recognizer, covered, crop, strip

DATASET = Path(__file__).parent / "dataset"
# Wycinki bez nicków, wrzucone do repo.
SAMPLES = Path(__file__).parent / "baza"
MIN_EXAMPLES = 5
# Klasa pustej podłogi: przy teleporcie pasek HP już jest, a bohatera jeszcze nie widać.
NOBODY = "_nikt"
FLOORS = []
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
NORMALIZE = [transforms.ToTensor(), transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225])]


def cover_head(image):
    """Czasem zasłania głowę jak itemy, żeby model poznawał bohatera z itemami i bez."""
    if random.random() < 0.3:
        ImageDraw.Draw(image).rectangle(strip(random.randint(1, 3)), fill=GRAY[::-1])
    return image


def like_floor(part, floors):
    """Które piksele wycinka wyglądają jak to samo miejsce na każdym z pustych teł, także w cieniu bohatera."""
    part, floors = part.astype(np.float32), floors.astype(np.float32)
    light = ((part * floors).sum(-1) + 1) / ((floors * floors).sum(-1) + 1)
    return (np.abs(part - floors * light[..., None]).max(-1) < 14) & (light > 0.45) & (light < 1.3)


def silhouette(part, floors):
    """Maska postaci (0 albo 255): wszystko, co różni się od pustego tła, a gdy tła nie ma, wynik GrabCut."""
    small = like_floor(part[::4, ::4], floors[:, ::4, ::4])
    # Tło zgodne także w miejscu postaci nie jest puste: stoi na nim ten sam bohater.
    score = np.where(small[:, 8:25, 12:20].mean((1, 2)) < 0.8, small.mean((1, 2)), 0)
    # Tła są z różnych aren i etapów meczu, więc liczą się tylko trzy najbardziej zgodne.
    best = score.argsort()[-3:]
    floor = like_floor(part, floors[best]).any(0).astype(np.uint8)
    if score.max() > 0.35 and floor[30:100, 48:80].mean() < 0.8:
        figure = cv2.morphologyEx(1 - floor, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        figure = cv2.morphologyEx(figure, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    else:
        mask = np.full((SIZE, SIZE), cv2.GC_PR_BGD, np.uint8)
        mask[14:122, 24:104] = cv2.GC_PR_FGD
        mask[30:100, 48:80] = cv2.GC_FGD
        mask[:, :6] = mask[:, -6:] = mask[-4:] = cv2.GC_BGD
        cv2.grabCut(part, mask, None, np.zeros((1, 65)), np.zeros((1, 65)), 3, cv2.GC_INIT_WITH_MASK)
        figure = np.isin(mask, (cv2.GC_FGD, cv2.GC_PR_FGD)).astype(np.uint8)
    figure[:9] = 0  # pasek HP pochodzi z nowej podłogi
    return figure * 255


def swap_floor(image):
    """Podmienia podłogę, żeby model poznawał bohatera na arenie, której jeszcze nie widział."""
    colors = image.convert("RGB")
    if image.mode != "RGBA" or random.random() > 0.6:
        return colors
    figure = cv2.GaussianBlur(np.array(image)[:, :, 3].astype(np.float32) / 255, (3, 3), 0)[:, :, None]
    # Zbyt mała albo zbyt duża maska oznacza, że wycinanie się nie udało.
    if not 0.08 < figure.mean() < 0.75:
        return colors
    if random.random() < 0.5:
        floor = np.linspace(*np.random.randint(0, 256, (2, 3)), SIZE)[:, None]
    else:
        floor = np.array(Image.open(random.choice(FLOORS)))
    return Image.fromarray((np.array(colors) * figure + floor * (1 - figure)).astype(np.uint8))


TRAIN = transforms.Compose(
    [
        swap_floor,
        cover_head,
        transforms.RandomAffine(6, translate=(0.08, 0.08), scale=(0.85, 1.15)),
        transforms.RandomHorizontalFlip(),
        # Arena zmienia barwę w trakcie meczu, a to nie może mylić modelu.
        transforms.ColorJitter(0.3, 0.3, 0.3, 0.05),
        *NORMALIZE,
        transforms.RandomErasing(0.3, scale=(0.02, 0.15)),
    ]
)
EVAL = transforms.Compose(NORMALIZE)


def examples():
    """Lista (bohater, numer meczu, zrzut, box). Dłuższa przerwa w zrzutach oznacza nowy mecz."""
    classes, result, match, last = read_lines(CLASSES), [], 0, None
    for path in sorted(LABELS.glob("2*.txt")):
        time = datetime.strptime(path.stem, "%Y-%m-%d_%H-%M-%S")
        match += last is not None and (time - last).total_seconds() > 600
        last = time
        result += [(name, match, path.stem, box) for box, name in from_yolo(path.read_text(), classes, 1920, 1080)]
    return result


def split(rows, seed=0):
    """Przydziela przykłady do train/val/test/unknown.

    Bohater stojący w tym samym miejscu przez kilka zrzutów to prawie ten sam obrazek,
    więc cała taka grupa trafia do jednej części. Inaczej test byłby ściąganiem.
    """
    by_name = defaultdict(lambda: defaultdict(list))
    for row in rows:
        name, match, _, (x1, y1, *_) = row
        by_name[name][match, round(x1 / 20), round(y1 / 20)].append(row)
    parts = {"train": [], "val": [], "test": [], "unknown": []}
    for name, groups in sorted(by_name.items()):
        total = sum(map(len, groups.values()))
        if total < MIN_EXAMPLES:
            parts["unknown"] += sum(groups.values(), [])
            continue
        groups = list(groups.values())
        random.Random(f"{seed}{name}").shuffle(groups)
        # Największa grupa zawsze idzie do nauki, reszta po ok. 15% do val i test.
        groups.sort(key=len, reverse=True)
        taken = {"train": groups[0], "val": [], "test": []}
        for group in groups[1:][::-1]:
            part = next((p for p in ("test", "val") if len(taken[p]) + len(group) <= max(0.15 * total, 1)), "train")
            taken[part] = taken[part] + group
        for part, items in taken.items():
            parts[part] += items
    return parts


def write(parts):
    """Zapisuje wycinki do folderów, po jednym na bohatera. Te do nauki mają maskę postaci w kanale alfa."""
    shutil.rmtree(DATASET, ignore_errors=True)
    reader = Reader(load())
    names = {name for name, *_ in parts["train"]}
    screens, taken = LABELS.parent / "screens", defaultdict(list)
    for _, match, shot, box in sum(parts.values(), []):
        taken[match, shot].append(box)
    shots = {shot: load_image(screens / f"{shot}.jpg") for _, shot in taken}
    arenas = [load_image(path) for path in sorted((screens / "areny").glob("*.jpg"))]
    for part, rows in parts.items():
        # ImageFolder numeruje klasy po folderach, więc każda część musi mieć te same.
        for name in names if part != "unknown" else {name for name, *_ in rows}:
            (DATASET / part / folder(name)).mkdir(parents=True, exist_ok=True)
        for i, (name, match, shot, box) in enumerate(rows):
            items = len(reader.worn_by(shots[shot], box))
            picture = crop(shots[shot], box, items)
            if covered(picture):
                continue
            if part == "train":
                free = [shots[s] for (m, s), boxes in taken.items() if m == match and far(box, boxes)]
                figure = silhouette(crop(shots[shot], box, 0), np.stack([crop(image, box, 0) for image in free + arenas]))
                if items:
                    x1, y1, x2, y2 = strip(items)
                    figure[y1 : y2 + 1, x1 : x2 + 1] = 255
                picture = np.dstack([picture, figure])
            _, png = cv2.imencode(".png", picture)
            png.tofile(DATASET / part / folder(name) / f"{shot}_{i}.png")


def far(box, taken):
    """Czy w tym miejscu nie stoi żaden z podanych bohaterów."""
    return all(abs(box[0] - b[0]) > 110 or abs(box[1] - b[1]) > 125 for b in taken)


def write_floors(rows):
    """Wycinki pustej podłogi z paskiem HP u góry: z oznaczonych zrzutów z dala od bohaterów i z pustych aren."""
    chance = random.Random(0)
    boxes = defaultdict(list)
    for _, _, shot, box in rows:
        boxes[shot].append(box)
    screens, hp = LABELS.parent / "screens", []
    shots = [(screens / f"{shot}.jpg", taken, 2) for shot, taken in sorted(boxes.items())]
    shots += [(path, [], 6) for path in sorted((screens / "areny").glob("*.jpg"))]
    for n, (path, taken, count) in enumerate(shots):
        part = {0: "val", 1: "test"}.get(n % 7, "train") if taken else "train"
        (DATASET / part / NOBODY).mkdir(parents=True, exist_ok=True)
        image = load_image(path)
        if taken:
            hp.append(crop(image, taken[0], 0)[:9])
        # Na pustej arenie nie ma pasków HP, więc pasek pochodzi z innego zrzutu.
        bar = hp[-1] if taken else chance.choice(hp)
        spots = [(chance.randrange(BOARD[0] + 60, BOARD[2] - 160), chance.randrange(200, 700)) for _ in range(200)]
        free = [(x, y) for x, y in spots if far((x, y), taken)]
        for i, (x, y) in enumerate(free[:count]):
            picture = crop(image, (x, y, x + 90, y + 100), 0)
            picture[:9] = bar
            _, png = cv2.imencode(".png", picture)
            png.tofile(DATASET / part / NOBODY / f"{path.stem}_{i}.png")


def folder(name):
    return name.replace("/", "-")


def train(epochs=25):
    """Uczy model i zwraca go w wersji najlepszej na val."""
    torch.manual_seed(0)
    data = ImageFolder(DATASET / "train", TRAIN, loader=lambda path: Image.open(path).copy())
    FLOORS[:] = sorted((DATASET / "train" / NOBODY).glob("*.png"))
    counts = np.bincount(data.targets)
    # Rzadcy bohaterowie są losowani częściej, żeby model nie stawiał zawsze na popularnych.
    sampler = WeightedRandomSampler([1 / counts[t] for t in data.targets], max(len(data), 1500))
    loader = DataLoader(data, 64, sampler=sampler)
    model = models.resnet18(weights=models.ResNet18_Weights.DEFAULT)
    model.fc = nn.Linear(model.fc.in_features, len(data.classes))
    model.to(DEVICE)
    optimizer = torch.optim.AdamW(model.parameters(), 3e-4, weight_decay=0.05)
    schedule = torch.optim.lr_scheduler.OneCycleLR(optimizer, 1e-3, total_steps=epochs * len(loader))
    loss_function = nn.CrossEntropyLoss(label_smoothing=0.1)
    best = -1, None
    for epoch in range(epochs):
        model.train()
        for images, targets in loader:
            optimizer.zero_grad()
            loss = loss_function(model(images.to(DEVICE)), targets.to(DEVICE))
            loss.backward()
            optimizer.step()
            schedule.step()
        truth, guess, sure = predict(model, "val")
        # Przy remisie wygrywa model pewniejszy poprawnych odpowiedzi.
        score = (truth == guess).mean() + 0.01 * sure[truth == guess].mean()
        if score > best[0]:
            best = score, {k: v.cpu().clone() for k, v in model.state_dict().items()}
        print(f"epoka {epoch + 1}: strata {loss.item():.2f}, val {(truth == guess).mean():.1%}", flush=True)
    model.load_state_dict(best[1])
    return model, data.classes


@torch.no_grad()
def predict(model, part):
    """Zwraca (prawda, odpowiedź, pewność) dla każdego wycinka."""
    model.eval()
    rows = []
    for images, targets in DataLoader(ImageFolder(DATASET / part, EVAL, allow_empty=True), 128):
        sure, guess = model(images.to(DEVICE)).softmax(1).max(1)
        rows.append(np.stack([targets.numpy(), guess.cpu().numpy(), sure.cpu().numpy()]))
    truth, guess, sure = np.concatenate(rows, axis=1)
    return truth.astype(int), guess.astype(int), sure


def report(model, classes):
    truth, guess, sure = predict(model, "test")
    nobody = classes.index(NOBODY)
    hero = truth != nobody
    print(f"\nTEST: {(truth == guess)[hero].mean():.1%} z {hero.sum()} wycinków, {len(set(truth[hero]))} bohaterów")
    for t, g, s in zip(truth, guess, sure):
        if t != g:
            print(f"  {classes[t]} wzięty za {classes[g]} (pewność {s:.0%})")
    _, strange, strange_sure = predict(model, "unknown")
    for limit in (0.5, 0.6, 0.7, 0.8):
        named = (sure >= limit) & (guess != nobody)
        wrong = (strange_sure >= limit) & (strange != nobody)
        print(
            f"próg {limit:.0%}: nazywa {named[hero].mean():.0%}, trafia {(truth == guess)[hero & named].mean():.1%}, "
            f"nieznanych bierze za znanych {wrong.mean():.0%} z {len(wrong)}, pustą podłogę {named[~hero].mean():.0%} z {(~hero).sum()}"
        )


def save(model, classes):
    """Zapisuje model dla aplikacji i sprawdza, czy poza PyTorchem odpowiada tak samo."""
    # Foldery nie mogą mieć "/" w nazwie, a bohater Akali K/DA ma.
    names = {folder(name): name for name in read_lines(CLASSES)} | {NOBODY: None}
    NAMES.write_text(json.dumps([names[c] for c in classes], ensure_ascii=False), encoding="utf8")
    whole = nn.Sequential(model, nn.Softmax(1)).eval().cpu()
    sample = torch.zeros(1, 3, SIZE, SIZE)
    torch.onnx.export(
        whole, (sample,), MODEL, input_names=["images"], dynamic_shapes=({0: torch.export.Dim("batch")},), external_data=False
    )
    files = [path for path in sorted((DATASET / "test").glob("*/*.png")) if path.parent.name != NOBODY]
    answers = Recognizer()([load_image(path) for path in files])
    right = [a == names[path.parent.name] for a, path in zip(answers, files) if a]
    print(f"Zapisany model: nazywa {len(right) / len(files):.0%} testowych wycinków, trafia {np.mean(right):.1%}")


if __name__ == "__main__":
    if (LABELS.parent / "screens").exists():
        parts = split(examples())
        write(parts)
        write_floors(sum(parts.values(), []))
    else:
        shutil.copytree(SAMPLES, DATASET, dirs_exist_ok=True)
        # Git nie trzyma pustych folderów, a każda część musi mieć te same klasy.
        for name in (path.name for path in (SAMPLES / "train").iterdir()):
            for part in ("val", "test"):
                (DATASET / part / name).mkdir(parents=True, exist_ok=True)
    print({path.name: f"{len(list(path.glob('*/*.png')))} wycinków" for path in DATASET.iterdir()})
    model, classes = train()
    report(model, classes)
    save(model, classes)
