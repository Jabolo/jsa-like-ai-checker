# Checker v3.1 · Wyniki techniczne

Protokół wewnętrzny przed badaniem niezależnym. Wersja bazowa v3 to
`e6ed864eb8f35e65ff0b4372e38ad86a612db73c` z gałęzi
`codex/scientific-calibration`. Plik [results31.json](../jsa/research/results31.json)
wiąże regułę pilotażu i sumy kontrolne kodu. Zmiana reguły lub metody wymaga
nowego protokołu przed analizą testową. Praca rozwojowa jest wyłączona z testu.

## Obsługa

Do istniejącego polecenia `jsa v3` z parametrami `--backend bielik --reuse-v2`
i `--priorities-from` dodaj `--technical` i wybierz nowy plik wyjściowy.
Raport otwiera Wyniki, jeśli rozpoznano ten rozdział. Tekst pozostaje poza
raportem, chyba że podano `--include-text`. Zachowaj oba warianty lokalnie.
Bez flagi technicznej pozostaje tryb v3. W JSON `priorities.reviews` zaczyna
się od całego dokumentu, następnie podaje rozdziały w kolejności pracy.

## Plan z góry

- Jednostką jest rodzina autora i pracy. Łączymy wersje, kopie i powiązania
  przed podziałem. Oddzielamy rozwój, kalibrację i jednokrotny test z nową
  uczelnią i rodziną generatorów. Pilot 50 rodzin, po 10 dla informatyki,
  mechaniki, elektroniki, materiałów lub chemii i biotechnologii, służy do
  oszacowania wariancji i liczebności testu. Dane wymagają odrębnej zgody.
- Dwóch niezależnych oceniających bez wglądu w wyniki ustala granice polskich
  Wyników, oddziela dyskusję i uzgadnia sporne etykiety oryginału. M0 oznacza
  zero, M1 jedną, M2 przynajmniej dwie zapisane wartości pomiarowe lub
  statystyczne. Zachowujemy te etykiety w wariantach. Raportowe M0–M2 są
  obliczane dla oglądanej wersji. Nie wpływają na zamrożone grupy odniesienia.
  Równoważymy dyscyplinę, pozycję i długości <90, 90–179, ≥180 słów.
- H0 to udokumentowany oryginał ludzki, H1 redakcja przez człowieka.
  A1 korekta językowa AI, A2 styl, A3 parafraza, A4 rozszerzenie, A5 generacja
  z tabeli, A6 redakcja ludzka po AI, A7 miejscowe wstawki. Zachowujemy
  historię zmian i sprawdzamy liczby, jednostki, kierunek efektów i negacje.
  W każdym wariancie przeliczamy cały dokument w jego kontekście.
- Główna miara to różnica v3 minus v2 w odsetku słów udokumentowanej
  interwencji w otwartych akapitach przy limicie 10% słów rozdziału.
  Liczymy pełny akapit raz. Kończymy przed pierwszym przekroczeniem, nawet
  przy pustej liście. v2 zachowuje kolejność pracy ze wskazaniami poza
  porównaniem. v3 porządkuje porównane akapity według najwyższego priorytetu,
  następnie pozycji. Luki wchodzą do mianownika. Dodatkowo 5%, 20% i całość.
- Średnia po wariantach w rodzinie, potem równe wagi rodzin. Przedział 95%
  z percentyli 10 000 losowań rodzin ze zwracaniem, ziarno 31. Osobno M2
  i M0+M1 w tej samej kolejce oraz każda metoda. Brak mianownika wyłącza
  obserwację z danego podzbioru. Na H0/H1 mierzymy udział otwartych słów.
- Kryteria do przyszłej decyzji obejmują ≥99% słów zmierzonych, makro-F1 ≥0,90
  na H0, zysk ≥5 punktów procentowych z dolną granicą >0 oraz dolne granice
  >−2 pkt w obu grupach. Proponowany limit wzrostu obciążenia H0/H1 przy
  10% to górna granica ≤2 pkt. Wymagamy także replikacji na nowych źródłach.
  Kryteria cząstkowe nie dają certyfikacji ani prawdopodobieństwa autorstwa.

## Odtworzenie statystyk

`jsa results31 przypadki.json --json` liczy wyłącznie statystyki opisowe.
Plik zawiera `protocol` z pola `priorities.protocol` i listę `cases`.
Każdy wpis ma pseudonim `family`, `arm`, pełne `rows` jednego rozdziału
z sekcji reading-data HTML bez treści, `original_m` (mapa ID na uzgodnioną
kategorię) i `targets` (mapa ID na listy przedziałów słów [od, do), od zera,
pusta mapa dla kontroli). Każdy oryginał H0 wprowadzamy raz. Wejście przygotowuje
badacz. Narzędzie nie poświadcza pochodzenia etykiet, niezależności ani zgód.
Macierz pomiarów ma wiersze rzeczywiste i kolumny przewidywane. Brak klasy
wyłącza makro-F1. Brak niezależnych danych pozostawia walidację otwartą.

Testy offline uruchamia `python -m unittest tests.test_technical tests.test_budget tests.test_results31`.
