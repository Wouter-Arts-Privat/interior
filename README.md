# Interieur Render

Maak van een SketchUp-beeld een fotorealistische render, lokaal op je eigen computer, met
**FLUX.2 klein 4B** (stable-diffusion.cpp). De geometrie van je SketchUp-beeld blijft behouden;
materialen, stijl en licht pas je aan met een prompt, foto's van het echte huis en/of een moodboard.

Losstaand van de Kleurplaat Maker, maar het hergebruikt diens `bin/` en `models/` als die in
`../kleurplaat` staan (geen dubbele ~9 GB). Anders downloadt `setup.bat` alles zelf.

## Installeren en starten
Windows: `setup.bat` (eenmalig), daarna `start.bat`. Mac: `./setup.sh`, daarna `./start.sh`.

## Gebruik
1. **Kamer**: elk project is een kamer, met eigen invoer en historie.
2. **Invoer**: SketchUp-beeld (verplicht), foto's van het echte huis en moodboard (optioneel).
   Sleep bestanden in het vak of gebruik de knoppen. Exporteer uit SketchUp bij voorkeur een
   scherpe PNG van de gewenste camerahoek zonder schaduw-/lijnen-overdaad.
3. **Prompt**: beschrijf wat je wilt, Nederlands mag. Qwen schrijft het om naar een goede
   Engelse beschrijving (uit te zetten, en aanpasbaar).
4. **Vaste kenmerken van deze kamer**: beschrijf kort wat het model niet goed uit de tekening
   haalt (gebogen glaswand, stijlen, kolommen, hoe de gordijnen hangen). Dit gaat bij elke render
   van die kamer mee. Zonder deze beschrijving verdwijnen zulke details vaak of hangen gordijnen
   midden voor het raam. Engels werkt iets betrouwbaarder dan Nederlands. Beschrijf alleen wat er echt is: woorden als "gebogen" worden overgenomen.
5. **Render** (Ctrl+Enter). Met Aantal > 1 krijg je meerdere varianten.

## Een render aanpassen (itereren)
Onder het beeld staat een regel **Pas aan**. Typ wat er anders moet, bijv. "maak de stoelen
rood en de muren warm wit", en druk op Enter. De getoonde render wordt het uitgangspunt en
alleen die wijziging wordt doorgevoerd; het resultaat komt als nieuwe vertakking in de
historie. Zo kun je stap voor stap verder werken, of vanaf een eerdere render een andere kant op.
Huisfoto's en moodboard worden bij aanpassen standaard niet meegestuurd (sneller, de render
bevat ze al); je kunt dat aanzetten op het tabblad Invoer.

## Historie en vertakken
Links staat de boom van alle renders. Selecteer er een en kies **Vertakken vanaf deze**: de
volgende render gebruikt die render als uitgangspunt (met het SketchUp-beeld erbij voor de
geometrie), dus beschrijf alleen wat er anders moet ("maak de bank donkerblauw fluweel").
Vertakkingen staan ingesprongen onder hun bron. **Terug naar SketchUp** begint weer een nieuwe tak.
**Instellingen terugzetten** haalt prompt, seed en invoerbeelden van een render terug.
Bij elke render kun je een notitie zetten. Alles staat in `projects/<kamer>/`.

## Tips
- **Formaat:** de standaard is 768 px lange zijde met invoerbeelden van 512 px (ca. 15 s op een
  RX 6800 XT). Op die kaart loopt een grotere render vast (het geheugen voor de aandacht-berekening
  past niet meer). De app stopt een render die 4 minuten niets meer meldt en zegt wat je kunt verkleinen.
  Op een Mac (unified memory) of een kaart met meer geheugen kun je in Instellingen hogere waarden proberen.
- Elk extra invoerbeeld maakt het renderen trager. Gebruik bij aanpassen liever geen huisfoto's/moodboard.
- Benoem bij **Pas aan** het object zo precies mogelijk ("de fauteuils op de achtergrond"), anders
  kan het model meer veranderen dan bedoeld.
- Geheugenfout? Verklein de lange zijde, zet VAE tiling of offload aan.
- Wil je meer afstand van een moodboard of meer vrijheid? Pas het tabblad **Teksten** aan.
