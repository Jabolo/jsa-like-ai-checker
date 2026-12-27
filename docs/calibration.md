# Kalibracja naukowa i czytnik v3

Celem jest pomiar błędów reguły wyboru fragmentów do lektury. Odsetek słów wskazanych przez Checker nie określa udziału AI w pracy. Wyniki nie odtwarzają działania systemu JSA. Nie należy na ich podstawie rozstrzygać o autorstwie ani samodzielności studenta.

## Uruchomienie lokalne

W repozytorium wykonaj `uv sync --frozen`. Polecenia poniżej zakładają uruchamianie `uv run --frozen jsa` z tego katalogu. Dla zwięzłości używamy nazwy `jsa`. Po aktywacji środowiska przez `source .venv/bin/activate` wskaże ona bieżącą wersję. Dodanie `--json` daje jeden dokument JSON na standardowym wyjściu. Błąd ma niezerowy kod wyjścia.

```bash
umask 077
export JSA_HOME="$HOME/.local/share/jsa"
jsa corpus audit --json
jsa corpus discover --year-to 2021 --language pl
jsa calibrate report
```

Ten zestaw poleceń nie wysyła tekstu ani nie uruchamia GPU. Raport bez nazwy zbioru przedstawia stan lokalnego rejestru prac. Domyślne `discover` wyświetla plan zapytań. [Obsługa metadanych](sources.md) jest opcjonalna. Katalog bibliograficzny nie zasila rejestru automatycznie.

### Co wymaga decyzji człowieka

| Decyzja | Czynność automatyczna po decyzji |
|---|---|
| Podstawa korzystania z każdego pliku, tożsamość wersji, pseudonimy i historia powstania | Sprawdzenie manifestu, sumy SHA-256, powiązań oraz ograniczeń |
| Akceptacja wydobycia narracji, danych osobowych i zakresu dalszego użycia | Zamrożenie odczytu, podział, pomiary liczbowe i wznawianie |
| Zgoda na przekształcenia i dowody interwencji | Plan podmian, ślad wersji, kontrola zakresów i zgodności źródeł |
| Zgoda na konkretną sesję oraz konto przy wysyłaniu tekstu do Colaba | Kontrola całej kolejki, limitów, kontekstu i zwolnienia sesji |
| Wybór metod, jednostki błędu i próby przed analizą | Dopasowanie, rejestracja reguł, zamknięta ocena, raporty i kontrola zgodności |

## 1. Rejestr i kontrola materiału

Pracuj w wydzielonym prywatnym katalogu. Spis bez manifestu sprawdza nazwy i typy plików, bez odczytu treści. Szablon zawiera ścieżki względne, więc jest prywatny. Przekazanie wypełnionego manifestu z `--dry-run` sprawdza już pliki i ich sumy.

```bash
jsa corpus import "$APPROVED" --dry-run --template "$PRIVATE/draft.jsonl"
jsa corpus import "$APPROVED" --manifest "$PRIVATE/approved.jsonl" --dry-run
jsa corpus import "$APPROVED" --manifest "$PRIVATE/approved.jsonl"
jsa corpus prepare
jsa corpus audit --details
jsa corpus review --id d001 --private-preview "$PRIVATE/d001.json"
```

Przykładowy kształt pojedynczej linii JSONL. Uzupełnij ewidencję rzeczywistymi dowodami. Domyślnie wszystkie uprawnienia są wyłączone.

```json
{"id":"d001","path":"d001.docx","author_id":"p001","family_id":"f001","label":"historical","year":2020,"degree":"master","discipline":"engineering","institution":"u01","language":"pl","intervention":"unverified","source":"","license":"","provenance":"","permissions":{"local_analysis":false,"remote_inference":false,"ai_transformation":false,"redistribution":false},"independence":false,"development_only":true}
```

- Pola `source`, `license` i `provenance` identyfikują źródło, podstawę korzystania i dowody powstania. Sam rok do 2021 pozwala kwalifikować pracę jako kandydata historycznego. Nie dowodzi autorstwa. Dla współczesnych kontroli ludzkich potrzebne są wiarygodne dowody, np. historia wersji. Rzeczywiste użycie pomocy AI wymaga udokumentowanej interwencji.
- `historical` i `human` są kontrolami. `machine` oznacza pełne wygenerowanie, `mixed` ingerencję w część materiału, `unknown` brak wystarczającej etykiety. Przy `mixed` można podać dokładne zakresy `spans` w indeksach słów narracji, od zera, z końcem wyłączonym. Brak zakresów uniemożliwia ocenę granic zmian. Opisz rodzaj ingerencji w `intervention`, model w `generator` i rewizję w `revision`.
- `independence=true` jest poświadczeniem opartym na źródłach. Nie nadaje go import ani wynik detektora. `development_only=true` trwale ogranicza materiał, np. znaną pracę używaną przy projektowaniu metody. Nie włączaj materiałów z niepotwierdzonym pochodzeniem do badania potwierdzającego.
- Stosuj jednolite pseudonimy autora we wszystkich jego pracach. `family_id` łączy wersje i pochodne. Identyfikatory, słowniki grup i nazwy prób mają być neutralnymi kodami. Dane osobowe oraz dowody zgód przechowuj oddzielnie. W raportach pojawiają się kody grup i małe liczebności. Raporty są przeznaczone do prywatnej pracy.
- DOCX, Markdown, TXT i PDF przechodzą lokalną ekstrakcję. Kontroluj podpisy, tabele, wzory, załączniki, język i tytuły. PDF może utracić układ. Moduł nie wykonuje OCR. Krytyczne błędy blokują zatwierdzenie. Detekcja danych osobowych jest heurystyczna. `privacy=cleared` dokumentuje przegląd w granicach udzielonych uprawnień, bez gwarancji anonimowości.
- Przygotowanie jest wznawialne. Weryfikuj prywatny podgląd i oryginał. Po potwierdzeniu podaj `prepared_sha` z przeglądu i odsyłacz do dowodu. Zmiana treści wymaga nowej wersji.

```bash
jsa corpus review --id d001 --prepared-sha "$READ_SHA" --evidence "$REVIEW_REF" --confirm-privacy
jsa corpus audit
```

## 2. Zamrożenie i profil ludzkich kontroli

```bash
jsa corpus split --dataset dev-01 --development-only --id d001
jsa corpus score --dataset dev-01
jsa calibrate reference --dataset dev-01
jsa calibrate report --dataset dev-01 --output "$PRIVATE/reference.html"
```

Profil tworzą wyłącznie ludzkie kontrole z części rozwojowej. Każda rodzina wnosi jedną medianę na warstwę. Wymagane minimum pięciu rodzin jest technicznym progiem opisu. Nie jest liczebnością wystarczającą do walidacji. Warstwy uwzględniają długość, rozdział, dyscyplinę i położenie w sekcji. Liczymy także szersze grupy do celów eksploracyjnych. Przy wyborze fragmentów w v3 wymagane jest dopasowanie długości, rozdziału i dyscypliny. Okna 150, 300 i 600 słów nakładają się. Krótsze odcinki mierzymy osobno. Pokrycie liczy każde słowo jeden raz.

Przy większym korpusie zamiast podziału wyłącznie rozwojowego użyj poniższego wzorca.

```bash
jsa corpus split --dataset pilot-01 --seed 42 --holdout institution=u07 --holdout generator_family=llama
```

Domyślne udziały wynoszą 60%, 20%, 20% na poziomie grup, osobno według obecności kontroli i interwencji. Przydziały wymuszone mają pierwszeństwo. Podział uwzględnia autora, rodzinę, identyczne pliki, znormalizowane tokeny i podobne teksty. Heurystyka podobieństwa porównuje pięciowyrazowe ciągi na podstawie 128 najmniejszych skrótów z progiem 0,75. Wykrywa część bliskich kopii. Nie rozpoznaje każdej parafrazy. Sprawdź raport duplikatów. Wcześniejsze przydziały wiążą kolejne wersje w tym samym rejestrze. Pochodne zachowują przydział źródła.

## 3. Kontrolowane interwencje

```bash
jsa corpus variants --plan "$PRIVATE/pilot.yaml" --dry-run
```

[Instrukcja wariantów](variants.md) obejmuje H0, H1 i A1–A7, udziały 0, 5, 10, 25, 50, 75 i 100%, rozmieszczenie zmian, odpowiedzi z plików i opcjonalny lokalny model. Dla materiału odłożonego zarejestruj recepturę przed podziałem. Standardowy przebieg nie wysyła tekstu do zewnętrznych usług generowania. Po utworzeniu warianty wymagają ponownego przeglądu i nowego zbioru z zamrożonym przydziałem. Ręczna weryfikacja jakości i faktycznych ingerencji pozostaje konieczna.

## 4. Pomiary w partiach

```bash
jsa corpus score --dataset dev-01 --backend bielik --reuse-v2 "d001=$PRIVATE/full.json" --dry-run
jsa corpus score --dataset dev-01 --backend bielik --reuse-v2 "d001=$PRIVATE/full.json"
jsa calibrate reference --dataset dev-01 --backend bielik
```

Bez `--remote` brakujący wynik Bielika zatrzymuje przebieg. Import pełnego pomiaru v2 wymaga zgodności modelu, źródła, narracji, kontekstów sekcji, metadanych i strat tokenów. Punkty zapisu zawierają liczby i skróty. Nie zawierają tekstu. Pomiary lokalne i pomiary Bielika zapisujemy w oddzielnych plikach Parquet. DuckDB obsługuje ich kontrolowany odczyt. Wartości Top-10 i krzywizny dotyczą całych akapitów. Nie są kopiowane do krótszych okien.

Dla wyraźnie uprawnionych materiałów `--remote` wymaga osobnego zezwolenia `remote_inference`, przeglądu prywatności i oczekiwanego konta wskazanego przez `JSA_COLAB_ACCOUNT`. Zanim uruchomisz sesję, porównaj konto przez `colab whoami` i sprawdź plan. Nagłówki, identyfikatory źródeł i etykiety nie są częścią danych wejściowych modelu. Treść analizowanej narracji jest przesyłana do Google. Domyślne limity wynoszą 4 dokumenty, 60 000 słów na partię i 1 sesję. Ograniczaj kolejkę przez `--role`. Nie dopuszczaj do wysyłki danych osobowych.

```bash
jsa corpus score --dataset pilot-01 --backend bielik --role development --remote --dry-run
```

## 5–6. Zamknięta ocena

```bash
jsa calibrate run --arm pilot-01:local --compare --output "$PRIVATE/run-01"
jsa calibrate run --arm pilot-01:local --compare --output "$PRIVATE/run-01" --execute
```

`run` wczytuje wyłącznie dane lokalne. Pierwsze polecenie sprawdza plan. Drugie dopasowuje wszystkie reguły, rejestruje je razem przed testem, ocenia i tworzy katalog z `index.html` oraz potwierdzeniem sum plików. Powtarzaj `--arm` dla wszystkich porównań współdzielących dane. `--compare` dodaje ustalony z góry model drzew. Dla maskowanych abstraktów dodaje także pomiary całych fragmentów. `--with-second` używa przygotowanego lokalnie drugiego modelu. Odłożone dane nie służą do wybierania parametrów. Po poznaniu wyniku poprawki metody wymagają nowej, niezależnej próby testowej.

Wariant krokowy z jednym protokołem wygląda następująco.

```bash
jsa corpus score --dataset pilot-01 --role development --role calibration
jsa calibrate fit --dataset pilot-01 --target-fpr 0.01 --compare
jsa calibrate reserve --arm pilot-01:local
jsa corpus score --dataset pilot-01 --role test
jsa calibrate evaluate --dataset pilot-01
jsa calibrate report --dataset pilot-01 --output "$PRIVATE/study.html"
```

[Metody statystyczne](statistics.md) opisują regułę, miary i przedziały. W sześciu widokach użytkownik przegląda korpus, odniesienie, interwencje, walidację, symulator progu i odporność. Suwak pokazuje wyłącznie część kalibracyjną. Zasada ustalona przed testem pozostaje stała.

## 7. Indywidualny raport v3

```bash
jsa v3 "$PRIVATE/input.docx" --dataset dev-01 --backend bielik \
  --reuse-v2 "$PRIVATE/full.json" --discipline engineering \
  --output "$PRIVATE/reader.html"
```

Opcjonalny `--baseline-v1` wskazuje pełny eksport tej samej wersji dokumentu. Przy pracy spoza próby udostępnij również kody `--author-id` i `--family-id`. Porównanie sprawdza zgodność wersji, wyklucza odniesienie do siebie i odrzuca zbiory innych gatunków. Brak potwierdzonej walidacji daje jawny brak decyzji przy zachowaniu pomiarów i informacji o pokryciu. Do zbiorczego `run` można dołączyć `--case`, `--case-dataset`, `--case-previous`, `--case-v1`, `--case-discipline`, `--case-author-id` i `--case-family-id`.

Jeśli dostępny jest domyślny pomiar v2, raport przelicza unię słów wybranych przez akapity i okna. Pokazuje wyniki dla progów 1,0, 1,5 i 2,0 na tych samych pomiarach. Porównanie z v1 oddziela liczbę zmierzonych akapitów od liczby akapitów, które przy danym układzie mogły wejść w serię. Wskazania obu wersji porównujemy na tym samym zakresie narracji. Podpisy nie zwiększają jej mianownika.

Dla formatu DOCX czytnik sprawdza dodatkowo wariant utworzony wyłącznie w pamięci. Zmienia odstępy po akapitach na 11 punktów i dodaje podpis przed co trzecim akapitem obiektu dokumentu. Ponownie odczytuje plik i porównuje tekst, kolejność, przypisanie do sekcji i klasyfikację. Tylko przy takich samych wejściach powtarza wybór v2 na wcześniejszych pomiarach i zlicza akapity, w których zmieniły się granice wskazań. Nie uruchamia kolejnej sesji GPU. Ten sprawdzian konkretnej pracy nie wpływa na progi ani na bramki walidacji.

Wymagania czytnika obejmują polski materiał w każdej części, kompletną informację o uczelniach i generatorach, niezależne prace kontrolne, górną jednostronną granicę 95% dla błędów w rodzinach do 1%, co najmniej 80% czułości na pełnych generacjach, pokrycie co najmniej 99%, kompletne etykiety, próbę nowej uczelni i rodziny modelu oraz stałość wektorów po wstawieniu pomijanych elementów układu. Ten ostatni sprawdzian ma stałe wejścia modelu. Nie bada wszystkich możliwych konwersji PDF i DOCX. Minimalna liczba niezależnych kontroli w odłożonym teście przy zerze błędów wynosi 299. Dokumenty rozwojowe nie liczą się do tego minimum. Spełnienie warunków nie daje podstaw do stwierdzenia pochodzenia tekstu.

### Trzy priorytety lektury

Aby otworzyć eksperymentalną listę lektury, wskaż ocenioną wcześniej [maskowaną próbę Śmigiel](benchmark.md) z porównaniem czterech sygnałów. Przykład używa próby prac `dev-01` do sprawdzenia warunków walidacji i osobnej próby abstraktów `public-masked` do określenia kolejności lektury.

```bash
jsa v3 "$PRIVATE/input.docx" --dataset dev-01 --backend bielik \
  --reuse-v2 "$PRIVATE/full.json" --discipline engineering \
  --priorities-from public-masked --output "$PRIVATE/priorities.html" --json
```

Wymagany jest domyślny pomiar v2 z kontekstem sekcji, progiem 45 słów i bez zewnętrznych odniesień. Czytnik odtwarza wskazania z pomiarów, sprawdza istniejący punkt zapisu dla zarejestrowanego pliku i potwierdza zgodność środowiska z pilotażem. Dla materiału znanego rejestrowi po sumie pliku lub narracji wymagane jest zatwierdzenie dokładnie tego pliku i jego odczytu (`prepared_sha`). Identyczne bajty mogą dawać różne odczyty zależnie od formatu. Czytnik weryfikuje zapis eksperymentu, model i próg przed użyciem. Nie dopasowuje niczego na otwieranej pracy. Brak lub niespójność wskazanej próby przerywa polecenie. Pominięcie `--priorities-from` zachowuje dotychczasowy raport. Przy powtarzaniu `calibrate run` z `--case` oraz `--case-previous` można dodać `--case-priorities-from public-masked`. Próba musi być oceniona już podczas kontroli planu.

| Priorytet | Które słowa trafiają na listę | Zastosowanie |
|---|---|---|
| Wysoki | Wspólna część wskazań v2 i czterech sygnałów | Od tego miejsca zacznij lekturę. |
| Kontekstowy | Słowa wskazane tylko przez v2 | Sprawdź ciąg akapitów, także na granicach okien. |
| Dodatkowy | Pozostałe słowa akapitu wskazanego przez cztery sygnały | Oceń osobno wpływ terminologii, liczb i układu opisu. |

Porównanie obejmuje akapity rozpoznane jako polskie, od 45 do 500 słów włącznie, z pomiarem Bielika i wyznaczonym priorytetem akapitowym v2. Język jest szacowany heurystycznie. v2 wybiera słowa z akapitów i okien przy wartości co najmniej 1,5. Druga reguła wybiera cały akapit po ścisłym przekroczeniu progu. Wykorzystuje średnią stratę, odsetek Top-10, krzywiznę na 100 tokenów i zmienność wygładzonej straty. Dodatkowa część akapitu wynika z różnicy zakresów. Model nie wskazuje samodzielnie granic wewnątrz akapitu.

Słowa liczymy raz. Jeśli v2 wybiera 60 ze 100 słów, a druga reguła cały akapit, 60 słów ma priorytet wysoki i 40 dodatkowy. Akapit figuruje w obu filtrach i tylko raz na wspólnej liście. Osobny filtr zachowuje słowa wskazane przez v2 poza zakresem porównania. Nie wliczamy ich do żadnego z trzech priorytetów. Karty podają udział w całej narracji bieżącego zakresu. Panel metody pokazuje też udział w słowach porównanych. Kreska oznacza brak porównania, zero oznacza brak wskazań po wykonaniu porównania.

Raport otwiera pierwszą część rozpoznaną jako wyniki, a w razie jej braku całą pracę. Można wskazać część, priorytet lub fragment mapy, uporządkować akapity według miejsca w pracy i rozwinąć sąsiadujące fragmenty v2 oraz wkład sygnałów. Filtr „Z pomiarami” korzysta z klasyfikacji v2 dla akapitów z co najmniej dwiema rozpoznanymi wartościami pomiarowymi. Filtry listy nie zmieniają sum na kartach. Oznaczenia lektury znikają po odświeżeniu.

Obie reguły korzystają z tych samych pomiarów. Pilotaż obejmował maskowane fragmenty abstraktów mierzone oddzielnie. Tutaj stosujemy jego zamrożoną regułę do oryginalnego tekstu w kontekście sekcji. Liczba akapitów przechodzących filtr pilotażu opisuje różnicę warunków. Nie ogranicza listy ani nie potwierdza trafności. Bramka walidacji prac pozostaje niezależna. `selected` może pozostać puste, gdy w `priorities` są już słowa do lektury. Żaden odsetek nie mierzy udziału AI.

**Prywatność.** Domyślnie HTML zawiera identyfikatory porządkowe akapitów, zakresy słów i pomiary bez treści pracy. Opcja `--include-text` w bezpośrednim poleceniu `v3` z priorytetami dodaje do HTML pełne akapity z co najmniej jednym wskazaniem, także v2 poza porównaniem. Mogą zawierać dane osobowe. Zapisz plik w prywatnym katalogu, poza synchronizacją, i nie udostępniaj go. Eksport jest lokalny z uprawnieniami `0600`. Treść akapitów nie trafia do wyniku JSON ani pakietu `calibrate run`. Przy ponownym uruchomieniu wskaż nową nazwę pliku.

## Prywatność, wycofanie i wznowienie

- Domyślne miejsce to `$JSA_HOME/research`. Prywatne pliki mogą zawierać treść, metadane, historię wersji i dane osobowe. Baza SQLite zawiera pełny odczyt po kompresji oraz lokalną ścieżkę źródła. Nie zapewnia szyfrowania. Nie synchronizuj jej z publicznym repozytorium. Materiał wejściowy pozostaje w miejscu wskazanym przez właściciela.
- `jsa corpus withdraw --id d001 --confirm-withdrawal` blokuje rekord, kopie z tą samą sumą pliku lub narracji, pochodne tych rekordów i ponowne użycie zależnych zbiorów w rejestrze. Operacja nie usuwa automatycznie kopii, zrzutów, historii, zewnętrznych raportów ani punktów zapisu. Sprawdź je osobno zgodnie z polityką retencji.
- Rejestr uwzględnia ograniczenia z metadanych oczekujących kopii. Nie otwiera ich treści do porównania podobieństwa przed zatwierdzeniem. Dla tej samej treści ograniczenia obowiązują również pośrednio przez zgodne sumy plików lub narracji. Przy blokowaniu kolejnego testu i weryfikacji autora uwzględniamy także skróty powiązań zachowane w innych zamrożonych zbiorach. Późniejsze powiązania, które łączą odrębne grupy w badaniu lub zmieniają ich dozwolony przydział, blokują dalsze wykorzystanie tej próby. Nowe powiązania z daną pracą wykluczają porównanie jej z własną rodziną.
- Przed rezerwacją GPU i ponownie przed wysłaniem archiwum sprawdzane są konto i aktywne uprawnienia. Rejestr blokuje równoległy zapis na czas przekazywania pliku. Zmiana zatwierdzona przed tym etapem zatrzymuje transfer. Nie można cofnąć rozpoczętego transferu. Zgody są ponownie weryfikowane przed kolejną partią i zapisaniem wyników. Zmiana danych rejestru podczas tworzenia raportu wymaga ponownego wygenerowania. Lokalny adapter generowania sprawdza dostęp do źródła przed każdym wysłaniem fragmentu do modelu.
- Wersja transportu z dodatkową kontrolą przed wysyłką zachowuje zgodność poprzedniego pomiaru. W kodzie podano dokładne sumy dwóch wersji sterownika po sprawdzeniu identyczności obliczeń i danych modelu. Inna zmiana pliku unieważnia zgodność pamięci podręcznej.
- Rejestracja poświadczeń i sum chroni przed przypadkową zmianą materiału. Osoba kontrolująca lokalny magazyn nadal może go zmienić. Rejestr nie jest niezależnym repozytorium prerejestracji badania.
- W razie przerwania uruchom ponownie plan z identycznymi danymi. Gotowe pomiary podlegają kontroli wersji i sum. Utwórz nowy katalog raportu. Wycofanie kodu polega na powrocie do wcześniejszej wersji w oddzielnym środowisku. Nie zmieniaj historycznych pomiarów. Polecenia `check` i `v2` zachowują własne zasady korzystania z Colaba i nie używają rejestru badawczego.
- [Procedura odtworzenia Śmigla](benchmark.md) obejmuje osobny publiczny materiał porównawczy. Weryfikację podstawowego środowiska wykonuje `uv run --frozen python -m unittest discover -s tests`. [Drugi model](second-model.md) ma osobne środowisko i test opcjonalny.
