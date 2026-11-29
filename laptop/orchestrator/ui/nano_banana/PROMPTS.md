# Nano Banana: la pinza che parla

Serve **una sola immagine per scena**: la scena senza la ganascia inferiore. La ganascia la ritaglio
io dall'originale, quindi resta identica al pixel e allineata. A Nano Banana chiediamo solo di
cancellare e ridipingere lo sfondo.

## Cosa fare (3 volte, una per scena)

1. Apri Nano Banana (Gemini, modello immagini) in una **chat nuova** per ogni scena.
2. Carica **solo** l'immagine `input_tN.png` di questa cartella. È la scena originale con la ganascia
   da togliere colorata di magenta pieno.
3. Incolla il prompt della scena (sotto), così com'è.
4. Scarica l'immagine **a piena risoluzione** e salvala in questa cartella come
   `nano_clean_t1.png`, `nano_clean_t2.png`, `nano_clean_t3.png`.
5. **Controlla prima di salvare:** non deve restare magenta, nessun pezzo di pinza nella zona
   cancellata, il resto della scena uguale. Se no, rigenera.

Quando i 3 file ci sono, da `laptop/`:

```bash
python scripts/make_ui_assets.py
```

Lo script crea `scene_taskN_clean.jpg` e `claw_jaw_tN.png` in `assets/`, e la pagina usa la pinza
che parla da sola.

## Prompt Task 1 (`input_t1.png`)

```text
Edit this image. The area painted solid magenta (#FF00FF) is one finger of the robot gripper and it
must disappear. Remove the magenta area completely and repaint what is behind it, continuing the
surrounding background exactly: the red brick wall, the wooden window frame, the snowy window and
the top of the grey conveyor belt. Keep the same hand-drawn cartoon style, black outlines, colours
and lighting. Do not draw any gripper part, claw, arm, hand or new object in that area, and leave no
magenta pixels. Change nothing outside the magenta area: same framing, same size (4:3), same
characters, same objects. Return the full image.
```

## Prompt Task 2 (`input_t2.png`)

```text
Edit this image. The area painted solid magenta (#FF00FF) is one finger of the robot gripper and it
must disappear. Remove the magenta area completely and repaint what is behind it, continuing the
surrounding background exactly: the light beige brick wall, the window with the snowy mountain and
the wooden window sill. Keep the same hand-drawn cartoon style, black outlines, colours and
lighting. Do not draw any gripper part, claw, arm, hand or new object in that area, and leave no
magenta pixels. Change nothing outside the magenta area: same framing, same size (4:3), same
characters, same objects. Return the full image.
```

## Prompt Task 3 (`input_t3.png`)

```text
Edit this image. The area painted solid magenta (#FF00FF) is one finger of the robot gripper and it
must disappear. Remove the magenta area completely and repaint what is behind it, continuing the
surrounding background exactly: the dark blue night sky with small falling snowflakes, the
snow-covered pine trees and the snowy hill. Keep the same hand-drawn cartoon style, colours and
lighting. Do not draw any gripper part, claw, arm, hand or new object in that area, and leave no
magenta pixels. Change nothing outside the magenta area: same framing, same size (4:3), same
characters, same gifts. Return the full image.
```

## Se Nano Banana sbaglia

- **Cambia tutta l'immagine** (colori, posizioni): non importa. Lo script prende da Nano Banana
  solo la zona che era magenta, il resto resta l'originale.
- **Lascia pezzi di pinza o magenta:** rigenera, oppure aggiungi in fondo al prompt *"The magenta
  area must become plain background only."*
- **Dopo 2-3 tentativi non va:** lasciamo la pinza ferma. La voce si vede comunque dalla pallina
  di SO Claus.
