# Przykładowa praca: analiza danych

## Wprowadzenie

Celem przykładowego opracowania jest przedstawienie sposobu porządkowania danych przed analizą tekstu. Dokument został przygotowany wyłącznie na potrzeby sprawdzenia programu i nie przedstawia rzeczywistych wyników badań. Zawiera kilka rozdziałów, zwykłe akapity, listy, tabelę oraz wykres. Dzięki temu można porównać, czy oba formaty zachowują kolejność i granice elementów.

W analizie przyjęto prosty podział pracy na przygotowanie materiału, wykonanie pomiaru oraz omówienie rezultatów. Każdy etap opisano osobno, aby w raporcie łatwo odnaleźć odpowiedni fragment. Szczególną uwagę zwrócono na polskie znaki, interpunkcję oraz liczbę słów w akapicie, ponieważ te elementy mogą wpływać na działanie parsera i późniejsze obliczenia.

## Metoda

Przygotowanie próby polegało na utworzeniu trzech wariantów oznaczonych literami A, B i C. Dla każdego wariantu zapisano czas potrzebny na wykonanie tych samych czynności. Liczby w tabeli są fikcyjne i służą wyłącznie do demonstracji. Użycie identycznej treści w obu plikach ułatwia porównanie rezultatów ekstrakcji oraz ocenę kompletności rozdziałów.

W pierwszym kroku sprawdzono kompletność danych oraz usunięto puste rekordy. Następnie uporządkowano nazwy pól i przygotowano zestawienie zbiorcze. Na końcu porównano trzy warianty, zachowując tę samą kolejność operacji. Opis ten jest celowo wystarczająco długi, aby przekroczyć próg czterdziestu pięciu słów stosowany przez analizator akapitów w przygotowanym środowisku testowym.

- Zebrać dane wejściowe i sprawdzić ich kompletność.
- Porównać trzy warianty według tej samej procedury.

| Wariant | Czas (min) | Liczba prób |
| --- | --- | --- |
| A | 45 | 3 |
| B | 32 | 3 |
| C | 24 | 3 |

## Wyniki

Najkrótszy czas przygotowania odnotowano dla wariantu C, a najdłuższy dla wariantu A. Wartości przedstawione na wykresie odpowiadają danym w tabeli, lecz sam obraz nie powinien zostać potraktowany jako tekst pracy. W rzeczywistym badaniu należałoby dodatkowo podać warunki pomiaru, liczbę powtórzeń oraz zakres niepewności uzyskanych wyników.

![Wykres fikcyjnych czasów](wykres.png)

## Wnioski

Przykład pokazuje, że poprawność analizy zależy nie tylko od obliczeń modelu, lecz także od jakości odczytu dokumentu. Jeśli granice akapitów lub nagłówków zostaną zmienione, porównanie wyników może być utrudnione. Dlatego przed uruchomieniem pełnej analizy warto sprawdzić podgląd tekstu i upewnić się, że struktura odpowiada dokumentowi źródłowemu.
