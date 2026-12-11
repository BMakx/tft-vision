# tft-vision

Doradca do Teamfight Tactics, który patrzy na ekran i podpowiada, co robić: co kupić, jaki item złożyć i w jaki comp iść. Projekt robiony dla zabawy, żeby sprawdzić, ile da się wyczytać z samego obrazu.

> [!CAUTION]
> ## NIE UŻYWAJ TEGO W GRACH RANKINGOWYCH
> Do not use this in ranked games.
>
> To nauka i zabawa, a nie sposób na wbijanie rangi. Zasady Riotu nie pozwalają na programy, które podpowiadają na żywo na podstawie stanu gry, **także poza rankedami**, więc możesz dostać za to karę na koncie. Używasz na własną odpowiedzialność. Najbezpieczniej testować na zrzutach ekranu, bez odpalania gry.

![Aplikacja obok zrzutu z gry](docs/app.png)

## Co potrafi

- czyta etap, level, złoto, sklep, traity i itemy z ławki,
- rozpoznaje bohaterów na planszy i ławce oraz to, co mają założone,
- porównuje to z compami z [TFT Academy](https://tftacademy.com) i pokazuje, czego brakuje,
- po wciśnięciu bocznego przycisku myszy proponuje 3 najlepiej pasujące compy,
- działa offline, metę pobiera raz dziennie w tle,
- ma opcjonalny czat z modelem Haiku, który widzi Twoją sytuację w grze.

Niczego nie klika, nie czyta pamięci gry i w nią nie ingeruje. Robi tylko zrzut ekranu i go analizuje.

## Uruchomienie

Potrzebny jest Windows, [uv](https://docs.astral.sh/uv/), gra po angielsku i rozdzielczość 1920x1080.

```
git clone https://github.com/BMakx/tft-vision
cd tft-vision
uv run python app.py
```

Za pierwszym razem program pobiera compy, ikony i dane setu, co trwa kilka minut. Potem internet nie jest potrzebny.

Czat jest płatny i wymaga własnego klucza API w zmiennej `TFT_ANTHROPIC_API_KEY`. Bez niego reszta działa normalnie.

## Jak to działa

1. **HUD** (sklep, złoto, traity) czyta OCR, a ikony itemów są porównywane z oryginałami.
2. **Bohaterowie** są szukani po zielonych paskach HP, a każdy wycinek rozpoznaje mała sieć ResNet18. Gdy nie jest pewna na co najmniej 70%, woli nic nie powiedzieć.
3. **Porady** to zwykły kod, bez AI: ile bohaterów, traitów i itemów zgadza się z compem.

Sieć działa na procesorze, żeby nie zabierać karty graficznej grze.

### Trening i tło

Na początku model mylił bohatera z areną, na której stał. Teraz każda postać jest wycinana z tła przez porównanie z pustą areną i w trakcie treningu trafia na losowe podłogi:

![Wycięci bohaterowie na nowych arenach](docs/tlo.png)

Test na całych meczach, których model nie widział:

| | nazwani bohaterowie | z tego dobrze |
|---|---|---|
| stary sposób | 67% | 100% |
| wycinanie z tła i 64 areny | **91%** | **100%** |

Liczone na 1187 wycinkach z 7 meczów. Reszta zostaje bez nazwy, zamiast dostać złą. Bohatera, którego sieć nigdy nie widziała, bierze za innego w ok. 2% przypadków.

## Baza wycinków

W `baza/` leży 2676 podpisanych wycinków 128x128 z setu 19, po jednym folderze na bohatera:

| Folder | Co w nim jest |
|---|---|
| `train` | do nauki, maska postaci jest w kanale alfa |
| `val`, `test` | do sprawdzania |
| `unknown` | bohaterowie, których mam za mało, żeby ich uczyć |
| `_nikt` (w środku) | pusta podłoga, w tym z 64 różnych aren |

To same wycinki, bez pełnych zrzutów ekranu i bez nicków graczy. Szare pola w rogu zasłaniają itemy.

Trening na tej bazie:

```
uv run --group train python train.py
```

## Własne zrzuty

| Skrypt | Do czego |
|---|---|
| `screenshot.py` | robi zrzut co 20 sekund |
| `arenas.py` | robi zrzut pustej areny po wciśnięciu K |
| `label.py` | okno do podpisywania bohaterów, znanych podpowiada sam |
| `test_vision.py` | sprawdza, czy wszystko dobrze czyta |

Gdy w `screens/` są Twoje zrzuty, `train.py` uczy się na nich zamiast na `baza/`.

## Czego jeszcze nie umie

- rozpoznaje 49 z 94 bohaterów, reszty mam za mało na zrzutach
- nie czyta gwiazdek ani HP,
- gubi niektóre założone itemy, głównie te z grubszą ramką,
- działa tylko w 1920x1080 i po angielsku.

---

tft-vision nie jest powiązane z Riot Games ani przez nie wspierane. Teamfight Tactics i grafiki z gry należą do Riot Games.
