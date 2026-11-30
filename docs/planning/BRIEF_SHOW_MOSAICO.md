# Brief per la parte creativa: voce + Mosaico nello show

Questo documento è per l'agente che lavora sulla parte creativa: copione dello show e grafica dello
schermo per i giudici. **Il codice non è compito tuo**, lo scriviamo noi. Tu progetti cosa si dice,
cosa si vede e quando, usando solo le cose elencate qui sotto. Il contesto completo è in
[GAME_PLAN.it.md](GAME_PLAN.it.md), in particolare §2 punteggi, §8 voce, §9 bozza dello show.

## Il progetto in 4 righe

- Un braccio robot SO-101 impara 3 compiti dalle nostre dimostrazioni: mettere una figurina nella
  scatola (Task 1), costruire una torre di 3 cubi e spingerla (Task 3), più il Task 2.
- Il robot è un personaggio, **l'elfo Elf-101**: un agente vocale ElevenLabs che ascolta, risponde in
  qualsiasi lingua e comanda il braccio.
- **Mosaico** è il database dove tutte le squadre dell'hackathon caricano le loro registrazioni. Le
  nostre policy sono addestrate su dati scaricati da lì.
- I giudici di Mosaico premiano chi usa davvero Mosaico, e chi lo collega alla voce.

## Perché conta: i punti in gioco

| Criterio | Punti | Cosa dimostra lo show |
|---|---|---|
| Voce: integrazione con robot e dati Mosaico | 7 | L'elfo risponde con dati veri presi da Mosaico |
| AI e tecnica: uso dei dati Mosaico | 7 | Abbiamo scelto, controllato e ripulito i dati grazie a Mosaico |
| Voce: significativa / qualità dell'interazione | 8 + 5 | La voce serve davvero, non è un gadget |
| Creatività | 15 | Il personaggio, le lingue, lo schermo |

## Cosa sa fare l'elfo con Mosaico (le tue "materie prime")

Ogni domanda la fa **un membro della squadra**, con naturalezza. L'elfo risponde a voce e lo schermo
per i giudici mostra la stessa risposta in grande. I numeri sotto sono esempi: quelli veri arrivano
da Mosaico.

| # | Domanda (esempio) | Risposta dell'elfo (esempio) | Sullo schermo | Pronto? |
|---|---|---|---|---|
| 1 | "Da dove hai imparato a prendere l'orso?" | "Da 70 lezioni salvate in Mosaico, 60.000 ripetizioni di studio. Nei test: 8 su 10." | Scheda dell'abilità: n. dimostrazioni, risultato nei test, nome dei dati in Mosaico | **Sì, sicuro** |
| 2 | "Conosci gli altri robot qui?" | "In Mosaico ci sono 9 squadre e 1.400 lezioni. La squadra X ha più cubi di noi. I dati della squadra Y li ho guardati, ma la loro telecamera era diversa e li ho scartati." | Classifica/mappa delle squadre in Mosaico, con le nostre evidenziate | **Sì, sicuro** |
| 3 | "Fammi vedere la tua prima lezione" | "Eccomi ieri alle 11, guarda che goffo. E adesso guarda qui." | **La dimostrazione intera** presa da Mosaico, aperta in **Rerun** (il visualizzatore di LeRobot): video delle due telecamere + curve dei movimenti dei giunti che scorrono nel tempo, a tutto schermo, accanto al braccio dal vivo | Forse (preparata prima, non scaricata dal vivo) |
| 4 | "Quali tue lezioni erano peggiori?" | "Tre lezioni dell'orso duravano il doppio delle altre: le abbiamo tolte." | Grafico delle durate con gli episodi scartati evidenziati | Forse |
| 5 | "Salva questa prova nella tua memoria" | "Salvato in Mosaico. Stanotte imparerò anche da voi." | Animazione "caricamento su Mosaico" | Solo detto: il caricamento vero avviene dopo lo show |

In più, durante il **Task 1** lo schermo può passare a una **vista statistiche a tutto schermo** mentre
il braccio si muove: abilità attiva, n. dimostrazioni, risultato nei test, provenienza dei dati.

## Altre cose che l'elfo sa già fare (dal sistema vocale dei compagni)

Puoi usarle nel copione: esistono già.

- **Si giudica da solo:** ogni prova finisce in un registro. Alla domanda "come te la cavi con
  l'orso?" risponde con la sua percentuale di successo reale ("7 delle ultime 10").
- **Controlla la torre con la telecamera:** riconosce i colori dei cubi e dice se la torre è
  nell'ordine richiesto ("verde, viola, arancione: confermato").
- **Sente se ha in mano qualcosa:** dalla posizione della pinza capisce se la presa è fallita, e lo
  dice senza che nessuno glielo segnali.
- **Si ferma e riprova a voce:** "stop", "riprova", "torna a casa" (posizione di partenza).
- **Esegue richieste in fila:** "metti l'orso e poi l'albero" diventa due abilità una dopo l'altra.
- **Dice la verità se qualcosa non va:** se Mosaico non risponde, lo dice invece di inventare.

## Cosa NON esiste (non progettarci sopra)

- **Mosaico non ha un visualizzatore web suo**: lo schermo per i giudici è una nostra pagina web
  (puoi disegnarla come vuoi), più Rerun per le dimostrazioni registrate.
- Tutto gira sul **Mac** accanto al braccio: schermo per i giudici, Rerun e voce sono lì.
- Niente domande sul "come si muoveva il braccio" (velocità, posizione dei giunti): Mosaico non
  permette di cercare questi valori.
- Niente voci o personaggi pre-registrati: con l'elfo parliamo solo noi.
- Niente dati in tempo reale sugli addestramenti: allo show sono già finiti.

## Vincoli dello show

- Parlano solo i membri della squadra, in modo naturale. Lingue: due di noi IT/EN, uno IT/EN/RU.
- Microfono: cuffie Bluetooth, chi parla può essere in un'altra stanza; la voce dell'elfo esce da
  una cassa alla postazione.
- Il robot può sbagliare: per ogni momento serve un piano B (l'elfo che ci scherza sopra, il video di
  riserva).
- Durata: circa 5-7 minuti (da confermare con gli organizzatori).
- Codice bloccato alle 13:30, prove generali 14:00-15:30: dopo le 13:30 si cambiano solo testi e
  grafica, non le funzioni.

## Cosa ci serve da te

1. **Dove inserire le domande 1 e 2** nello show (sono quelle sicure), con le frasi esatte che diciamo
   noi. Devono suonare spontanee, non come un test. Le domande 3-5 come varianti opzionali.
2. **La grafica dello schermo per i giudici**: vista normale (trascrizione, abilità attiva, ultima
   immagine della telecamera con il verdetto), vista statistiche a tutto schermo per il Task 1, vista
   video per la domanda 3. Descrivi layout, testi e colori: la pagina la costruiamo noi.
3. **Il personaggio**: come l'elfo racconta i numeri di Mosaico senza sembrare un report (ironia,
   frasi brevi, un tormentone).
4. Per ogni momento, **quale criterio di punteggio copre**: nessun criterio deve restare scoperto.

Per ogni cosa che proponi e che non è nella tabella sopra, chiedi a noi se si può fare prima di
costruirci sopra lo show.
