import time
from datetime import datetime
from pathlib import Path

from PIL import ImageGrab

folder = Path(__file__).parent / "screens"
folder.mkdir(exist_ok=True)

print(f"Zapisuję do {folder}, Ctrl+C kończy")
try:
    while True:
        path = folder / f"{datetime.now():%Y-%m-%d_%H-%M-%S}.jpg"
        ImageGrab.grab().save(path, quality=95)
        print(path.name)
        time.sleep(20)
except KeyboardInterrupt:
    print("Koniec")
