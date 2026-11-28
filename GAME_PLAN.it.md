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
| Task 3, torre di cubi | 20 | 3 policy ACT (torre da 2, torre da 3, spinta) con controllo e nuovo tentativo a ogni fase. L'impilamento da solo vale 9 |
| **Voce ElevenLabs** | **20** | La voce *decide* cosa fa il robot (8). La voce comanda le azioni e risponde con i dati Mosaico (7). Bassa latenza, interruzioni, tutte le lingue (5) |
| **Approccio AI e tecnico** | **20** | Policy imparate, un modello che controlla il risultato dalla telecamera, nuovi tentativi (8). Mosaico usato per scegliere gli episodi, valutare e spiegare (7). Posizioni, luce e lingue diverse (5) |
| **Innovazione e creatività** | **15** | Personaggio dell'elfo, telefonata di Babbo Natale, spettacolo dal vivo in più lingue, schermo per i giudici |
| Bonus dati | +5 | Tanti episodi validi e variati caricati su Mosaico, comprese le prove autonome |

Regole dei giudici da ricordare:

- Ogni task si prova **3 volte**, con gli oggetti disposti a caso dai giudici.
- **Qualsiasi tocco conta come intervento umano.** Dare l'istruzione a voce *non* conta.
  Fermare il robot per sicurezza chiude la prova.
- La **scatola non viene spostata** (confermato dal mentor).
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
| Approccio T3 | **3 policy: torre da 2 → torre da 3 → spinta**, con l'ordine dei colori fisso (verde, viola, arancione) |
| Come partono le abilità | Oggi: un processo `lerobot-rollout --duration=N` per ogni abilità, e l'elfo parla mentre il modello si carica. Domani, solo se l'attesa è brutta: un nostro runner che tiene tutte le policy caricate |
| Voce | Agente ElevenLabs + **client tools** in Python sul Mac. Tutte le lingue attive, rilevamento automatico della lingua attivo |
| Memoria | Un piccolo servizio sulla macchina cloud interroga Mosaico, e il Mac lo raggiunge con un tunnel ssh |
| Autoverifica | Un modello di visione guarda un'immagine della telecamera frontale: "cosa c'è sul tavolo?" e "è nella scatola?", poi nuovo tentativo se serve |
| Prove autonome | Registrate anche loro (`--strategy.type=episodic`), caricate su Mosaico ed etichettate come riuscite o fallite |
| Dati delle altre squadre | Solo dopo aver controllato a occhio la disposizione delle telecamere, e tenuti solo se un confronto misurato dimostra che aiutano |
| SmolVLA | Scommessa in parallelo: allenato di notte sugli stessi dati, mentre la GPU sarebbe ferma |
| Scadenze (dom) | Ultimi dati alle 09:00, ultimi modelli alle 12:00, codice bloccato alle 13:30, poi prove generali |

### Perché un ordine fisso dei cubi?

Una policy ACT impara "in questa scena, fai questo". Se nelle dimostrazioni a volte il viola va
sul verde e altre volte ci va l'arancione, la policy vede **la stessa scena con due risposte
diverse** e fa la media: allunga la mano nel vuoto *tra* i due cubi.

Con l'ordine fisso ogni fase fa sempre la stessa cosa:
- fase 1: il viola sul verde, ovunque si trovi il verde;
- fase 2: l'arancione sul viola.

Il regolamento non chiede un ordine dei colori, quindi non perdiamo punti. Far scegliere
l'ordine a voce richiederebbe una policy per ogni coppia di colori, circa 6 invece di 2.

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

Serve una chiave API. **La via più semplice: una chiave gratuita di Gemini da Google AI Studio**
(2 minuti, piano gratuito). Va solo nel file `.env` e non va mai committata.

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
   base dell'asta e la posizione della scatola. Uno spostamento anche piccolo dopo aver
   registrato fa smettere di funzionare tutte le policy ACT.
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
| `t1_tree` | `Put the Christmas tree in the box` | 50 | posizione e orientamento a caso, 1–3 figurine sul tavolo |
| `t1_bear` | `Put the polar bear in the box` | 60 | somiglia al pupazzo, quindi più dimostrazioni |
| `t1_snowman` | `Put the snowman in the box` | 60 | idem |
| `t3_stack2` | `Put the purple cube on the green cube` | 50 | cubi sparsi a caso |
| `t3_stack3` | `Put the orange cube on the purple cube` | 50 | parte da una torre da 2. Registratela subito dopo ogni dimostrazione di `t3_stack2` |
| `t3_push` | `Push the tower forward by 1 cm` | 40 | spinta delicata e bassa, da dietro |
| `t2_rack` | `Put the shapes on the rack` | ~20 | sabato sera, per il bonus dati e per un tentativo |

```bash
just record t1_bear "Put the polar bear in the box" 60 --dataset.episode_time_s=25 --dataset.reset_time_s=15
# per aggiungere episodi dopo (per esempio con la luce della sera): stesso comando + --resume=true
```

- Nelle dimostrazioni variate **posizione e rotazione** degli oggetti, **quali altri oggetti ci
  sono sul tavolo** e la **luce**. Non variate né la scatola né la telecamera.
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

- Annotate riuscita o fallimento per ogni episodio, poi caricate gli `eval_*` su Mosaico con
  queste etichette. L'Ingegnere verifica se la CLI `mosaico` può impostare i metadati su una
  sequenza; se non può, si usa un file `evals.csv` nella repo, letto dal servizio memoria.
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

- **Voce:** una voce da elfo creata con **Voice Design**. Babbo Natale ha una seconda voce creata
  allo stesso modo.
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
| `build_tower` | — | torre da 2 → controllo → torre da 3 → controllo, riprovando la singola fase |
| `push_tower` | — | spinta → controllo |
| `stop` | — | ferma subito l'abilità in corso |
| `memory` | `question` | interroga il servizio memoria (statistiche, ultime prove, chi gliel'ha insegnato) |
| `play_sfx` | `name` | jingle, rullo di tamburi, "ops", applausi (generati in anticipo) |

- Il parametro `object` è una **lista chiusa**. Che uno dica "bonhomme de neige", "Schneemann" o
  "снеговик", l'LLM lo traduce in `snowman`.
- **Nascondere l'attesa:** l'agente parla **prima** di ogni chiamata ai tool ("Arrivo,
  orsetto!"), e copre i 5–10 secondi di caricamento del modello.
- **Da verificare presto:** se `stop` si può chiamare a voce mentre `pick` è ancora in corso.
  Serve un gestore del tool asincrono e le interruzioni permesse. Se non funziona: un grosso tasto
  fisico di "stop" sul Mac.
- **Microfono:** la sala è rumorosa. Usate cuffie con microfono o un microfono vicino, e provate i
  turni di parola nella sala vera. Piano B: parlare tenendo premuto un tasto.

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
| Voice Design | Le voci dell'elfo e di Babbo Natale |
| Multilingua e rilevamento della lingua | Lo spettacolo in più lingue |
| Sound Effects | Jingle quando riesce, rullo di tamburi durante la spinta, "ops" quando riprova |
| Music | La sigla dello spettacolo e la colonna sonora del video |
| Dubbing | Il video di riserva doppiato in IT / EN / RU |

### 8.5 Schermo per i giudici (secondo livello)

Una semplice pagina web locale accanto al braccio: trascrizione in diretta, abilità attiva, ultima
immagine della telecamera con il giudizio del modello, statistiche Mosaico. I giudici la guardano
mentre il braccio si muove, quindi è lì che il progetto diventa "bello".

---

## 9. Lo spettacolo (presentazione)

Lingue della squadra: **Voce e spettacolo** IT/EN, **un compagno** IT/EN, **un compagno**
IT/EN/**RU**.

| Minuto | Scena | Chi |
|---|---|---|
| 0:00 | **Apertura:** stacco musicale ElevenLabs, luci sulla postazione. "Squilla" un telefono: è **Babbo Natale** (voce creata con Voice Design, clip pre-registrata) che chiama in russo: emergenza, i regali non sono impacchettati! | Chi conduce fa partire la chiamata, il compagno che parla russo traduce sorridendo |
| 0:30 | **L'elfo si presenta** dal vivo in italiano, poi si gira verso i giudici in inglese. Presenta i suoi "maestri" | Elfo + chi conduce |
| 1:00 | **Scena del maestro:** il Maestro dice "Ti ho insegnato tutto io!". L'elfo consulta `memory`: "Sessanta volte. E due volte hai fatto cadere l'orso." | Maestro + elfo |
| 1:30 | **Task 1 dal vivo, in tre lingue:** chi conduce in IT "Metti il pupazzo nella scatola"; il compagno RU "Положи белого медведя в коробку", e l'elfo risponde in russo; EN "Pack whatever is left". Il controllo dalla telecamera si vede sullo schermo | Tutta la squadra |
| 3:00 | **Task 3:** "Costruisci la torre!" Rullo di tamburi durante la spinta, jingle se la torre resta in piedi | Chi conduce |
| 4:00 | **Sotto il cofano (45 secondi):** schema dell'architettura, come Mosaico ha scelto e valutato i dati, i numeri del registro, SmolVLA se ha vinto | Ingegnere |
| 4:45 | **Tocca ai giudici:** "Chiedete qualsiasi cosa a Elfo-101, in qualsiasi lingua." Risponde con i suoi dati | Elfo |
| 5:30 | **Chiusura:** Babbo Natale richiama in un'altra lingua per ringraziare. La squadra dice la battuta finale | Tutti |

- Le prove ufficiali (3 per task) si fanno separatamente e in **"modalità prova"**: frasi brevi,
  l'elfo dice solo lo stretto necessario. Lo spettacolo è in **"modalità show"**, con un prompt o
  un'opzione diversa.
- **Piano B:** un video di 60–90 secondi girato domenica mattina con le prove migliori, un
  timelapse del dietro le quinte, la musica ElevenLabs e il doppiaggio in 3 lingue. Se la demo dal
  vivo fallisce, lo facciamo partire e continuiamo a parlare.
- **Filmate tutto da adesso** con il telefono: le dimostrazioni, la prima policy traballante, la
  squadra di notte. È il materiale per il video.

---

## 10. Tabella di marcia

### Sabato 28 (da adesso alle 23:00)

| Ora | 🧑‍🏫 Maestro | 🛠️ Ingegnere | 🎙️ Voce e spettacolo |
|---|---|---|---|
| 11:45–12:00 | Regole d'oro: telecamera, scotch, cavi | idem | Domande al mentor del §12. Prendere una chiave Gemini |
| 12:00–13:00 | **Prova completa** | **Prova completa** | Agente ElevenLabs: voice design, personaggio, lingue, tool ancora finti |
| 13:00–13:30 | Pranzo a turni: **il braccio non si ferma** | | |
| 13:30–15:30 | Registra `t1_tree`, `t1_bear`, `t1_snowman` | Rimette a posto gli oggetti, poi carica sul cloud e su Mosaico ogni dataset. **Lancia l'addestramento T1 v1** man mano che i dataset sono pronti | `elf.py` con un finto robot (i tool stampano invece di muovere). Bozza del servizio memoria sul cloud |
| 15:30–17:30 | Registra `t3_stack2` + `t3_stack3`, poi `t3_push` | Scarica T1 v1. **Braccio prenotato 16:30–16:50**: 10 prove di valutazione per abilità. Caricamenti, poi addestramento T3 v1 | Verifica dalla telecamera (`look`, controllo). Generazione di effetti sonori e musica |
| 17:30–19:30 | Dimostrazioni extra di T1 dove v1 ha sbagliato | Avvio delle abilità (`lerobot-rollout --duration`) chiamato da `elf.py` | **Primo test voce → braccio sul Mac (circa alle 18)** |
| 19:30–20:30 | Cena a turni | | |
| 20:30–22:15 | **Dimostrazioni con la luce della sera** per T1 e T3. `t2_rack` ×20 | Valutazione di T3 v1. Query di selezione in Mosaico. Griglia di confronto con le altre squadre | Schermo per i giudici, clip di Babbo Natale, copione dello spettacolo |
| 22:15–22:50 | Carica tutto | **Lancia gli addestramenti notturni in tmux:** T1 v2, T3 v2, T2 v1, scommessa SmolVLA | Commit del codice. Annota i problemi aperti per domani |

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
| Telecamera o scatola spostate dopo aver registrato | Segni con lo scotch, regola d'oro 1 |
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
4. Possiamo usare delle **casse** per Babbo Natale e per l'elfo durante la valutazione?
