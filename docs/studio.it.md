# Primi passi con SkyUse Studio

## Installazione

1. [Scarica e verifica il file `.pyz`](distribution.md) (istruzioni in inglese). Per usare la voce, installa Python 3.13 a 64 bit con Tk. Su macOS e Linux servono anche Rust e Cargo.
2. Nella cartella dei download esegui `py -3.13 file.pyz` su Windows o `python3.13 file.pyz` su macOS e Linux. Sostituisci `file.pyz` con il nome del file scaricato.
3. Scegli **Italiano** per il programma di installazione. La scelta vale solo per questa procedura. Installa Studio. Aprilo dal menu delle applicazioni o con `skyuse studio`. Studio conserva la lingua scelta in precedenza. Puoi cambiarla in basso a sinistra.

## Tutorial

Premi **F1** per esercitarti in una finestra simulata. Imparerai a scegliere un’area, verificare il risultato e fermarti con **Esc**. Alla fine puoi provare **Ascolto** senza audio né microfono.

[Guarda i sei esercizi](media/skyuse-studio.mp4) · 48 secondi, indicazioni in inglese

## Comandi diretti

Scegli **Connessione → Comandi diretti**. Per questi comandi scritti non serve un modello. Tra virgolette riporta il testo esatto del pulsante.

| Dove | Cosa scrivere | Risultato |
|---|---|---|
| **Attività**, senza finestra selezionata | `Apri Notes` | Studio inserisce «Notes» nella ricerca locale. Decidi tu se aprire l’app. |
| **Attività**, con un’area selezionata | `Clicca su «Next»` | In modalità di prova controlli il piano senza fare clic. Per eseguirlo, scegli **Live** e conferma. |
| **Live**, con mouse e tastiera disattivati | `Mostra «Next»` | Un indicatore evidenzia il pulsante se il testo compare una sola volta nell’area scelta. |

## Live

Condividi una finestra o un’area. Su Windows puoi scegliere anche un monitor o l’intero desktop, incluse le notifiche visibili. **Accesso completo** richiede una finestra intera o uno schermo. Il microfono richiede un consenso separato. Su Wayland puoi dettare bozze, ma Live non è disponibile.

## Ascolto

1. In **Connessione** configura il riconoscimento vocale locale e scarica il modello. Apri **Ascolto**. Il microfono è ancora spento.
2. Imposta **Frase di attivazione**, **Risposta vocale** e modalità di risposta. **Salva** compare dopo una modifica. Puoi provarla anche senza salvarla.
3. In **Voce e lingua** scegli il microfono. **Prova microfono** mostra un avviso. Solo **Avvia test** apre l’ingresso per cinque secondi. La modalità **Livello** misura il segnale senza salvare o inviare audio.
4. Scegli **Solo bozza** e la durata (10 minuti, un’ora o fino all’arresto). Premi **Attiva** e conferma. Lascia Studio aperto. Durante l’attesa SkyUse elabora l’audio in locale senza acquisire lo schermo.
5. Pronuncia la frase di attivazione, attendi l’eventuale risposta e detta la richiesta. Studio mostra solo l’ultima bozza, senza eseguirla.
6. Premi **Interrompi** sulla barra o **Esc** in Studio, oppure di’ «Ferma» mentre detti un comando. Dopo l’arresto puoi rivedere la bozza in Live.

### Attivazione rapida

In **Ascolto → Insegna frase → Inizia** ripeti dieci volte una parola breve entro 90 secondi. Lascia circa mezzo secondo tra due esempi. Scegli **Prova la frase**, poi ripeti la prova con un nome simile. La prova non avvia comandi. Con **Attivazione rapida** pronuncia solo il nome, attendi la risposta o il segnale sullo schermo e detta una richiesta. Durante l’attesa usa **Esc** o il pulsante sulla barra. La voce può interrompere la sessione dopo l’attivazione.

SkyUse conserva un solo profilo acustico locale, senza salvare registrazioni. Anche una registrazione riprodotta da un altoparlante può attivarlo. Per un primo tentativo usa **Solo bozza**. [Misure e limiti](../paper/v42/keyword-spotting.md)

[Guarda come configurare Ascolto](media/skyuse-listening.mp4) · 32 secondi, senza usare il microfono

## Provare la frase di attivazione

In **Prova microfono**, scegli **Frase di attivazione → Avvia test**. Pronuncia solo la frase. Il microfono si chiude prima del riconoscimento locale. Durante il test SkyUse non esegue comandi.

Per un nome di almeno cinque lettere, puoi chiedere di vedere una variante che differisce di una sola lettera. Se vuoi accettarla, scegli **Applica**, ripeti il test, chiudilo e seleziona **Salva**. La variante funziona solo come richiamo isolato. Con **Rimuovi** e **Salva** puoi revocarla.

## Le mie parole

Apri **Voce e lingua → Le mie parole**. Scrivi un nome o un termine per riga e scegli **Salva**. La lista rimane sul dispositivo. Dalla prossima sessione di dettatura locale, SkyUse ripristina le maiuscole e le minuscole dei termini esatti.

In **Attività**, oppure dopo aver interrotto **Ascolto**, scegli **Controlla ortografia**. Seleziona le correzioni che vuoi applicare alla bozza. SkyUse lascia invariati i comandi diretti. Per eliminare la lista, scegli **Svuota elenco → Salva**.

## Permessi

In **Ascolto** puoi abilitare **Accesso completo** solo su Windows. Chiunque vicino al microfono può usare la frase di attivazione per aprire app e cartelle, cambiare finestra e usare mouse e tastiera senza ulteriori conferme. Microfono e permessi valgono per una sessione. La voce non può estendere i permessi.

Su Windows il comando per Outlook prepara una bozza **senza inviarla**. La casella di posta può salvarla e sincronizzarla. Controlla destinatario, oggetto e testo, soprattutto nel nuovo Outlook, dove SkyUse non può rileggere i campi.

Guide in inglese · [Studio](studio.md) · [Live](live.md)
