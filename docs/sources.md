# Wyszukiwanie metadanych prac magisterskich

Polecenie `jsa corpus discover` służy wyłącznie do przygotowania listy kandydatów.
Domyślnie zwraca plan. Nie odczytuje poprzedniej listy, nie pobiera metadanych
i nie zapisuje plików. W badaniu ograniczonym do wskazanych prac korzystaj
wyłącznie z tego trybu planowania.

```bash
uv run jsa corpus discover --year-from 2012 --year-to 2021 --language pl --limit 200 --json
uv run jsa corpus discover --source open-icm --license CC-BY --license CC0 --json
```

## Zgoda na źródła i zakres danych

Dopiero po ustaleniu dozwolonego zakresu zbierania danych można jawnie dodać
`--fetch-public-metadata`. Opcja dotyczy zapytań do publicznych API opisów bibliograficznych.
Polecenie nie pobiera plików prac. Nie dodaje kandydatów do rejestru badań, nie przesyła ich
do modeli i nie przyznaje uprawnień. Każdy wynik ma `rights_status=unverified`.
Otwarty dostęp i opis licencji wymagają osobnej weryfikacji przed użyciem pełnego tekstu.
Rok publikacji z katalogu może różnić się od daty złożenia lub obrony.
Sam rok nie potwierdza autorstwa ani metody przygotowania pracy.

Opcja `--source` przyjmuje następujące wartości.

| Wartość | Pochodzenie opisów | Ograniczenia |
|---|---|---|
| `open-icm` | [Repozytorium OPEN ICM](https://pon.edu.pl/aktualnosci/253-open) | Wybrane kolekcje prac dyplomowych i magisterskich. Przy braku informacji o kolekcji wydziałowej uczelnia i dziedzina pozostają nieznane. |
| `uam` | [Repozytorium UAM](https://repozytorium.amu.edu.pl/) | Wybrane kolekcje prac magisterskich. Dziedzina pochodzi z kolekcji. |
| `openaire` | [OpenAIRE Graph](https://graph.openaire.eu/docs/apis/graph-api/filter-based-queries/research-products/) | Metadane CC BY, źródło OpenAIRE Graph. Zakres ograniczony do wpisów repozytorium WSB-NLU z uchwytem Handle. Dziedzina pochodzi z klasyfikacji FOS. |
| `all` | Wszystkie powyższe | Domyślny zakres planu. |

OPEN ICM i UAM udostępniają [OAI-PMH](https://www.openarchives.org/OAI/openarchivesprotocol.html).
Program przetwarza odpowiedzi Dublin Core w pamięci. Zapisuje tylko identyfikator i adres
rekordu, dostawcę, rok, stopień, język, szacowaną afiliację i dziedzinę, deklarację
licencji, stan weryfikacji i czas utworzenia wpisu. Pomija tytuły, autorów, streszczenia
oraz dane kontaktowe. Dla OpenAIRE Graph wykorzystuje projekcję pól. Przy ponownym
wykorzystaniu metadanych zachowaj [wymagane wskazanie OpenAIRE](https://graph.openaire.eu/docs/apis/terms/).
Warunki dla metadanych nie określają licencji pracy.

## Dobór i wznowienie

Wyniki trafiają do `sources/<catalog>.jsonl` w prywatnym katalogu badań.
Wartość domyślna `--catalog` to `theses`. Argument przyjmuje prostą nazwę bez rozszerzenia.
Dla nowej polityki filtrów lub odświeżenia wybierz nową nazwę. Limit od 1 do 2000
dotyczy liczby zapisanych wyników. Pełny katalog przy tym samym limicie
nie uruchamia kolejnych zapytań.

Po obsłużonym przerwaniu lub błędzie dostawcy program zapisuje częściową listę,
jeżeli znalazł dodatkowe wpisy. Ponowienie tego samego polecenia odczytuje listę,
powtarza stronicowanie i scala rekordy według adresu. Wymuszone zakończenie
procesu przed zapisem może utracić ostatnie postępy. Nie uruchamiaj dwóch procesów
dla tej samej listy. Program nie podąża za przekierowaniami. Zachowuje odstęp
co najmniej 3 sekund między żądaniami do danego repozytorium OAI i 61 sekund
dla OpenAIRE Graph w obrębie procesu. Po odpowiedzi HTTP 429 przerywa pracę.

Dla istniejącej, dozwolonej lokalnej migawki OPEN ICM można wskazać
`--source open-icm --icm-snapshot PLIK`. Ten wariant działa bez sieci. Oczekuje
JSONL z polami `handle`, `set`, `year` i `license_url` lub wartością null w ostatnim
polu. Dane wejściowe muszą być wcześniej ograniczone do otwartych pozycji
polskojęzycznych oznaczonych jako prace magisterskie. Program nie może sam
zweryfikować tych cech z czterech pól migawki.

Priorytet otrzymują wpisy z oznaczeniem CC BY lub CC0. Następnie program preferuje
słabiej reprezentowane afiliacje, dziedziny i lata. Zbiór jest celowy i może zawierać
dużo tekstów z jednej uczelni lub dziedziny. Klasyfikacja pochodzi z metadanych.
Przed włączeniem do badania zweryfikuj stopień, język, autora, uczelnię, dziedzinę,
datowanie, prawa do przetwarzania i niezależność dokumentów. Identyczny adres
pozwala usunąć powtórzony rekord. Nie wykrywa wielu wydań tej samej pracy
ani tekstów jednego autora.

Testy `python -m unittest tests.test_discovery` korzystają wyłącznie z danych
syntetycznych i nie wysyłają żądań sieciowych.
