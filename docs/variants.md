# Kontrolowane warianty tekstu

Moduł `jsa.research.variants` przygotowuje pary „źródło i redakcja”. Mierzymy skutki udokumentowanych ingerencji na tych samych fragmentach. Jedna rodzina może mieć wiele wariantów. Liczba niezależnych źródeł pozostaje taka sama.

## Warunki i interpretacja

- Przygotuj dokument w rejestrze i zamroź jego przydział do części rozwojowej, kalibracyjnej lub testowej. Eksperyment wymaga pól `quality="approved"`, `privacy="cleared"` oraz jawnych uprawnień `local_analysis=true` i `ai_transformation=true`. Dodatkowe notatki, fakty oraz materiały do tłumaczenia lub redakcji również wymagają sprawdzenia praw i prywatności przed użyciem.
- Wariant zachowuje identyfikatory źródła, rodziny i autora, przydział do zbioru oraz ewentualne ograniczenie do prac rozwojowych. Otrzymuje `independence=false`, statusy `pending` i wyłączone uprawnienia. Sprawdź treść, cytowania, ślady redakcji, zmianę długości, zgodność językową i zgodność z protokołem. Uprawnienia i wyniki przeglądu potwierdź oddzielnie. Nie publikuj źródła, podmian ani zapisów eksperymentu w repozytorium kodu.
- Wybór fragmentu opisuje zakres ingerencji. Model może zwrócić dokładnie to samo zdanie albo zmienić samą interpunkcję. Tego rodzaju próby wymieniaj oddzielnie w wynikach. Nie traktuj liczby słów w podmienionym fragmencie jako oszacowania autorstwa AI. Załącznik z instrukcjami i odpowiedziami przechowuj prywatnie.
- Pilotaż powinien zawierać osobne kontrole redakcji ludzkiej oraz próby wyłącznie interpunkcyjne. Wybierz ustawienia przed oglądaniem wyników, zapisz wersję środowiska, kodu i modelu. Poza rodzinami dokumentów odłóż do osobnej oceny również rodziny generatorów.

| Kod | Interwencja | Wymagany materiał kontrolny |
|---|---|---|
| H0 | Kopia kontrolna bez zmian, 0% | Zachowuje etykietę źródła. Nie licz jej jako kolejnego autora. |
| H1 | Redakcja człowieka | Wersja przed i po, historia korekty. Etykieta pozostaje nieustalona do sprawdzenia. |
| A1 | Korekta pisowni, gramatyki i interpunkcji | Oryginał i odpowiedź modelu |
| A2 | Korekta stylistyczna | Oryginał i odpowiedź modelu |
| A3 | Parafraza | Oryginał i odpowiedź modelu |
| A4 | Rozwinięcie notatek | Odrębne, sprawdzone notatki do każdego fragmentu |
| A5 | Nowy tekst na podstawie faktów | Odrębny zestaw sprawdzonych faktów do każdego fragmentu |
| A6 | Redakcja odpowiedzi modelu przez człowieka | Wcześniejsza odpowiedź, wersja po redakcji, historia zmian |
| A7 | Tłumaczenie na polski | Fragment w języku źródłowym lub osobny materiał równoległy |

Domyślną etykietą roboczą wariantów AI jest `mixed`. Przy A4 i A5 z podmianą całej narracji przypisywana jest etykieta robocza `machine`. Deklaracja w pliku podmian wymaga potwierdzenia pochodzenia. H1 oraz A6 wymagają udziału człowieka i nie korzystają z adaptera modelu.

## Plan bez zapisu i bez generowania

Przykład API zakłada, że `doc` jest kompletnym słownikiem zatwierdzonego dokumentu z przydziałem `partition`. Wywołania nie modyfikują źródła ani rejestru.

```python
from jsa.research import variants

proposal = variants.plan(
    doc, intervention="A3", percent=25, placement="scattered", seed=42
)
assert "plan_id" in proposal
```

Plan zawiera identyfikatory, współrzędne, sumy SHA-256 i ostrzeżenia. Podmiana wymaga ponownego potwierdzenia zgodności planu i źródła. Zastosuj to samo ziarno dla różnych interwencji na tym samym materiale i zachowaj plan. Do porównań proporcji użyj `PROPORTIONS` o wartościach 0, 5, 10, 25, 50, 75 i 100. Obsługiwane są też inne wartości całkowite od 1 do 100. Dodatni udział zaokrąglamy do najbliższego słowa, przy remisie w górę, z minimum jednego słowa.

| `placement` | Metoda doboru |
|---|---|
| `contiguous` | Ciągły przedział w kolejności czytania |
| `scattered` | Do trzech rozłącznych przedziałów oddzielonych co najmniej jednym słowem, gdy jest to możliwe |
| `paragraph` | Przedział w jednym akapicie wystarczającej długości |
| `chapter` | Przedział w jednym rozdziale wystarczającej długości |
| `whole_chapter` | Cały rozdział najbliższy żądanemu udziałowi, z osobno raportowanym udziałem rzeczywistym |
| `chapters` | Rozkład na co najmniej dwa rozdziały, z uwzględnieniem długości i liczby dostępnych słów |

Granice mogą przecinać zdania. Sprawdź miejsca połączeń po podmianie. Każdy przedział dzielony jest na segmenty w obrębie akapitów. Dla przedziału dotykającego kilku akapitów model otrzymuje osobne zadania, co może wpływać na spójność. Zakresy omijają tabele, podpisy i pozostałe wyłączenia.

## Materiał przygotowany poza modelem

`prompt_requests` zwraca prywatne instrukcje i tekst do każdego segmentu, opcjonalnie ze słownika `inputs` indeksowanego przez identyfikatory segmentów. A4, A5 i A6 wymagają tego słownika. A7 może z niego skorzystać. W tych przypadkach do instrukcji trafia wybrany materiał równoległy. Zachowaj instrukcje i ich skróty z podmianami. Nie wyświetlaj treści instrukcji w logach.

```python
requests = variants.prompt_requests(doc, proposal)
# responses zawiera prywatne odpowiedzi pod kluczami s1, s2 itd.
payload = {"plan_id": proposal["plan_id"], "replacements": responses}
edited = variants.run(
    doc, proposal, transform=variants.supplied(proposal, payload),
    generator=generator_id, revision=revision_id
)
```

Każdy segment musi mieć dokładnie jedną odpowiedź. Używaj pseudonimu redaktora i identyfikatora wersji przy H1. Przy H0 przekaż `transform=None`, `generator="control"` oraz `revision="v1"`. Pytonowy interfejs `run` przyjmuje również własną zaufaną funkcję lokalną o sygnaturze `transform(text, segment) -> str`. Funkcja dostaje potencjalnie poufny fragment. Nie podłączaj do niej niesprawdzonych procesów ani usług.

## Opcjonalny adapter Ollama na tej samej maszynie

Korzystaj wyłącznie z zaufanego, odizolowanego serwera działającego na `127.0.0.1:11434`. Najpierw potwierdź wyłączenie chmury w konfiguracji i logach serwera według [instrukcji Ollama](https://docs.ollama.com/faq#how-do-i-disable-ollamas-cloud-features). Sprawdź dostęp do wag GGUF i dokładny skrót modelu w [lokalnym wykazie modeli](https://docs.ollama.com/api/tags). Potwierdzenie `offline_confirmed=True` jest oświadczeniem operatora. Sam adres lokalny nie dowodzi izolacji sieciowej procesu ani braku zapisu logów lub pamięci podręcznej.

```python
identity = {"generator": local_name_with_tag, "revision": exact_digest}
adapter = variants.ollama(doc, proposal, **identity, offline_confirmed=True)
edited = variants.run(doc, proposal, transform=adapter, **identity)
```

Podaj nazwę w formie `model:tag` i 64 małe cyfry szesnastkowe SHA-256. Dla dodatkowych materiałów przekaż `inputs` do `ollama`. Adapter sprawdza oznaczenia źródła zdalnego i skrót przed oraz po każdym żądaniu. Używa [lokalnego interfejsu generowania](https://docs.ollama.com/api/generate), bez powłoki, pobierania modeli, przekierowań, pośredników i automatycznych ponowień. Zmiana modelu lub ucięta odpowiedź przerywa przetwarzanie. Ziarno i temperatura są zapisywane, ale wynik może zależeć od platformy.

## Współrzędne i dowody

- Wszystkie przedziały są półotwarte i liczone od zera. Słowa liczy `jsa.parser.WORD_RE`. Akapity wyłączone nie zajmują pozycji w indeksie słów. Zakresy znaków odwołują się do indeksów napisów Pythona w znormalizowanym akapicie.
- `plan.segments[].start/end` oraz `chars` odnoszą się do źródła. Pole `spans` zawiera przedziały podmienionych fragmentów w nowej narracji. Pole `changed_spans` obejmuje tylko dodane lub zastąpione słowa w wyniku. Korekta interpunkcji i usunięcie słowa mogą pozostawić tę listę pustą.
- `provenance.trace` zawiera skróty wejścia i wyjścia, zakresy `output_span` i `output_chars` oraz listy `word_edits` i `char_edits`. Każdy wpis ma postać `[start_źródła, koniec_źródła, start_wyniku, koniec_wyniku]`. Puste zakresy reprezentują wstawienie albo usunięcie. Przy powtarzanych frazach istnieje więcej niż jedno prawidłowe dopasowanie. Zapis odwzorowuje różnice między wersjami, nie historię naciśnięć klawiszy.
- Rozróżniaj `target_words`, `treated_source_words` i `provenance.treated_output_words`. Po zmianie długości także mianownik się zmienia. Podstawą końcowego udziału jest `provenance.output_words`. Suma `sha256` wariantu opisuje uporządkowaną reprezentację identyfikatorów i tekstów akapitów. `normalized_sha256` służy wykrywaniu powtórzeń w narracji.
- Wszystkie pomiary modelu są usuwane z kopii podczas generowania wariantu. Po przeglądzie przelicz jego kontekst oddzielnie. Flagi i automatyczne liczniki danych osobowych ułatwiają kontrolę, ale wymagają weryfikacji.

## Warianty w prywatnym rejestrze CLI

Polecenie `jsa corpus variants` obsługuje jeden dokument źródłowy i wiele warunków w jednym pliku YAML. W rejestrze źródło musi mieć zatwierdzoną jakość i prywatność oraz jawne zgody na analizę lokalną i transformację. Każdy warunek sprawdza te wymagania także przy planowaniu. Nie można użyć wcześniejszej pochodnej jako źródła.

### Pilotaż w części rozwojowej

Przykładowy `pilot.yaml` odnosi się do wcześniej zamrożonego zbioru `pilot` i syntetycznego rekordu `tekst-01`. Trzymaj plan, materiały i odpowiedzi w prywatnym katalogu poza repozytorium.

```yaml
dataset: pilot
base_id: tekst-01
variants:
  - intervention: H0
    percent: 0
  - intervention: A2
    percent: 25
    placement: paragraph
    seed: 42
    provider: supplied
    generator: model-lokalny
    revision: "wersja-1"
    # responses: styl.json
```

Najpierw sprawdź liczbę fragmentów i identyfikator `plan_id` warunku A2. Domyślne wykonanie i `--dry-run` zwracają plan bez tekstu, nie zapisują wariantów ani nie wywołują modelu.

```sh
jsa corpus variants --plan pilot.yaml --dry-run --json
```

Jeśli redaktor potrzebuje materiału, poniższe polecenie tworzy prywatny plik z instrukcjami i fragmentami. Działa tylko w części rozwojowej. Każda lista w pliku odpowiada jednemu warunkowi, w kolejności z YAML. Plik powstaje w katalogu `research/requests` z trybem `0600`. Istniejący plik pozostaje bez zmian. Nie wysyłaj go do usług zewnętrznych. Przy wycofaniu źródła usuń ręcznie również wyeksportowane kopie zgodnie z zasadami retencji.

```sh
jsa corpus variants --plan pilot.yaml --execute --export-prompts --json
```

Dla przykładowego pojedynczego segmentu przygotuj `styl.json` i podstaw rzeczywisty identyfikator z planu. Podaj dokładnie jedną odpowiedź dla każdego zwróconego identyfikatora segmentu. Dołącz odpowiedzi tylko wtedy, gdy ich pochodzenie odpowiada zadeklarowanemu warunkowi.

```json
{
  "plan_id": "identyfikator-warunku-A2",
  "replacements": {"s1": "W badaniu porównano słownictwo dwóch grup esejów."}
}
```

Odkomentuj `responses` w planie i zatwierdź wykonanie. Dla A4, A5 i A6 dodaj też pole `inputs` ze ścieżką do pliku JSON, przykładowo `{"s1": "Materiał do rozwinięcia."}`. Przy A7 jest to opcjonalne. Ścieżki do plików JSON muszą być względne i prowadzić do zwykłych plików wewnątrz katalogu planu.

```sh
jsa corpus variants --plan pilot.yaml --execute --json
```

Zamiast odpowiedzi z pliku można podać `provider: ollama`, lokalną nazwę modelu z tagiem jako `generator` i pełny skrót SHA-256 jako `revision`. Pomiń `responses`. Po sprawdzeniu izolacji serwera opisanej wyżej dodaj `--ollama-offline` do polecenia z `--execute`. Opcja nie uruchamia serwera ani nie zmienia jego konfiguracji.

### Z góry ustalona próba kalibracyjna lub testowa

1. **Przed pierwszym podziałem** zarejestruj komplet warunków dla każdego źródła. W YAML podaj przyszłą nazwę zbioru. Możesz sprawdzić wykonalność poleceniem `jsa corpus variants --plan pilot.yaml --freeze-recipe --dry-run --json`. Przydział jest jeszcze nieznany, więc `plan_id` pozostaje pusty. W tym trybie pliki przygotowanych wcześniej odpowiedzi zawierają wyłącznie `replacements`. Jeśli nie masz takich odpowiedzi, wybierz uprawniony, odizolowany model lokalny albo ogranicz eksperyment do części rozwojowej.
2. Zapisz skrót protokołu poleceniem `jsa corpus variants --plan pilot.yaml --freeze-recipe --execute --json`. Przy dostawcy Ollama dodaj `--ollama-offline` również przy rejestracji. Ten krok sprawdza konfigurację, nie wywołuje modelu. Zapis wiąże nazwę zbioru, wersję źródła i kodu generatora wariantów, parametry, wybrane fragmenty oraz skróty materiałów i odpowiedzi. Zachowaj dokładną wersję kodu i wszystkie pliki. Rejestr dopuszcza jeden taki protokół na źródło.
3. Po rejestracji wszystkich planów zamroź podział źródeł poleceniem `jsa corpus split --dataset pilot --json`. Potem wykonaj każdy zarejestrowany plan raz, bez `--freeze-recipe`, niezależnie od przydziału. Po otwarciu testu tej populacji wykonanie na części kalibracyjnej i testowej jest zablokowane. Nie wybieraj korzystnych wyników i zachowaj ewidencję wszystkich nieudanych prób.
4. Sprawdź każdy zapis przez `jsa corpus review --id ID --private-preview prywatny-podglad.json --json`. Zweryfikuj prywatność, poprawność treści, pochodzenie i zgodność z protokołem przed osobnym zatwierdzeniem. Utwórz nowy zbiór z zatwierdzonymi parami. Istniejący manifest źródeł nie zmienia się.

### Zakres zapisu i ograniczenia

Cała partia zapisuje się w jednej transakcji po ponownej weryfikacji źródła, planu i załączników. Błąd w jednym wariancie wycofuje zapis partii. Wywołań modelu i prywatnych eksportów nie da się w ten sposób cofnąć. Rejestr zachowuje autora, rodzinę i przydział, ustawia `independence=false`, `quality=pending` i `privacy=pending`. W odróżnieniu od samego API biblioteki zapis CLI dziedziczy wyłącznie jawne prawo do analizy lokalnej. Kolejne transformacje, przetwarzanie zdalne i redystrybucja pozostają wyłączone.

Prywatne pole `experiment_trace` zawiera plan, historię zmian, identyfikator i wersję generatora oraz skróty protokołu i materiałów. `provenance` w metadanych zawiera skrót tego zapisu. Sprawdzane są kolizje identyfikatorów i sum kontrolnych między częściami zbioru oraz podobieństwo do aktywnych zatwierdzonych dokumentów z pozostałych części. Wykrywanie podobieństwa jest przybliżone. Rejestr nie potwierdzi samodzielnie autorstwa, pochodzenia ręcznie dostarczonych odpowiedzi ani pełnej historii pracy poza narzędziem.
