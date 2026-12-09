import Foundation

/// The menu bar app's language: the same setting as the window and the `ata` messages
/// (ATA_UI_LANG in ~/.config/ata/env: en, pt-PT or pt-BR), or the Mac's first language.
/// English is written in the code; this catalog has the Portuguese (pt-BR nil = as pt-PT).
enum UILanguage {
    static let current: String = {
        let code = (Config.value("ATA_UI_LANG")?.isEmpty == false ? Config.value("ATA_UI_LANG")! : Locale.preferredLanguages.first ?? "en")
            .replacingOccurrences(of: "_", with: "-").lowercased()
        if code.hasPrefix("pt-pt") || code == "pt-ao" || code == "pt-mz" { return "pt-PT" }
        if code.hasPrefix("pt") { return "pt-BR" }
        return "en"
    }()
}

/// `key` in the interface language, with {name} placeholders filled from `vars`.
func L(_ key: String, _ vars: [String: Any] = [:]) -> String {
    var text = key
    if UILanguage.current != "en", let (ptPT, ptBR) = catalog[key] {
        text = UILanguage.current == "pt-BR" ? (ptBR ?? ptPT) : ptPT
    }
    for (name, value) in vars {
        text = text.replacingOccurrences(of: "{\(name)}", with: "\(value)")
    }
    return text
}

private let catalog: [String: (String, String?)] = [
    "no calendar to write to": ("sem calendário para escrever", nil),
    "(see person)": ("(ver pessoa)", nil),
    "1:1 with {name} at {time}": ("1:1 com {name} às {time}", nil),
    "A “State of me” for this week, from the meetings and commitments. Click to review.": ("Um “State of me” desta semana, a partir das reuniões e compromissos. Clique para rever.", "Um “State of me” desta semana, a partir das reuniões e compromissos. Clique para revisar."),
    "Ask…": ("Perguntar…", nil),
    "Ata's setup isn't finished": ("Falta concluir a instalação do Ata", nil),
    "Because {reason}. Processing the meeting.": ("Porque {reason}. A processar a reunião.", "Porque {reason}. Processando a reunião."),
    "Cancel": ("Cancelar", nil),
    "Check in System Settings → Privacy & Security that Ata has access to Microphone and System Audio Recording.": ("Confirme em Definições do Sistema → Privacidade e Segurança que o Ata tem acesso a Microfone e a Gravação de áudio do sistema.", "Confirme em Ajustes do Sistema → Privacidade e Segurança que o Ata tem acesso a Microfone e a Gravação de áudio do sistema."),
    "Click to record this meeting.": ("Clique para gravar esta reunião.", nil),
    "Click to see what there is about {name}.": ("Clique para ver o que tem sobre {name}.", nil),
    "Commitment": ("Compromisso", nil),
    "Couldn't change opening at login": ("Não foi possível alterar o arranque automático", "Não foi possível alterar a abertura automática"),
    "Couldn't convert the second brain": ("Não foi possível converter o second brain", nil),
    "Couldn't open Ata": ("Não foi possível abrir o Ata", nil),
    "Couldn't open Terminal": ("Não foi possível abrir o Terminal", nil),
    "Couldn't record": ("Não foi possível gravar", nil),
    "Empty recording discarded": ("Gravação vazia descartada", nil),
    "Export the second brain…": ("Exportar o second brain…", nil),
    "Exporting the second brain…": ("A exportar o second brain…", "Exportando o second brain…"),
    "Finish setup…": ("Concluir instalação…", nil),
    "Folders and fields now have English names; the content didn't change. There's a full copy from before in ~/.local/share/ata/backups.": ("Pastas e campos passam a ter nomes em inglês; o conteúdo não mudou. Há uma cópia completa de antes em ~/.local/share/ata/backups.", nil),
    "I stopped the recording": ("Parei a gravação", nil),
    "I'll stop recording in {n} min. Still in the meeting? Keep recording.": ("Paro a gravação daqui a {n} min. Ainda estás em reunião? Continuar a gravar.", "Paro a gravação daqui a {n} min. Ainda está em reunião? Continuar a gravar."),
    "Keep recording": ("Continuar a gravar", nil),
    "Meeting": ("Reunião", nil),
    "Meeting saved": ("Reunião guardada", "Reunião salva"),
    "Microphone in use: {apps}": ("Microfone em uso: {apps}", nil),
    "Next: {time} · {title}": ("Próxima: {time} · {title}", nil),
    "No access to the calendar: System Settings → Privacy & Security → Calendars → Ata": ("Sem acesso ao calendário: Definições do Sistema → Privacidade → Calendários → Ata", "Sem acesso ao calendário: Ajustes do Sistema → Privacidade → Calendários → Ata"),
    "No access to the microphone": ("Sem acesso ao microfone", nil),
    "No meetings yet": ("Ainda não há reuniões", nil),
    "No one has spoken in the call for {n} min": ("Ninguém fala na chamada há {n} min", nil),
    "No speech was detected, so no note was made.": ("Não foi detetada fala, por isso não foi criada nenhuma nota.", "Não foi detectada fala, por isso nenhuma nota foi criada."),
    "Note saved in the second brain. Click to open.": ("Nota guardada no second brain. Clique para abrir.", "Nota salva no second brain. Clique para abrir."),
    "Note saved. There are {n} things to review (voices, people, commitments).": ("Nota guardada. Há {n} coisas para rever (vozes, pessoas, compromissos).", "Nota salva. Há {n} coisas para revisar (vozes, pessoas, compromissos)."),
    "Note saved. There's 1 thing to review (voices, people, commitments).": ("Nota guardada. Há 1 coisa para rever (vozes, pessoas, compromissos).", "Nota salva. Há 1 coisa para revisar (vozes, pessoas, compromissos)."),
    "Notes, people, commitments, audio and voices in a .zip in Downloads.": ("Notas, pessoas, compromissos, áudio e vozes num .zip em Transferências.", "Notas, pessoas, compromissos, áudio e vozes em um .zip em Downloads."),
    "Open Ata": ("Abrir o Ata", nil),
    "Open Ata's menu → Finish setup… (local transcription and models).": ("Abra o menu do Ata → Concluir instalação… (transcrição local e modelos).", nil),
    "Open at login": ("Abrir ao iniciar sessão", "Abrir ao iniciar"),
    "Open in Claude Code…": ("Abrir no Claude Code…", nil),
    "Open the second brain folder": ("Abrir a pasta do second brain", nil),
    "Prepare the week's update on Fridays": ("Preparar a atualização da semana à sexta", "Preparar a atualização da semana na sexta"),
    "Process pending recordings ({n})": ("Processar gravações pendentes ({n})", nil),
    "Processing 1 recording…": ("A processar 1 gravação…", "Processando 1 gravação…"),
    "Processing the meeting failed": ("Falhou o processamento da reunião", "O processamento da reunião falhou"),
    "Processing {n} recordings…": ("A processar {n} gravações…", "Processando {n} gravações…"),
    "Quit": ("Sair", nil),
    "Recent meetings": ("Reuniões recentes", nil),
    "Record": ("Gravar", nil),
    "Record meeting": ("Gravar reunião", nil),
    "Review": ("Rever", "Revisar"),
    "Run in Terminal:": ("Corra no Terminal:", "Rode no Terminal:"),
    "Second brain converted": ("Second brain convertido", nil),
    "See briefing": ("Ver briefing", nil),
    "Stop and process": ("Parar e processar", nil),
    "Stop now": ("Parar já", nil),
    "Suggest recording when an app uses the microphone": ("Sugerir gravação quando uma app usa o microfone", "Sugerir gravação quando um app usa o microfone"),
    "Summarize meetings": ("Resumir as reuniões", nil),
    "The audio was kept. Click to see the log.": ("O áudio foi mantido. Clique para ver o log.", nil),
    "The briefing is ready. Click to see it.": ("O briefing está pronto. Clique para o ver.", "O briefing está pronto. Clique para ver."),
    "The call ended": ("A chamada terminou", nil),
    "The export failed": ("A exportação falhou", nil),
    "The local server didn't start. See {log}.": ("O servidor local não arrancou. Veja {log}.", "O servidor local não iniciou. Veja {log}."),
    "The recording is at {n} h": ("A gravação vai em {n} h", "A gravação está em {n} h"),
    "This week's update is ready": ("A atualização da semana está pronta", nil),
    "Turn Ata on in System Settings → Privacy & Security → Microphone.": ("Ative o Ata em Definições do Sistema → Privacidade e Segurança → Microfone.", "Ative o Ata em Ajustes do Sistema → Privacidade e Segurança → Microfone."),
    "Use the calendar (briefing before 1:1s)": ("Usar o calendário (briefing antes das 1:1)", nil),
    "invalid date": ("data inválida", nil),
    "it reached {n} h": ("chegou às {n} h", nil),
    "no one had spoken in the call for {n} min": ("ninguém falava na chamada há {n} min", nil),
    "request refused": ("pedido recusado", nil),
    "the call ended": ("a chamada terminou", nil),
    "unknown action": ("ação desconhecida", nil),
    "{apps} is using the microphone": ("{apps} está a usar o microfone", "{apps} está usando o microfone"),
    "● Recording: {time}": ("● A gravar: {time}", "● Gravando: {time}")
]
