# Second brain

Arquivo pessoal de conhecimento. Abre o Claude Code nesta pasta (`cd ~/second-brain && claude`)
para fazer perguntas sobre o conteúdo.

## Estrutura

- `reunioes/AAAA-MM-DD-HHMM-slug.md`: uma nota por reunião, gerada pelo `ata` (https://github.com/andrevnobre/ata).
  - Frontmatter: `data`, `duracao_min`, `titulo`, `tipo` (1:1, equipa, cliente, entrevista, outra),
    `participantes`, `tags`, `audio`.
  - Secções: Resumo, Decisões, Ações (retrato do que se combinou), Tópicos, Transcrição.
  - Na transcrição, "Eu" é o dono das notas. Os outros participantes aparecem pelo nome quando
    a voz foi reconhecida ou foi possível deduzi-lo da conversa, ou como "Pessoa 1", "Pessoa 2"… (vozes separadas
    automaticamente; pode haver trocas pontuais). "Outros" = não foi possível separar.
    É reconhecimento automático de fala, por isso pode haver erros em nomes próprios e termos técnicos.
- `pessoas/<nome>.md`: uma página por pessoa. Frontmatter `nome`, `papel`, `aliases`
  (outras grafias do nome), `email` (liga aos convites do calendário), `ultima_reuniao`. A secção "Notas" é escrita à mão (o `ata` só lhe
  acrescenta linhas datadas quando o utilizador confirma no Perguntar); a "Linha do tempo" tem uma entrada por reunião (a mais recente primeiro) com o que
  vale a pena lembrar sobre a pessoa.
- `pessoas/anexos/<nome>/`: documentos sobre a pessoa (notas antigas de 1:1, avaliações, planos
  de carreira), muitas vezes de antes do `ata`. Dos .docx/.pdf/.rtf há um `<ficheiro>.txt` ao
  lado com o texto: lê esse. Adicionam-se na janela ou com `ata anexar "Nome" <ficheiro>`.
- `times/<nome>.md`: um time. Frontmatter `nome`, `membros` (nomes como em `pessoas/`), `aliases`,
  `jira` (chaves de projeto), `confluence` (espaços), `slack` (canais); secção "Notas" à mão. Uma
  reunião é do time se o título o nomeia ou se os membros são a maioria dos participantes, a não ser
  que a nota tenha `times: [...]` no frontmatter (escolhido à mão; `[]` = nenhum time).
- `compromissos.md`: checklist de quem se comprometeu com o quê, com prazo e ligação à reunião.
  As linhas indentadas por baixo de um item são a descrição dele (e "📅 …" diz que está no calendário).
  É aqui que se marca `[x]` quando algo fica feito (a fonte de verdade, não as notas).
- `decisoes.md`: decisões por reunião, a mais recente primeiro.
- `reunioes/audio/`: o áudio comprimido (m4a) de cada reunião. Não está no git.
- `.ata/`: dados internos do `ata` (gravações em processamento, impressões de voz, briefings
  gerados em `.ata/briefings/<pessoa>.md`). Não editar à mão.

Todas as entradas automáticas ligam à reunião de origem com `[[reunioes/<ficheiro>|…]]`.
`ata refresh reunioes/<nota>.md` volta a resumir uma nota e atualiza pessoas, compromissos e
decisões dessa reunião sem duplicar (útil depois de corrigir nomes na transcrição).

## Como responder

- Cita sempre a nota de origem (caminho + data) e, quando relevante, o timestamp da transcrição.
- Para "o que ficou por fazer", usa `compromissos.md` (`- [ ]`).
- Para perguntas sobre uma pessoa, começa por `pessoas/<nome>.md` e segue as ligações para as reuniões; vê também `pessoas/anexos/<nome>/`.
- Para preparar uma 1:1 com alguém (ou corre `ata briefing "Nome"`): notas e linha do tempo da pessoa, compromissos abertos dela e
  do dono das notas para com ela, e temas que ficaram pendentes da última conversa.
- Se o utilizador corrigir algo:
  - um nome mal transcrito: edita a nota e, se for uma pessoa, acrescenta a grafia errada a `aliases`;
  - um compromisso concluído: marca `[x]` em `compromissos.md`;
  - uma "Pessoa N" identificada: corre `ata name reunioes/<nota>.md "Pessoa N" "Nome"` (troca o nome,
    guarda a voz para as próximas reuniões e volta a resumir). Também se faz na janela do Ata.
