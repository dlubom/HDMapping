# Przekazanie jednej karty serii R

Po weryfikacji pushu podstaw rzeczywiste wartości i usuń niewłaściwe warianty. Prompt ma wystarczyć bez poprzedniego czatu.
Po INCOMPLETE przekaż tę samą kartę z brakującymi kryteriami. Po PASSED przekaż kolejną z [planu](../review-plan.md).
Po R09 przedstaw warianty i rekomendację. Prompt R10 musi zawierać wyraźną decyzję właściciela. Gdy jej brakuje, przekaż do rozstrzygnięcia tylko tę decyzję, bez zlecania implementacji.
Po zaliczeniu R13 podsumuj odbiór i zakończ serię.

```text
Pracujemy w moim forku https://github.com/dlubom/HDMapping na mcp/development
w istniejącym drafcie PR #1. Wykonaj wyłącznie [RXX — nazwa lub kontynuacja].
Zweryfikowany zdalny SHA po przekazaniu [pełny SHA].
Poprzedni raport [ścieżka i link przypięty do SHA]. Badany kod [SHA].
Stan przekazania [wyniki, ograniczenia, brakujące dowody, wymagane decyzje].

Sprawdź Git, remotes i bieżący zdalny SHA. Zachowaj cudze zmiany.
Uwzględnij przesunięcie bazy bez resetowania lub przepisywania historii.
Przeczytaj AGENTS.md i w plans/mcp/ dokumenty README.md, quality.md, status.md,
design.md, ograniczenia globalne implementation-plan.md, review-status.md,
zasady serii R i wskazaną kartę review-plan.md oraz raport poprzednika.
Pracuj na wspólnej gałęzi mcp/development.

[Konkretny zakres tej karty, dowód lub scenariusz, kryteria odbioru,
testy i wyłączenia. R09 obejmuje wyłącznie analizę. Dla R10 podaj wybór właściciela.]

Zlecam wyłącznie tę kartę, wymagane kontrole według plans/mcp/quality.md,
przegląd, raport plans/mcp/results/[RXX].md, aktualizację plans/mcp/review-status.md,
commit i zwykły push na mcp/development mojego forka. Dla zmian kodu zweryfikuj
macierz CI na dokładnym SHA kodu. Dla samych dokumentów sprawdź linki, spójność
i diff oraz zastosuj [skip ci]. Podaj PASS/FAIL/NOT RUN wraz z dowodami.
Bez otwierania lub scalania PR, zmian main i upstream oraz release.

Sprawdź zdalny SHA i opublikowane pliki. Podaj wynik, ograniczenia, linki,
SHA kodu i końcowy SHA. Przygotuj gotowy prompt nowego czatu według
plans/mcp/prompts/review-next-task-template.md. Po INCOMPLETE kontynuuj
tę samą kartę w nowym czacie, po PASSED przekaż następną z uwzględnieniem
decyzji po R09 i zakończenia po R13. Powtórz zasadę jednej karty, kontroli
z quality.md, raportu, commit/pushu, kolejnego promptu i zatrzymania.
Zakończ po bieżącej karcie.
```
