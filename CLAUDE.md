# mywhoosh-sync — werkafspraken

## Herbruikbaar eerst (vaste regel)
- Schrijf nieuwe code als herbruikbare eenheid; herschrijf bestaande code naar een gedeelde functie of module zodra ze op een tweede plek nodig is.
- Herhaalde logica (HTTP-aanroepen, parsing, bestandsbewerking, opmaak) → één functie in de passende module van `m2g/`, met een test in `tests/`.
- Geen kopieën met kleine verschillen: maak het verschil een parameter.
- Zie je bij een wijziging een duplicaat: meld het en stel de samenvoeging voor.

## Beveiliging
- Zie `docs/security/` (5 bestanden). Geheimen alleen in `.env`; de pre-commit hook in `.githooks/` blokkeert de rest.
