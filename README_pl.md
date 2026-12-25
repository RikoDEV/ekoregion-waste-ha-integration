<div align="center">

<img src="custom_components/ekoregion_waste/brand/logo@2x.png" alt="Kalendarz odpadów Eko-Region" width="360" />

# Kalendarz odpadów Eko-Region

**Nieoficjalna integracja: terminy odbioru odpadów z eko-region.pl jako kalendarz Home Assistant, który sam się aktualizuje.**

Wybierz gminę, miejscowość i ulicę. Integracja znajdzie harmonogram PDF, odczyta z niego terminy
i sama będzie sprawdzać zmiany.

[Szybki start](#szybki-start) · [Encje](#encje) · [Przypomnienie](#wieczorne-przypomnienie) · [Jak to działa](#jak-to-działa) · [English](README.md)

</div>

---

## Funkcje

- **Dowolna liczba lokalizacji.** Każda to *podwpis* integracji z własnym urządzeniem i kalendarzem.
  Dostępne są wszystkie gminy z eko-region.pl oprócz miasta Pabianice, dla którego strona nie ma
  harmonogramów
- **Automatyczna aktualizacja.** Strona jest sprawdzana co 12 godzin (można zmienić). Niezmieniony
  PDF nie jest pobierany ponownie
- **Zachowuje bieżący rok.** Jesienią Eko-Region podmienia PDF na przyszłoroczny pod tym samym
  adresem. Każdy odczytany rok jest zapisywany, więc grudzień nie znika
- **Działa bez połączenia.** Znane terminy są dostępne, gdy strona nie działa
- **Rozumie szczegóły**: przesunięte dni, np. `7(czw)`, popiół zamiast bio lub razem ze zmieszanymi,
  terminy wielkogabarytów i dokumenty z kilkoma harmonogramami
- **Zgłasza problemy** w *Ustawienia → Naprawy* i nigdy nie zgaduje nieczytelnej daty
- Po polsku i angielsku

## Szybki start

1. W HACS otwórz menu (⋮) → **Niestandardowe repozytoria**, dodaj
   `https://github.com/RikoDEV/ekoregion-waste-ha-integration` jako **Integracja** i pobierz.
   Instalacja ręczna: skopiuj `custom_components/ekoregion_waste` do `config/custom_components/`.
2. Uruchom ponownie Home Assistant.
3. Otwórz **Ustawienia** → **Urządzenia oraz usługi** → **Dodaj integrację** → **Eko-Region Waste
   Calendar** i wybierz lokalizację.
4. Kolejne miejsca dodasz przyciskiem **Dodaj lokalizację** na stronie integracji. Menu obok
   lokalizacji pozwala ją zmienić lub usunąć.

## Encje

| Encja | Znaczenie |
| --- | --- |
| Kalendarz *Odbiór odpadów* | Jedno całodniowe wydarzenie na rodzaj odpadów |
| *Następny odbiór*, *Następne odpady*, *Dni do odbioru* | Najbliższy dzień odbioru i co jest odbierane |
| *Metale i tworzywa sztuczne*, *Papier*, *Szkło*, *Bio*, *Zmieszane*, *Popiół*, *Wielkogabaryty* | Najbliższy termin danego rodzaju; powstają tylko te z Twojego harmonogramu |
| *Odbiór dzisiaj*, *Odbiór jutro* | Włączone, gdy jest odbiór; atrybuty `waste_types` i `waste_names` |
| Zdarzenie *Zmiana harmonogramu* | `new_year` lub `updated`, z terminami `added` i `removed` |
| *Harmonogram ważny do*, *Ostatnie sprawdzenie*, przycisk *Sprawdź zmiany* | Diagnostyka |

Wielkogabaryty bywają ogłaszane jako okres („6 - 14 maja”, codziennie inna miejscowość). Okres jest
widoczny w kalendarzu i własnym sensorze, ale nie włącza *Odbiór jutro*.

## Wieczorne przypomnienie

Schemat wysyła jedną wiadomość z listą odpadów odbieranych następnego dnia:

[![Importuj schemat.](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FRikoDEV%2Fekoregion-waste-ha-integration%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fekoregion_waste%2Freminder.yaml)

## Jak to działa

Strona podaje jeden PDF na miejscowość lub ulicę. Tabela jest w większości zamieniona na krzywe,
więc daty nie są tekstem. Integracja odtwarza operacje rysowania strony, znajduje siatkę i kolorowe
kolumny, a kształty cyfr porównuje ze wzorcami. Kształt, który do niczego
nie pasuje wystarczająco dobrze, jest zgłaszany, a nie zgadywany.

Parser sprawdzono na wszystkich 626 plikach PDF opublikowanych w grudniu 2026 (789 stron, około
49 000 terminów). Odczytano wszystkie strony. Jeden termin miał niezgodny dzień tygodnia: to
błąd w samym dokumencie.

Ograniczenia:

- Uwagi o wielkogabarytach narysowane krzywymi (np. Galewice) nie są odczytywane
- Gdy Eko-Region zmieni układ, zostają ostatnie znane terminy i pojawia się wpis w Naprawach

## Zastrzeżenie

Projekt społecznościowy, niepowiązany z EKO-REGION Sp. z o.o. Harmonogramy należą do ich
właściciela, a rozstrzygający jest zawsze oficjalny dokument. Licencja kodu: [MIT](LICENSE).
