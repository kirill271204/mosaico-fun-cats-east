# Richiesta per Antigravity: la pinza che parla

Incolla tutto il blocco qui sotto in Antigravity.

```
Per ciascuna delle 3 scene (scene_task1.jpg, scene_task2.jpg, scene_task3.jpg, 1200×896) MODIFICA
l'immagine originale: non generarne una nuova. Stessa inquadratura, stessa dimensione 1200×896.
Produci 2 file per scena:

1. scene_taskN_clean.jpg
   Identica all'originale, ma SENZA la ganascia inferiore mobile della pinza (quella lunga che
   punta in basso a destra). Al suo posto ricostruisci lo sfondo in modo naturale (mattoni,
   finestra, cielo, neve, regali). Il resto dell'immagine non deve cambiare.

2. claw_jaw_tN_green.png
   Stessa posizione e dimensione dell'originale, ma con SOLO la ganascia inferiore mobile
   visibile; tutto il resto riempito di verde pieno #00FF00.
   Niente ombre, niente bordi sfumati verdi sulla ganascia.

N = 1, 2, 3 (6 file in tutto).
Salvali in: C:\Users\conte\GitHub\mosaico\mosaico-fun-cats-east\laptop\orchestrator\ui\assets\
```

Quando i 6 file sono nella cartella, da `laptop/`:

```bash
python scripts/make_ui_assets.py
```

Lo script rende trasparente il verde e crea `claw_jaw_tN.png`. La pagina passa da sola alla pinza
che si muove con la voce.
