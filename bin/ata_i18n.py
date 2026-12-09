"""The language ata talks to you in: messages from the CLI and the window's server.

ATA_UI_LANG picks it (en, pt-PT or pt-BR); without it, the Mac's first preferred language,
and English when that's none of them. The window (web/i18n.js) and the menu bar app
(L10n.swift) follow the same setting. This is only the interface: the second brain's
structure is always English, and its content is in the language each meeting was held in.

Messages are written in English in the code; `tr()` looks them up here. A pt-BR entry of
None means "same as pt-PT".
"""

import os
import subprocess

LANGS = ("en", "pt-PT", "pt-BR")


def normalize(code):
    code = (code or "").strip().replace("_", "-")
    low = code.lower()
    if low.startswith("pt-pt") or low == "pt-ao" or low == "pt-mz":
        return "pt-PT"
    if low.startswith("pt"):  # "pt" alone is Brazilian Portuguese on macOS
        return "pt-BR"
    return "en" if code else ""  # anything else: English


def detect():
    lang = normalize(os.environ.get("ATA_UI_LANG", ""))
    if lang:
        return lang
    try:
        out = subprocess.run(["defaults", "read", "-g", "AppleLanguages"], capture_output=True, text=True, timeout=5)
        first = next((x.strip(' ",') for x in out.stdout.splitlines()[1:] if x.strip(' ",()')), "")
        return normalize(first) or "en"
    except (OSError, subprocess.TimeoutExpired):
        return "en"


LANG = detect()

CATALOG = {
    # ata_server.py
    "meeting not found": ("reunião não encontrada", None),
    "commitment not found (did the file change?)": ("compromisso não encontrado (o ficheiro mudou?)",
                                                    "compromisso não encontrado (o arquivo mudou?)"),
    "commitment not found": ("compromisso não encontrado", None),
    "who or what is missing": ("falta quem ou o quê", None),
    "the deadline must be YYYY-MM-DD": ("o prazo deve ser AAAA-MM-DD", None),
    "dates must be YYYY-MM-DD": ("as datas devem ser AAAA-MM-DD", None),
    "team not found": ("equipa não encontrada", "time não encontrado"),
    "person or team not found": ("pessoa ou equipa não encontrada", "pessoa ou time não encontrado"),
    "the name is missing": ("falta o nome", None),
    "team {name} already exists": ("a equipa {name} já existe", "o time {name} já existe"),
    "{name} already exists": ("{name} já existe", None),
    "update not found": ("atualização não encontrada", None),
    "person not found": ("pessoa não encontrada", None),
    "unknown person": ("pessoa desconhecida", None),
    "the person or the text is missing": ("falta a pessoa ou o texto", None),
    "the person's page has no {section} section": ("a página da pessoa não tem a secção {section}",
                                                  "a página da pessoa não tem a seção {section}"),
    "the question is missing": ("falta a pergunta", None),
    "invalid conversation": ("conversa inválida", None),
    "no answer": ("sem resposta", None),
    "failed": ("falhou", None),
    "not found": ("não encontrado", None),
    "unknown route": ("rota desconhecida", None),
    "audio not found": ("áudio não encontrado", None),
    "document not found": ("documento não encontrado", None),
    "request refused": ("pedido recusado", "pedido recusado"),
    "invalid response": ("resposta inválida", None),
    "file too big (at most {mb} MB)": ("ficheiro demasiado grande (máximo {mb} MB)",
                                        "arquivo grande demais (máximo {mb} MB)"),
    "no 1:1 for {days} days": ("sem 1:1 há {days} dias", None),
    "{n} overdue commitment": ("{n} compromisso atrasado", None),
    "{n} overdue commitments": ("{n} compromissos atrasados", None),
    "same email": ("mesmo email", "mesmo e-mail"),
    "same name": ("mesmo nome", None),
    "short name": ("nome curto", None),
    "nickname?": ("alcunha?", "apelido?"),
    # bin/ata
    "voice separation failed; using \"{others}\"": ("a separação de vozes falhou; a usar \"{others}\"",
                                                     "a separação de vozes falhou; usando \"{others}\""),
    "no summary: {why}": ("sem resumo: {why}", None),
    "summary failed ({exc}); keeping the transcript only": ("o resumo falhou ({exc}); a guardar só a transcrição",
                                                            "o resumo falhou ({exc}); salvando só a transcrição"),
    "\"{label}\" isn't in the transcript": ("\"{label}\" não aparece na transcrição", None),
    "it's the same page": ("é a mesma página", None),
    "not a meeting of the second brain: {path}": ("não é uma reunião do second brain: {path}", None),
    "{what} failed: {e}": ("{what} falhou: {e}", None),
    "the briefing": ("o briefing", None),
    "the state of play": ("o ponto de situação", "o panorama"),
    "the update": ("a atualização", None),
    "invalid file name": ("nome de ficheiro inválido", "nome de arquivo inválido"),
    "file type not supported: {name} (use {types})": ("tipo de ficheiro não suportado: {name} (use {types})",
                                                       "tipo de arquivo não suportado: {name} (use {types})"),
    "I don't know anyone (or any team) called {name} (see people/ and teams/)": (
        "não conheço ninguém (nem nenhuma equipa) chamado {name} (ver people/ e teams/)",
        "não conheço ninguém (nem nenhum time) chamado {name} (veja people/ e teams/)"),
    "I don't know any team called {name} (see teams/)": ("não conheço nenhuma equipa chamada {name} (ver teams/)",
                                                         "não conheço nenhum time chamado {name} (veja teams/)"),
    "I don't know anyone called {name} (see people/)": ("não conheço ninguém chamado {name} (ver people/)",
                                                        "não conheço ninguém chamado {name} (veja people/)"),
    "the end of the period is before its start": ("o fim do período é antes do início", None),
    "unknown format: {fmt} (state-of-me or 5-15)": ("formato desconhecido: {fmt} (state-of-me ou 5-15)", None),
    "no meetings or done commitments between {start} and {end}": (
        "não há reuniões nem compromissos feitos entre {start} e {end}", None),
    "using only the first {min} min: the call ended there": ("a usar só os primeiros {min} min: a chamada acabou aí",
                                                             "usando só os primeiros {min} min: a chamada acabou aí"),
    "transcribing your microphone…": ("a transcrever o teu microfone…", "transcrevendo o seu microfone…"),
    "transcribing the other participants…": ("a transcrever os outros participantes…",
                                             "transcrevendo os outros participantes…"),
    "telling the other participants' voices apart…": ("a separar as vozes dos outros participantes…",
                                                      "separando as vozes dos outros participantes…"),
    "voices recognized: {names}": ("vozes reconhecidas: {names}", None),
    "1:1 with {name}: the other voice should be {name}'s (to confirm)": (
        "1:1 com {name}: a outra voz deve ser de {name} (por confirmar)",
        "1:1 com {name}: a outra voz deve ser de {name} (a confirmar)"),
    "Empty recording discarded": ("Gravação vazia descartada", None),
    "summarizing with {llm}…": ("a resumir com {llm}…", "resumindo com {llm}…"),
    "compressing the audio…": ("a comprimir o áudio…", "comprimindo o áudio…"),
    "to review: {what}": ("rever: {what}", "revisar: {what}"),
    "not recording: `ata [title]` records only from a terminal (unknown command: {cmd})":
        ("não gravo: `ata [título]` só grava a partir de um terminal (comando desconhecido: {cmd})",
         "não vou gravar: `ata [título]` só grava a partir de um terminal (comando desconhecido: {cmd})"),
    "couldn't count what there is to review ({exc})": ("não consegui contar o que há para rever ({exc})",
                                                        "não consegui contar o que há para revisar ({exc})"),
    "this note has no transcript": ("esta nota não tem transcrição", None),
    "the summary failed; the note was left as it was": ("o resumo falhou; a nota ficou como estava", None),
    "there's no second brain in {path}": ("não há second brain em {path}", None),
    "exporting {n} files ({mb} MB)…": ("a exportar {n} ficheiros ({mb} MB)…", "exportando {n} arquivos ({mb} MB)…"),
    "the export is incomplete ({why}); nothing was changed": ("a exportação ficou incompleta ({why}); nada foi alterado",
                                                              None),
    "files missing": ("faltam ficheiros", "faltam arquivos"),
    "migration: {src} and {dst} both exist and differ; sort it out by hand and run `ata migrate` again": (
        "migração: {src} e {dst} existem os dois e são diferentes; resolve à mão e corre `ata migrate` de novo",
        "migração: {src} e {dst} existem os dois e são diferentes; resolva à mão e rode `ata migrate` de novo"),
    "{path} was written by a newer version of ata; update ata": (
        "{path} foi escrito por uma versão mais nova do ata; atualiza o ata",
        "{path} foi escrito por uma versão mais nova do ata; atualize o ata"),
    "converting the second brain to the new format (English names): {path}": (
        "a converter o second brain para o formato novo (nomes em inglês): {path}",
        "convertendo o second brain para o formato novo (nomes em inglês): {path}"),
    "full copy before converting: {path}": ("cópia completa antes da conversão: {path}", None),
    "{path} is already in the current format": ("{path} já está no formato atual", None),
    "{path} converted": ("{path} convertido", None),
    "; copy in {path}": ("; cópia em {path}", None),
    "(no readable text)": ("(sem texto legível)", None),
    "(voice saved)": ("(voz guardada)", "(voz salva)"),
    " or ": (" ou ", None),
    "I don't know {name} (see people/)": ("não conheço {name} (ver people/)", "não conheço {name} (veja people/)"),
    "deleted; files in {path}": ("apagada; ficheiros em {path}", "apagada; arquivos em {path}"),
    # ata_llm.py
    "unknown ATA_LLM_PROVIDER: {p} (use {ps})": ("ATA_LLM_PROVIDER desconhecido: {p} (use {ps})", None),
    "needs Claude Code (claude) installed": ("precisa do Claude Code (claude) instalado", None),
    "ATA_LLM_MODEL is missing for the {p} provider": ("falta ATA_LLM_MODEL para o provider {p}", None),
    "the API key is missing: ATA_LLM_API_KEY, or in the Keychain with `security add-generic-password -s ata -a {p} -w`": (
        "falta a chave da API: ATA_LLM_API_KEY, ou no Keychain com `security add-generic-password -s ata -a {p} -w`",
        None),
    "Claude didn't answer in time": ("o Claude não respondeu a tempo", None),
    "with Claude Code, conversations use claude's own sessions": (
        "com o Claude Code, as conversas usam sessões do próprio claude", None),
    "{llm}: couldn't connect to {url} ({why})": ("{llm}: não consegui ligar a {url} ({why})",
                                                 "{llm}: não consegui conectar a {url} ({why})"),
    "{llm}: invalid response": ("{llm}: resposta inválida", None),
}


def tr(message, **values):
    """`message` in the interface language, with {values} filled in."""
    if LANG != "en":
        pt_pt, pt_br = CATALOG.get(message, (None, None))
        message = (pt_br if LANG == "pt-BR" and pt_br else pt_pt) or message
    return message.format(**values) if values else message


def trn(n, one, many, **values):
    """`one` or `many` by n, translated; {n} is filled in."""
    return tr(one if n == 1 else many, n=n, **values)
