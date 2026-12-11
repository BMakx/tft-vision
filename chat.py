"""Czat z Haiku, który zna aktualny set i dostaje stan gry przy każdym pytaniu."""
import os

import anthropic

MODEL = "claude-haiku-5-5"

ROLE = """Jesteś doradcą gracza Teamfight Tactics i rozmawiasz tylko o TFT.
Gracz czyta odpowiedzi w trakcie rundy, więc zacznij od konkretnej decyzji, a powód dodaj w jednym lub dwóch zdaniach.
Pisz po polsku, zwykłym tekstem bez markdownu. Nazwy championów, traitów i itemów zostaw po angielsku.

Set i patch są nowsze niż Twoja wiedza, dlatego opieraj się na danych poniżej, a nie na pamięci o starszych setach.
Przed każdym pytaniem dostajesz odczyt ekranu. Nie ma w nim, ile gracz ma HP ani ile gwiazdek mają jego bohaterowie.
"nierozpoznany" to bohater, którego program widzi, ale nie zna jego nazwy.
Znak "?" oznacza, że wartości nie widać. Jeśli decyzja zależy od czegoś, czego nie widzisz, powiedz to albo dopytaj."""


class ChatError(Exception):
    """Błąd z komunikatem gotowym do pokazania w oknie."""


def knowledge(game):
    """Cała wiedza o secie jako tekst. Musi być identyczna przy każdym pytaniu, inaczej nie zadziała cache."""
    champions, items = game["champions"], game["items"]
    name = lambda unit_id: champions[unit_id]["name"]
    item = lambda item_id: items[item_id]["name"]
    lines = [f"PATCH {game['patch']}", "", "TRAITY (progi)"]
    lines += [f"{trait}: {'/'.join(map(str, levels))}" for trait, levels in game["traits"].items()]
    lines += ["", "CHAMPIONY (koszt, traity)"]
    lines += [f"{c['name']}: {c['cost']}, {', '.join(c['traits'])}" for c in champions.values() if c["traits"]]
    lines += ["", "PRZEPISY NA ITEMY"]
    lines += [f"{i['name']} = {' + '.join(map(item, i['recipe']))}" for i in items.values() if i["recipe"]]
    lines += ["", "COMPY Z TFT ACADEMY (tier X = zależne od konkretnego augmentu)"]
    for comp in game["comps"]:
        units = [name(u["id"]) + (f" ({', '.join(map(item, u['items']))})" if u["items"] else "") for u in comp["units"]]
        lines.append(f"[{comp['tier']}] {comp['name']}: {'; '.join(units)}. Na start: {', '.join(map(name, comp['early']))}")
        lines.append(f"Wskazówki: {comp['tips']}")
    return "\n".join(lines)


class Chat:
    def __init__(self, game):
        # Osobna nazwa klucza, żeby inne programy na tym komputerze nie zaczęły go używać i naliczać opłat.
        # Bez niej SDK szuka standardowych danych logowania.
        self.client = anthropic.Anthropic(api_key=os.environ.get("TFT_ANTHROPIC_API_KEY"))
        self.system = [
            {"type": "text", "text": f"{ROLE}\n\n{knowledge(game)}", "cache_control": {"type": "ephemeral"}}
        ]
        self.messages = []

    def ask(self, question, situation):
        """Zwraca odpowiedź kawałkami. Nieudane pytanie nie zostaje w historii."""
        turn = {"role": "user", "content": f"<odczyt_ekranu>\n{situation}\n</odczyt_ekranu>\n\n{question}"}
        try:
            with self.client.messages.stream(
                model=MODEL,
                max_tokens=8000,
                output_config={"effort": "low"},
                system=self.system,
                messages=[*self.messages, turn],
            ) as stream:
                yield from stream.text_stream
                answer = stream.get_final_message()
        except TypeError as error:
            # Tak SDK zgłasza brak jakichkolwiek danych logowania.
            if "authentication" not in str(error):
                raise
            raise ChatError("Brak klucza API. Ustaw zmienną TFT_ANTHROPIC_API_KEY i uruchom program ponownie.")
        except anthropic.AuthenticationError:
            raise ChatError("Klucz API jest nieprawidłowy albo wygasł.")
        except anthropic.RateLimitError:
            raise ChatError("Za dużo zapytań, spróbuj za chwilę.")
        except anthropic.APIStatusError as error:
            raise ChatError(f"Błąd API ({error.status_code}): {error.message}")
        except anthropic.APIConnectionError:
            raise ChatError("Brak połączenia z internetem. Reszta doradcy działa dalej.")
        if answer.stop_reason == "refusal":
            raise ChatError("Haiku odmówił odpowiedzi, zadaj pytanie inaczej.")
        # Całe content, razem z blokami thinking: API wymaga ich w niezmienionej postaci.
        self.messages += [turn, {"role": "assistant", "content": answer.content}]
