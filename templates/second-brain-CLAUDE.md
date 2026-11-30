# Second brain

Arquivo pessoal de conhecimento. Abre o Claude Code nesta pasta (`cd ~/second-brain && claude`)
para fazer perguntas sobre o conteúdo.

## Estrutura

- `reunioes/AAAA-MM-DD-HHMM-slug.md`: uma nota por reunião, gerada pelo `ata` (https://github.com/andrevnobre/ata).
  - Frontmatter: `data`, `duracao_min`, `titulo`, `participantes`, `tags`, `audio`.
  - Secções: Resumo, Decisões, Ações (`- [ ]` checklist), Tópicos, Transcrição.
  - Na transcrição, "Eu" é o dono das notas. Os outros participantes aparecem pelo nome quando
    foi possível deduzi-lo da conversa, ou como "Pessoa 1", "Pessoa 2"… (vozes separadas
    automaticamente; pode haver trocas pontuais). "Outros" = não foi possível separar.
    É reconhecimento automático de fala, por isso pode haver erros em nomes próprios e termos técnicos.
- `reunioes/audio/`: o áudio comprimido (m4a) de cada reunião. Não está no git.
- `.ata/`: gravações brutas em processamento. Ignorar.

## Como responder

- Cita sempre a nota de origem (caminho + data) e, quando relevante, o timestamp da transcrição.
- Para "o que ficou por fazer", procura `- [ ]` nas secções de Ações.
- Para perguntas sobre uma pessoa ou tema, pesquisa no frontmatter (participantes/tags) e no texto.
- Se o utilizador corrigir algo (um nome mal transcrito, uma ação concluída), edita a nota diretamente.
