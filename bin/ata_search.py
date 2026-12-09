"""Finding the notes that answer a question, for LLMs that can't read the files themselves.

Claude Code reads the second brain on its own (Read/Grep/Glob). An API model only knows what
it's sent, so "Perguntar" first picks the pieces of the brain that matter for the question
and sends those, with AGENTS.md as the guide. Standard library only: a BM25 ranking over
meeting summaries, transcript chunks, people and team pages, decisions and documents, plus
two things words alone would miss: the pages of the people the question names, and the open
commitments (most questions about "what's pending" share no word with the answer).
"""

import math
import re
import unicodedata
from collections import Counter

CHUNK = 2500          # characters per transcript or document chunk
PAGE_MAX = 8000       # a person or team page sent whole up to this
STOPWORDS = set("""
a o os as um uma uns umas de do da dos das no na nos nas em por para com sem que se e ou mas
como mais menos muito pouco foi era ser estar esta este isso isto aquilo eu tu ele ela nos vos
eles elas meu minha teu tua seu sua qual quais quem quando onde porque pra pro ja nao sim tem
ter ha the of to in on at for with without and or but is are was were be been it this that
these those what which who whom when where why how do does did have has had i you he she we
they my your his her our their el la los las un una del al con sin por que es son
""".split())


def norm(text):
    return unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()


def terms(text):
    return [w for w in re.findall(r"[a-z0-9]+", norm(text)) if len(w) >= 3 and w not in STOPWORDS]


def chunks(text, size=CHUNK):
    """Split on paragraph boundaries into pieces of about `size` characters."""
    out, cur = [], ""
    paras = []
    for para in text.split("\n\n"):  # a paragraph too long by itself (text from a PDF) is cut at spaces
        while len(para) > size:
            cut = para.rfind(" ", 0, size)
            cut = cut if cut > 0 else size
            paras.append(para[:cut])
            para = para[cut:].lstrip()
        paras.append(para)
    for para in paras:
        if cur and len(cur) + len(para) > size:
            out.append(cur)
            cur = ""
        cur = (cur + "\n\n" + para) if cur else para
    if cur.strip():
        out.append(cur)
    return out


def documents(ata):
    """[(source, text, kind)] for everything worth searching in the brain."""
    docs = []
    for note in sorted(ata.MEETINGS.glob("*.md"), reverse=True):
        text = note.read_text(errors="replace")
        head, _, transcript = text.partition(ata.TRANSCRIPT)
        rel = f"meetings/{note.name}"
        docs.append((rel, head.strip(), "meeting"))
        title = ata.frontmatter(text).get("title") or note.stem
        for i, piece in enumerate(chunks(transcript.strip())):
            stamp = re.search(r"\[(\d+:\d+:\d+)\]", piece)
            docs.append((f"{rel} (transcript{' from ' + stamp.group(1) if stamp else ''}; {title})", piece, "transcript"))
    for folder, kind in ((ata.PEOPLE, "person"), (ata.TEAMS, "team")):
        for page in sorted(folder.glob("*.md")) if folder.exists() else []:
            docs.append((f"{folder.name}/{page.name}", page.read_text(errors="replace")[:PAGE_MAX], kind))
    if ata.DECISIONS.exists():
        for block in re.split(r"(?m)^(?=## )", ata.DECISIONS.read_text())[1:]:
            docs.append(("decisions.md", block.strip(), "decision"))
    if ata.ATTACHMENTS.exists():
        for f in sorted(ata.ATTACHMENTS.rglob("*")):
            if not f.is_file() or f.suffix.lower() not in (".txt", ".md", ".markdown"):
                continue
            rel = f.relative_to(ata.BRAIN).as_posix()
            for piece in chunks(f.read_text(errors="replace")):
                docs.append((rel, piece, "document"))
    return docs


def open_commitments(ata, limit=20000):
    if not ata.COMMITMENTS.exists():
        return ""
    blocks = [b for b in ata.commitment_blocks(ata.COMMITMENTS.read_text().splitlines())
              if b[0].startswith("- [ ] ")]
    text = "\n".join("\n".join([line, *details]) for line, details in blocks)
    return text[-limit:]  # the newest are at the end


def named_people(ata, query):
    """Pages of the people the question names (by name or alias, whole words)."""
    q = f" {' '.join(re.findall(r'[a-z0-9]+', norm(query)))} "
    found = []
    for p in ata.people():
        names = [p["nome"], *p["aliases"]]
        if any(len(n) >= 3 and f" {' '.join(re.findall(r'[a-z0-9]+', norm(n)))} " in q for n in names):
            found.append(p)
    return found


def context(ata, query, budget=80000):
    """The notes to send with a question, as one Markdown text of at most `budget` characters."""
    docs = documents(ata)
    tokenized = [Counter(terms(text + " " + src)) for src, text, _ in docs]
    n = len(docs) or 1
    avg = sum(sum(t.values()) for t in tokenized) / n or 1
    df = Counter(w for t in tokenized for w in t)
    q_terms = set(terms(query))
    people = named_people(ata, query)
    person_files = {f"people/{p['path'].name}" for p in people}
    person_words = {w for p in people for n_ in [p["nome"], *p["aliases"]] for w in terms(n_)}

    def score(i):
        src, _, kind = docs[i]
        t = tokenized[i]
        length = sum(t.values()) or 1
        s = 0.0
        for w in q_terms | person_words:
            tf = t.get(w, 0)
            if tf:
                idf = math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5))
                s += idf * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * length / avg))
        if kind == "meeting":
            s *= 1.3  # a summary says more per word than a stretch of transcript
        return s

    ranked = sorted((i for i in range(len(docs)) if docs[i][0] not in person_files),
                    key=score, reverse=True)
    parts, used = [], 0

    def add(src, text):
        nonlocal used
        piece = f'<note source="{src}">\n{text.strip()}\n</note>\n'
        if used + len(piece) > budget:
            return False
        parts.append(piece)
        used += len(piece)
        return True

    for p in people:
        add(f"people/{p['path'].name}", p["path"].read_text(errors="replace")[:PAGE_MAX])
    commitments = open_commitments(ata)
    if commitments:
        add("commitments.md (open items only)", commitments)
    for i in ranked:
        if score(i) <= 0:
            break
        add(docs[i][0], docs[i][1])
    return "\n".join(parts)
