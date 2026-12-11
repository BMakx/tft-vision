import ctypes
import time
import winsound
from datetime import datetime
from pathlib import Path

from PIL import ImageGrab

K = 0x4B
folder = Path(__file__).parent / "screens" / "areny"
folder.mkdir(parents=True, exist_ok=True)

print(f"K robi zrzut do {folder}, Ctrl+C kończy")
held = False
try:
    while True:
        down = bool(ctypes.windll.user32.GetAsyncKeyState(K) & 0x8000)
        if down and not held:
            path = folder / f"{datetime.now():%Y-%m-%d_%H-%M-%S-%f}.jpg"
            ImageGrab.grab().save(path, quality=95)
            winsound.MessageBeep()  # w grze nie widać konsoli
            print(path.name)
        held = down
        time.sleep(0.02)
except KeyboardInterrupt:
    print("Koniec")
