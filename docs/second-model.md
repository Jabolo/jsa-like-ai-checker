# Lokalny pomiar niezależnym modelem językowym

Moduł `jsa.research.second` oblicza trzy cechy polskiego fragmentu na CPU w FP32. Służy do porównania różnych modeli na tej samej jawnej próbie badawczej. O pochodzeniu tekstu nie można wnioskować z samych strat. Współzależność cech z wynikami Bielika wymaga pomiaru na wydzielonych danych.

## Źródło i warunki

Wykorzystujemy [radlab/polish-gpt2-small-v2](https://huggingface.co/radlab/polish-gpt2-small-v2/tree/e630575c347638b681229e504433bf7669198c9d), Research And Development Laboratory (radlab), licencja [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Model, tokenizator i konfiguracja pozostają bez zmian. Repozytorium projektu zawiera kod pomiaru, bez wag.

- Rewizja `e630575c347638b681229e504433bf7669198c9d` ma [publiczny wykaz plików i identyfikatorów](https://huggingface.co/api/models/radlab/polish-gpt2-small-v2/revision/e630575c347638b681229e504433bf7669198c9d?blobs=true).
- Tylko jawne wywołanie `fetch` pobiera z Hugging Face trzy pliki przez HTTPS, bez uwierzytelniania. Sprawdza rozmiar i SHA-256 przed publikacją. Kolejne wywołanie wykorzystuje zgodne pliki. Błędne pliki pozostają nienaruszone.
- `measure` zawsze sprawdza lokalne pliki. Ładuje tylko wagi SafeTensors i dane JSON przez klasy bibliotek zainstalowanych lokalnie. Brak lub błąd pliku przerywa pomiar bez pobierania czegokolwiek. Moduł nie zapisuje fragmentów ani nie wysyła ich do sieci.

| Plik | Bajty | SHA-256 |
|---|---:|---|
| `config.json` | 912 | `9cd688fa1ae445de058bf27376f63a5e711d23afa93a3113e95b887f3ea8dda4` |
| `tokenizer.json` | 2 375 270 | `5639f9d1b52b39d78c227e50720edb12987f01c67daf73903ecad176f307f475` |
| `model.safetensors` | 503 128 704 | `8c6331a66b16f3873706615f015a50396120b5237ee4750edc2a62cbfaad23e6` |

## Przygotowanie środowiska

Poniższy przykład zakłada macOS ARM64, Python 3.12 i uruchamianie poleceń w katalogu źródłowym. Utwórz oddzielne środowisko w wolnym katalogu. Zależności i model zajmują około 1,1 GiB. Pobranie modelu jest osobnym krokiem. Zależności projektu są potrzebne do wywołania całego modułu badawczego.

```bash
umask 077
BASE="$HOME/.cache/jsa-second"
mkdir -p "$BASE"
uv venv --python 3.12 "$BASE/venv"
PY="$BASE/venv/bin/python"
uv pip install --no-cache --python "$PY" --only-binary=:all: \
  torch==2.8.0 transformers==4.57.6 tokenizers==0.22.1 \
  safetensors==0.6.2 numpy==2.2.6 duckdb==1.5.6 \
  markdown-it-py==4.0.0 pypdf==6.21.4 python-docx==1.2.0 \
  scikit-learn==1.8.0 scipy==1.17.1 pyyaml==6.0.3
uv pip install --python "$PY" --no-deps --editable .
export JSA_SECOND_MODEL="$BASE/model"
"$PY" -B -c 'from jsa.research import second; import os; print(second.fetch(os.environ["JSA_SECOND_MODEL"]))'
```

Weryfikacja offline na tekstach syntetycznych obejmuje również porównanie wyniku grupowego z niezależnym wywołaniem GPT-2 dla pojedynczej sekwencji. W podstawowym środowisku test rzeczywistej inferencji jest pomijany, jeżeli brakuje bibliotek lub katalogu modelu.

```bash
export HF_HOME="$BASE/hf" HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 TRANSFORMERS_OFFLINE=1
"$PY" -B -m unittest tests.test_second -v
```

## Protokół

`second.measure(texts, path)` zwraca iterator wyników w kolejności wejścia. Każdy tekst wymaga od 45 do 500 słów (`\b\w+\b`) i maksymalnie 10 000 znaków. Poszczególne teksty mają osobne konteksty. Model pracuje w trybie ewaluacji bez generowania tekstu, dodatkowego prefiksu i dodatkowych tokenów specjalnych.

Dla sekwencji długości N mierzymy N−1 strat następnego tokenu. Okno obejmuje maksymalnie 1024 tokeny, krok wynosi 512. Część wspólna zapewnia kontekst. Ten sam cel jest liczony tylko raz. Dopisane po prawej stronie wypełnienie krótszych sekwencji nie dostarcza celów ani kontekstu wcześniejszym pozycjom. Jedna partia obejmuje najwyżej osiem sekwencji i 2048 pozycji z wypełnieniem.

| Pole | Interpretacja |
|---|---|
| `nll_mean` | Średnia ujemnego logarytmu naturalnego prawdopodobieństwa rzeczywistego kolejnego tokenu |
| `token_loss_sd` | Populacyjne odchylenie standardowe tych strat bez wygładzania |
| `tokens_per_word` | Wszystkie N tokenów podzielone przez liczbę słów |

`second.signature()` identyfikuje model, dozwolone pliki, wersje głównych bibliotek, schemat pomiaru i rozmiar okien. Przy zmianach sprzętu i bibliotek mogą wystąpić niewielkie różnice numeryczne. Ocena skuteczności wymaga tej samej populacji i tych samych podziałów między modelami. Wyniki badań nad abstraktami nie walidują automatycznie całych prac dyplomowych.
