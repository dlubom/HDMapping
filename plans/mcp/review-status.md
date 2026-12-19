# MCP — stan poprawek po przeglądzie

[Plan R01–R13](review-plan.md) zatwierdzony 2026-12-16. Wspólna gałąź [mcp/development](https://github.com/dlubom/HDMapping/tree/mcp/development) w [drafcie #1](https://github.com/dlubom/HDMapping/pull/1).
[Historia P00–P17](status.md) pozostaje osobno. Odbiór Claude Desktop jest odłożony.

**Następny czat** — [kontynuacja R01](results/R01.md#dalszy-odbiór). [Macierz po aktualizacji z main, f18f4665](https://github.com/dlubom/HDMapping/actions/runs/50511378597) ma **7 PASS, 1 FAIL, 0 NOT RUN**. macOS ARM64 ON/OFF zaliczono na obu SHA. W [Ubuntu bundled ON](https://github.com/dlubom/HDMapping/actions/runs/50511378597/job/155858254477#step:18:1) test `processing-step2-registration` pod Valgrindem przekroczył limit 90 s. Zależny Package **NOT RUN**. Przed rozpoczęciem R10 wymagany jest wybór wariantu po audycie R09.

| Karta | Zakres | Stan | Raport |
| --- | --- | --- | --- |
| [R01](review-plan.md#r01) | Ochrona plików przy eksporcie Step 1 | INCOMPLETE | [R01](results/R01.md) |
| [R02](review-plan.md#r02) | Trwałość wyników po eksporcie z GUI | TODO | — |
| [R03](review-plan.md#r03) | Timeout i anulowanie procesów | TODO | — |
| [R04](review-plan.md#r04) | Indeksy więzów MJP | TODO | — |
| [R05](review-plan.md#r05) | Współrzędne lokalne LAS/LAZ | TODO | — |
| [R06](review-plan.md#r06) | Jednostki czasu LAS/LAZ | TODO | — |
| [R07](review-plan.md#r07) | MJS, JSON i ślady odniesienia | TODO | — |
| [R08](review-plan.md#r08) | Obserwacje, przekroje i RMS | TODO | — |
| [R09](review-plan.md#r09) | Audyt Step 1 CLI, GUI i MCP | TODO | — |
| [R10](review-plan.md#r10) | Realizacja wariantu wybranego po R09 | TODO | — |
| [R11](review-plan.md#r11) | Wspólna kolejka GUI i MCP | TODO | — |
| [R12](review-plan.md#r12) | Kontrole jakości i paczki | TODO | — |
| [R13](review-plan.md#r13) | Odbiór regresyjny | TODO | — |

TODO oznacza kartę nierozpoczętą. Po pracy zmień jej stan na PASSED lub INCOMPLETE, dodaj odsyłacz do raportu i zaktualizuj wskazanie następnego czatu. Zasady odbioru opisuje [plan](review-plan.md#zasady-serii-r).
