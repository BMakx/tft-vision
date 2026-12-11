"""Rysuje podpowiedzi: sklep, traity, itemy i docelowy skład na wspólnej siatce pięciu kolumn."""
import tkinter as tk
from tkinter import font

from PIL import Image, ImageTk

import advice
import data

BG, SURFACE, FG, DIM = "#0b1d22", "#173239", "#eef3f0", "#8fa9a8"
# Złoto oznacza tylko "zrób to teraz", postęp traitów ma osobny kolor.
ACTION, PROGRESS, ERROR = "#f2c14e", "#5fc9b8", "#ff8f6b"
# Kolory kosztu takie jak w grze.
COSTS = {1: "#8a9a9a", 2: "#2fa35a", 3: "#2f7fd6", 4: "#c93fb8", 5: "#ff9d3c"}
VERDICTS = {"comp": "Kup", "early": "Na start", "flex": "Zamiennik"}
HEAD, BODY, SMALL = ("Bahnschrift", -20, "bold"), ("Bahnschrift", -16), ("Bahnschrift", -13)

MARGIN, GAP, COLUMNS = 16, 8, 5


class View(tk.Canvas):
    def __init__(self, root, game, pick):
        """pick(comp): wywoływane po kliknięciu podpowiedzi, None oznacza jej zamknięcie."""
        super().__init__(root, bg=BG, highlightthickness=0)
        self.game, self.pick, self.images, self.shown, self.args = game, pick, {}, None, None
        # Niektóre nazwy mają w danych kilka ID, obrazek ma tylko to ze sklepu.
        self.ids = {c["name"]: i for i, c in game["champions"].items() if self.path("champions", i).exists()}
        self.body = font.Font(root, font=BODY)
        self.bind("<Configure>", lambda _: self.args and self.show(*self.args))
        self.bind("<MouseWheel>", lambda event: self.yview_scroll(-event.delta // 120, "units"))

    def path(self, folder, name):
        return data.DATA / folder / f"{name}.png"

    def image(self, folder, name, size, dim=False):
        key = folder, name, size, dim
        if key not in self.images:
            path = self.path(folder, name)
            if not path.exists():
                return None
            image = Image.open(path).convert("RGB").resize(size, Image.LANCZOS)
            if dim:
                image = Image.blend(image, Image.new("RGB", size, BG), 0.65)
            self.images[key] = ImageTk.PhotoImage(image)
        return self.images[key]

    def show(self, comp, state, error, best):
        """Rysuje od nowa tylko wtedy, gdy zmieniła się treść albo szerokość okna."""
        self.args = comp, state, error, best
        width = self.winfo_width()
        content = width, comp, state, str(error), best
        if width < 100 or content == self.shown:
            return
        if not self.shown or self.shown[0] != width:
            self.images.clear()
        # Nowa podpowiedź jest na górze, więc okno do niej wraca.
        top = self.canvasy(0) if self.shown and best == self.shown[-1] else 0
        self.shown = content
        self.delete("all")

        self.card = (width - 2 * MARGIN - (COLUMNS - 1) * GAP) // COLUMNS
        self.splash = self.card, self.card * 152 // 256
        self.right = self.column(COLUMNS - 1) + self.card
        self.y = 4
        if error:
            self.note(f"Błąd odczytu ekranu: {error}", ERROR)
        if state:
            self.hud(state)
            self.best(best)
            self.shop(state, comp)
            self.traits(state, comp)
            self.crafting(state, comp)
            self.heroes(state)
        else:
            self.note("Czekam na grę na głównym monitorze.")
        mine = advice.owned(state["units"]) if state and state["units"] else None
        self.units("Docelowy skład", comp["units"], mine)
        self.units("Na start", [{"id": i, "items": []} for i in comp["early"]], mine)

        height = self.y + MARGIN
        self.config(scrollregion=(0, 0, width, max(height, self.winfo_height())))
        self.yview_moveto(top / max(height, self.winfo_height()))

    def column(self, i):
        return MARGIN + i * (self.card + GAP)

    def write(self, x, y, text, color=FG, font=BODY, anchor="nw", **options):
        return self.create_text(x, y, text=text, fill=color, font=font, anchor=anchor, **options)

    def heading(self, text):
        self.y += 18
        self.write(MARGIN, self.y, text, font=HEAD)
        self.y += 32

    def note(self, text, color=DIM):
        text = self.write(MARGIN, self.y, text, color, width=self.right - MARGIN)
        self.y = self.bbox(text)[3] + 4

    def champion(self, x, y, unit_id, dim=False, tags=()):
        """Splash z paskiem w kolorze kosztu. Obiekty bez obrazka dostają puste pole."""
        w, h = self.splash
        image = unit_id and self.image("champions", unit_id, self.splash, dim)
        if image:
            self.create_image(x, y, image=image, anchor="nw", tags=tags)
            cost = COSTS.get(self.game["champions"][unit_id]["cost"], DIM)
            self.create_rectangle(x, y + h, x + w, y + h + 3, fill=SURFACE if dim else cost, width=0, tags=tags)
        else:
            self.create_rectangle(x, y, x + w, y + h + 3, fill=SURFACE, width=0, tags=tags)

    def name(self, x, y, text, color=FG):
        fits = self.body.measure(text) <= self.card
        self.write(x, y if fits else y + 2, text, color, BODY if fits else SMALL)

    def hud(self, state):
        x = MARGIN
        for label, value in (("Etap", state["stage"]), ("Level", state["level"]), ("Złoto", state["gold"])):
            x = self.bbox(self.write(x, self.y, label, DIM))[2] + 5
            x = self.bbox(self.write(x, self.y, "?" if value is None else value))[2] + 18
        self.write(self.right, self.y + 2, "Boczny przycisk myszy dobiera comp", DIM, SMALL, anchor="ne")
        self.y += 14

    def best(self, rows):
        if not rows:
            return
        self.heading("Najlepiej pasujące compy")
        close = self.write(self.right, self.y - 29, "Zamknij", DIM, anchor="ne")
        self.on_click(close, None)
        # Tytuł i cztery linie opisu muszą się zmieścić także przy małym splashu w wąskim oknie.
        splash = self.splash[1] + 3
        h = max(splash, 100)
        for i, (comp, mine, traits, items, shop) in enumerate(rows):
            tag = f"best{i}"
            self.create_rectangle(MARGIN, self.y, self.right, self.y + h, fill=SURFACE, width=0, tags=tag)
            # Na splashu bohater, który w tym compie nosi najwięcej itemów.
            self.champion(MARGIN, self.y + (h - splash) // 2, max(comp["units"], key=lambda unit: len(unit["items"]))["id"], tags=tag)
            if i == 0:
                self.create_rectangle(MARGIN + 1, self.y + 1, self.right - 2, self.y + h - 2, outline=ACTION, width=3, tags=tag)
            x = self.column(1) + 4
            self.write(x, self.y + 8, f"{comp['tier']}  {comp['name']}", tags=tag)
            names = dict.fromkeys(self.game["items"][item]["name"] for item in items)
            found = (("Masz", mine[:4]), ("Traity", traits[:2]), ("Itemy", list(names)[:2]), ("W sklepie", list(dict.fromkeys(shop))[:2]))
            text = "\n".join(f"{label}: {', '.join(reasons)}" for label, reasons in found if reasons)
            self.write(x, self.y + 29, text or "Mało danych, decyduje głównie tier.", DIM, SMALL, tags=tag)
            self.on_click(tag, comp)
            self.y += h + GAP
        self.y -= GAP

    def on_click(self, tag, comp):
        self.tag_bind(tag, "<Button-1>", lambda _: self.pick(comp))
        self.tag_bind(tag, "<Enter>", lambda _: self.config(cursor="hand2"))
        self.tag_bind(tag, "<Leave>", lambda _: self.config(cursor=""))

    def shop(self, state, comp):
        self.heading("Sklep")
        w, h = self.splash
        mine = advice.owned(state["units"])
        for i, (card, verdict) in enumerate(zip(state["shop"], advice.shop_advice(state["shop"], comp, self.game))):
            x = self.column(i)
            self.champion(x, self.y, self.ids.get(card), dim=not verdict)
            self.name(x, self.y + h + 9, card or "", FG if verdict else DIM)
            if mine[card]:
                self.create_rectangle(x + w - 58, self.y + h - 19, x + w - 3, self.y + h - 3, fill=BG, width=0)
                self.write(x + w - 7, self.y + h - 18, f"masz {mine[card]}", font=SMALL, anchor="ne")
            if verdict:
                buy = verdict == "comp"
                color = ACTION if buy else FG
                # Obrys po wewnętrznej stronie, żeby karta nie wystawała z siatki.
                self.create_rectangle(x + 1, self.y + 1, x + w - 2, self.y + h + 1, outline=color, width=3 if buy else 1)
                strip = self.y + h + 32
                self.create_rectangle(x, strip, x + w, strip + 26, fill=ACTION if buy else SURFACE, width=0)
                self.write(x + w / 2, strip + 13, VERDICTS[verdict], BG if buy else FG, anchor="center")
        self.y += h + 58

    def traits(self, state, comp):
        self.heading("Traity")
        rows = advice.trait_progress(state["traits"], state["traits_complete"], comp, self.game)
        width = (self.right - MARGIN - 24) // 2
        for i, (trait, have, target, following) in enumerate(rows):
            x, y = MARGIN + i % 2 * (width + 24), self.y + i // 2 * 38
            self.write(x, y, trait, FG if have else DIM)
            self.write(x + width, y, advice.trait_text(have, target, following), FG if have else DIM, anchor="ne")
            # Trait liczony gwiazdkami nie ma celu, więc pasek pokazuje drogę do następnego progu.
            goal = target or following or have
            for n in range(goal):
                left, end = x + n * (width + 2) / goal, x + (n + 1) * (width + 2) / goal - 2
                self.create_rectangle(left, y + 22, end, y + 27, fill=PROGRESS if n < (have or 0) else SURFACE, width=0)
        self.y += (len(rows) + 1) // 2 * 38

    def crafting(self, state, comp):
        self.heading("Do złożenia teraz")
        ready = advice.item_advice(state["items"], advice.worn(state["units"]), comp, self.game)
        size, height = 40, max(self.splash[1] + 3, 40)
        for item, parts, unit_id in ready:
            middle = self.y + (height - size) // 2
            for i, part in enumerate(parts):
                self.item(MARGIN + i * (size + 4), middle, part, size)
            x = self.column(1)
            self.create_rectangle(x - 2, middle - 2, x + size + 2, middle + size + 2, fill=ACTION, width=0)
            self.item(x, middle, item, size)
            self.write(x + size + 12, middle + 1, self.game["items"][item]["name"])
            self.write(x + size + 12, middle + 22, f"dla: {self.game['champions'][unit_id]['name']}", DIM, SMALL)
            self.champion(self.column(COLUMNS - 1), self.y, unit_id)
            self.y += height + GAP
        if not ready:
            self.note("Z komponentów na ławce nie złożysz nic pod ten comp.")

    def heroes(self, state):
        self.heading("Twoi bohaterowie")
        if not state["units"]:
            self.note("Pokażą się przed najbliższą walką.")
            return
        equipped = [{"id": self.ids.get(u["name"]), "items": u["items"]} for u in state["units"] if u["items"]]
        if equipped:
            self.grid(equipped, None)
        rest = [unit for unit in state["units"] if not unit["items"]]
        names = [name if count == 1 else f"{name} ×{count}" for name, count in advice.owned(rest).most_common()]
        if unknown := sum(not unit["name"] for unit in rest):
            names.append(f"nierozpoznani: {unknown}")
        if names:
            self.note(("Bez itemów: " if equipped else "") + ", ".join(names))

    def units(self, title, units, mine):
        """mine: posiadani bohaterowie, brakujący są przygaszeni. None, gdy ich jeszcze nie widać."""
        names = {self.game["champions"][unit["id"]]["name"] for unit in units}
        self.heading(title if mine is None else f"{title}, masz {len(names & mine.keys())} z {len(names)}")
        self.grid(units, mine)

    def grid(self, units, mine):
        h = self.splash[1]
        size = min((self.card - 4) // 3, 36)
        for start in range(0, len(units), COLUMNS):
            row = units[start : start + COLUMNS]
            for i, unit in enumerate(row):
                x = self.column(i)
                name = self.game["champions"][unit["id"]]["name"] if unit["id"] else "?"
                missing = mine is not None and not mine[name]
                self.champion(x, self.y, unit["id"], dim=missing)
                self.name(x, self.y + h + 8, name, DIM if missing else FG)
                for n, item in enumerate(unit["items"]):
                    self.item(x + n * (size + 2), self.y + h + 30, item, size)
            self.y += h + 38 + (size if any(unit["items"] for unit in row) else 0)

    def item(self, x, y, item_id, size):
        image = self.image("items", item_id, (size, size))
        if image:
            self.create_image(x, y, image=image, anchor="nw")
        else:
            self.create_rectangle(x, y, x + size, y + size, fill=SURFACE, width=0)
            self.write(x + 2, y + 2, self.game["items"][item_id]["name"], font=SMALL, width=size)
