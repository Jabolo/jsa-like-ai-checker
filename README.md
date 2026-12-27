# Analiza tekstu z Colab T4

Wersja eksperymentalna. Polecenia `check` i `v2` odczytują plik lokalnie i przy braku wcześniejszych pomiarów przesyłają tekst analizowanych sekcji do sesji Colab T4. Raport `v3` i przebieg `calibrate run` działają lokalnie. Narzędzie mierzy przewidywalność tekstu. Nie wykrywa ani nie wyklucza użycia AI. Trafność na niezależnych pracach dyplomowych pozostaje nieznana.

## Badania nad kalibracją i raport v3

[Przewodnik po kalibracji](docs/calibration.md) opisuje rejestr zgód, przygotowanie korpusu, wersjonowanie pomiarów, podział rodzin, eksperymenty, test odłożony i raporty. Czytnik v3 działa lokalnie i wstrzymuje wybór skalibrowany bez wystarczających dowodów. Opcja `--priorities-from` włącza [trzy priorytety lektury](docs/calibration.md#trzy-priorytety-lektury). Raport otwiera rozdział z wynikami, pokazuje zgodność v2 z czterema sygnałami Bielika i pozwala przejść do odpowiednich akapitów. Priorytety nie wyznaczają pochodzenia tekstu.

```bash
uv sync --frozen
uv run --frozen jsa corpus audit --json
uv run --frozen jsa corpus discover --year-to 2021 --language pl
uv run --frozen jsa calibrate report
```

Ten podgląd działa bez Colaba. [Publiczna próba Śmigiel](docs/benchmark.md) służy wyłącznie do porównań na abstraktach. [Interwencje](docs/variants.md), [metody statystyczne](docs/statistics.md) i [drugi model](docs/second-model.md) mają osobne protokoły. Prezentowane progi są celami eksperymentu. Narzędzie nie rozstrzyga o autorstwie.

## Checker v2 · eksperymentalna analiza narracji

Polecenie `jsa v2` uruchamia nowy panel. Polecenie `jsa check` pozostaje zgodne z analizą v1.
Uruchamiaj z bieżącego repozytorium lub ponownie zainstaluj narzędzie po zmianach.

```bash
uv run jsa v2 praca.docx --preview
uv run jsa v2 praca.docx --baseline ID_POMIARU_V1 --json
uv run jsa v2 praca.docx --refresh
uv run jsa report /sciezka/full.json --output nowy-panel.html
```

- Podgląd działa lokalnie. Sprawdź liczbę wyłączeń i ostrzeżenia przed przekazaniem tekstu do Colaba. Pełny pomiar wysyła narrację, w tym krótkie akapity. Dokumenty mogą zawierać dane osobowe także w narracji. Dane z tabel i inne wyłączenia pozostają w lokalnym raporcie. Zabezpiecz folder `JSA_HOME`, historię, cache oraz notatki. Usunięcie samego HTML nie usuwa pozostałych kopii.
- `--baseline` jest opcjonalny. Używa zapisanego pomiaru v1 o tej samej sumie SHA-256. Panel rozdziela serie i dodatkowe wskazania v1. Wiersz „Możliwe do wyboru” pokazuje w v1 strukturalny zasięg serii przed sprawdzeniem PPL, w v2 słowa z dostępną grupą porównawczą w akapicie lub oknie. Zakresy obu wersji różnią się. `jsa diff` porównuje pomiary w ramach jednej wersji.
- `--min-words` (domyślnie 45) steruje jedynie samodzielnymi wskazaniami. Model przetwarza narrację w obrębie sekcji. Akapity poniżej 10 przypisanych tokenów są tylko kontekstem. Zmiana tekstu lub kontekstu wymaga ponownego pomiaru. Zmiana progu długości może korzystać z tych samych wyników tokenów.
- Odczyt DOCX rozpoznaje podpisy na podstawie stylu lub etykiety z numerem i interpunkcją. Panel zachowuje widoczne odwołania Worda z kontrolek cytowań obok znormalizowanej treści modelu. To odczyt tekstu, nie wierna reprodukcja Worda. Nagłówki, osadzone obiekty, pola, grafiki, zmiany śledzone, przypisy i kontrolki blokowe mogą być pominięte. Rozpoznawanie elementów formalnych i załączników jest heurystyczne. Markdown ma uproszczony odczyt, m.in. bez treści tabel.
- Okna po 150, 300 i 600 słów obejmują ocenioną narrację jednej sekcji. Krok wynosi połowę rozmiaru, a ostatnie okno dosuwamy do końca. Każdy token trafia do jednego słowa według początku tokenu, separator do następnego słowa lub ostatniego na końcu. PPL okna to wykładnik średniej straty tokenów, bez zaokrąglania mapy. Brak okien w krótkiej sekcji nie wyklucza indywidualnego wskazania. Wspólne słowa w zaznaczonych przedziałach liczymy raz.
- Wskaźnik priorytetu to `(mediana log PPL − log PPL) / (1,4826 × MAD)`. Roboczy próg 1,5 i minimum 12 obserwacji są parametrami eksperymentalnymi. Nie ma narzuconej kwoty wskazań. Porównujemy oddzielnie rozmiary okien i akapity. Uwzględniamy początek sekcji, dla akapitów również długość (<90, 90–179, ≥180) i charakter pomiarowy. Gdy grupa jest za mała lub MAD wynosi zero, pomijamy kolejno rodzaj, długość i pozycję. Bez grupy ocena priorytetu pozostaje niedostępna. Okna zachodzą na siebie, obserwacje nie są niezależne.
- Domyślnie punktem odniesienia jest analizowany dokument. Powtarzalna opcja `--reference ID_V2` pozwala zamiast tego podać zewnętrzne pomiary z historii. Dobierz legalnie dostępne, niezależne prace kontrolne tej samej dziedziny i języka. Narzędzie odrzuca ten sam plik, duplikaty SHA i niezgodne konfiguracje, ale nie potwierdza pochodzenia ani niezależności dokumentów. Każda jednostka ma taką samą wagę, więc długie dokumenty mogą dominować. To porównanie opisowe. Brak kalibracji, progów autorstwa i walidacji zgodności z oficjalnym JSA.
- Przed użyciem do oceny skuteczności należy odłożyć niezależne dane testowe według autora i pracy, ustalić pochodzenie tekstu i granice zmian oraz zmierzyć fałszywe alarmy na pracach własnych, czułość i lokalizację na pracach mieszanych. Testy regresji nie zastępują tej walidacji.

Testy lokalne uruchamia `uv run python -m unittest discover -s tests`. Test interakcji panelu wymaga Node.js i Playwright Chromium, opcjonalnie `JSA_TEST_CHROMIUM` ze ścieżką do binarnego Chromium.

## Instalacja

Wymagany jest Python 3.11+, uv, Google Colab CLI i dostęp do konta Colab z T4.

```bash
uv tool install google-colab-cli
colab usage
colab sessions
uv tool install .
```

Potwierdź, że oba polecenia Colab działają na oczekiwanym koncie. Jeśli CLI żąda kodu, dokończ jego proces OAuth w terminalu. Połączenie GitHuba w GUI Colaba nie loguje Colab CLI.

## Praca

```bash
jsa check sample/przykladowa_praca.docx --preview
jsa check sample/przykladowa_praca.docx
uv run jsa report path/to/full.json --output path/to/new.html --json
jsa history
jsa diff IDENTYFIKATOR_1 IDENTYFIKATOR_2 --html porownanie.html
```

`--preview` nie uruchamia GPU. `--context akapit` analizuje osobno akapity, domyślnie używany jest kontekst sekcji. `--refresh` pomija cache, a `--min-words` zmienia minimalną liczbę słów. Opcjonalny `--threshold LICZBA` dodaje wybrany przez użytkownika próg przeglądu PPL. Nie jest to skalibrowany próg AI i nie zmienia kolorów rankingu. Dla agenta dodaj `--json`, aby uzyskać JSON na stdout i kod wyjścia 0 lub 1.

`jsa report` tworzy lokalnie nowy raport HTML z istniejącego `full.json`. Nie łączy się z Colabem, nie uruchamia GPU i nie nadpisuje pliku wyjściowego.

Akapity ze zmienionej sekcji są przeliczane ponownie, razem z krótkimi akapitami stanowiącymi kontekst. Cache uwzględnia tekst, kontekst, rewizję modelu i kod obliczeń. Ponowna analiza bez zmian korzysta z lokalnych wyników. Każdy pomiar tworzy osobny zapis w historii. `jsa history` pokazuje identyfikatory, pokrycie, liczbę serii i udział wybranych słów. `jsa diff` porównuje dwa identyfikatory, a `--html` zapisuje samodzielny raport porównania bez nadpisywania istniejącego pliku. HTML pokazuje m.in. serie i zmiany wyboru do przeglądu, bez tekstu akapitów; może zawierać nazwy sekcji. Diff porównuje wyłącznie ocenione akapity i stosuje heurystykę dopasowania, która może się mylić przy dużych zmianach lub zmianie kolejności. Ostrzeżenia sygnalizują różnice konfiguracji i ograniczenia porównania.

Treść kodu inline Markdown jest uwzględniana w analizie. Osobne bloki kodu pozostają wyłączone. Zmiana ekstrakcji może zmienić wynik i liczbę ocenionych akapitów.

Dane i pełne raporty trafiają domyślnie do `~/.local/share/jsa`. Zmienna `JSA_HOME` pozwala wybrać katalog. Pełny HTML i historia zawierają tekst dokumentu, a cache przechowuje treść w wynikach tokenów. Plik aggregate.json nie zawiera tekstu akapitów. Dla wrażliwych dokumentów upewnij się, że możesz je przetwarzać w Colabie.

CLI tworzy osobną sesję T4 i próbuje ją zamknąć po zakończeniu, błędzie oraz SIGTERM. Nazwa sesji jest widoczna na stderr. Po awarii komputera lub wymuszonym SIGKILL sprawdź `colab sessions` i w razie potrzeby `colab stop -s NAZWA`. Koszty i dostępność GPU zależą od konta. Próbka DOCX została zweryfikowana na Colab T4 z modelem Bielik NF4.

## Źródło, dane i starszy notebook

Jedynym utrzymywanym źródłem CLI jest katalog repozytorium i gałąź `main` synchronizowana z `origin/main`. Zmiany wprowadzaj w `jsa/` i testuj w tym samym repozytorium. Instalacja `uv tool install .` jest osobną kopią narzędzia; po zmianach zainstaluj ją ponownie albo uruchamiaj `uv run jsa ...` z katalogu repozytorium.

Notebooki w repozytorium i na Google Drive są historyczne: nie pobierają automatycznie zmian CLI i nie stanowią równorzędnej, aktualnej wersji. Pliki źródłowe prac mogą leżeć na Google Drive lub lokalnie; CLI odczytuje wskazaną ścieżkę, przesyła wyekstrahowany tekst do tymczasowej sesji Colab, a wyniki, historia i cache zapisuje lokalnie w `JSA_HOME` (domyślnie `~/.local/share/jsa`). Synchronizacja folderu Google Drive nie aktualizuje kodu repozytorium. Nie dodawaj prywatnych dokumentów, raportów ani cache do repozytorium, szczególnie publicznego.

## Jak korzystać z wyniku v1

Obwódka oznacza serię do przeczytania. Dodatkowa lista „Poza seriami” pokazuje pojedyncze akapity z czerwonej grupy wszystkich trzech metryk mapy podstawowej. Pomija podpisy i akapity już wybrane do serii. Miary korzystają z jednego modelu. Lista nie zmienia odsetka słów do przeglądu i nie jest niezależnym potwierdzeniem autorstwa.

Pokrycie liczymy względem słów po wykluczeniach. Udział słów do lektury liczymy względem słów w ocenionych akapitach. Porównanie wersji rozróżnia identyczny odczyt, dopasowanie przybliżone i brak pary. Zmiana eksportu może wpływać na wszystkie trzy liczby.

Domyślny raport prostego przeglądu wskazuje serie co najmniej trzech kolejnych akapitów z najniższej tercji PPL w dokumencie. Akapity muszą należeć do tej samej sekcji. Akapity bez wyniku i podpisy przerywają serię. Akapity z pomiarami pozostają w raporcie. Procent oznacza udział ocenionych słów objętych zaznaczonymi seriami, a nie prawdopodobieństwo użycia AI.

Na mapie prostego widoku pięć kolorów pokazuje względne położenie wyniku w tej pracy: od zielonego dla najmniej przewidywalnych akapitów do czerwonego dla najbardziej przewidywalnych. Równe wyniki mają ten sam kolor. Po wybraniu innej metryki szary oznacza brak jej wyniku. Obwódka wskazuje serię do przeczytania, a ✓ oznacza ręczne przejrzenie; nie zmieniają one koloru. W trybie eksperckim kolory pokazują względne tercyle wybranej metryki. Opcjonalny `--threshold LICZBA` jest niezależnym, ręcznie wybranym progiem PPL; nie zastępuje rankingu kolorów. Podział na kolory i dodatkowe wskazówki nie zmieniają pomiarów modelu ani reguły wyznaczania serii.

Przy akapicie może pojawić się lokalna różnica PPL: jego wynik minus średnia PPL bezpośrednio sąsiadujących ocenionych akapitów w tej samej sekcji. Bez takiego sąsiada różnica nie jest wyznaczana. To kontekst do lektury, nie wynik autorstwa.

PPL opisuje przewidywalność tekstu przez model, nie autorstwo. Wynik może zależeć od dokumentu, formatu i kontekstu. Zielony fragment nie potwierdza ludzkiego autorstwa.

W pełnym raporcie można oznaczać akapity jako przejrzane i dodawać notatki. Postęp i notatki są zapisywane lokalnie w przeglądarce, jeśli jej pamięć jest dostępna. Menu „Postęp i podsumowanie” pozwala wyeksportować je do JSON i zaimportować z powrotem do raportu tej samej analizy; import zastępuje bieżący postęp. Plik jest powiązany z identyfikatorem analizy i może zawierać poufne notatki. Chronić go tak jak pełny raport. Opcja „Drukuj podsumowanie / PDF” otwiera okno drukowania przeglądarki; można w nim wybrać zapis do PDF. Podsumowanie zawiera identyfikator i nazwę źródła, serie, decyzje oraz notatki, więc również może zawierać dane poufne.

Przeczytaj wybrane fragmenty w kontekście, sprawdź źródła, dane oraz historię zmian, jeśli jest dostępna. Podpisy i tekst z pomiarami bywają schematyczne. Raport może pomijać elementy dokumentu; sprawdź ostrzeżenia i pokrycie. Wynik może pomagać organizować lekturę, ale sam nie uzasadnia zarzutu ani decyzji wobec autora.

Nie wyznaczamy progu na podstawie pojedynczej pracy ani samych kolorów. Przyszła walidacja wymaga niezależnych prac ludzkich, AI i mieszanych, podziału po autorach i pracach oraz pomiaru fałszywych alarmów i czułości na odłożonym zbiorze. Do tego czasu progi autorstwa i prawdopodobieństwa użycia AI nie są dostępne.

[Checker v3.1 · Wyniki techniczne, budżety lektury i protokół](docs/results31.md) — dodaj `--technical` do lokalnego raportu v3 z priorytetami.

### Checker v4 · Analiza SI

Raport otwiera Wyniki, pokazuje zaznaczenia w kolejności tekstu i zachowuje
wskazania v3.1, w tym odrębne wskazania v2 poza porównaniem. Potrzebny jest
zgodny pełny raport v2 z tego samego pliku i oceniona próba czterech sygnałów
użyta w v3.1. Przykład w powłoce bash lub zsh

```bash
args=(v4 praca.docx --reuse-v2 poprzedni/full.json --priorities-from smigiel-t4-01)
jsa "${args[@]}" --output raport.html
```

Pierwsze wywołanie bez zapisanych pomiarów v4 zwraca skrót planu i nie wysyła
tekstu. Tylko przy osobnej zgodzie na jednorazowe wysłanie treści narracji do
Google Colab ustaw oczekiwany adres w `JSA_COLAB_ACCOUNT` i wykonaj

```bash
jsa "${args[@]}" --output raport.html --confirm-t4 SKRÓT_PLANU
```

Zgoda dotyczy analizy indywidualnej. Nie zmienia uprawnień korpusu. Rezerwacja
próby jest jednorazowa. Po błędzie sprawdź stan sesji i zapisu przed dalszą
pracą. Lokalny zapis `$JSA_HOME/research/v4` zawiera pozycje i cztery wartości
dla tokenów bez tekstu. Zachowaj go w prywatnym katalogu. Kolejne wywołania
bez opcji potwierdzenia korzystają z zapisu. Raport nie nadpisuje plików.

```bash
jsa "${args[@]}" --output prywatny.html --include-text
```

Ten wariant zawiera całą narrację. Wersja domyślna zawiera tylko mapę i dane
liczbowe. Dla akapitu poniżej 45 słów szukamy najkrótszego polskiego fragmentu
45–500 słów z sąsiadujących całych akapitów tej samej sekcji. Przy remisie
wybieramy wcześniejszy początek. Łączymy wyniki tokenów z kontekstu sekcji
i ponownie obliczamy cztery cechy. Stosujemy eksperymentalną regułę v3.1.
Brak odpowiedniego fragmentu pozostawia lukę. Wskazanie obejmuje cały
fragment. Udział liczymy po scaleniu zaznaczeń względem słów narracji
wybranego rozdziału lub pracy. Wynik pomaga wybrać tekst do lektury.
Nie jest miarą autorstwa ani prognozą oficjalnego wyniku JSA.
