# Jak interpretować kalibrację

Model służy do ustalenia kolejności czytania. Wynik liniowy wyraża nasilenie sygnału na skali ustalonej podczas dopasowania. Nie przypisujemy mu znaczenia prawdopodobieństwa autorstwa ani udziału AI w dokumencie. Etykieta eksperymentalna opisuje znaną interwencję. Korekta językowa i wygenerowanie całego tekstu wymagają oddzielnej interpretacji.

## Protokół

1. Przed podziałem usuń duplikaty, potwierdź historię plików i powiąż wszystkie redakcje pracy i prace tego samego autora. Zapisz plan doboru dokumentów, grup dziedzinowych, progów i rozdzielenia autorów. Osobno wyznacz odłożone generatory lub uczelnie. Sam podział po autorze nie sprawdza przenoszenia wyniku na inne uczelnie lub modele.
2. Przed pomiarem wybierz populację, główną definicję interwencji i cel FPR. Jeśli celem jest wykrywanie generowania akapitów, opracuj osobne badanie dla korekty językowej. Zmiana progu po lekturze raportu testowego wymaga nowej próby testowej.
3. W części rozwojowej dopasuj parametry skalowania i regresję. Na części kalibracyjnej wybierz wartość progową. Dopiero po zamrożeniu modelu oblicz wyniki testu. Funkcja `evaluate` nie dopasowuje żadnego parametru.
4. Przed interpretacją sprawdź liczbę niezależnych rodzin, braki pomiarów, rozkład długości, rozkład dziedzin i interwencji. Wypisz także wyniki modelu z jedną cechą. Nie wybieraj po fakcie lepszego wariantu na podstawie testu.

W plikach JSON regułę oznaczono jako `jsa-research-logit-1`. Odcisk obejmuje współczynniki, skalowanie, cechy, identyfikatory podziału, docelowy FPR, próg i model porównawczy. Wykrywa przypadkową zmianę operacyjnych parametrów. Autentyczność źródła i integralność pozostałych danych zależą od kontroli dostępu do plików i rejestru badań. Odciski identyfikatorów oraz nazwy podgrup mogą być wrażliwe.

## Obserwacje i wagi

Funkcja `fit(development, calibration, target_fpr=0.01)` korzysta z okien o dodatniej długości. Przedziały słów mają początek włączony i koniec wyłączony. Słowo o indeksie 0 jest pierwszym słowem narracji. Ten sam porządek i definicja słowa obowiązują dla adnotacji i okien.

| Etykieta | Dopasowanie | Ocena przy zamrożonym progu |
|---|---|---|
| `historical`, `human` | Okna kontrolne | Kontrole, również do oceny fałszywych wskazań |
| `machine` | Wszystkie okna interwencji | Cała narracja z interwencją |
| `mixed` | Tylko okna w całości zawarte w oznaczonym obszarze | Dokument z interwencją, lokalizacja na podstawie oznaczonych zakresów |
| `unknown` | Pominięte | Wyłącznie opis pokrycia |

Dla tekstu mieszanego bez zakresów można ocenić wskazanie dokumentu, ale nie można ocenić jego lokalizacji. Przypadek bez okien pozostaje bez wyniku dokumentu i wchodzi do zestawienia braków. Zbyt krótka lub rozproszona interwencja może nie dostarczyć w pełni oznaczonego okna do dopasowania. Sprawdź `development.skipped_labeled_documents`.

Algorytm scala przechodnio powiązania przez `author_id`, `family_id`, SHA pliku i, jeżeli dostępny, SHA znormalizowanej narracji. Jeżeli ten sam identyfikator, autor, rodzina dokumentów lub odcisk występuje w różnych częściach eksperymentu, obliczenia są wstrzymane. Podobieństwo nieidentycznych wersji i kompletność informacji o autorach wymagają wcześniejszego audytu.

Każda z dwóch klas otrzymuje połowę całkowitej wagi. W obrębie klasy dzielimy ją równo między niezależne rodziny, następnie między dokumenty rodziny. Wewnątrz dokumentu każde objęte pomiarem słowo dzieli swój udział równo między obejmujące je okna treningowe. Suma wag obserwacji odpowiada liczbie rodzin dostarczających okna. Dzięki temu duża liczba redakcji, długi tekst i wspólne słowa w wielu oknach mają ograniczony wpływ.

Standaryzacja używa ważonej średniej i odchylenia standardowego z części rozwojowej. Stała cecha otrzymuje skalę 1. Stosujemy logistyczną regresję z regularyzacją L2 i parametrem `C=1`. Dodatkowy model z jedną cechą używa średniej straty tokenów, a przy braku pomiarów neuronowych współczynnika zmienności długości zdań. Oba modele przechodzą ten sam protokół osobno.

## Reguła wskazania

Wynik dokumentu to maksymalna wartość liniowa wśród jego okien. Rodzina kontrolna otrzymuje najwyższy wynik z jej ocenionych kontroli. Dla celu α i liczby m zmierzonych rodzin kontrolnych porządkujemy te wyniki malejąco i wybieramy element o indeksie `floor(α × m)`, licząc od zera. Wskazanie następuje wyłącznie powyżej progu. Remisy na granicy nie wyzwalają wskazania. Przy celu 1% oraz 30 rodzinach próg jest największą wartością w kontrolach. Brak wskazań w tej samej próbie wynika wówczas z konstrukcji reguły.

Tak ustalony próg ogranicza empiryczną częstość wskazań rodzin kontrolnych w części kalibracyjnej. Zależność od długości dokumentu pozostaje możliwa. Wartości bezwzględne z różnych konfiguracji lub modeli nie muszą być porównywalne.

Do analizy czułości na zmianę progu służą wyłącznie dane kalibracyjne. Wykresy ROC i precyzja–pełność są próbkowane do 50 punktów każdy. ROC AUC i średnia precyzja (AP) są liczone na pełnych wynikach dokumentów. Ocena testowa udostępnia liczby przy ustalonym progu i zbiorcze miary rankingowe. Różnice w częstości klas wpływają na precyzję, także wtedy, gdy FPR i czułość są podobne.

## Wnioskowanie i ograniczenia

- `fpr` i `tpr` dotyczą ocenionych dokumentów. `family_fpr` zlicza rodziny kontrolne zawierające przynajmniej jedno fałszywe wskazanie. `family_tpr` wymaga trafienia wszystkich ocenionych dokumentów z interwencją w danej rodzinie.
- Przedziały `fpr_ci95` i `tpr_ci95` są dwustronnymi dokładnymi przedziałami dwumianowymi na poziomie rodzin. `fpr_upper95` jest osobną, jednostronną górną granicą 95% dla rodzin. Obliczamy je wyłącznie dla odłożonej próby prac, gdy dla wszystkich etapów potwierdzono `scope=thesis` oraz `independence=true`. Dla próbek demonstracyjnych i nieakademickich stosujemy wyłącznie wyniki opisowe. Zależne obserwacje, dobór celowy, nierzetelne etykiety, wielokrotna ocena tych samych dokumentów lub dobór progu na danych testowych mogą unieważnić interpretację przedziału.
- Przy zerze błędów w n niezależnych rodzinach kontrolnych jednostronna granica wynosi `1 − 0.05^(1/n)`. Dla 298 rodzin przekracza 1%, dla 299 wynosi około 0,997%. Pole `target_supported` dotyczy wyłącznie tego kryterium FPR i wymaga braku dokumentów bez wyniku. Nie oznacza akceptacji czułości, kompletności odczytu ani trafności lokalizacji. Wynik jednej podgrupy nie przenosi się automatycznie na inne. Przedziały podgrup nie mają korekty na wielokrotne porównania.
- `localization` liczy sumy słów po scaleniu przedziałów osobno w każdym dokumencie. Precyzja to słowa wspólne względem wskazanych. Pełność to słowa wspólne względem objętych interwencją. IoU to część wspólna względem sumy obu obszarów. Fałszywe wskazania w kontrolach pogarszają precyzję. Oznaczone słowa pominięte przez pomiar pogarszają pełność. Interwencja może obejmować fragmenty zachowane bez zmiany. Interpretacja zależy od protokołu adnotacji.
- Brak mianownika daje `null`, w tym przy braku którejś klasy dla ROC AUC i AP. Brak danych uczących jednej klasy lub kontroli do ustalenia progu zatrzymuje dopasowanie.

Regresje syntetyczne uruchamia `python -m unittest tests.test_statistics_research`. Weryfikują rozdzielenie prób, zliczanie rodzin, wagi nakładających się okien, remisy, przedziały ufności, brakujące etykiety, integralność JSON i lokalizację zakresów.

## Zaplanowane porównanie z drzewami

Drugą metodą jest klasyfikator `GradientBoostingClassifier` z rodziny modeli wzmacnianych gradientowo. Wariant `jsa-research-boost-1` ma z góry ustalone 64 drzewa o głębokości do dwóch podziałów. Tempo uczenia wynosi 0,05, a każde rozgałęzienie musi zostawić w liściu co najmniej pięć okien i 2% całkowitej wagi próbki. Stosujemy stratę logistyczną, zerowy wynik początkowy, pełną próbkę na każdym kroku i ziarno 20261227. Liczba etapów jest stała.

Dopasowanie, ważenie rodzin, kontrola powiązań między próbami, sposób agregacji i liczenie lokalizacji podlegają temu samemu protokołowi co regresja. Każdy model wyznacza własny próg na tych samych rodzinach kontrolnych przy wspólnym docelowym FPR. Progi i wartości funkcji decyzyjnych mają różne skale. Porównujemy częstości wskazań oraz lokalizację na tej samej odłożonej próbie. W małej próbie może powstać model zwracający jeden stały wynik. Wyniki porównania są opisowe, a wybór modelu na ich podstawie wymaga osobnego niezależnego sprawdzenia.

Operacyjna część modelu to dane liczbowe JSON. Każdy węzeł wewnętrzny zawiera kolejno indeks cechy, próg oraz lewe i prawe poddrzewo, a liść przechowuje pojedynczy przyrost. Porównujemy współrzędne po zaokrągleniu do `float32` z progami o precyzji `float64`, tak jak w scikit-learn. Wynik okna stanowi sumę przyrostów razy tempo uczenia. Walidacja sprawdza wersję, parametry, wymiary, dopuszczalne indeksy i głębokości oraz odcisk modelu. Test `python -m unittest tests.test_boost` porównuje przenośny odczyt i `decision_function` na próbkach syntetycznych, także tuż przy granicach podziału, z tolerancją bezwzględną 10⁻¹².
