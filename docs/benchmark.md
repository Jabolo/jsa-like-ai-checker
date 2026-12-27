# Śmigiel · zewnętrzna próba na polskich abstraktach

Ten eksperyment sprawdza przenoszenie wyników na fragmenty abstraktów naukowych i ich maszynowe kontynuacje. Nie zawiera zweryfikowanych prac dyplomowych. Nie wolno nim zastępować niezależnej walidacji na pracach, wyznaczać liczby niezależnych autorów ani szacować skali użycia AI przez studenta.

## Odtworzenie

```bash
uv run jsa corpus benchmark --dry-run --json
uv run jsa corpus benchmark --json
uv run jsa corpus benchmark --offline --json
```

Podgląd nie korzysta z sieci. Pierwsze uruchomienie pobiera z Zenodo 10 plików o łącznym rozmiarze 61 290 097 bajtów. Weryfikuje rozmiary i SHA-256 przed analizą, a pełne pliki źródłowe przetwarza w pamięci. Wyniki trafiają wyłącznie do `$JSA_HOME/research/sources/benchmark/smigiel` (domyślnie pod `~/.local/share/jsa`). Pliki mają tryb 0600, katalog próbki 0700. Importer nie wysyła tekstu do usług zewnętrznych. Ponowne wywołanie sprawdza sumy obu plików w lokalnym manifeście i odmawia nadpisania zmienionych danych. Aby niezależnie odtworzyć pobranie, użyj innego, pustego prywatnego katalogu `JSA_HOME`.

## Źródło i warunki

Źródłem jest [Śmigiel, rekord Zenodo 18919631](https://zenodo.org/records/18919631) na licencji [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Zbiór opracowali Jakub Strebeyko, Alina Wróblewska i Piotr Przybyła. Publikacja [Śmigiel Dataset, LREC 2026](https://aclanthology.org/2026.lrec-1.828/) opisuje sposób przygotowania materiału. Korzystamy z wierszy oznaczonych `plsc` w metadanych Zenodo. Źródłowy [zbiór PLSC](https://huggingface.co/datasets/rafalposwiata/plsc) obejmuje abstrakty naukowe i wskazuje CC0 1.0. Wybrano podzbiór, usunięto część rekordów i dodano metadane. Treść wybranych fragmentów zachowano. Dostęp i pomiar kontrolny wykonano 27 grudnia 2026 r.

## Protokół smigiel-plsc-v1

Każdy wiersz JSONL zawiera identyfikator, tekst, SHA-256 tekstu, liczbę słów według reguły v2, etykietę `key` (0 człowiek, 1 model), `label`, `model`, strategię dekodowania, źródło, podział i liczony od zera indeks w pliku źródłowym. Zachowano oryginalne nazwy modeli i strategii. `author_id` jest puste, ponieważ publikacja nie dostarcza identyfikatorów autorów. Żaden rekord nie jest dowodem niezależności prac dyplomowych.

| Plik wynikowy | Podzbiór Zenodo | Pole split | Człowiek | Model |
|---|---|---|---:|---:|
| sample.jsonl | training | train | 600 | 600 |
| sample.jsonl | testA | test_a | 138 | 138 |
| sample.jsonl | testB | test_b | 197 | 197 |
| paired_beta.jsonl | RAW_testbeta.csv | test_beta | 383 | 383 |

**Próba główna.** W `sample.jsonl` wiersze pochodzą z gotowych, oczyszczonych zestawów. Każdy zachowuje podział źródłowy. Dobór progu i uczenie można prowadzić tylko w obrębie `train`. Zestawy testowe służą wyłącznie do oceny. Nie odtwarzamy z podobieństwa treści domniemanych par, więc `family_id` jest puste.

**Druga próba.** W `paired_beta.jsonl` każda para pochodzi z jednego wiersza źródłowego i dostaje jeden `family_id`. Pole `text` z CSV jest fragmentem ludzkim, a `gen` kontynuacją modelu Llama 3.3 70B Instruct. Model o etykiecie `llama-lg` nie występuje w próbie treningowej. Rodzinę zachowujemy tylko wtedy, gdy oba fragmenty przejdą filtry. Nie kopiujemy promptów ani prefiksów. Oceniając niepewność, losuj całe pary. Długości i format surowych generacji mogą zmienić wynik, więc nie da się przypisać całej różnicy wyłącznie zmianie modelu.

**Nie łącz obu ocen.** Część materiału beta posłużyła do budowy opublikowanych testów A i B. W pobranej próbce 307 z 766 surowych fragmentów beta współdzieli z którymś z tych testów co najmniej 12 kolejnych słów po normalizacji. Raportuj oba doświadczenia osobno.

## Reguły doboru i ograniczenia

- Długość od 45 do 500 słów. W próbie głównej liczebności obu klas są równe w pasmach 45–59, 60–89, 90–119, 120–179 i 180–500 słów. Algorytm przechodzi kolejno przez pasma, wybiera po jednej obserwacji z każdej klasy według deterministycznego porządku SHA-256 i stosuje limit 600 na klasę w treningu oraz 250 na klasę w każdym z dwóch testów. Surowe pary zachowują własne długości.
- Wyłączamy rekordy z rozpoznanymi danymi osobowymi, wybranymi słowami wrażliwymi lub adresami internetowymi. To ogranicza zakres tematyczny próbki. Filtr nie gwarantuje anonimowości. Materiały pozostają lokalne.
- Dobór odrzuca wspólny ciąg dwunastu słów po normalizacji NFKC i zamianie wielkości liter. Oddzielnie porównuje pary beta z treningiem i innymi parami. Włączenie jednego wariantu nie zależy od wyników klasyfikatora. Test ogranicza dosłowne powtórzenia, ale nie wyklucza zależności tematycznej ani kilku tekstów jednego autora.
- Etykieta języka pochodzi ze zbioru. W kontroli pomocniczej znaleziono cztery fragmenty treningowe i dwa w surowej próbie beta z dużym udziałem angielskich słów funkcyjnych. Kontrola wykrywała co najmniej 8 wystąpień angielskich słów funkcyjnych i ponad dwukrotną przewagę nad polskimi na krótkich listach pomocniczych. Taka heurystyka nie rozstrzyga języka i nie wpływała na dobór.
- Pokrycie i odsetek błędnych wskazań opisują tę próbkę i jej schemat doboru. Nie przenoś częstości klas na populację studentów. Dla par surowych jednostką losowania jest para. Liczbę próbek i niepewność dla każdej oceny podawaj osobno.

Manifest zawiera wersję protokołu, źródło, datę, prawa, sposób przekształcenia, sumy plików źródłowych i wynikowych oraz liczby przykładów. Pliki z tekstem i ich pochodne pozostają poza repozytorium kodu.

## Oddzielny protokół porównania metod

Materiał źródłowy pozostaje w magazynie lokalnym. Zewnętrzny pomiar wymaga oddzielnej, ograniczonej zgody. Nie można go uruchomić przez `corpus score --remote` na zbiorze abstraktów. Wszystkie ramiona współdzielące materiał testowy trzeba wskazać przed jego oceną.

```bash
jsa corpus assemble --dataset public-main
jsa corpus assemble --dataset public-beta --paired
jsa corpus pilot --source public-main --dataset public-masked
jsa corpus pilot --source public-main --dataset public-masked --freeze
jsa corpus pilot --source public-main --dataset public-masked --plan
```

1. Część treningowa Śmigla jest dzielona na rozwój i kalibrację w proporcji 75 do 25. Opublikowane części A i B tworzą test główny. Druga próba używa tych samych materiałów rozwojowych i kalibracyjnych oraz osobno raportowanych par beta. Llama w większym wariancie jest nowym rozmiarem modelu. Ta sama rodzina występuje w rozwoju.
2. `smigiel-masked-v1` sprawdza przypiętą sumę opublikowanej, przefiltrowanej próbki. Wykrywa dodatkowe wzorce identyfikatorów i zastępuje wyrazy zawierające wielkie litery słowem „nazwa”, z wyjątkiem zamkniętej listy pospolitych słów. Pomija fragmenty z ponad 20% zastąpień. Filtry mogą zmieniać styl i rozkład dziedzin. Nie gwarantują anonimowości. Sprawdź dopuszczalność konkretnego transferu.
3. Dobór jest deterministyczny według skrótów, oddzielnie w każdej części, paśmie długości i źródłowym podziale. Pary służą wyłącznie wyrównaniu liczebności. Nie oznaczają wspólnego autorstwa. Zbiór kalibracyjny zawiera po sto przykładów w klasie. Z rozwoju i testu usuwamy całe pary do osiągnięcia limitu 60 000 słów łącznie. Partie są rozdzielone kontekstowo na poziomie dokumentów.
4. `--freeze` zapisuje lokalne pochodne bez trwałego prawa wysyłki. `--plan` weryfikuje zestaw i pokazuje `input_sha`. Dopiero świadome potwierdzenie tego skrótu przy wcześniej zweryfikowanym koncie pozwala na jeden start T4. Przesyłka jest budowana z przypiętych danych publicznych. Numery identyfikacyjne rejestru, etykiety, teksty prac i źródłowe pliki nie są częścią przesyłki. Rejestr uruchomienia wyklucza automatyczną ponowną próbę również po błędzie. Po przerwaniu sprawdź stan sesji i lokalnych zapisów.
5. Przy braku uprawnienia do zdalnego pomiaru można wybrać wyłącznie ramiona tekstowe i pominąć opcje drugiego modelu. Po otwarciu testu nie wolno dopisywać metod na tych samych obserwacjach.

Przykład dla odrębnie zatwierdzonego pomiaru. `JSA_COLAB_ACCOUNT` oznacza oczekiwane konto aktualnie zalogowane w Colab CLI. Polecenie nie zmienia konta. `CONFIRMED_INPUT_SHA` pochodzi z zaakceptowanego planu.

```bash
jsa corpus pilot --source public-main --dataset public-masked \
  --confirm-transfer-sha "$CONFIRMED_INPUT_SHA"
```

Drugi model jest opcjonalny. Przygotuj [lokalne środowisko i przypięte pliki](second-model.md). Poniższe polecenie przetwarza próbkę na CPU z wyłączonym pobieraniem dodatkowych danych.

```bash
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 \
  "$PY" -B -c 'from jsa.cli import main; raise SystemExit(main())' \
  corpus second --model-path "$JSA_SECOND_MODEL" --dataset public-masked
```

Wspólne uruchomienie wykonaj najpierw bez `--execute`, aby zweryfikować kompletność wejść. Każdy pomiar obejmuje te same fragmenty danego ramienia. Wyłączony jest zdalny tryb ratunkowy.

```bash
jsa calibrate run --arm public-masked:local --arm public-masked:bielik \
  --arm public-main:local --arm public-beta:local \
  --compare --with-second --output "$PRIVATE/experiment" --execute
```

Regresje okien korzystają z lokalnych cech tekstowych albo z ich połączenia ze stratami tokenów Bielika. Modele porównawcze obejmują pojedynczą cechę, drzewa oraz reguły dla całych fragmentów. Cztery sygnały to średnia strata tokenów, odsetek Top-10, krzywizna przeliczona na 100 tokenów i odchylenie wygładzonej straty. Dodatkowe porównania obejmują stratę polskiego GPT-2 oraz obie straty łącznie. Rozdzielczość pomiaru całego fragmentu nie pozwala wnioskować o granicach edycji wewnątrz tego fragmentu.

W teście lokalnym na parach beta przycinamy obie wersje do krótszej długości. Wymieniamy centralny odcinek o najbliższej całkowitej liczbie słów dla udziałów 0, 5, 10, 25, 50, 75 i 100%. Przykłady z różnymi udziałami są zależne. Zapisujemy liczbę oznaczonych tekstów, sumy słów podmiany i wskazania oraz ich część wspólną. Test nie symuluje procesu redakcji prowadzonego przez studenta.
