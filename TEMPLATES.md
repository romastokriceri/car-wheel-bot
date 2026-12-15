# Шаблони публікацій Kleinanzeigen

Де живуть: `post_generator.py` (стандартні, варіанти A/B) і `ka_templates.py` (запаска, дефекти).
Плейсхолдери в {фігурних дужках} підставляє код. Рядки з порожніх полів пропускаються.
Для кожного типу (шини / диски / комплект) бот випадково вибирає варіант A або B.
В кінець кожного поста код додає `ID: NNN`.

"Original" додається перед маркою, якщо марка: Toyota, BMW, VW.

---

## 1. ЗАГОЛОВКИ (до 65 символів)

Шини:
`{set}x {saison}reifen {marke} {grosse} {li}{gi}`
Приклад: 4x Sommerreifen Continental 215/65 R16 98H

Диски:
`{Original }{marke} {zoll} Zoll Alufelgen {pcd} ET{et} {до 3 марок авто}`
Приклад: Com4Wheels 15 Zoll Alufelgen 4x108 ET27 Peugeot Citroën Ford

Комплект:
`{Original }{marke диска} Alufelgen {zoll} Zoll {pcd} ET{et} mit {saison}reifen {grosse шини} {profil}mm`
Приклад: Audi Alufelgen 17 Zoll 5x112 ET56 mit Winterreifen 225/45 R17 8mm

Запаска:
`Reserverad {size} {pcd} – {Notrad|Vollrad} – ID {id}`

З дефектами:
`{n}x {marke} {size} – mit Mängeln, reduzierter Preis – ID {id}`

---

## 2. ТРИ ТЕКСТИ «СТАН» (для дисків і комплектів, вибір за ID)

1. Guter gebrauchter Zustand.
   Normale Gebrauchsspuren vorhanden, keine Beschädigungen.
2. Gepflegter Gebrauchtartikel in gutem Zustand.
   Kleinere Gebrauchsspuren sind vorhanden.
3. Guter Zustand für das Alter.
   Normale Gebrauchsspuren und kleinere Kratzer vorhanden.

---

## 3. ШИНИ — варіант A

Zum Verkauf stehen {set} {saison}reifen der Premium-Marke {marke}.

{marke} {modell}
{grosse} {li}{gi}
DOT {dot}
Profil ca. {profil} mm

Die Reifen befinden sich in einem sehr guten gebrauchten Zustand.

✅ Keine Beschädigungen
✅ Keine Schnitte
✅ Gleichmäßiges Profil
✅ Sofort einsatzbereit

Passend für viele Modelle, z. B.:   (блок лише якщо база знайшла авто)
  — {авто}

✅ Montage möglich
✅ Abholung oder Lieferung möglich

Außerdem haben wir eine große Auswahl an gebrauchten Reifen und Alufelgen auf Lager – für jedes Budget.

Bei Fragen gerne melden.
Schnelle Antwort.

## 4. ШИНИ — варіант B

Zum Verkauf stehen {set} {saison}reifen der Marke {marke} in gutem Zustand.

Technische Daten:
  Hersteller:  {marke}
  Modell:  {modell}
  Größe:  {grosse}
  Saison:  {saison}
  Lastindex / Geschw.:  {li} / {gi}
  DOT:  {dot}
  Profil:  ca. {profil} mm

Alle {set} Reifen gleichmäßig abgefahren, keine Flicken, keine Risse.

Passend u.a. für:
  — {авто}
  — Weitere Fahrzeuge mit der Reifengröße {grosse}
Kompatibilität bitte vor dem Kauf prüfen.

Montage möglich.
Bei Interesse oder Fragen gerne melden.

---

## 5. ДИСКИ — варіант A

Felgendaten:
{Original }{marke} Alufelgen
KBA {kba}
{zoll} Zoll
{et}
{pcd}

DIA {dia}
{loch}-Loch
Größe: {grosse диска}


Zustand:
{один із 3 текстів стану}


Passend u.a. für:
{▪ авто з бази}
Bitte selbst prüfen, ob die Felgen zu Ihrem Fahrzeug passen.

✅ Montage möglich

Große Auswahl an gebrauchten Reifen & Alufelgen laufend auf Lager.
Bei Interesse gerne melden — schnelle Antwort!

## 6. ДИСКИ — варіант B

{Original }{marke} Alufelgen in gutem gebrauchtem Zustand.
Normale Gebrauchsspuren vorhanden, keine Beschädigungen.

Technische Daten:

• Hersteller: {Original }{marke}
• KBA: {kba}
• Größe: {grosse диска}

• Lochkreis: {pcd}
• ET{et}
• Nabenbohrung (DIA): {dia} mm


Passend für:

• {авто з бази}

• Weitere Modelle mit Lochkreis {pcd}

Auf Wunsch können passende Sommer-, Winter- oder Ganzjahresreifen montiert werden.

Bitte prüfen Sie selbst, ob die Felgen für Ihr Fahrzeug geeignet sind.
Weitere Räder und Fahrzeugteile finden Sie in unseren anderen Anzeigen.

Bei Interesse gern melden – schnelle Antwort!

---

## 7. КОМПЛЕКТ (диски + шини) — варіант A

Felgendaten:
{Original }{marke диска} Alufelgen
KBA {kba}
{zoll} Zoll
{et}
{pcd}

DIA {dia}
{loch}-Loch
Größe: {grosse диска}

Reifen:
{marke шини} {modell шини}
{grosse шини} {li}{gi}
DOT {dot}
Profil: {profil} mm

Zustand:
{один із 3 текстів стану}


Passend u.a. für:
{▪ авто з бази}
Bitte selbst prüfen, ob die Felgen zu Ihrem Fahrzeug passen.

✅ Montage möglich

Große Auswahl an gebrauchten Reifen & Alufelgen laufend auf Lager.
Bei Interesse gerne melden — schnelle Antwort!

## 8. КОМПЛЕКТ — варіант B

{Original }{marke диска} Alufelgen mit montierten {marke шини} {saison}reifen —
kompletter {saison}satz, direkt fahrbereit.

Felgen:
  Hersteller:  {Original }{marke}
  Teilenummer:  KBA {kba}
  Größe:  {grosse диска}
  Lochkreis:  {pcd}
  Einpresstiefe:  ET{et}
  Nabenbohrung:  {dia} mm
  Lochanzahl:  {loch}-Loch

Reifen:
  Hersteller:  {marke шини}
  Modell:  {modell шини}
  Größe:  {grosse шини}
  Saison:  {saison}
  Lastindex / Geschw.:  {li} / {gi}
  DOT:  {dot}
  Profil:  ca. {profil} mm

Zustand:
{один із 3 текстів стану}

Passend u.a. für:
  — {авто з бази}
  — Weitere Fahrzeuge mit Lochkreis {pcd}
Kompatibilität bitte vor dem Kauf prüfen.

Montage möglich.
Bei Interesse gerne melden.

---

## 9. ЗАПАСКА (нові, з ka_templates.py)

{Notrad|Reserverad} {size} auf {felgenart}.
Lochkreis {pcd}, ET {et}, Mittenloch {dia}.
Profiltiefe {tread} mm gemessen · DOT {dot}
Zustand: {zustand_text}
Passend für: bitte vorab mit dem Fahrzeugschein prüfen.
Hinweis: Notrad nur für kurze Strecken, Höchstgeschwindigkeit laut Aufdruck beachten.   (лише для Notrad)
Abholung in Siegen, Montage über unsere Partnerwerkstatt möglich.
Rückgabe möglich. Artikel-ID: {id}

## 10. З ДЕФЕКТАМИ (нові, з ka_templates.py)

Gebrauchte {Reifen|Räder|Reifen und Räder} mit sichtbaren Mängeln, deshalb günstiger.
Mängel: {список дефектів}.
Einstufung: {kosmetisch | Nutzung eingeschränkt | nicht für den Straßenverkehr}.
Profiltiefe {tread} mm gemessen · DOT {dot}
Alle Mängel sind auf den Fotos markiert, bitte genau ansehen.
Nur als Ersatzteil/Bastlerware, nicht für den Straßenverkehr.   (лише для «Defekt / nicht straßentauglich»)
Abholung in Siegen. Artikel-ID: {id}

Заборонені фрази для будь-чого, крім стану «Gut»: «wie neu», «sehr guter Zustand», «neuwertig», «Top Zustand».

---

## Параметри форми Kleinanzeigen (не текст)

Категорія 223 (Reifen & Felgen), ціна VB, стан Gebraucht, доставка «Abholung und Versand möglich», до 10 фото.

## Примітки для правок

- Шаблони A і B (розділи 3–8) кажуть «sehr guten / guten gebrauchten Zustand» і «Keine Beschädigungen». Для лотів із дефектами використовується розділ 10.
- У стандартних шаблонах немає фрази про майстерню й «Rückgabe möglich», вони є лише в шаблоні запаски. Якщо їх треба в усіх, скажіть.
- У шаблонах запаски й дефектів місто Siegen вписане в код, а в ka_draft береться KA_CITY із config.
