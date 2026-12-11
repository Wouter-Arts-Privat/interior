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
4. **Render** (Ctrl+Enter). Met Aantal > 1 krijg je meerdere varianten.

## Historie en vertakken
Links staat de boom van alle renders. Selecteer er een en kies **Vertakken vanaf deze**: de
volgende render gebruikt die render als uitgangspunt (met het SketchUp-beeld erbij voor de
geometrie), dus beschrijf alleen wat er anders moet ("maak de bank donkerblauw fluweel").
Vertakkingen staan ingesprongen onder hun bron. **Terug naar SketchUp** begint weer een nieuwe tak.
**Instellingen terugzetten** haalt prompt, seed en invoerbeelden van een render terug.
Bij elke render kun je een notitie zetten. Alles staat in `projects/<kamer>/`.

## Tips
- Elk extra invoerbeeld maakt het renderen trager (bij 4 beelden ~15x). Verklein zo nodig
  "Max. grootte invoerbeelden" in Instellingen, of gebruik minder foto's.
- Geheugenfout? Verklein de lange zijde, zet VAE tiling of offload aan.
- Wil je meer afstand van een moodboard of meer vrijheid? Pas het tabblad **Teksten** aan.
