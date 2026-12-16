# MCP — poprawki po przeglądzie PR #1

Punktem odniesienia jest [wersja 2b310d48](https://github.com/dlubom/HDMapping/tree/2b310d48194a41fe8ccac9e7a49361c7c522c78f) w [drafcie #1](https://github.com/dlubom/HDMapping/pull/1).
Dowody poniżej dotyczą tej wersji. Na początku karty sprawdź zachowanie bieżącej bazy.
[Stan kart](review-status.md) i [prompt R01](prompts/R01.md) pozwalają zacząć w nowym czacie.

## Zasady serii R

- Jedna karta na czat, kolejno R01–R13. Każda dziedziczy zweryfikowany wynik poprzedniej. Pracuj na wspólnym `mcp/development` w `dlubom/HDMapping`. Zasady tworzenia gałęzi `mcp/pXX` i przekazywania kart P dotyczą poprzedniej serii.
- Sprawdź adresy remote, stan pracy i SHA zdalnej gałęzi. Zachowaj cudze zmiany. Przy zmianie bazy sprawdź różnice i uwzględnij nowy stan bez przepisywania historii. Nie otwieraj ani nie scalaj PR, nie wypychaj do upstream lub main i nie wydawaj wersji.
- Obowiązują [AGENTS.md](../../AGENTS.md), [projekt](design.md), [ograniczenia globalne](implementation-plan.md#global-constraints) i [standard jakości](quality.md). Zachowaj decyzje z [historii P00–P17](status.md), w tym domyślne MCP ON i odroczony odbiór Claude Desktop.
- Przy poprawce najpierw odtwórz problem na kodzie produkcyjnym. Ogranicz diff do karty. Sprawdź przypadek błędny i poprawny oraz zgodność dotychczasowych wywołań. Nie zmieniaj wzorca trajektorii ani tolerancji. Przy zmianach przetwarzania użyj też realnego nagrania poza repozytorium i natywnego odczytu. Testuj logikę, bez automatyzacji wyglądu GUI.
- Zrób przegląd zmian, `git diff --check` i `git diff --submodule`. Dla zmian kodu wykonaj obowiązujące kontrole Go/C++ i [macierz CI](quality.md#macierz-github-actions) dla dokładnego SHA kodu na forku. Dla samych dokumentów sprawdź spójność, linki i diff. Commity wyłącznie dokumentacyjne oznacz `[skip ci]`.
- Zapisz raport w `plans/mcp/results/RXX.md` i zaktualizuj [status R](review-status.md). Podaj bazę, zakres, środowisko, wersje, komendy, badany SHA oraz dowody przed i po dla każdego kryterium. Oznacz wyniki PASS, FAIL lub NOT RUN. Uzasadnij kontrole poza zakresem. Zachowaj historyczne raporty P.
- Wykonaj commit i zwykły push na fork. Zweryfikuj opublikowane pliki i zdalny SHA. Odróżnij go od SHA testowanego kodu. Pełny odbiór oznacza PASSED. Przy braku wymaganego dowodu lub niepowodzeniu zapisz INCOMPLETE i wskaż, co pozostało.
- Przekaż [prompt do nowego czatu](prompts/review-next-task-template.md) i zakończ. Po PASSED przekaż wyłącznie kolejną kartę, po INCOMPLETE kontynuację tej samej. Po R09 potrzebna jest decyzja właściciela przed R10. Po R13 przekaż wynik końcowego odbioru.

Ścieżki w kartach są względne wobec głównego katalogu repozytorium. Numery linii odnoszą się do wersji z przeglądu.

## R01

**Step 1 — ochrona istniejącego pliku przy eksporcie** · [P05](results/P05.md) · [P07](results/P07.md)

W `apps/lidar_odometry_step_1/step1_operations.cpp` funkcja `deliver` (192–230) dopuszcza zwykły plik i przekazuje `!native` do `MovePublishedPath` w `processing/src/ResultPublisher.cpp`. Próba z eksportem poses zastąpiła treść istniejącego pliku. Zbadaj też `export_file`, `validate_scope` i wywołanie z `lidar_odometry_gui.cpp`.

- [ ] Odtwórz kolizję przez `step1.export` poza katalogami nagrania i migawki. Bez jawnej zgody na zastąpienie zwróć czytelny konflikt i zachowaj bajty starego pliku. Obecny kontrakt nie zawiera zgody. Wystarczy odmowa nadpisania bez dodawania nowej opcji.
- [ ] Zabezpiecz sam moment publikacji, także gdy inny zapis utworzy cel po sprawdzeniu ścieżki. Sprawdź dwa zapisy do tej samej nazwy. Tylko jeden może opublikować wynik.
- [ ] W `processing/tests/step1_operations_test.cpp` sprawdź nowy i zajęty cel. Obejmij LAS, LAZ, trajektorię i poses. Zweryfikuj zachowanie bez `destination` i eksportu kompletnego. Uruchom `processing-step1` i `processing-publication`. Poza zakresem są obliczenia LIO i przebudowa CLI.

## R02

**Step 3 — trwałość wyniku po eksporcie z GUI** · [P04](results/P04.md) · [P16](results/P16.md)

W `apps/multi_session_registration/multi_session_registration.cpp` po `connectProject` i zastosowaniu wyniku katalogi sesji należą do publikacji. Funkcja `export_project_files` (1251–1291) zapisuje obok sesji. W próbie z `WriteProjectTrajectory` dodanie `0/0_trajectory_tum.txt` spowodowało błąd `Snapshot owned files do not match the manifest` w `processing/src/SnapshotStore.cpp`.

- [ ] Otwórz projekt w żywym GUI, zastosuj wynik i wybierz **Save all marked trajectories → Save all as TUM TXT**. Sprawdź również wspólny folder, CSV, LAS/LAZ i przekroje korzystające z tego samego mechanizmu.
- [ ] Eksport z zarządzanego projektu zapisuje w bezpiecznej lokalizacji poza migawką. Zachowaj lokalizacje dla zwykłych projektów i pełną kontrolę manifestu. Kolejka należy do R11.
- [ ] Porównaj inwentarz i skróty plików przed i po. Ponownie użyj tej samej migawki w `list_project_items` i `project.save`. Sprawdź `processing-project-export` oraz `processing-snapshot`.

## R03

**Koordynator — timeout i anulowanie procesów** · [P03](results/P03.md)

W `apps/hdmapping_mcp/internal/supervisor/process.go` funkcje `exchange` i `stopProcess` czekają bez limitu na odpowiedź lub zakończenie procesu nadzorującego. Próba z milczącym procesem trwającym 9 s dała około 9,01 s zarówno dla timeoutu 5 s, jak i anulowania po 200 ms.

- [ ] Odtwórz brak `hello` oraz zawieszenie po starcie. Użyj kontrolowanego procesu testowego i ograniczonego czasu oczekiwania. Sprawdź proces nadzorujący i workera oddzielnie.
- [ ] Sprawdź sprzątanie w `supervisor.go` i `recovery.go`. Po anulowaniu nie pozostaje osierocony worker. Zachowaj ochronę wejść do zakończenia procesu i pierwszeństwo potwierdzonej publikacji.
- [ ] Kolejne zadanie otrzymuje wolne miejsce, a `Scheduler.Close` kończy pracę. Sprawdź też zwykłe odłączenie klienta, restart i testy `cmd/mcp/lifecycle_test.go`. Uruchom testy Go i race zgodnie ze standardem.

## R04

**Step 3 — indeksy więzów w MJP** · [P14](results/P14.md) · [P15](results/P15.md)

W `apps/multi_session_registration/project_io.cpp` funkcja `ReadProjectSettings` konwertuje indeksy przed walidacją. Dla dwóch sesji z jednym skanem `ValidateProjectScanIndices` zaakceptowała `index_from = 0.9` jako 0 oraz `index_session_to = 4294967297` jako 1.

- [ ] Sprawdź typ i zakres przed konwersją wszystkich czterech indeksów sesji i skanów. Odrzuć wartości ułamkowe, ujemne, przepełnienia i indeksy poza rzeczywistym zakresem. Błąd nie może zmienić otwartego projektu.
- [ ] Rozszerz `processing/tests/project_io_test.cpp` o powyższe przypadki i poprawne wartości graniczne. Otwórz ponownie prawidłowy starszy MJP i porównaj końce więzów. Bez zmian optymalizatora.

## R05

**Step 2 — współrzędne lokalne LAS/LAZ** · [P13](results/P13.md)

Prześledź `apps/multi_view_tls_registration/step2_io_operations.cpp` (749–759) i `save_all_to_las` w `core/include/Core/export_laz.h`. Przy zerowym offsecie punkt X = 1,25 m z przesunięciem skanu +4 m miał po odczycie globalnie 5,25 m, lokalnie 9,25 m. GUI opisuje układ pierwszego skanu.

- [ ] Sprawdź transformację `T_pierwszy⁻¹ · T_skan · p` względem pierwszego wybranego skanu. Użyj także obrotu z przesunięciem, niewybranego skanu 0 i niezerowego offsetu. Rozróżnij współrzędne punktu i offset nagłówka LAS.
- [ ] Dodaj odczyt przez LASzip w `processing/tests/session_io_operations_test.cpp`. Dla powyższego przykładu lokalne X ma wynieść 1,25 m. Sprawdź pozostałych użytkowników funkcji i zachowanie eksportu globalnego. Nie zmieniaj jednostek czasu.

## R06

**Step 2 — jednostki czasu w LAS/LAZ** · [P13](results/P13.md) · [P16](results/P16.md)

W `core/src/point_cloud.cpp` odczyt przypisuje surowy `gps_time`. W `core/include/Core/export_laz.h` ścieżka `writePoint` mnoży go przez 10⁹. Test `processing/tests/session_io_operations_test.cpp` (138–156) oczekuje dla tego samego punktu 2,125 × 10⁹ w pliku zbiorczym i 2,125 w osobnym.

- [ ] Prześledź źródła i jednostki dla wariantów LAS/LAZ w krokach 1–3, w tym przekrojów i trajektorii. Odróżnij czas z rekordu LAS od czasu obliczanego w sekundach. Ogranicz zmianę do potwierdzonych błędów konwersji.
- [ ] Sprawdź dwa kolejne cykle importu i eksportu przez LASzip dla układów globalnego, lokalnego i osobnych plików. Surowe 2,125 pozostaje 2,125. Uwzględnij czas zerowy, opcję pomijania zer i rzeczywiste nagranie. Porównaj geometrię, ID skanów i intensywności. Nie zmieniaj trajektorii LIO.

## R07

**Step 2 i 3 — sesje MJS i JSON** · [P13](results/P13.md) · [P14](results/P14.md)

W `apps/multi_view_tls_registration/step2_io_operations.cpp` funkcja `Materialize` dopuszcza JSON, ale `ReadNativeSessionTracks` w `processing/src/NativeSessionResult.cpp` wymaga rozszerzenia `.mjs`. Próba odczytu identycznych metadanych przeszła dla `.mjs`, a zawiodła dla `.json` i `.MJS`. W `apps/multi_session_registration/project_capture.cpp` podobny warunek pomija ślady.

- [ ] Otwórz tę samą poprawną sesję w obu formatach i przy różnej wielkości liter. Oddziel wymagania wejścia od walidacji własnej publikacji. Zachowaj limity metadanych i odrzucanie niepoprawnych danych.
- [ ] W `processing-session-io` i `processing-project-io` sprawdź zachowanie `enu_origin`, `gnss_measurements` i `tum_trajectory` po zapisie i ponownym otwarciu, również w pełnym eksporcie projektu po odłączeniu źródła.

## R08

**Step 2 — obserwacje, przekroje i RMS** · [P13](results/P13.md)

W `apps/multi_view_tls_registration/step2_io_operations.cpp` import ustawia `observations`, a `write_roi` wymaga też `intersections`. W `multi_view_tls_registration_gui.cpp` (8666–8675) nowe obserwacje zastępują stare, ale `ObservationPicking::add_intersection` dopisuje obszary. Zweryfikuj oba przypadki w działającym kodzie.

- [ ] Odtwórz bez GUI ciąg `session.open → session.import_observations → export_result` z formatem `intersection_csv`. Porównaj centra, obszary, zawartość przekrojów i RMS z tymi samymi danymi w żywym stanie.
- [ ] Zaimportuj kolejno A i B o różnych środkach i znanych odchyłkach dla co najmniej dwóch skanów. Sprawdź powiązanie RMS z właściwym obszarem, także dla podzbioru skanów. Zachowaj niezależne ręczne edycje zgodnie z kontraktem GUI. Dodaj regresję w `processing-session-io`.

## R09

**Step 1 — audyt CLI, GUI i MCP** · [P07](results/P07.md) · wyłącznie analiza

W `apps/lidar_odometry_step_1/` porównaj `lidar_odometry_gui.cpp`, `step1_operations.cpp`, `recording_capture.cpp` i `odometry_capture.cpp` z `recording_sources/` oraz `apps/hdmapping_mcp/internal/mcp/step1.go`. CLI przyjmuje też BAG/MCAP, a wejście `recording` wymaga katalogu. Obie ścieżki korzystają z `compute_step_1` i `compute_step_2`.

- [ ] Rozpisz odpowiedzialności i duplikację od wejścia i TOML do wyniku. Porównaj działanie na plikach i niezapisanym stanie, raporty błędów, postęp, kolejkę, anulowanie, ponowienie i odłączenie klienta.
- [ ] Na tych samych danych Parking i ustawieniach porównaj czas, szczyt pamięci, zajętość dysku i koszt utrwalania wejść. Pokaż osobne przebiegi i wersje. Porównaj wyniki bajtowo oraz przez natywny odczyt. Oddziel wyniki P07 od bieżących pomiarów.
- [ ] Oceń według tych samych kryteriów pozostawienie obecnej architektury, wspólny silnik C++ oraz uruchamianie istniejącego CLI przez koordynator tam, gdzie wystarcza. Wskaż jedną rekomendację, koszty, ograniczenia i minimalny zakres R10. Nie zmieniaj produktu, testów ani CI.
- [ ] Po odbiorze analizy przedstaw właścicielowi decyzję. Wstrzymaj R10 do wyraźnego wyboru wariantu. Zatwierdzenie listy kart nie rozstrzyga tej decyzji.

## R10

**Step 1 — realizacja zatwierdzonego wariantu** · wymaga raportu R09 i decyzji właściciela

- [ ] Przytocz decyzję w raporcie i ogranicz diff do uzgodnionych miejsc wskazanych w R09. Jeśli wybrano pozostawienie architektury, odnotuj decyzję i jej weryfikację bez wymuszania refaktoryzacji.
- [ ] Porównaj przed i po według procedury R09. Zachowaj dotychczasowe opcje CLI, formaty wejściowe, domyślne parametry, stan GUI, samodzielny CLI i kontrakt zadań. Nie rozszerzaj obsługi formatów bez uzgodnienia.
- [ ] Sprawdź ścieżki CLI, GUI i MCP oraz build OFF. Porównaj LAZ, CSV, poses i metadane. Wyjaśnij różnice, w tym pola czasu. Sprawdź trajektorię bez zmiany goldenów i tolerancji.

## R11

**Wspólna kolejka ciężkich operacji GUI i MCP** · [Q20](design.md) · [P06](results/P06.md)

W `apps/multi_session_registration/multi_session_registration.cpp` (3323–3329) **Save all point clouds as single LAZ** wywołuje bezpośrednio `save_all_sessions_to_las`. Funkcja `projectWorkAvailable` sprawdza stan lokalny. Prześledź również przyciski w `lidar_odometry_gui.cpp` i `multi_view_tls_registration_gui.cpp` aż do `jobs.submit` i `internal/jobs/scheduler.go`.

- [ ] Sporządź listę ciężkich operacji trzech GUI, istniejących wyjątków i potwierdzonych obejść. Usuń nieuzgodnione obejścia przy MCP ON. Zachowaj format, zakres, widoczność, ID sesji i lokalizację wyników, z uwzględnieniem R02.
- [ ] Przy limicie 2 uruchom zadania na niezależnych stanach z GUI i MCP. Trzecie czeka, anulowanie zwalnia rezerwację, zamknięcie okna nie niszczy zadania. Sprawdź błąd startu koordynatora, tryb OFF i niezależne CLI. Testuj kontrakt mostu i kolejki.

## R12

**Kontrole jakości i zawartość paczek** · [standard jakości](quality.md) · [P17](results/P17.md)

W `processing/CMakeLists.txt` (54–81) target `processing_step1_engine` pomija `hdmapping_processing_target` z `cmake/processing_quality.cmake`. Zweryfikuj rzeczywiste polecenia kompilacji, nie tylko ustawienia CMake.

- [ ] Porównaj nowe targety i zmienione jednostki z zakresem ostrzeżeń, clang-tidy, ASan/UBSan i osobnego TSan. Sprawdź flagi kompilacji i linkowania, wykrycie testów i propagację błędów w istniejącym CI. Zamknij potwierdzone luki bez osłabiania reguł.
- [ ] Porównaj rzeczywistą zawartość Windows deploy, DMG i DEB przy ON/OFF z instalacją. Sprawdź, które testy trafiają do paczek i czego wymaga `scripts/check_mcp_install.py`. Rozróżnij narzędzia testowe od zależności produktu. Zachowaj sprawdzenia relokacji i projekcji przy zmianach pakowania.

## R13

**Odbiór regresyjny całej serii** · wymaga odebranych R01–R12

- [ ] Zweryfikuj raporty i dokładny SHA końcowego kodu. Uruchom odpowiednie regresje R01–R12 oraz pełną macierz ON/OFF z odczytem wyników i sprawdzeniem gotowych paczek. Podaj linki do jobów, wersje, identyfikatory danych i skróty artefaktów.
- [ ] Na rzeczywistych danych przejdź w Codex przez kroki 1 → 2 → 3 → eksport, bez GUI i z żywym stanem. Porównaj z CLI w obsługiwanym zakresie. Sprawdź odczyt natywny, kompletność po odłączeniu źródeł, geometrię, czas i identyfikatory.
- [ ] Sprawdź kolejkę, anulowanie, utratę odpowiedzi, zamknięcie klienta i GUI, awarię oraz restart koordynatora. Odróżnij odzyskanie wyniku od ponownego wykonania zadania.
- [ ] Podaj werdykt dla serii R i pozostające ograniczenia, w tym odroczony zakres Claude Desktop. Nie zamykaj historycznych braków bez dowodów. Zakończ raportem bez uruchamiania kolejnej karty, merge ani wydania.
