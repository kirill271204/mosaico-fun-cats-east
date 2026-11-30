# Piano di gioco: Elfo-101 🎄🤖

> 🇬🇧 English version: [GAME_PLAN.md](GAME_PLAN.md)
>
> Il nostro piano per **Physical Education Vol. 1** (Mosaico Hack Days, Milano, 27–29 novembre 2026).
> Leggetelo una volta insieme, scegliete i ruoli e poi seguitelo. Scritto sabato alle 11:40.

---

## 1. La strategia in una pagina

**Elfo-101** è l'apprendista di Babbo Natale e vive dentro un braccio SO-101. Gli si parla **in
qualsiasi lingua**. Impacchetta i giocattoli che gli chiedi e costruisce la torre. Controlla il
proprio lavoro con la telecamera e, se sbaglia, riprova da solo. Se gli chiedi come ha imparato,
risponde usando **i propri dati di addestramento salvati in Mosaico**.

Perché vince:

- **55 punti su 100 non dipendono dal successo del braccio**: voce 20, approccio AI e tecnico 20,
  creatività 15. Quasi tutte le squadre faranno funzionare il braccio e poi ci attaccheranno
  sopra la voce. Noi progettiamo voce, dati e spettacolo come **un'unica idea** fin dall'inizio.
- Ogni funzionalità punta a una riga precisa della tabella dei punti (§2). Niente è decorazione.
- La parte robot resta volutamente semplice e affidabile: **una policy ACT per ogni abilità**, e
  la voce sceglie quale far partire. I rischi li prendiamo sullo spettacolo, non sul robot.

Cosa **non** facciamo, di proposito:

- **Squint**, o qualsiasi reinforcement learning in simulazione: richiede una copia simulata dei
  task e giorni di messa a punto.
- **Task 2** (forme sui pioli): solo una ventina di dimostrazioni e un tentativo alla fine.
- La registrazione comandata a voce ("Elfo, guardami") solo se avanza tempo.

---

## 2. Dove sono i punti

| Categoria | Punti | Come li prendiamo |
|---|---|---|
| Task 1, impacchettare i giocattoli | 10 | 3 policy ACT (albero, orso, pupazzo) messe in fila dalla voce, con controllo dalla telecamera e nuovo tentativo |
| Task 2, forme sui pioli | 15 | Bassa priorità: circa 20 dimostrazioni, un ACT, tentativo se resta tempo |
| Task 3, torre di cubi | 20 | Ordine scelto a voce: "X su Y" → "ultimo cubo" → spinta, con controllo e nuovo tentativo a ogni fase. L'impilamento da solo vale 9 |
| **Voce ElevenLabs** | **20** | La voce *decide* cosa fa il robot (8). La voce comanda le azioni e risponde con i dati Mosaico (7). Bassa latenza, interruzioni, tutte le lingue (5) |
| **Approccio AI e tecnico** | **20** | Policy imparate, un modello che controlla il risultato dalla telecamera, nuovi tentativi (8). Mosaico usato per scegliere gli episodi, valutare e spiegare (7). Posizioni, luce e lingue diverse (5) |
| **Innovazione e creatività** | **15** | Personaggio dell'elfo, spettacolo dal vivo naturale in più lingue, ordine dei cubi scelto dal vivo, schermo per i giudici |
| Bonus dati | +5 | Tanti episodi validi e variati caricati su Mosaico, comprese le prove autonome |

Regole dei giudici da ricordare:

- Ogni task si prova **3 volte**, con gli oggetti disposti a caso dai giudici.
- **Qualsiasi tocco conta come intervento umano.** Dare l'istruzione a voce *non* conta.
  Fermare il robot per sicurezza chiude la prova.
- **La scatola del Task 1 può essere messa ovunque** nell'area raggiungibile, quindi nelle
  dimostrazioni ne variamo la posizione (vedi la zona scatola nei §5 e §7.1).
- Il mentor vuole anche che nel Task 1 il robot sappia **prendere un oggetto preciso** quando
  glielo si chiede, non solo "impacchettarli tutti e tre".

---

## 3. Le decisioni prese

| Tema | Decisione |
|---|---|
| Obiettivo | 1° posto assoluto. Il lavoro sulla voce vale anche per il premio ElevenLabs |
| Computer | I 2 Mac gestiscono i bracci, le registrazioni e il programma vocale. Il portatile Windows lavora via ssh sulla macchina cloud e sviluppa il codice vocale con un finto robot |
| Ordine dei task | **T1 → T3 → T2** |
| Approccio T1 | **Un ACT per figurina**. "Impacchetta tutto" li fa partire uno dopo l'altro |
| Approccio T3 | **Ordine dei cubi scelto a voce ogni volta** (il giudice ha detto che "adattabile" vale di più): "X su Y" (un ACT per coppia di colori) → "ultimo cubo sulla torre" (un ACT, funziona con qualsiasi colore) → spinta. Vedi sotto |
| Come partono le abilità | Oggi: un processo `lerobot-rollout --duration=N` per ogni abilità, e l'elfo parla mentre il modello si carica. Domani, solo se l'attesa è brutta: un nostro runner che tiene tutte le policy caricate |
| Voce | Agente ElevenLabs + **client tools** in Python sul Mac. Tutte le lingue attive, rilevamento automatico della lingua attivo |
| Memoria | Un piccolo servizio sulla macchina cloud interroga Mosaico, e il Mac lo raggiunge con un tunnel ssh |
| Autoverifica | **Gemini** (chiave gratuita da Google AI Studio) guarda un'immagine della telecamera frontale: "cosa c'è sul tavolo?" e "è nella scatola?", poi nuovo tentativo se serve |
| Prove autonome | Registrate anche loro (`--strategy.type=episodic`), caricate su Mosaico ed etichettate come riuscite o fallite |
| Dati delle altre squadre | Solo dopo aver controllato a occhio la disposizione delle telecamere, e tenuti solo se un confronto misurato dimostra che aiutano |
| SmolVLA | Scommessa in parallelo: allenato di notte sugli stessi dati, mentre la GPU sarebbe ferma |
| Scadenze (dom) | Ultimi dati alle 09:00, ultimi modelli alle 12:00, codice bloccato alle 13:30, poi prove generali |

### Ordine dei cubi scelto a voce ("adattabile", come chiesto dal giudice)

Il problema: ACT ignora le parole. Un solo ACT allenato su ordini diversi vede **la stessa scena
con risposte diverse** (a volte il viola va sul verde, a volte ci va l'arancione), fa la media e
allunga la mano nel vuoto *tra* i cubi. Quindi l'ordine va scelto decidendo **quale policy far
partire**, non con la frase.

Il trucco che tiene le cose piccole: solo la **prima** mossa dipende dall'ordine.

| Fase | Cosa succede | Policy |
|---|---|---|
| 1 | "Metti **X** su **Y**" | **un piccolo ACT per ogni coppia ordinata di colori**: 6 in tutto (`t3_s1_purple_on_green`, `t3_s1_orange_on_green`, …) |
| 2 | "Metti l'ultimo cubo sulla torre" | **1 ACT per qualsiasi colore.** Sul tavolo resta un solo cubo, quindi non c'è niente da scegliere. Le dimostrazioni devono coprire tutte le combinazioni di colori |
| 3 | "Spingi la torre di 1 cm" | 1 ACT |

- A voce: "Costruisci la torre: arancione sotto, poi verde, poi viola." Diventa
  `build_tower(order=[orange, green, purple])`, che fa partire `t3_s1_green_on_orange`, poi
  `t3_s2_last`, poi `t3_push`, con un controllo Gemini dopo ogni fase.
- **Rete di sicurezza:** la coppia predefinita (viola sul verde) la registriamo **il doppio**.
  Se una coppia chiesta dal giudice non funziona, l'elfo lo dice con onestà e propone l'ordine
  predefinito.
- **Scommessa SmolVLA n. 2:** le stesse dimostrazioni della fase 1, ognuna con la sua frase
  ("Put the orange cube on the green cube"), allenano **un solo** SmolVLA che capisce i colori. I
  colori sono molto più facili da distinguere di orso e pupazzo, quindi è la sua occasione
  migliore. Se funziona, sostituisce i 6 ACT.
- Costo: il T3 passa da circa 140 a circa 190 dimostrazioni. Ne vale la pena: "adattabile" dà
  punti di generalizzazione (istruzioni nuove) ed è esattamente quello che ha chiesto il giudice.

### A cosa serve il modello di visione, e serve una chiave API?

ACT ha "occhi per muoversi": vede i pixel e muove le giunture, ma non sa *dirti* niente. Un
**modello visione-linguaggio** (Gemini, Claude o GPT) guarda una foto e **risponde a parole**. Lo
usiamo in tre modi:

1. **Prima di agire**: "Quali figurine ci sono sul tavolo?" Così l'elfo può dire *"Non vedo la
   renna, ho l'albero, l'orso e il pupazzo: quale vuoi?"*. È la gestione delle incomprensioni.
2. **Dopo aver agito**: "Il pupazzo è dentro la scatola rossa?" Se la risposta è no, l'elfo
   riprova da solo, fino a 2 volte, e non è un intervento umano. Più prove riuscite, e punti per
   percezione e pianificazione.
3. **Distinguere l'orso dal pupazzo** (entrambi bianchi con il cappello rosso), come secondo
   parere.

**Decisione: Gemini**, con una chiave gratuita da Google AI Studio (2 minuti, piano gratuito).
Va solo nel file `.env` e non va mai committata.

Idea in più per il premio ElevenLabs, non ancora verificata: l'SDK Python di ElevenLabs (2.80)
può mandare **immagini all'agente stesso** (`send_multimodal_message` con file caricati). Se
funziona con il nostro agente, l'elfo potrebbe "vedere" direttamente tramite ElevenLabs, e Gemini
resterebbe come riserva.

---

## 4. Ruoli

Scegliete i ruoli da questa tabella. Una sola regola: **il Maestro non fa nient'altro**, perché il
braccio è il nostro collo di bottiglia.

| | 🧑‍🏫 **Maestro** (Mac) | 🛠️ **Ingegnere** (Mac) | 🎙️ **Voce e spettacolo** (Windows) |
|---|---|---|---|
| Si occupa di | Tutte le dimostrazioni, la qualità dei dati, provare le policy sul braccio, le regole d'oro del §5 | Prova completa iniziale, caricamento sul cloud e su Mosaico, addestramenti, query per scegliere gli episodi, valutazione, controllo dei dati degli altri, verifica dalla telecamera, avvio delle abilità | Agente ElevenLabs, personaggio e voci, client tools, servizio memoria, schermo per i giudici, effetti sonori e musica, video, copione della presentazione |
| Adatto a | Mano ferma, pazienza, metodo | Chi si trova bene con terminale, ssh, Python | Creatività, Python, attenzione a come appare ai giudici |
| Inoltre | Ha una parte nello spettacolo (§9) | Rimette a posto gli oggetti durante le registrazioni (circa il 30% di tempo risparmiato). Spiega l'architettura nello spettacolo | Conduce lo spettacolo. Dalle 18 circa prova la voce sul robot vero |

---

## 5. Regole d'oro alla postazione (prima di toccare qualsiasi cosa)

1. **La telecamera frontale non si sposta più.** Fissatela all'asta e segnate con lo scotch la
   base dell'asta. Uno spostamento anche piccolo dopo aver registrato fa smettere di funzionare
   tutte le policy ACT.
   - **Zona scatola:** la scatola può spostarsi, quindi segnate con lo scotch **l'area in cui può
     stare**. Deve essere dentro l'inquadratura della telecamera frontale e raggiungibile dal
     braccio, ampia quanto potrebbero usarla i giudici. Numerate 5 punti al suo interno (angoli +
     centro) e alternateli durante le dimostrazioni.
2. **Cavi fuori dall'area di lavoro**, fissati con lo scotch. Finiscono nelle immagini e si
   impigliano nella pinza.
3. **Non ricalibrare mai i bracci** dopo aver iniziato a registrare. La calibrazione è salvata in
   `laptop/calibration/`, e cambiarla rende i dati incoerenti.
4. **Ogni dimostrazione parte e finisce nella stessa posa di riposo.** È quello che permette di
   mettere le abilità in fila.
5. **Un solo modo di fare ogni abilità**: arrivo dall'alto, presa, salita alta (le pareti della
   scatola sono alte), rilascio dentro la scatola, ritorno a riposo. Conta più la coerenza della
   quantità.
6. **Luce:** la valutazione è domenica dalle 16:00, quando fuori è quasi buio. Registrate circa un
   terzo delle dimostrazioni **la sera, con le luci della sala accese**.
7. **I servomotori si scaldano** dopo lunghe sessioni con il braccio guida: 5 minuti di pausa ogni
   30–40 minuti.
8. **Le chiavi segrete** (ElevenLabs, Gemini, Mosaico) vanno solo in `.env`, che git già ignora.
9. **Non sovrascrivete mai un modello che funziona.** Date un numero di versione a ogni
   addestramento (`t1_bear_v1`, `_v2` …) e annotatelo nel registro (§7.5).

---

## 6. Passo 0: la prova completa (prima ora, Maestro e Ingegnere)

**Di cosa si tratta:** facciamo girare tutta la catena una volta, con solo 5 dimostrazioni e un
addestramento di 5 minuti. Il robot si muoverà male, ed è normale. Lo scopo è trovare adesso
tutti i problemi di configurazione (`.env`, nomi delle telecamere, porte, percorsi ssh, nome su
Mosaico, immagini nel parquet), non dopo 4 ore di registrazioni.

```bash
# laptop/
just record smoke "Put the snowman in the box" 5 --dataset.episode_time_s=20 --dataset.reset_time_s=10
just viz smoke 0                 # ci sono le immagini di entrambe le telecamere?
just upload smoke
```

```bash
# ssh hackathon, poi cloud/
just push smoke                                     # TEAM deve essere impostato in .env
mosaico sequence ls --locator "<TEAM>_smoke_*"      # ci sono 5 sequenze?
just extract smoke --locator "<TEAM>_smoke_*"       # ricostruisce outputs/smoke da Mosaico
just train smoke act 1000                           # circa 5 minuti
```

```bash
# laptop/
just pull outputs/train/smoke_act
just rollout outputs/pulled/smoke_act "Put the snowman in the box"   # Ctrl+C per fermare
```

La prova è riuscita quando il braccio si muove guidato dalla policy. Se `just upload` non trova
la cartella, controllate che `CLOUD_DIR` in `laptop/.env` corrisponda a dove avete clonato la
repo sulla macchina cloud.

La catena **obbliga l'addestramento a passare da Mosaico** (`push` → `extract` → `train`). È un
vantaggio: è proprio l'"uso dei dati raccolti" che i giudici premiano.

---

## 7. Piano robot

### 7.1 Come registrare

Tasti durante la registrazione: **→** chiude l'episodio in anticipo (premetelo appena il braccio
è tornato a riposo), **←** scarta l'episodio e lo fa rifare, **Esc** ferma tutto. La durata
impostata è solo un massimo.

| Dataset | Frase del task (salvata nei dati) | Dimostrazioni | Note |
|---|---|---|---|
| `t1_tree` | `Put the Christmas tree in the box` | 60 | posizione e orientamento a caso, 1–3 figurine sul tavolo, **scatola su uno dei 5 punti** |
| `t1_bear` | `Put the polar bear in the box` | 70 | somiglia al pupazzo, quindi più dimostrazioni |
| `t1_snowman` | `Put the snowman in the box` | 70 | idem |
| `t3_s1_purple_on_green` | `Put the purple cube on the green cube` | 40 | coppia predefinita, la nostra rete di sicurezza. Cubi sparsi a caso |
| `t3_s1_<sopra>_on_<sotto>` ×5 | `Put the <sopra> cube on the <sotto> cube` | 20 ciascuna | le altre 5 coppie ordinate |
| `t3_s2_last` | `Put the last cube on the tower` | 50 | parte da una torre da 2 qualsiasi: registratela subito dopo ogni dimostrazione della fase 1. Coprite tutti i colori |
| `t3_push` | `Push the tower forward by 1 cm` | 40 | spinta delicata e bassa, da dietro. Variate i colori della torre |
| `t2_rack` | `Put the shapes on the rack` | ~20 | sabato sera, per il bonus dati e per un tentativo |

```bash
just record t1_bear "Put the polar bear in the box" 60 --dataset.episode_time_s=25 --dataset.reset_time_s=15
# per aggiungere episodi dopo (per esempio con la luce della sera): stesso comando + --resume=true; il numero allora vuol dire "quanti IN PIÙ"
```

- **Tasti su macOS:** se l'app del terminale non ha il permesso di Accessibilità, le frecce
  vengono lette dal terminale, quindi **cliccate di nuovo sulla finestra del terminale** dopo che
  si apre il visualizzatore delle telecamere.

- Nelle dimostrazioni variate **posizione e rotazione** degli oggetti, **quali altri oggetti ci
  sono sul tavolo**, il **punto della scatola** (alternate i 5 punti, va bene anche una piccola
  rotazione) e la **luce**. La telecamera non si tocca mai. Con la scatola che si sposta servono
  circa 10 dimostrazioni in più per figurina: la policy deve imparare a cercare la scatola, non a
  ricordarsi dove sta.
- Distribuite bene le variazioni. Ogni blocco di 10 dimostrazioni deve coprire tutto il tavolo,
  non un angolo alla volta.
- L'Ingegnere lancia `just upload <nome>` e `just push <nome>` **dopo ogni dataset**, senza
  aspettare la sera. Così copriamo il bonus dati e seguiamo il consiglio degli organizzatori di
  caricare presto.

### 7.2 Addestramento

```bash
# cloud/, dentro tmux (tmux new -s t1bear)
just extract t1_bear_v1 --locator "<TEAM>_t1_bear_*"
just train t1_bear_v1 act 20000          # prima versione, circa 1 ora (stima)
```

- **v1** a 20k passi, per vedere in fretta se l'abilità si impara. Gli addestramenti notturni
  (**v2**) a 60–80k passi su tutti i dati.
- Controllate con `nvidia-smi`. ACT è un modello piccolo, quindi probabilmente 2–3 addestramenti
  possono girare insieme.
- `just dashboard` (dal portatile) mostra le curve di addestramento in trackio.
- **Scommessa SmolVLA** (di notte): estraete tutti i `t1_*` insieme e lanciate
  `just train t1_all_v1 smolvla 20000`. Stessi dati, un solo modello che capisce la frase. Se su
  10 prove batte gli ACT, è una storia ottima per i giudici. Se no, non lo nominiamo.

### 7.3 Valutazione (che produce anche altri dati)

Ogni nuovo modello fa **10 prove autonome registrate**:

```bash
# laptop/ (porte e telecamere come nel justfile)
uv run lerobot-rollout --strategy.type=episodic --policy.path=outputs/pulled/t1_bear_v1/checkpoints/last/pretrained_model \
  --robot.type=so101_follower ... --dataset.repo_id=local/eval_t1_bear_v1 --dataset.root=data/eval_t1_bear_v1 \
  --dataset.num_episodes=10 --dataset.episode_time_s=25 --dataset.video=false --task="Put the polar bear in the box"
```

- Annotate riuscita o fallimento per ogni episodio. **Verificato nel codice: Mosaico 0.9 non
  permette di cambiare i metadati di una sequenza dopo il caricamento** (`sequence_update`
  aggiunge solo topic e la CLI fa solo filtri), e `lerobot_injector --metadata` vale per tutti gli
  episodi di un dataset. Quindi **dividiamo prima di caricare**, con lo strumento di LeRobot:

  ```bash
  uv run lerobot-edit-dataset --repo_id local/eval_t1_bear_v1 --root data/eval_t1_bear_v1 \
    --new_root data/eval_t1_bear_v1_split --operation.type split \
    --operation.splits '{"ok": [0,1,3,4,6,7,9], "fail": [2,5,8]}'
  # → data/eval_t1_bear_v1_split/ok e .../fail; spostateli in data/eval_t1_bear_v1_ok e _fail, poi upload + push di ciascuno
  ```

  Il risultato resta così in Mosaico nel metadato `dataset` (`…_ok` / `…_fail`), e si può
  interrogare con `mosaico sequence ls -m dataset=eval_t1_bear_v1_ok`.
- Il risultato è una **percentuale di successo per ogni modello, salvata in Mosaico**. È quella
  che l'elfo cita, e diventa una slide.

### 7.4 Scelta degli episodi con Mosaico e dati delle altre squadre

- Prima di ogni v2 o v3, **interrogate Mosaico per escludere gli episodi cattivi**, con le query
  aggregate su durata e segnale della pinza. Per esempio: escludete gli episodi molto più corti o
  più lunghi della media, o quelli in cui la pinza si chiude più di due volte. La query si mostra
  nella presentazione.
- **Dati delle altre squadre**, in 4 controlli:
  1. stessi nomi delle telecamere, stessa risoluzione e stessi fps (l'estrattore rifiuta il resto);
  2. stesso task, da leggere nella frase salvata dentro i dati, non nel nome che gli ha dato la
     squadra;
  3. **un'immagine della telecamera frontale per squadra, messe in griglia** (uno script di 20
     righe): tenete solo le squadre con telecamera e scatola messe come le nostre;
  4. addestrate con e senza, confrontate su 10 prove e tenete il migliore.

### 7.5 Registro degli addestramenti

Una tabella condivisa (una nota o un foglio), una riga per modello: dataset, numero di episodi,
filtri, passi, successi su 10, note. Domenica ci dice cosa usare, ed è una slide già pronta per il
punteggio "approccio AI e tecnico".

---

## 8. Piano voce: ElevenLabs ovunque

> **Il sistema vocale che usiamo davvero è quello del branch `feat/voice-skill-orchestrator`**
> (vedi i suoi `docs/ARCHITECTURE.md` e `docs/VOICE_AGENT.md`): un server HTTP di tool sul Mac
> (`laptop/orchestrator/server.py`) che ElevenLabs raggiunge con un tunnel, il registro delle prove,
> il controllo della torre dai colori dei cubi, il controllo della pinza e `data_report`, che
> interroga Mosaico via ssh. Sostituisce il disegno con i client tools dei §8.1–8.2 e `voice/elf.py`.
> Tutto gira sul Mac.

### 8.1 Architettura

```mermaid
flowchart LR
  Judge((Giudice / squadra)) -- qualsiasi lingua --> Agent[Agente ElevenLabs<br/>personaggio Elfo-101]
  Agent -- client tools --> Elf[elf.py sul Mac]
  Elf -- lerobot-rollout --duration --> Arm[SO-101 follower]
  Elf -- 1 immagine --> VLM[Modello di visione<br/>Gemini / Claude]
  Elf -- tunnel ssh :8000 --> Mem[servizio memoria<br/>macchina cloud]
  Mem --> Mosaico[(Mosaico)]
  Elf --> HUD[Schermo per i giudici]
```

### 8.2 L'agente (dashboard ElevenLabs)

- **Voce:** una voce da elfo creata con **Voice Design**.
- **Lingue:** attivatele tutte, e aggiungete lo strumento di sistema **language detection**
  (rilevamento della lingua).
- **Prompt del personaggio:** allegro, sfacciato, frasi brevi. Mentre un'abilità è in corso
  racconta in una frase cosa sta facendo. Non inventa mai fatti sul proprio addestramento: chiede
  sempre al tool `memory`.
- **Client tools** (implementati in `elf.py` con `ClientTools.register`):

| Tool | Parametri | Cosa fa |
|---|---|---|
| `look` | — | il modello di visione elenca gli oggetti sul tavolo |
| `pick` | `object`: tree / bear / snowman | fa partire l'abilità, controlla dalla telecamera, riprova fino a 2 volte |
| `pack_all` | — | `look`, poi `pick` per ogni figurina ancora sul tavolo |
| `build_tower` | `order`: 3 colori, dal basso verso l'alto (predefinito verde, viola, arancione) | fase 1 per quella coppia → controllo → ultimo cubo → controllo, riprovando la singola fase |
| `push_tower` | — | spinta → controllo |
| `stop` | — | ferma subito l'abilità in corso |
| `memory` | `question` | interroga il servizio memoria (statistiche, ultime prove, chi gliel'ha insegnato) |
| `play_sfx` | `name` | jingle, rullo di tamburi, "ops", applausi (generati in anticipo) |

- Il parametro `object` è una **lista chiusa**. Che uno dica "bonhomme de neige", "Schneemann" o
  "снеговик", l'LLM lo traduce in `snowman`.
- **Nascondere l'attesa:** l'agente parla **prima** di ogni chiamata ai tool ("Arrivo,
  orsetto!"), e copre i 5–10 secondi di caricamento del modello.
- **Stop a voce mentre un'abilità è in corso: verificato a metà.**
  - Controllato nel codice dell'SDK (2.80): i client tools girano in un pool di thread, separati
    dalla conversazione, quindi il microfono continua ad ascoltare e un secondo tool (`stop`) può
    girare mentre `pick` è ancora in corso.
  - Resta da verificare se il server ElevenLabs manda la chiamata a `stop` mentre `pick` non ha
    ancora risposto. Si prova in 5 minuti con [`voice/elf.py`](voice/elf.py) (robot finto, la
    procedura è all'inizio del file). Se non funziona, con `--background` `pick` risponde subito
    e comunica il risultato quando l'abilità finisce.
  - Un tasto fisico di "stop" sul Mac resta come riserva.
- **Microfono: cuffie Bluetooth**, chi parla magari da un'altra stanza. Tre cose da controllare:
  - La voce dell'elfo deve uscire da una **cassa alla postazione**, non nelle cuffie, altrimenti
    i giudici non sentono niente. Su macOS si scelgono ingresso e uscita separatamente
    (Impostazioni Suono). `DefaultAudioInterface` usa i dispositivi predefiniti del sistema.
  - Quando il microfono delle cuffie è attivo, il Bluetooth passa alla qualità "chiamata"
    (16 kHz). Per il riconoscimento vocale va bene, ma provatelo.
  - Chi parla dall'altra stanza **non vede il tavolo**, quindi l'elfo deve dire cosa vede
    (`look`). Per lo spettacolo è anzi un vantaggio. Durante la valutazione, però, i giudici
    vorranno qualcuno alla postazione: decidetelo domenica.

### 8.3 Servizio memoria (macchina cloud)

- Circa 80 righe di FastAPI + `mosaicolabs`. Per esempio `GET /skill/bear` restituisce
  `{demos: 60, teachers: [...], trials: 20, successes: 17, last_trial: "...", last_fail: {...}}`.
- Si avvia in tmux sulla macchina cloud. Il Mac lo raggiunge con
  `ssh -N -L 8000:localhost:8000 hackathon`.
- Lo stesso indirizzo alimenta lo schermo per i giudici e la scelta degli episodi.

### 8.4 Tutta la suite ElevenLabs (per il premio speciale)

| Funzione ElevenLabs | Dove la usiamo |
|---|---|
| Agents (riconoscimento vocale, LLM, sintesi vocale, turni di parola, interruzioni) | L'elfo, dal vivo |
| Voice Design | La voce dell'elfo |
| Multilingua e rilevamento della lingua | Lo spettacolo in più lingue |
| Sound Effects | Jingle quando riesce, rullo di tamburi durante la spinta, "ops" quando riprova |
| Music | La sigla dello spettacolo e la colonna sonora del video |
| Dubbing | Il video di riserva doppiato in IT / EN / RU |

### 8.5 Schermo per i giudici (secondo livello)

Una semplice pagina web locale accanto al braccio: trascrizione in diretta, abilità attiva, ultima
immagine della telecamera con il giudizio del modello, statistiche Mosaico. I giudici la guardano
mentre il braccio si muove, quindi è lì che il progetto diventa "bello".

### 8.6 Voce × Mosaico: cosa sa rispondere l'elfo (deciso domenica)

Estendono i tool del server dei compagni (`self_assessment`, `data_report`, registro delle prove). Lo
schermo per i giudici mostra la stessa risposta a tutto schermo. Mosaico non ha un visualizzatore web
suo (non c'è né nell'SDK né nei documenti: chiedete al mentore); per i dati usiamo **Rerun**, il
visualizzatore che LeRobot apre già con `just viz`.

| # | La domanda (fatta da noi, con naturalezza) | Cosa risponde l'elfo | Come | Stato |
|---|---|---|---|---|
| 1 | "Da dove hai imparato?" | La provenienza esatta del modello in uso: "70 sequenze `<TEAM>_t1_bear_*`, 60.000 passi, 8 su 10 nei test" | Percentuale di successo: `self_assessment` (c'è già). Nuovo: provenienza di ogni modello (filtro, sequenze, passi) accanto alla sua voce in `skills.toml` | **Entro le 13:30** |
| 2 | "Conosci gli altri robot qui?" | Squadre ed episodi di tutti in Mosaico, più i dati di quale altra squadra abbiamo controllato e perché li abbiamo tenuti o scartati | `data_report` (c'è già) + l'elenco di `cloud/scripts/harvest.py` (branch `feat/smolvla-harvester`). Nuovo: il "tenuti/scartati e perché" detto a voce | **Entro le 13:30** |
| 3 | "Fammi vedere la tua prima lezione" | Apre **la dimostrazione intera** (le due telecamere + le curve dei giunti nel tempo) a tutto schermo, accanto al braccio dal vivo | Una sequenza scaricata da Mosaico con `just extract`, copiata sul Mac, aperta in Rerun (`lerobot-dataset-viz`). Preparata **prima** dello show | Se avanza tempo |
| 4 | "Quali tue lezioni erano peggiori?" | Come abbiamo ripulito i dati: "tre dimostrazioni dell'orso duravano il doppio, le abbiamo tolte dalla v2" | Durata delle sequenze da Mosaico | Se avanza tempo |
| 5 | "Salva questa prova nella tua memoria" | "Salvato. Stanotte imparerò anche da voi" | Il registro salva già ogni prova; detto dal vivo, caricato con `just push` **dopo** lo show | Se avanza tempo |

- **Statistiche a tutto schermo nel Task 1:** mentre il braccio si muove, lo schermo per i giudici
  passa a una vista con le statistiche (dimostrazioni, risultato nei test e provenienza dell'abilità
  attiva, dagli endpoint 1 e 2).
- Non si può fare: filtrare per valori dei giunti ("quando il braccio andava veloce?"). Mosaico salva
  le colonne dei giunti di LeRobot come tipo generico `Unmodeled`, quindi si cerca solo per nome,
  metadati e tempo.
- La parte creativa (copione, grafica dello schermo) si lavora a parte; il codice lo facciamo noi.

---

## 9. Lo spettacolo (presentazione): bozza, da rifinire domenica

Principi concordati: **con l'elfo parliamo solo noi**, senza personaggi pre-registrati e senza
niente di forzato. Deve sembrare una conversazione naturale che però mostra tutto.

Lingue della squadra: **Voce e spettacolo** IT/EN, **un compagno** IT/EN, **un compagno**
IT/EN/**RU**.

| Minuto | Momento | Chi |
|---|---|---|
| 0:00 | Stacco musicale ElevenLabs. Chi conduce saluta l'elfo in italiano. L'elfo si presenta e chiede chi sono queste persone | Chi conduce + elfo |
| 0:30 | **Il maestro, con naturalezza:** "Ti ricordi chi ti ha insegnato?" L'elfo consulta `memory`: "Sessanta volte. E due volte hai fatto cadere l'orso." | Maestro + elfo |
| 1:00 | **Task 1 in tre lingue, una richiesta ciascuno:** IT "Metti il pupazzo nella scatola", RU "Положи белого медведя в коробку" (l'elfo risponde in russo), EN "Pack whatever is left". Il controllo dalla telecamera si vede sullo schermo | Tutta la squadra |
| 2:30 | **Task 3 con l'ordine scelto dal vivo:** "Arancione sotto, poi verde, poi viola." Rullo di tamburi durante la spinta, jingle se la torre resta in piedi | Chi conduce |
| 3:30 | **Sotto il cofano (45 secondi):** architettura, come Mosaico ha scelto e valutato i dati, i numeri del registro | Ingegnere |
| 4:15 | **Tocca ai giudici:** "Chiedetegli qualsiasi cosa, in qualsiasi lingua." | Giudici + elfo |

- Le prove ufficiali (3 per task) si fanno separatamente e in **"modalità prova"**: frasi brevi,
  l'elfo dice solo lo stretto necessario. Lo spettacolo è in **"modalità show"**, con un prompt o
  un'opzione diversa.
- **Piano B:** un video di 60–90 secondi girato domenica mattina con le prove migliori, un
  timelapse del dietro le quinte, la musica ElevenLabs e il doppiaggio in 3 lingue. Se la demo dal
  vivo fallisce, lo facciamo partire e continuiamo a parlare.
- **Filmate tutto da adesso** con il telefono. L'elenco delle riprese è nel §14.

---

## 10. Tabella di marcia

### Sabato 28 (da adesso alle 23:00)

| Ora | 🧑‍🏫 Maestro | 🛠️ Ingegnere | 🎙️ Voce e spettacolo |
|---|---|---|---|
| 11:45–12:00 | Regole d'oro: telecamera, scotch, cavi | idem | Domande al mentor del §12. Prendere una chiave Gemini |
| 12:00–13:00 | **Prova completa** | **Prova completa** | Agente ElevenLabs: voice design, personaggio, lingue, tool ancora finti |
| 13:00–13:30 | Pranzo a turni: **il braccio non si ferma** | | |
| 13:30–15:30 | Registra `t1_tree`, `t1_bear`, `t1_snowman` | Rimette a posto gli oggetti, poi carica sul cloud e su Mosaico ogni dataset. **Lancia l'addestramento T1 v1** man mano che i dataset sono pronti | `elf.py` con un finto robot (i tool stampano invece di muovere). Bozza del servizio memoria sul cloud |
| 15:30–17:30 | Registra `t3_s1_purple_on_green` + `t3_s2_last`, poi `t3_push`. Le altre coppie la sera | Scarica T1 v1. **Braccio prenotato 16:30–16:50**: 10 prove di valutazione per abilità. Caricamenti, poi addestramento T3 v1 | Verifica dalla telecamera (`look`, controllo). Generazione di effetti sonori e musica |
| 17:30–19:30 | Dimostrazioni extra di T1 dove v1 ha sbagliato | Avvio delle abilità (`lerobot-rollout --duration`) chiamato da `elf.py` | **Primo test voce → braccio sul Mac (circa alle 18)** |
| 19:30–20:30 | Cena a turni | | |
| 20:30–22:15 | **Luce della sera:** le altre 5 coppie `t3_s1_*` (20 ciascuna), dimostrazioni extra di T1, `t2_rack` ×20 se resta tempo | Valutazione di T3 v1. Query di selezione in Mosaico. Griglia di confronto con le altre squadre | Schermo per i giudici, copione dello spettacolo |
| 22:15–22:50 | Carica tutto | **Lancia gli addestramenti notturni in tmux:** T1 v2, i 6 ACT `t3_s1_*`, T3 v2, scommesse SmolVLA (tutto T1, tutta la fase 1 di T3), T2 v1 se registrato | Commit del codice. Annota i problemi aperti per domani |

### Domenica 29 (08:00 → 16:00)

| Ora | Tutti / note |
|---|---|
| 08:00–09:00 | Scaricare i modelli della notte. **10 prove di valutazione** per ciascuno. Aggiornare il registro |
| 09:00 | **Stop ai dati:** solo ultime dimostrazioni mirate sui punti deboli. Eventuali v3 lanciate entro le **10:00** al più tardi |
| 09:00–11:30 | Flusso vocale completo sul braccio vero, in tutte le lingue. Girare il **video di riserva**. Doppiarlo |
| 12:00 | **Stop ai modelli:** si sceglie il migliore per ogni abilità guardando il registro |
| 13:00–13:30 | Pranzo |
| 13:30 | **Codice bloccato:** da qui solo correzioni di errori evidenti |
| 14:00–15:30 | **Prove generali ×2:** una persona esterna dispone i task a caso, 3 prove per task, più lo spettacolo completo cronometrato |
| 15:30–16:00 | Caricare tutto, provare il microfono, sistemare la postazione, respirare |

---

## 11. Rischi e contromisure

| Rischio | Contromisura |
|---|---|
| Telecamera spostata dopo aver registrato | Segni con lo scotch, regola d'oro 1 |
| I giudici mettono la scatola fuori dalla nostra zona | Zona ampia. Il controllo Gemini si accorge di un rilascio mancato e fa riprovare. Chiedete al mentor quanto può spostarsi la scatola |
| Orso e pupazzo confusi | Più dimostrazioni, verifica dalla telecamera, nuovo tentativo |
| Il rumore della sala rovina la voce | Microfono vicino, prove nella sala, piano B con tasto per parlare |
| La luce della sera è diversa da quella delle dimostrazioni | Un terzo delle dimostrazioni registrate con la luce della sera |
| L'addestramento notturno si blocca | tmux; i modelli v1 restano sempre come riserva |
| Servomotori surriscaldati | Pause; non lasciare il braccio sotto sforzo |
| Il braccio si affloscia a fine abilità (motori rilasciati) | Ogni abilità finisce in posa di riposo, oppure `--robot.disable_torque_on_disconnect=false` |
| La demo dal vivo fallisce | Video di riserva, e l'elfo ci scherza su ("Anche gli elfi hanno le giornate no") |
| Chiavi finite su git | Solo in `.env` (già ignorato da git) |

---

## 12. Domande per il mentor (da fare adesso)

1. Nella valutazione del Task 1 ci saranno **figurine in più come distrazione**? Se sì,
   aggiungiamo 1–2 oggetti estranei nelle dimostrazioni.
2. **Bonus dati:** qual è la durata minima di una sequenza, e quali topic sono obbligatori? Le
   registrazioni delle prove autonome contano?
3. **Formato della valutazione:** quando passano i giudici dalla nostra postazione, quanto tempo
   abbiamo, e lo spettacolo è separato dalle 3 prove per task?
4. Possiamo usare delle **casse** per l'elfo durante la valutazione, e possiamo parlargli da fuori
   dalla postazione (cuffie Bluetooth)?

---

## 13. Cosa può fare subito chi ha Windows (senza robot)

1. **Controllo con Gemini:** prendere la chiave, poi scrivere `voice/vision.py` (una trentina di
   righe): entra un'immagine, esce un JSON (`{"on_table": [...], "in_box": [...]}`). **Provarlo
   sulle 5 foto della nostra postazione** scattate stamattina, soprattutto per orso e pupazzo.
2. **Agente ElevenLabs** nella dashboard: Voice Design per l'elfo, prompt del personaggio, tutte
   le lingue + rilevamento della lingua, poi i client tools `pick` e `stop` (§8.2).
3. **Prova dello stop** con [`voice/elf.py`](voice/elf.py) e le cuffie Bluetooth:
   `uv run --with "elevenlabs[pyaudio]" python voice/elf.py`. Comunicare il risultato alla
   squadra.
4. **Suoni:** generare jingle, rullo di tamburi, "ops" e applausi con Sound Effects, più 10–15
   secondi di musica per l'apertura. Salvarli in `voice/sfx/`.
5. **ssh da Windows** (OpenSSH è già incluso): mettere il `.pem` in `C:\Users\<tu>\.ssh\`,
   restringerne i permessi con `icacls <chiave>.pem /inheritance:r /grant:r "%USERNAME%:R"`, e
   usare lo stesso blocco `~/.ssh/config` del README. Poi, sulla macchina cloud, scrivere la prima
   query di memoria con l'SDK `mosaicolabs` (quante sequenze ha la nostra squadra per ogni
   dataset) e metterla dentro FastAPI (§8.3).
6. Aggiungere a `elf.py` i tool che mancano: `look`, `pack_all`, `build_tower(order)`,
   `push_tower`, `memory`, `play_sfx`. Sempre con il robot finto, così sul Mac basterà sostituire
   `run_skill()`.

---

## 14. Cosa filmare (per il video di riserva e per lo spettacolo)

Telefono in orizzontale, 5–10 secondi per ripresa. Mettete tutto in un unico album condiviso.

| Ripresa | Perché |
|---|---|
| La mano del Maestro sul braccio guida e il follower che la copia, da vicino e da lontano | "Come insegniamo all'elfo", il cuore della storia |
| Il riposizionamento degli oggetti tra una dimostrazione e l'altra (accelerato ×8 al montaggio) | Timelapse: "400 dimostrazioni" |
| **La prima policy che sbaglia** (traballa, manca l'orso) | Il "prima" del prima e dopo. Ai giudici piace vedere i progressi |
| La stessa abilità che funziona, più tardi | Il "dopo" |
| Il terminale o l'elenco di Mosaico che si riempie con le nostre sequenze | Mostra la parte dati, che vale 7 punti |
| Le curve di addestramento nella dashboard | Fa vedere che "impara" |
| Qualcuno che parla all'elfo in IT / EN / RU, con il braccio che si muove | Il momento della voce multilingua |
| Un nuovo tentativo dopo il controllo dalla telecamera ("ops, riprovo") | Mostra l'intelligenza del robot |
| La squadra di notte, cibo, risate (2–3 riprese) | Storia ed energia |
| **Domenica mattina: una prova completa pulita per ogni task** (la migliore, telefono fermo) | Il cuore del video di riserva |
