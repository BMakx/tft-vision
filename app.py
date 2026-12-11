"""Okno z podpowiedziami: czyta główny monitor i porównuje stan gry z wybranym compem."""
import ctypes
import queue
import threading
import tkinter as tk
from tkinter import ttk

import cv2
import numpy as np
from PIL import ImageGrab

import advice
import data
from chat import Chat, ChatError
from reader import Reader
from view import ACTION, BG, BODY, DIM, ERROR, FG, GAP, MARGIN, SURFACE, VERDICTS, View

TITLE, TEXT = ("Bahnschrift", -24, "bold"), ("Segoe UI", -16)


def new_match(before, now):
    """Numer rundy cofa się tylko wtedy, gdy zaczyna się kolejny mecz."""
    return bool(before and now and now < before)


class App:
    def __init__(self, root):
        self.root, self.game = root, data.load()
        self.state, self.error, self.best = None, None, None
        self.pressed, self.down, self.new_meta = threading.Event(), False, False
        root.title(f"tft-vision, patch {self.game['patch']}")
        root.geometry("640x1000")
        root.minsize(520, 500)
        root.configure(bg=BG)
        self.style()

        header = tk.Frame(root, bg=BG)
        header.pack(fill="x", padx=MARGIN, pady=(14, 10))
        self.names = [f"{c['tier']}  {c['name']}" for c in self.game["comps"]]
        self.choice = ttk.Combobox(header, values=self.names, state="readonly", font=TITLE, height=24)
        self.choice.current(0)
        self.choice.bind("<<ComboboxSelected>>", self.choose)

        self.chat_on = tk.BooleanVar()
        self.chat_button = tk.Checkbutton(
            header, text="Czat", variable=self.chat_on, command=self.toggle_chat, indicatoron=False, font=BODY, bd=0,
            padx=16, pady=8, bg=SURFACE, fg=FG, selectcolor=ACTION, activebackground=SURFACE, activeforeground=FG,
        )
        self.chat_button.pack(side="right", fill="y", padx=(GAP, 0))
        self.choice.pack(side="left", fill="x", expand=True)
        self.build_chat()

        self.view = View(root, self.game, self.pick)
        self.view.pack(fill="both", expand=True)

        threading.Thread(target=self.watch, daemon=True).start()
        threading.Thread(target=self.update_meta, daemon=True).start()
        self.refresh()
        self.mouse()

    def style(self):
        # Ciemny pasek tytułu Windows (DWMWA_USE_IMMERSIVE_DARK_MODE).
        self.root.update_idletasks()
        window = ctypes.windll.user32.GetParent(self.root.winfo_id())
        ctypes.windll.dwmapi.DwmSetWindowAttribute(window, 20, ctypes.byref(ctypes.c_int(1)), 4)

        style = ttk.Style(self.root)
        style.theme_use("clam")
        flat = dict.fromkeys(("bordercolor", "lightcolor", "darkcolor", "background", "fieldbackground"), SURFACE)
        style.configure("TCombobox", **flat, foreground=FG, arrowcolor=FG, arrowsize=18, padding=(10, 6))
        # Bez tego wybrana nazwa zostaje podświetlona jak zaznaczony tekst.
        same = {k: [("readonly", v)] for k, v in (("fieldbackground", SURFACE), ("selectbackground", SURFACE), ("selectforeground", FG))}
        style.map("TCombobox", **same, background=[("active", SURFACE)])
        style.configure("TScrollbar", **flat, troughcolor=BG, arrowcolor=DIM)
        options = {"background": SURFACE, "foreground": FG, "selectBackground": ACTION, "selectForeground": BG, "font": BODY}
        for name, value in options.items():
            self.root.option_add(f"*TCombobox*Listbox.{name}", value)

    def choose(self, _event):
        self.choice.selection_clear()
        self.view.yview_moveto(0)
        self.draw()

    def pick(self, comp):
        if comp:
            self.choice.current(self.game["comps"].index(comp))
        self.best = None
        self.view.yview_moveto(0)
        self.draw()

    def mouse(self):
        # Sam odczyt stanu bocznych przycisków (XBUTTON1 i 2), gra dostaje kliknięcie jak zwykle.
        down = any(ctypes.windll.user32.GetAsyncKeyState(button) & 0x8000 for button in (0x05, 0x06))
        if down and not self.down:
            self.pressed.set()
        self.down = down
        self.root.after(30, self.mouse)

    def build_chat(self):
        self.chat = Chat(self.game)
        self.pieces = queue.Queue()
        self.panel = tk.Frame(self.root, bg=SURFACE)
        row = tk.Frame(self.panel, bg=SURFACE)
        row.pack(side="bottom", fill="x", padx=MARGIN, pady=(0, 14))
        self.question = tk.Entry(
            row, font=TEXT, bg=BG, fg=FG, insertbackground=FG, disabledbackground=BG, disabledforeground=DIM, bd=0,
            highlightthickness=1, highlightbackground=DIM, highlightcolor=ACTION,
        )
        self.question.pack(side="left", fill="both", expand=True, ipady=7, ipadx=6)
        self.question.bind("<Return>", self.send)
        self.clear = tk.Button(
            row, text="Nowy mecz", command=self.clear_chat, font=BODY, bd=0, padx=14,
            bg=BG, fg=FG, activebackground=BG, activeforeground=ACTION, disabledforeground=DIM,
        )
        self.clear.pack(side="right", fill="y", padx=(GAP, 0))
        self.log = tk.Text(
            self.panel, bg=SURFACE, fg=FG, font=TEXT, bd=0, padx=MARGIN, pady=12, height=13, spacing2=3, wrap="word",
            state="disabled",
        )
        self.log.pack(fill="both", expand=True)
        self.log.tag_config("me", font=("Segoe UI", -16, "bold"), spacing1=10, spacing3=3)
        self.log.tag_config("error", foreground=ERROR)
        self.log.tag_config("hint", foreground=DIM)
        self.clear_chat()

    def toggle_chat(self):
        self.chat_button.config(fg=BG if self.chat_on.get() else FG)
        if self.chat_on.get():
            self.panel.pack(side="bottom", fill="x", before=self.view)
            self.question.focus_set()
        else:
            self.panel.pack_forget()

    def write(self, text, tag=None):
        self.log.config(state="normal")
        self.log.insert("end", text, tag)
        self.log.config(state="disabled")
        self.log.see("end")

    def clear_chat(self):
        self.chat.messages.clear()
        self.log.config(state="normal")
        self.log.delete("1.0", "end")
        self.write("Zapytaj o swoją sytuację. Haiku widzi wybrany comp, sklep, traity, itemy i Twoich bohaterów.", "hint")
        self.empty = True

    def situation(self):
        """Stan gry i rady z okna jako tekst dla czatu."""
        comp, state, game = self.game["comps"][self.choice.current()], self.state, self.game
        item = lambda item_id: game["items"][item_id]["name"]
        lines = [f"Wybrany comp: [{comp['tier']}] {comp['name']}"]
        if not state:
            return "\n".join(lines + ["Gry jeszcze nie widać na ekranie."])

        shop = zip(state["shop"], advice.shop_advice(state["shop"], comp, game))
        traits = advice.trait_progress(state["traits"], state["traits_complete"], comp, game)
        ready = advice.item_advice(state["items"], advice.worn(state["units"]), comp, game)
        units = "; ".join(
            f"{u['name'] or 'nierozpoznany'}{' (ławka)' if u['bench'] else ''}"
            + (f" z itemami {', '.join(map(item, u['items']))}" if u["items"] else "")
            for u in state["units"] or []
        )
        lines += [
            f"Etap {state['stage'] or '?'}, level {state['level']}, złoto {state['gold']}",
            "Sklep: " + ", ".join((card or "puste") + (f" ({VERDICTS[v]})" if v else "") for card, v in shop),
            "Traity compa (jest / cel): " + "; ".join(f"{t} {advice.trait_text(*rest)}" for t, *rest in traits),
            "Do złożenia teraz: "
            + ("; ".join(f"{item(i)} dla {game['champions'][u]['name']}" for i, _, u in ready) or "nic pod ten comp"),
            f"Moi bohaterowie: {units or ('?' if state['units'] is None else 'brak')}",
            "Wszystkie widoczne traity: "
            + (", ".join(f"{t} {'?' if n is None else n}" for t, n in state["traits"].items()) or "brak"),
            "Itemy na ławce: " + (", ".join(map(item, state["items"])) or "brak"),
        ]
        if not state["traits_complete"]:
            lines.append("Lista traitów jest niepełna, część zasłonięta.")
        return "\n".join(lines)

    def send(self, _event):
        question = self.question.get().strip()
        if not question or self.question["state"] == "disabled":
            return
        if self.empty:
            self.log.config(state="normal")
            self.log.delete("1.0", "end")
            self.empty = False
        self.write(f"{question}\n", "me")
        self.question.delete(0, "end")
        self.question.config(state="disabled")
        self.clear.config(state="disabled")
        threading.Thread(target=self.answer, args=(question, self.situation()), daemon=True).start()
        self.show_answer()

    def answer(self, question, situation):
        # Tkinter nie działa z innych wątków, więc kawałki odpowiedzi idą przez kolejkę.
        try:
            for piece in self.chat.ask(question, situation):
                self.pieces.put((piece, None))
        except ChatError as error:
            self.pieces.put((str(error), "error"))
        except Exception as error:
            self.pieces.put((f"Nieoczekiwany błąd: {error}", "error"))
        self.pieces.put(None)

    def show_answer(self):
        while not self.pieces.empty():
            piece = self.pieces.get()
            if piece is None:
                self.write("\n")
                self.question.config(state="normal")
                self.clear.config(state="normal")
                self.question.focus_set()
                return
            self.write(*piece)
        self.root.after(50, self.show_answer)

    def watch(self):
        reader = Reader(self.game)
        while True:
            pressed = self.pressed.is_set()
            self.pressed.clear()
            try:
                image = cv2.cvtColor(np.array(ImageGrab.grab()), cv2.COLOR_RGB2BGR)
                state = reader.read(image)
                # Bez levelu nie widać HUD-u (karuzela, wybór augmentu), zostaje ostatni odczyt.
                if state["level"]:
                    # W walce nie widać Twoich bohaterów, zostają ci sprzed walki.
                    if state["units"] is None and self.state and not new_match(self.state["stage"], state["stage"]):
                        state["units"] = self.state["units"]
                    self.state = state
                if pressed and self.state:
                    self.best = advice.best_comps(self.state, self.game)
                self.error = None
            except Exception as error:
                self.error = error
            # Naciśnięcie przycisku skraca czekanie na następny odczyt.
            self.pressed.wait(1)

    def update_meta(self):
        # Trwający mecz zostaje przy starych danych, nowe wchodzą po ponownym uruchomieniu.
        self.new_meta = data.refresh()

    def refresh(self):
        if self.new_meta:
            self.root.title("tft-vision, jest nowa meta: uruchom ponownie")
        self.draw()
        self.root.after(500, self.refresh)

    def draw(self):
        self.view.show(self.game["comps"][self.choice.current()], self.state, self.error, self.best)


if __name__ == "__main__":
    root = tk.Tk()
    App(root)
    root.mainloop()
