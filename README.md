<img src="web/static/icon-192.png" alt="" width="96" height="96">

# Finanzen 📈

Finanzen ist der Finanzüberblick für euren Haushalt: das Girokonto bei der
Sparkasse, das Tagesgeld bei der DKB, das Depot bei Trade Republic, die
STAK-Anteile vom Arbeitgeber, die Wohnung samt Kredit und der Goldbarren im
Schrank – alles an einem Ort, mit Verlauf und ehrlicher Rendite.

Kurz gesagt: einmal reinschauen und wissen, wo ihr steht – und ob euer Depot
besser läuft als der MSCI World.

> **Stand:** Konten, Depots, alle Anlageformen, Tilgungsplan, tägliche Kurse,
> Rendite, Dashboard mit Benchmark, Bankanbindung per FinTS, CSV-Import (Bank
> und Portfolio Performance), Export, tägliche Sicherung, Haltefrist für
> Krypto, Privatmodus, Benachrichtigungen sowie Verträge & Abos sind fertig.
> Als Nächstes: der Budget-Planer – siehe [docs/ANFORDERUNGEN.md](docs/ANFORDERUNGEN.md).

| Übersicht | Depot | Kredit | Konten |
| --- | --- | --- | --- |
| ![Nettovermögen mit Verlauf, Aufteilung nach Anlageklasse und Person](docs/screenshots/dashboard.png) | ![Depot mit Rendite im Vergleich zum MSCI World](docs/screenshots/depot.png) | ![Tilgungsplan mit Restschuld, Zinsen und Sondertilgungen](docs/screenshots/kredit.png) | ![Konten gruppiert nach Anlageklasse mit Personenfilter](docs/screenshots/konten.png) |

<sub>Screenshots mit Beispieldaten.</sub>

## Was Finanzen für dich machen wird

- **Alles in einer Summe** – Konten, Depots, Immobilien, Krypto, Gold,
  Altersvorsorge und Kredite ergeben euer Nettovermögen, mit Verlauf über die
  Jahre.
- **Rendite, die stimmt** – zeitgewichtet (TTWROR) und geldgewichtet (IZF),
  damit Sparpläne und Entnahmen das Ergebnis nicht verfälschen.
- **Direkt von der Bank** – Sparkasse, DKB und OLB per FinTS; Trade Republic
  und die Advanzia-Kreditkarte per CSV-Import, die Bitcoins bei BSDEX per
  eigenem Import.
- **Kurse von selbst** – täglich über onvista oder Yahoo Finance, per ISIN,
  mit automatischer Ausweichquelle.
- **Steuern im Griff** – Freistellungsaufträge richtig verteilen, sehen, was
  bis Jahresende noch steuerfrei geht, die Vorabpauschale vorab kennen und die
  Zahlen für die Anlage KAP parat haben.
- **Für den ganzen Haushalt** – jede Person meldet sich selbst an, Konten
  gehören einer Person oder euch gemeinsam.
- **Für sich bleiben** – läuft auf eurem eigenen Server, keine Cloud, kein
  Tracking. Bank-PINs werden nur gespeichert, wenn du das willst, und dann
  verschlüsselt.
- **Nachvollziehbar** – ein Änderungsprotokoll zeigt, wer wann was geändert
  hat, auch über KI-Assistenten. Du siehst deine angemeldeten Geräte und
  meldest fremde ab; Admins können Personen überall abmelden oder sperren.
- **Als App installieren** – Finanzen ist eine PWA und funktioniert auf dem
  Handy wie eine App.

## Für wen ist das?

Finanzen passt zu dir, wenn du ...

- Konten und Depots bei mehreren Banken hast und den Überblick in einer
  Tabelle satt bist,
- wissen willst, was dein Depot wirklich bringt – nicht nur „+12 %“,
- auch Dinge wie Immobilien, Mitarbeiterbeteiligungen oder Gold mitzählen willst,
- selbst hostest und deine Finanzdaten nicht bei einem Fremden ablegen willst.

## Schnellstart mit Docker

Auf garageband die Ordner anlegen – das Datenverzeichnis gehört dem Benutzer
im Container (UID 10001):

```bash
sudo mkdir -p /data/container/finanzen/data /data/container/finanzen/db
```

```bash
sudo chown 10001:10001 /data/container/finanzen/data
```

Vorlagen kopieren:

```bash
cp .env.example .env
```

```bash
cp compose.example.yml compose.yml
```

In `.env` mindestens `PUBLIC_URL`, `POSTGRES_PASSWORD` (`openssl rand -hex 32`),
`SESSION_KEY` (`openssl rand -base64 32`), `OIDC_ISSUER` und `OIDC_CLIENT_ID`
ausfüllen (siehe „Login über OIDC“ unten), dann:

```bash
docker compose up -d
```

```bash
docker compose ps
```

`finanzen` und `finanzen-db` zeigen nach ein paar Sekunden „healthy“. Die App
lauscht auf Port **43651** (innen und außen gleich), das Image ist
`ghcr.io/doenke/finanzen:latest`.

## Ein erster Rundgang

### 1. Anmelden

`https://finanzen.kanonenwiese.de` öffnen und auf „Mit Kanonenwiese SSO
anmelden“ tippen. Wer sich zum ersten Mal anmeldet, landet automatisch im
Haushalt – mit Vornamen und Profilbild aus Pocket ID.

### 2. Haushalt vervollständigen

Unter **Haushalt** (am Handy über Optionen) steht jede Person, die sich schon einmal angemeldet hat.
Kinder oder andere Personen ohne eigenen Login legst du dort mit „+ Person“ an,
damit du ihnen später Konten und Anlagen zuordnen kannst. Jede Person bekommt
eine Farbe, die später in Diagrammen wieder auftaucht.

### 3. Konten und Anlagen anlegen

Unter **Konten** legst du mit „+ Konto“ alles an, was Wert hat – oder kostet:

- **Girokonto, Tagesgeld, Kreditkarte:** einen Kontostand zu einem Stichtag
  eintragen, spätere Umsätze werden darauf gerechnet. Ein Stand im Monat
  reicht auch.
- **Depot, Krypto, STAK-Anteile, Edelmetalle:** Käufe, Verkäufe und
  Dividenden als Transaktionen erfassen, Bestand und Einstand (FIFO) rechnet
  Finanzen selbst. Für STAK-Zertifikate trägst du den festgesetzten Kurs je
  Periode beim Wertpapier ein; er gilt bis zum nächsten Eintrag. Beim Gold
  zählt der Feingehalt mit.
- **Immobilie, Altersvorsorge, Sonstiges:** Schätzwert oder Wert aus der
  Standmitteilung zu Stichtagen, dazu Beiträge oder Mieteinnahmen.
- **Festgeld:** Betrag, Zins und Laufzeit – der Wert wird bis zur Fälligkeit
  aufgezinst.
- **Kredit:** Darlehensbetrag, Zins, Tilgung oder Rate und erste Rate – daraus
  entsteht der **Tilgungsplan** mit Restschuld zum Ende der Zinsbindung,
  Zinsen bisher und noch, Schuldenfrei-Datum und CSV-Export. Geplante
  Sondertilgungen (z. B. jedes Jahr im Dezember) fließen ein, das
  Sondertilgungsrecht wird überwacht. Trägst du die Restschuld aus dem
  Kontoauszug ein, rechnet der Plan ab dort weiter.
  Hat sich die Rate geändert – oder wird sie es? Unter **Ratenänderungen**
  trägst du ab einem Datum die neue Rate ein, auch rückwirkend; Restschuld,
  Verlauf und Szenarien rechnen damit. Hat die Bank dafür (oder für etwas
  anderes) eine Gebühr auf den Kredit geschlagen, trägst du sie unter
  **Gebühren** ein – sie erhöht die Restschuld ab diesem Tag und wird mit
  abgezahlt.
  Unter **Szenarien** spielst du durch, was wäre, wenn: geplante oder
  zusätzliche Sondertilgungen, eine höhere Rate ab einem Stichtag oder ein
  anderer Zins nach der Zinsbindung. Bis zu vier Varianten stehen neben dem
  Plan ohne Sondertilgungen – mit Schuldenfrei-Datum, Restschuld zum Ende der
  Zinsbindung, Zinsersparnis und wie viel früher ihr fertig seid.

**Kurse:** Neue Wertpapiere bekommen ihre Kurse **automatisch**: Finanzen
fragt die Quellen in der Reihenfolge, die du unter **Einstellungen → Daten →
Kurse** festlegst – standardmäßig **onvista** (findet Aktien, ETFs, Fonds,
Anleihen, Krypto und Edelmetalle per ISIN und wählt einen Euro-Handelsplatz),
dann Yahoo Finance (nur mit Yahoo-Symbol wie `EUNL.DE`), dann EODHD und zum
Schluss nur der aktuelle Kurs von onvista. Die erste Quelle, die liefert,
gewinnt. Am Wertpapier kannst du stattdessen genau eine Quelle festlegen,
dann fragt Finanzen nur diese – oder du pflegst die Kurse von Hand.
Meldet eine Quelle „zu viele Anfragen“, lässt Finanzen sie eine Stunde in
Ruhe und versucht es dann für die fehlenden Wertpapiere von selbst noch
einmal. **EODHD** ist eine Quelle mit eigenem Schlüssel und darum
verlässlicher als die freien Quellen: Hol dir auf eodhd.com einen Schlüssel –
der kostenlose mit 20 Abrufen am Tag reicht für ein normales Depot –, trag
ihn als `EODHD_API_TOKEN` in die `.env` ein und schieb EODHD in der
Reihenfolge nach vorn, wenn du es zuerst fragen willst. Finanzen findet das
Wertpapier dort über die ISIN und merkt es sich. Sind die Abrufe des Tages
aufgebraucht, geht es mit der nächsten Quelle weiter. Wie viele Abrufe dir
heute noch bleiben und wie viele Zusatzabrufe du hast, steht in den
Einstellungen direkt bei EODHD; nach jedem Kursabruf aktualisiert sich die
Zahl. onvista und Yahoo nennen kein Kontingent.
In den Einstellungen siehst du außerdem für jedes Wertpapier, woher der letzte
Kurs kam und was jede Quelle beim letzten Versuch gemeldet hat – etwa „zu
viele Anfragen“ bei onvista und „Kurse bis 04.12.“ bei EODHD. Auf der Seite
des Wertpapiers steht dasselbe noch einmal, und jeder Kurs zeigt seine Quelle.
Die Historie ab dem ersten Kauf wird sofort geladen, danach kommt jeden
Tag um 23:30 Uhr der Schlusskurs dazu – auch am Wochenende, damit Krypto
aktuell bleibt. Kurse, die älter als drei
Handelstage sind, werden als „veraltet“ markiert.

Jedes Konto gehört einer Person oder mehreren mit Anteilen. Finanzen zeigt
trotzdem immer den ganzen Haushalt – wem was gehört, zählt nur bei der
Vorsorge, etwa für die Steuer auf die Renten.

### 4. Wissen, wo ihr steht

Das Menü hat die Punkte **Übersicht, Konten, Anlagen, Budget, Vorsorge**
und **Einstellungen** – am Rechner unten beim Profil, am Handy in der
Leiste. Die Einstellungen zeigen immer einen Bereich: Profil (mit Darstellung
und Geräten), Benachrichtigungen, Haushalt & Banken (auch Kategorien), Kurse
& Daten (Export, Sicherungen), KI-Assistenten und Verwaltung
(Änderungsprotokoll, Benutzer).

Die **Übersicht** beantwortet „Wo stehen wir?“: Nettovermögen mit der
Veränderung seit Vormonat und Jahresbeginn, verfügbar und gebunden, der
Verlauf und kurz die Rendite – Gewinn, IZF und TTWROR mit euren drei besten
und schwächsten Anlagen. Die Liste zeigt, was ihr in den letzten 12 Monaten
mit einer Anlage verdient habt, in Euro und in Prozent des eingesetzten
Geldes. Hochgerechnet wird nichts: Ein ETF, den du vor einer Woche gekauft
hast, steht mit seinen +1,2 % seit dem Kauf da, nicht mit einer Jahresrendite
von 86 %. Konten mit weniger als 1 € blendet die Übersicht aus, unter
**Konten** findest du sie weiterhin.

Oben rechts zeigt eine **Ampel**, wie aktuell eure Daten sind. Fährst du mit
der Maus darüber (am Handy: antippen), siehst du, was einen Blick braucht –
mit Link dorthin. Jede Quelle hat ihren eigenen Rhythmus: Kurse ein paar
Handelstage, Bankabrufe eine Woche, Konten per CSV einen Monat (Sparkonten ein
Quartal), Renten und Immobilien ein Jahr. Depots und Krypto ohne Bankabruf
ändern sich nur bei Käufen – hier reicht ein Blick alle sechs Monate, und
„Stimmt so“ bestätigt, dass sich nichts getan hat. Läuft ein **Sparplan**
(Finanzen erkennt ihn an den monatlichen Käufen), erwartet die Ampel jeden
Monat eine neue Ausführung – egal ob das Depot per Bankabruf oder per CSV
kommt. Gelb heißt „etwa doppelt so alt wie erwartet“, Rot „noch älter“.
Deine eigenen Bankzugänge rufst du direkt in der Ampel ab: „Abrufen“ steht bei
jedem Bankabruf, der einen Blick braucht, und unten gibt es für jeden deiner
Zugänge einen Knopf. Praktisch für Banken wie die DKB, die bei jedem Abruf
eine Bestätigung in der App verlangen – der nächtliche Abruf kann das nicht,
die Ampel zeigt es dann an.

Alles Weitere zur Rendite steht unter **Anlagen**: die Rendite eurer Anlagen
als **TTWROR** (wie gut die Anlagen selbst gelaufen sind, egal wann ihr Geld
eingezahlt habt) und als **IZF** (eure persönliche Rendite pro Jahr, mit
Timing), auf Wunsch mit einem Vergleichswert wie einem MSCI-World-ETF, dazu
die Rendite je Anlage und der Vergleich der Wertpapiere. Dieselbe Auswertung
gibt es für jedes einzelne Konto und Depot, mit allen Zeiträumen von einem
Monat bis „seit Beginn“. Ein Zeitraum oben rechts gilt für die ganze Seite; Erklärungen
zu den Zahlen findest du hinter dem kleinen ⓘ neben den Überschriften.

**Verfügbar und gebunden** trennt, was ihr kurzfristig nutzen könntet –
sofort auf den Haushaltskonten (abzüglich Kreditkarten) oder angelegt in
Tagesgeld, Depots, Krypto und Edelmetallen –, von
dem, was festliegt (Festgeld, Altersvorsorge, Immobilien, Beteiligungen,
sonstige Anlagen) – mit dem Datum, ab dem es frei wird: Fälligkeit beim
Festgeld, Rentenbeginn bei der Altersvorsorge oder ein eigenes „frei ab“.
Passt die Einteilung bei einem Konto nicht, stellst du sie unter
„Bearbeiten“ → Verfügbarkeit um. Jede Spalte trägt ihre Summe oben; darunter
stehen die Schulden, was nach Abzug der Schulden verfügbar bliebe, und das
Vermögen netto. Depots und Krypto klappst du auch hier auf
und siehst jede Position mit Stückzahl, aktuellem Wert und Gewinn in Prozent;
STAK-Anteile stehen direkt als eine Zeile da.

Unter **Anlagen** zeigt **Rendite je Anlage**, was welche Anlage bringt – sortiert
nach dem Gewinn im Zeitraum in Prozent des eingesetzten Geldes, ohne
Hochrechnung (Anlagen, die erst im Zeitraum dazukamen, zählen ab dem Kauf);
IZF und TTWROR stehen daneben, sobald der Zeitraum mindestens ein Jahr umfasst – und woraus sich eure
Gesamtrendite zusammensetzt: Jede Anlage steuert ihren Gewinn in Euro und in
Prozentpunkten bei, die Balken addieren sich zur Gesamtrendite des gewählten
Zeitraums (Standard: ein Jahr). Depots und Krypto stehen dort nicht als
Ganzes, sondern mit jeder einzelnen Position; Kosten und Steuern ohne
Position erscheinen in der Zusammensetzung als eigene Zeile. Konten ohne
Gewinn im Zeitraum (etwa das Girokonto) lässt die Rangliste weg.

So rechnet Finanzen:

- Käufe, Verkäufe, Beiträge und Einzahlungen sind Ein- und Auszahlungen und
  zählen nicht als Gewinn. Dividenden, Zinsen und Kursgewinne schon.
- Umbuchungen innerhalb des Haushalts – Girokonto aufs Depot – heben sich in
  der Gesamtsicht auf.
- Bei Immobilien und Altersvorsorge gilt zwischen zwei Bewertungen der letzte
  Wert plus die Beiträge seither.
- Kredite stecken im Nettovermögen, aber nicht in der Rendite.

**Haltefrist bei Krypto und Gold:** Im Krypto- oder Edelmetall-Konto siehst
du je Coin, wie viel du schon steuerfrei verkaufen könntest (gehalten länger
als ein Jahr, § 23 EStG), was noch in der Frist steckt und wann der nächste
Kaufposten frei wird. Gerechnet wird nach FIFO. Dazu kommen deine Verkäufe
nach Jahr – getrennt in steuerpflichtig und steuerfrei, mit Hinweis auf die
Freigrenze von 1.000 €.

**Seite eines Wertpapiers:** Ein Klick auf eine Position – im Depot, in der
Übersicht oder unter Steuern – öffnet die Seite des Wertpapiers. Oben siehst du
Bestand, Wert, Einstand und Kursgewinn über alle Depots zusammen, darunter den
**Kursverlauf** und den **Wert deiner Position** mit dem eingesetzten Geld –
Käufe und Verkäufe sind als kleine Dreiecke markiert, Zeitraum wählbar, beim
Wert mit dem Gewinn im Zeitraum. Oben steht außerdem, was das Papier in den
letzten 12 Monaten gebracht hat (bei jüngeren Käufen: seit dem Kauf). Es folgen alle **Transaktionen** als Tabelle (aus
allen Depots). Kurse, Kursquellen und Stammdaten sind eingeklappt, damit die
Seite übersichtlich bleibt.

**Mehr zu einem Wertpapier:** Das kleine Pfeil-Symbol neben jeder Position (und
der Link auf der Wertpapierseite) öffnet die Seite des Papiers bei der
**Deutschen Börse** – mit Kursverlauf, Kennzahlen und Stammdaten. Finanzen findet
die passende Seite über die ISIN selbst, auch wenn die Art (Aktie, ETF, Fonds)
nicht ganz stimmt.

**Positionen im Vergleich:** In jedem Depot (und unter **Anlagen** für alle
Depots zusammen) vergleichst du die einzelnen Wertpapiere: Kursverlauf
aller Positionen ab gleichem Start, Gewichtung, Rendite gegen Schwankung als
Streudiagramm, eine Kennzahlentabelle (1 Monat bis 5 Jahre, Schwankung,
größter Rückgang) und eine Korrelations-Matrix, die zeigt, wie gut die
Positionen das Risiko streuen. Kurse lädt Finanzen dafür mindestens fünf
Jahre zurück – auch wenn du ein Wertpapier erst seit Kurzem hast. Überlegst du, etwas dazuzukaufen, gib oben die
ISIN oder den Namen ein („Zum Vergleich“): Finanzen lädt die Kurse und zeigt
das Wertpapier gestrichelt neben deinen Positionen – mit Rendite, Schwankung
und Korrelation, aber ohne dass es bei Wert und Gewichtung mitzählt. Mit
dem × am Namen unter dem Eingabefeld nimmst du es wieder heraus.

**Altersvorsorge:** Unter **Vorsorge** rechnet Finanzen hoch, was ihr im Alter
monatlich zur Verfügung habt – standardmäßig für den ganzen Haushalt, auf
Wunsch je Person, in heutiger Kaufkraft und in drei Szenarien
(vorsichtig, mittel, optimistisch). Dazu zählen die gesetzliche Rente aus
deiner Renteninformation, alle Vorsorge-Verträge mit Rentenprognose und eine
Entnahme aus deinem Kapital (Depots, Krypto, Tagesgeld, Festgeld,
Beteiligungen), das bis zum Rentenbeginn mit Rendite und Sparrate wächst.
Für den Haushalt nimmt Finanzen als Rentenbeginn die Mitte zwischen euren
Rentenbeginnen. Als Sparrate nimmt Finanzen euer Gespartes der letzten zwölf
Monate – ohne die Beiträge zu Verträgen mit Rentenprognose, denn die stecken
schon in deren Rente. Renten steigen unterschiedlich: Die gesetzliche Rente etwa mit der
Inflation, die VBL- und andere Betriebsrenten um 1 % im Jahr, private Renten
gar nicht (Überschüsse sind nicht garantiert). Den Satz kannst du je Vertrag
unter „Steigerung ab Rentenbeginn“ ändern. Finanzen zeigt dazu, was am Ende
der Entnahmezeit real übrig ist. Rentenbeginn, Sparrate, Inflation, Renditen und Entnahmedauer
stellst du selbst ein. Netto ist grob geschätzt: Kranken- und Pflegeversicherung der
Rentner, Einkommensteuer nach Grundtarif und Abgeltungsteuer auf Gewinne. Die
Alle Verträge auf einmal holst du dir aus der **Digitalen Rentenübersicht**:
Exportiere auf rentenuebersicht.de deine Vorsorgeansprüche als CSV und lade
die Datei unten auf der Seite **Vorsorge** hoch. Finanzen ordnet jeden Vertrag
über Vertragsnummer, Anbieter und Produktart deinen Verträgen zu – oder legt
ihn neu an –, du prüfst die Vorschau und übernimmst. Gesetzliche Rente,
Riester, Basisrente und private Renten bekommen ihre Prognose und den
Rentenbeginn, der Kapitalstand landet als Bewertung im Vertrag, und jeder
Stand bleibt im Verlauf. Einzelne Renteninformationen kannst du auch als PDF
bei Claude hochladen; der Assistent trägt sie über die MCP-Anbindung ein.

### 5. Bank verbinden (FinTS)

Unter **Banken** legst du mit „+ Bank“ Sparkasse, DKB, OLB & Co. an:
Bankleitzahl und FinTS-Adresse gelten für den ganzen Haushalt, dazu kommt
dein eigener Zugang mit dem Anmeldenamen wie im Online-Banking. Hat schon
jemand die Bank angelegt, fügst du dort nur noch „Mein Zugang“ hinzu. Jede
Person sieht nur ihre eigenen Zugangsdaten und ruft nur mit ihrem eigenen
Zugang ab – die abgerufenen Konten sehen alle. Finanzen fragt dann nach der PIN, lässt dich das
TAN-Verfahren wählen und zeigt die Konten, die die Bank kennt. Du
entscheidest je Konto: neu anlegen, mit einem vorhandenen verknüpfen oder
weglassen. IBAN und BIC stehen in den Stammdaten des Kontos; fehlt die BIC,
ergänzt Finanzen sie beim ersten Abruf von der Bank. Hast du Umsätze vorher per CSV
importiert, übernimmt der Abruf sie nicht noch einmal. Kreditkarten geben manche Banken – etwa
die Sparkassen – per FinTS nicht heraus; deren Umsätze importierst du per
CSV, Finanzen sagt dir das beim Abruf.

- **Aktualisieren** holt Salden, Umsätze (beim ersten Mal 90 Tage) und
  Depotbestände. Verlangt die Bank eine TAN, erscheint sie im Dialog –
  pushTAN und App-Freigaben bestätigst du einfach in der Banking-App,
  photoTAN scannst du vom Bildschirm, beim chipTAN gibst du die TAN aus der
  manuellen Eingabe ein (Flickercode wird nicht angezeigt).
- **PIN speichern** ist freiwillig. Ohne gespeicherte PIN fragt Finanzen bei
  jedem Abruf. Mit gespeicherter PIN (verschlüsselt mit `SECRETS_KEY`) kann
  Finanzen jede Nacht selbst abrufen; braucht die Bank alle 90 Tage eine
  TAN-Freigabe, siehst du unter Banken einen Hinweis.
- **Depots:** Beim ersten Abruf übernimmt Finanzen den Bestand zum
  Einstandskurs laut Bank. Später zeigt es Abweichungen zwischen Bank und
  deinen Transaktionen. Fehlt ein Kauf, zum Beispiel aus dem Sparplan, und ist
  seine Wertpapierabrechnung auf dem Girokonto schon da (nach dem
  Buchungstext der DKB), legt Finanzen ihn selbst an. Alles andere bucht es
  auf Wunsch als Ein- oder Auslieferung.

### 6. Umsätze und Depots importieren

Öffne das Konto oder Depot und tippe auf **Import** – so ist gleich klar, wohin
die Daten gehen. Finanzen liest den CSV-Export deiner Bank
(Sparkasse „CSV-CAMT“, DKB, OLB, …), Exporte aus **Portfolio
Performance** und die Transaktionsliste von **BSDEX**. Bei BSDEX landen
ausgeführte Käufe und Verkäufe im Krypto-Depot, Einzahlungen und der
Euro-Anteil jeder Order auf dessen Verrechnungskonto – so stimmen Bitcoin-Bestand,
Einstand inklusive Gebühren und das Euro-Guthaben bei der Börse. Zieht die Bank
Steuern oder Gebühren direkt ab und weist sie in einer eigenen Spalte aus (wie
**Trade Republic** bei den Zinsen), wird daraus eine eigene Buchung – so stimmt der
Saldo, und die Zinsen zählen in der Rendite nach Steuern. Hast du die Datei schon
früher importiert, importier sie einfach noch mal: dann kommen nur die Steuern dazu. Du siehst vorher, was neu ist, was schon da ist und was nicht
passt. Spaltenzuordnungen speicherst du als Vorlage, doppelte Buchungen
werden übersprungen, und jeder Import lässt sich mit einem Klick komplett
rückgängig machen. Beim Portfolio-Performance-Import werden fehlende
Wertpapiere gleich mit angelegt – samt Kurshistorie ab dem ersten Kauf. Zinsgutschriften auf Tagesgeld- und
Girokonten („Zinsen für Guthaben“, „Haben-Zins“, „Zinszahlung“ …) erkennt
Finanzen beim Import und beim Bankabruf selbst und zählt sie als Rendite statt
als Einzahlung.

**Direkt teilen:** Ist Finanzen auf dem Android-Handy installiert, taucht es
im Teilen-Menü auf. Teile die CSV aus der Banking-App, von BSDEX oder aus
der Dateien-App an Finanzen – die Importseite öffnet sich mit der Datei,
erkennt, ob sie von der Bank, aus Portfolio Performance oder von BSDEX
stammt, und wählt das passende Konto vor, wenn es nur eins gibt. (iPhone
und iPad unterstützen das Teilen an Web-Apps leider nicht; dort wählst du
die Datei auf der Importseite aus.)

### 7. Verträge und Abos im Blick

Unter **Bilanz → Verträge & Abos** sucht Finanzen in euren Umsätzen nach Zahlungen, die
regelmäßig wiederkommen – Miete, Strom, Versicherungen, Netflix, der Kredit,
das Gehalt, die Sparrate. Es erkennt wöchentliche bis jährliche Zahlungen,
auch wenn mal ein Monat fehlt, und trennt Abos, die über PayPal laufen,
ebenso Gehalt und Spesen vom selben Arbeitgeber.
Jeder Vorschlag kommt mit einer Kategorie; du übernimmst ihn, änderst Name
oder Kategorie oder ignorierst ihn.

Geld zwischen euren eigenen Konten gehört in die Kategorie **Umbuchungen**:
Die zählt nirgends mit – weder als Einnahme noch als Ausgabe noch als
Sparrate. Überweisungen an eine eigene IBAN oder an euren eigenen Namen
schlägt Finanzen dort automatisch vor. Sparpläne, Riester und Co. stehen
unter **Sparen & Anlegen** und zählen als Sparrate.

Die Übersicht zeigt dann eure Fixkosten im Monat, die regelmäßigen
Einnahmen, die Sparraten und was frei bleibt, die Kosten nach Kategorie und
was in den nächsten 30 Tagen fällig ist. Finanzen markiert, wenn ein Betrag
sich geändert hat (Preiserhöhung) oder eine Zahlung ausbleibt (gekündigt?).
Die Kategorie landet auch an den einzelnen Umsätzen – die Grundlage für den
späteren Budget-Planer. Am besten holst du vorher ein Jahr Umsätze ab, dann
findet Finanzen auch die jährlichen Zahlungen.

**Monatsbilanz:** Im Menüpunkt **Budget** zeigt die **Monatsbilanz** aus euren
echten Buchungen, was jeden Monat reinkam, rausging und gespart wurde – als
Balken für die letzten zwölf Monate und im Detail je Monat: Ausgaben nach
Kategorie, Einnahmen und wohin gespart wurde (z. B. „DKB Girokonto → DKB
Tagesgeld“). Ein Klick auf eine Kategorie, eine Einnahme oder ein Sparziel
zeigt die einzelnen Buchungen dahinter – mit Empfänger, Verwendungszweck und
Konto. Passt eine Kategorie nicht, wählst du direkt in der Zeile eine andere;
das gilt nur für diese Buchung und schlägt Regeln und die automatische
Erkennung. „Automatisch“ nimmt die Festlegung wieder zurück. Ganz unten stehen
**alle Buchungen** des gewählten Monats – durchsuchbar, filterbar nach
Ausgaben, Einnahmen, Gespartem, Umbuchungen oder „Ohne Kategorie“ und mit
derselben Kategorie-Auswahl je Zeile; „Regel…“ macht aus einer Buchung gleich
eine Regel für alle ähnlichen. Die Liste ist zugeklappt – gibt es Buchungen
ohne Kategorie, bringt dich ein Knopf direkt dorthin. Dafür hat jedes Konto eine Rolle: **Alltag** (Girokonten,
Kreditkarte) als **Haushaltskonto** oder (Tagesgeld, Depots,
Verrechnungskonten) als **Sparkonto**. Gespart ist, was von Haushalts- auf
Sparkonten fließt (auch Wertpapierkäufe: eine Abbuchung, die zu einem Kauf im
Depot passt, erscheint als „Girokonto → Depot“), abzüglich Entnahmen, plus
direkte Sparbeiträge wie Riester
oder Sparpläne. Geld zwischen Konten derselben Art zählt nicht. Welche Konten
Haushaltskonten sind, siehst du in der Kontenliste am Etikett
„Haushaltskonto“; ändern kannst du es unter „Bearbeiten“ → Rolle in der Bilanz.

**Jahresbilanz:** Daneben fasst die **Jahresbilanz** zusammen, was über einen
längeren Zeitraum reinkam, rausging und gespart wurde – seit Jahresbeginn, für
die letzten zwölf abgeschlossenen Monate oder für ein ganzes Kalenderjahr.
Jede Summe steht mit dem Monatsdurchschnitt und im Vergleich zum selben
Zeitraum ein Jahr vorher da (seit Jahresbeginn: bis zum selben Tag). Die
Kategorien zeigen Summe, Ø pro Monat, Vorjahr und Veränderung; ein Klick
öffnet die Buchungen dahinter, auch hier mit Kategorie-Auswahl je Buchung.

**Kategorien per Regel:** Bekannte Händler (REWE, Aldi, dm, Lieferando,
Amazon, Geldautomat …) ordnet Finanzen selbst zu. Für den Rest zeigt
**Budget → Kategorien** die häufigsten Ausgaben ohne Kategorie der letzten
zwölf Monate – ein Tipp auf „Regel anlegen“ legt eine Regel an („enthält kiosk → Lebensmittel“),
mit Vorschau, welche Buchungen sie trifft. Regeln gelten auch für alle
künftigen Buchungen; du kannst sie auf Empfänger, Verwendungszweck, Ein- oder
Ausgaben und ein Konto beschränken. Auf derselben Seite verwaltest du alle
Regeln und die Kategorien selbst (Ausgaben, Einnahmen, Sparen & Anlegen,
Umbuchungen).

### 8. Steuern im Griff

Unter **Steuern** siehst du für jedes Jahr, was eure Kapitalerträge steuerlich
bedeuten – gerechnet wie die Banken, aber für alle Banken zusammen.

- **Freistellungsaufträge:** Trag ein, wie ihr den Sparer-Pauschbetrag auf
  die Banken verteilt habt (verheiratet: 2.000 € gemeinsam, sonst 1.000 € je
  Person). Ein Auftrag gilt weiter, bis du ihn änderst. Ein Balken zeigt je
  Bank, was schon genutzt ist und was bis Jahresende noch dazukommt – aus
  dem Zinssatz am Konto (optional unter „Bearbeiten“) oder den Zinsen der
  letzten zwölf Monate, den Dividenden des Vorjahres, Festgeld bei Fälligkeit
  und der Vorabpauschale im Januar. Reicht ein Auftrag nicht, während woanders
  etwas übrig bleibt, sagt Finanzen Bescheid und schlägt eine bessere
  Aufteilung vor – auch fürs nächste Jahr. „Vorschlag übernehmen“ füllt das
  Formular, du musst die Aufträge dann noch bei den Banken ändern.
- **Kapitalerträge:** je Bank Zinsen, Dividenden, Gewinne und Verluste (Aktien
  getrennt), Vorabpauschale, Verlusttopf, steuerpflichtiger Rest, geschätzte
  und tatsächlich einbehaltene Steuer. Fonds mit Teilfreistellung; die Fondsart
  schätzt Finanzen aus dem Namen, du kannst sie unten auf der Seite festlegen.
- **Für die Steuererklärung:** wie viel Pauschbetrag ungenutzt blieb und was
  ihr über die Anlage KAP ungefähr zurückbekommt, Hinweis auf die
  Verlustbescheinigung (bis 15. Dezember), Erträge ohne deutschen
  Steuerabzug wie die STAK-Dividenden mit anrechenbarer Quellensteuer und
  private Veräußerungsgewinne aus Krypto und Gold. Alles auch als CSV.
- **Gewinne steuerfrei mitnehmen:** Bleibt vom Freistellungsauftrag etwas
  übrig, zeigt Finanzen, wie viele Anteile du bis Jahresende verkaufen (und
  direkt wieder kaufen) kannst, ohne Steuern zu zahlen.
- **Vorabpauschale:** je Fonds, was Anfang Januar fällig wird, damit genug auf
  dem Verrechnungskonto liegt.

Unter **Einstellungen** auf der Seite legst du fest, wer gemeinsam veranlagt
ist, wer Kirchensteuer zahlt (in NRW 9 %) und – falls das neue BMF-Schreiben
schneller da ist als das nächste Update – den Basiszins. Bei einem Konto ohne
deutschen Steuerabzug (die STAK ist das automatisch) stellst du das unter
„Bearbeiten“ → Steuerabzug ein. Alles ist eine Schätzung, keine
Steuerberatung.

### 9. Zum Startbildschirm hinzufügen

Im Browsermenü „Zum Startbildschirm hinzufügen“ bzw. „App installieren“
wählen. Unter **Einstellungen** schaltest du zwischen hell, dunkel und
„wie das System“ um.

Die installierte App bleibt aktuell: Nach einem Update siehst du oben „Es gibt
eine neue Version“, und spätestens beim nächsten Seitenwechsel lädt sie neu – du
musst sie dafür nicht schließen.

**Privatmodus:** Das Auge oben auf der Übersicht (am Rechner in der
Seitenleiste) macht alle Beträge unkenntlich – praktisch, wenn du jemandem
etwas auf dem Handy zeigst. Prozente bleiben sichtbar. Die Einstellung gilt
nur auf diesem Gerät.

**Benachrichtigungen:** Unter **Einstellungen** schaltest du Push für dein
Gerät ein und wählst je Ereignis Push und/oder E-Mail:

- Bankabruf fehlgeschlagen oder TAN-Freigabe nötig (nur für deinen Zugang)
- Festgeld oder Zinsbindung läuft aus (Standard: 30 Tage vorher)
- Nettovermögen ändert sich stark (an einem Tag oder in einer Woche, ab
  einem Prozentsatz oder Betrag)
- Bewertung fällig: Rentenstand, Immobilienwert oder STAK-Kurs ist älter als
  13 Monate
- Freistellungsauftrag fast ausgeschöpft oder reicht voraussichtlich nicht
  (Standard: ab 90 % der Prognose bis Jahresende)
- Steuern zum Jahresende: im Dezember Aufträge prüfen, Vorabpauschale,
  steuerfrei mitnehmbare Gewinne, Verlustbescheinigung
- **Monatsbericht** per E-Mail am 1.: Nettovermögen, Veränderung, Rendite im
  Monat und seit Jahresbeginn, größte Bewegungen

E-Mails – auch der Monatsbericht – sind am Anfang ausgeschaltet; du
schaltest sie je Ereignis selbst ein. Push braucht einmalig ein Schlüsselpaar
in der `.env` (siehe unten), E-Mail die SMTP-Werte. Auf iPhone und iPad kommt Push nur in der installierten App
an (über „Zum Home-Bildschirm“).

### 10. Mit Claude verbinden (MCP)

Finanzen hat einen eingebauten MCP-Server. Damit kann Claude (oder ein
anderer Assistent mit MCP) deine Konten lesen und für dich Dinge eintragen –
zum Beispiel einen Rentenvertrag aus dem PDF-Kontoauszug anlegen, deine
Renteninformation eintragen, Stände nachtragen, Käufe buchen, die
Wertpapier-Buchungen eines Depots prüfen, die Altersvorsorge hochrechnen oder
die Freistellungsaufträge prüfen und eintragen. Löschen kann der Assistent nichts.

Praktisch für die **Steuererklärung**: Frag Claude zum Beispiel „Such mir alles
Steuerrelevante aus 2026 heraus“. Es bekommt Spenden, Versicherungen,
Handwerker, Kinderbetreuung und mehr nach Themen sortiert, deine
Kapitalerträge einzeln und kann alle Konten nach Buchungen durchsuchen.
Finanzen findet die Buchungen über Stichwörter – prüf die Treffer also selbst –
und sagt dazu, in welchen Monaten bei einem Konto Buchungen fehlen.

1. In Claude unter **Einstellungen → Connectors → Eigenen Connector
   hinzufügen** die Adresse `https://finanzen.kanonenwiese.de/mcp`
   eintragen (steht auch unter **Einstellungen → KI-Assistenten** zum
   Kopieren).
2. Beim Verbinden meldest du dich wie gewohnt über Pocket ID an und
   bestätigst den Zugriff.
3. Fertig – Claude arbeitet mit deinem Namen. Unter **Einstellungen** siehst
   du, welche Assistenten verbunden sind (mit ihrer Adresse), und kannst sie
   jederzeit trennen. Alles, was ein Assistent einträgt, steht im
   **Änderungsprotokoll** mit seinem Namen.

Pass beim Bestätigen auf, **wohin** der Zugriff geht: Die Seite zeigt die
Adresse des Assistenten. Gehört sie nicht zu einem bekannten Assistenten
(`MCP_TRUSTED_HOSTS`, vorbelegt mit `claude.ai` und `claude.com`), warnt
Finanzen deutlich und du musst ausdrücklich bestätigen, dass du die Verbindung
selbst gestartet hast. So bringt dich ein fremder Link nicht dazu, jemand
anderem eure Finanzdaten freizugeben.

Es braucht keine weitere Konfiguration: Anmeldung, Registrierung des
Assistenten und Tokens (OAuth 2.1 mit PKCE) erledigt Finanzen selbst.

## Login über OIDC

Finanzen hat keine eigenen Passwörter – angemeldet wird über Pocket ID.

1. In Pocket ID einen OIDC-Client **finanzen** anlegen.
2. Callback-URL: `https://finanzen.kanonenwiese.de/auth/callback`
3. **Public Client** mit PKCE (ohne Secret). Bei einem vertraulichen Client
   das Secret in `OIDC_CLIENT_SECRET` eintragen.
4. Unter „Allowed User Groups“ nur die Gruppe eures Haushalts zulassen – wer
   nicht drin ist, kommt gar nicht erst bis zur App.
5. Client-ID in `OIDC_CLIENT_ID`, `https://id.kanonenwiese.de` in
   `OIDC_ISSUER`.

Wer in der Gruppe `admins` ist (`OIDC_ADMIN_GROUP`), bekommt die
Admin-Funktionen wie Benutzerverwaltung und Backup. Die Gruppe wird bei jeder
Anmeldung neu gelesen.

Jede Anmeldung ist eine eigene Sitzung (30 Tage) und steht unter
**Einstellungen → Angemeldete Geräte**. Abmelden beendet sie wirklich – ein
kopiertes Cookie hilft dann nicht mehr. Unter **Einstellungen → Benutzer**
können Admins jemanden auf allen Geräten abmelden (auch verbundene
Assistenten) oder ganz sperren, etwa wenn ein Handy verloren ist. Wer gesperrt
ist, kommt auch über Pocket ID nicht mehr hinein, bis ein Admin entsperrt. Das Profilbild aus Pocket
ID wird beim Login einmal geladen und von Finanzen selbst ausgeliefert.

## Kleine Konfiguration, große Wirkung

| Einstellung | Wofür? |
| --- | --- |
| `PUBLIC_URL` | Öffentliche Adresse, z. B. `https://finanzen.kanonenwiese.de` |
| `POSTGRES_PASSWORD` | Passwort der Datenbank (nur Buchstaben und Ziffern) |
| `SESSION_KEY` | Signiert das Anmelde-Cookie; ändern meldet alle ab |
| `SECRETS_KEY` | Verschlüsselt gespeicherte Bank-PINs – **nie ändern, gut aufheben** |
| `OIDC_ISSUER`, `OIDC_CLIENT_ID` | Anmeldung über Pocket ID |
| `MCP_TRUSTED_HOSTS` | Adressen bekannter KI-Assistenten; bei anderen warnt die Zustimmungsseite |
| `FINTS_PRODUCT_ID` | Registrierungsnummer für FinTS (Deutsche Kreditwirtschaft) |
| `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY` | Schlüssel für Push-Nachrichten, einmal erzeugen mit `docker compose run --rm app python -m finanzen vapid` |
| `SMTP_HOST`, `SMTP_FROM`, … | E-Mail-Versand für Benachrichtigungen und Monatsbericht |

Alle Werte mit Erklärung stehen in [.env.example](.env.example). Was dort
schon drinsteht, aber noch nicht genutzt wird, ist entsprechend markiert.

---

## Betriebsecke

### Reverse Proxy (z. B. Nginx Proxy Manager)

Einen Proxy Host `finanzen.kanonenwiese.de` auf `http://garageband:43651`
anlegen, dann:

- **Force SSL** einschalten – ohne HTTPS keine installierbare App und keine
  sichere Anmeldung.
- **HTTP/2** und **HSTS** dürfen an.

Für DNS und Firewall gibt es den n8n-Provisioning-Workflow (Name `finanzen`,
Port `43651`).

### Wichtige Hinweise für den Betrieb

- **Healthcheck:** `https://finanzen.kanonenwiese.de/healthz` – 200 mit
  Version, wenn Datenbank und Datenverzeichnis passen, sonst 503 mit dem
  betroffenen Teil. Gut für Uptime Kuma. `/healthz/live` meldet nur, dass der
  Prozess läuft.
- **Version:** steht unter Einstellungen und in `/healthz`, Schema x.yy.zzz.
- **Updates:** `docker compose pull && docker compose up -d`. Datenbank-Migrationen
  laufen beim Start von selbst, die App im Browser holt sich die neue Version still.
- **`DEV_LOGIN=true`** erlaubt die Anmeldung nur mit einem Namen, ohne Pocket ID –
  **niemals in Produktion**.
- **Backup:** Finanzen schreibt jede Nacht um 3:30 Uhr eine Sicherung aller
  Daten nach `/data/container/finanzen/data/backup/` (`BACKUP_SCHEDULE`,
  `BACKUP_KEEP_DAYS`). Admins sehen sie unter Einstellungen und können dort
  auch sofort sichern. Diesen Ordner zusätzlich auf ein anderes Gerät
  kopieren. Wiederherstellen in eine frische Datenbank (gleiche App-Version):

  ```bash
  docker compose run --rm app python -m finanzen restore /data/backup/finanzen-2026-11-23_0330.json.gz
  ```

- **Image privat?** Ist das Paket auf ghcr.io privat, auf garageband einmal
  `docker login ghcr.io` mit einem Token (Scope `read:packages`) ausführen
  oder das Paket in GitHub auf „public“ stellen.
- **`SECRETS_KEY`** nach dem ersten Speichern einer PIN nie mehr ändern und
  getrennt vom Backup aufbewahren.
- **Export vs. Sicherung:** Der JSON-Export unter Einstellungen (für alle)
  lässt Anmeldesitzungen, Assistenten-Zugänge, Push-Schlüssel und
  Bank-Zugangsdaten weg – die PIN, den FinTS-Zustand und die Anmeldenamen
  anderer Personen. Vollständig ist nur die Sicherung der Admins.

## Lizenz

[MIT](LICENSE)
