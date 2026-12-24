# Analiza tekstu z Colab T4

Wersja eksperymentalna. CLI wykonuje ekstrakcję lokalnie i przesyła tekst analizowanych sekcji do sesji Colab T4. Celem jest poglądowy przegląd fragmentów pod kątem użycia AI. Narzędzie mierzy przewidywalność tekstu, nie wykrywa ani nie wyklucza użycia AI; jego skuteczność i częstość błędów nie są znane.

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

## Jak korzystać z wyniku

Obwódka oznacza serię do przeczytania. Dodatkowa lista „Poza seriami” pokazuje pojedyncze akapity z czerwonej grupy wszystkich trzech metryk mapy podstawowej. Pomija podpisy i akapity już wybrane do serii. Miary korzystają z jednego modelu. Lista nie zmienia odsetka słów do przeglądu i nie jest niezależnym potwierdzeniem autorstwa.

Pokrycie liczymy względem słów po wykluczeniach. Udział słów do lektury liczymy względem słów w ocenionych akapitach. Porównanie wersji rozróżnia identyczny odczyt, dopasowanie przybliżone i brak pary. Zmiana eksportu może wpływać na wszystkie trzy liczby.

Domyślny raport prostego przeglądu wskazuje serie co najmniej trzech kolejnych akapitów z najniższej tercji PPL w dokumencie. Akapity muszą należeć do tej samej sekcji. Akapity bez wyniku i podpisy przerywają serię. Akapity z pomiarami pozostają w raporcie. Procent oznacza udział ocenionych słów objętych zaznaczonymi seriami, a nie prawdopodobieństwo użycia AI.

Na mapie prostego widoku pięć kolorów pokazuje względne położenie wyniku w tej pracy: od zielonego dla najmniej przewidywalnych akapitów do czerwonego dla najbardziej przewidywalnych. Równe wyniki mają ten sam kolor. Po wybraniu innej metryki szary oznacza brak jej wyniku. Obwódka wskazuje serię do przeczytania, a ✓ oznacza ręczne przejrzenie; nie zmieniają one koloru. W trybie eksperckim kolory pokazują względne tercyle wybranej metryki. Opcjonalny `--threshold LICZBA` jest niezależnym, ręcznie wybranym progiem PPL; nie zastępuje rankingu kolorów. Podział na kolory i dodatkowe wskazówki nie zmieniają pomiarów modelu ani reguły wyznaczania serii.

Przy akapicie może pojawić się lokalna różnica PPL: jego wynik minus średnia PPL bezpośrednio sąsiadujących ocenionych akapitów w tej samej sekcji. Bez takiego sąsiada różnica nie jest wyznaczana. To kontekst do lektury, nie wynik autorstwa.

PPL opisuje przewidywalność tekstu przez model, nie autorstwo. Wynik może zależeć od dokumentu, formatu i kontekstu. Zielony fragment nie potwierdza ludzkiego autorstwa.

W pełnym raporcie można oznaczać akapity jako przejrzane i dodawać notatki. Postęp i notatki są zapisywane lokalnie w przeglądarce, jeśli jej pamięć jest dostępna. Menu „Postęp i podsumowanie” pozwala wyeksportować je do JSON i zaimportować z powrotem do raportu tej samej analizy; import zastępuje bieżący postęp. Plik jest powiązany z identyfikatorem analizy i może zawierać poufne notatki. Chronić go tak jak pełny raport. Opcja „Drukuj podsumowanie / PDF” otwiera okno drukowania przeglądarki; można w nim wybrać zapis do PDF. Podsumowanie zawiera identyfikator i nazwę źródła, serie, decyzje oraz notatki, więc również może zawierać dane poufne.

Przeczytaj wybrane fragmenty w kontekście, sprawdź źródła, dane oraz historię zmian, jeśli jest dostępna. Podpisy i tekst z pomiarami bywają schematyczne. Raport może pomijać elementy dokumentu; sprawdź ostrzeżenia i pokrycie. Wynik może pomagać organizować lekturę, ale sam nie uzasadnia zarzutu ani decyzji wobec autora.

Nie wyznaczamy progu na podstawie pojedynczej pracy ani samych kolorów. Przyszła walidacja wymaga niezależnych prac ludzkich, AI i mieszanych, podziału po autorach i pracach oraz pomiaru fałszywych alarmów i czułości na odłożonym zbiorze. Do tego czasu progi autorstwa i prawdopodobieństwa użycia AI nie są dostępne.
