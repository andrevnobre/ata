"""A schema-1 brain (Portuguese names) converted to schema 2, word for word in its content."""

import hashlib

from helpers import BRAIN, BrainTest, ata

MEETING = """---
data: 2026-11-20 10:00
duracao_min: 30
titulo: "Planeamento"
tipo: "equipa"
participantes: ["Pedro", "Pessoa 2", "Outros"]
audio: audio/2026-11-20-1000-planeamento.m4a
---

# Planeamento

## Resumo

Falámos do lançamento.

## Ações

- **Eu**: Marcar a reunião (até 2026-11-25)
- **Pessoa 2**: Rever o plano

## Transcrição

**[00:00:01] Eu:** Olá.
**[00:00:03] Pessoa 2:** Bom dia.
**[00:00:05] Outros:** Tudo bem.
"""

PERSON = """---
nome: "Pedro"
papel: "Engenheiro"
aliases: []
ultima_reuniao: 2026-11-20
---

# Pedro

## Notas

<!-- Escreve aqui à vontade: o ata nunca altera esta secção. -->

Gosta de feedback por escrito.

## Linha do tempo

### 2026-11-20 · [[reunioes/2026-11-20-1000-planeamento|Planeamento]]

- Participou na reunião.
"""

COMMITMENTS = """# Compromissos

<!-- O ata acrescenta aqui o que ficou combinado em cada reunião.
     Marca [x] quando estiver feito; podes editar ou apagar linhas à vontade. -->

- [ ] **Eu**: Marcar a reunião · até 2026-11-25 · [[reunioes/2026-11-20-1000-planeamento|2026-11-20]]
- [x] **Pedro**: Enviar a spec · [[reunioes/2026-11-20-1000-planeamento|2026-11-20]]
  ✔ feito 2026-11-22
"""


class Migration(BrainTest):
    def setUp(self):
        super().setUp()
        import shutil
        shutil.rmtree(BRAIN)
        self.write("reunioes/2026-11-20-1000-planeamento.md", MEETING)
        self.write("reunioes/audio/2026-11-20-1000-planeamento.m4a", "audio")
        self.write("pessoas/pedro.md", PERSON)
        self.write("pessoas/anexos/pedro/cv.txt", "cv")
        self.write("times/core.md", '---\nnome: "Core"\nmembros: ["Pedro"]\n---\n\n# Core\n\n## Notas\n')
        self.write("compromissos.md", COMMITMENTS)
        self.write("decisoes.md", "# Decisões\n\n## 2026-11-20 · [[reunioes/2026-11-20-1000-planeamento|Planeamento]]\n\n- Lançar em março\n")
        self.write("CLAUDE.md", "Lê reunioes/ e pessoas/.\n")
        self.write(".ata/speakers/2026-11-20-1000-planeamento.json",
                   '{"Pessoa 2": {"source": "claude"}, "Eu": {"source": "voz"}}')
        self.write(".ata/mencionadas.json", '{"Wagner": [{"stem": "x", "titulo": "T", "data": "2026-11-20", "notas": ["Sai"]}]}')
        done_line = "- [x] **Pedro**: Enviar a spec · [[reunioes/2026-11-20-1000-planeamento|2026-11-20]]"
        self.old_id = hashlib.sha1(done_line.encode()).hexdigest()[:12]
        self.write(".ata/rever-ignorado.json", f'["feito:{self.old_id}", "vozes:abc"]')

    def test_detects_and_converts(self):
        self.assertEqual(ata.brain_schema(), 1)
        ata.ensure_brain(backup=False)
        self.assertEqual(ata.brain_schema(), 2)
        for old in ("reunioes", "pessoas", "times", "compromissos.md", "decisoes.md"):
            self.assertFalse((BRAIN / old).exists(), old)

        meeting = self.read("meetings/2026-11-20-1000-planeamento.md")
        fm = ata.frontmatter(meeting)
        self.assertEqual((fm["title"], fm["type"], fm["duration_min"]), ("Planeamento", "team", "30"))
        self.assertEqual(fm["participants"], ["Pedro", "Speaker 2", "Others"])
        for heading in ("## Summary", "## Action items", "## Transcript"):
            self.assertIn(heading + "\n", meeting)
        self.assertIn("- **Me**: Marcar a reunião (due 2026-11-25)", meeting)
        self.assertIn("**[00:00:03] Speaker 2:** Bom dia.", meeting)
        self.assertIn("**[00:00:05] Others:** Tudo bem.", meeting)
        self.assertIn("Falámos do lançamento.", meeting, "content stays in the meeting's language")
        self.assertTrue((ata.AUDIO / "2026-11-20-1000-planeamento.m4a").exists())

        person = self.read("people/pedro.md")
        fm = ata.frontmatter(person)
        self.assertEqual((fm["name"], fm["role"], fm["last_meeting"]), ("Pedro", "Engenheiro", "2026-11-20"))
        self.assertIn("## Notes\n", person)
        self.assertIn("## Timeline\n", person)
        self.assertIn("Gosta de feedback por escrito.", person)
        self.assertIn("[[meetings/2026-11-20-1000-planeamento|Planeamento]]", person)
        self.assertIn(f"- {ata.ATTENDED}", person)
        self.assertTrue((ata.ATTACHMENTS / "pedro/cv.txt").exists())
        self.assertEqual(ata.teams()[0]["membros"], ["Pedro"])

        c = self.read("commitments.md")
        self.assertTrue(c.startswith("# Commitments\n"))
        self.assertIn("- [ ] **Me**: Marcar a reunião · due 2026-11-25 · [[meetings/", c)
        self.assertIn("  ✔ done 2026-11-22", c)
        self.assertIn("[[meetings/", self.read("decisions.md"))

        speakers = ata.load_json(ata.SPEAKERS / "2026-11-20-1000-planeamento.json", {})
        self.assertEqual(speakers, {"Speaker 2": {"source": "guessed"}, "Me": {"source": "voice"}})
        self.assertEqual(ata.load_json(ata.MENTIONS, {})["Wagner"][0]["notes"], ["Sai"])

        new_line = next(l for l in c.splitlines() if l.startswith("- [x]"))
        new_id = hashlib.sha1(new_line.encode()).hexdigest()[:12]
        self.assertEqual(ata.load_json(ata.STATE / "review-dismissed.json", []), [f"done:{new_id}", "voices:abc"],
                         "dismissed reviews follow their commitment")

        self.assertTrue((BRAIN / "AGENTS.md").exists())
        self.assertEqual(self.read("CLAUDE.md"), ata.CLAUDE_IMPORT)
        self.assertTrue((ata.TRASH / "CLAUDE.v1.md").exists(), "the old guide is kept")

    def test_converted_brain_still_works(self):
        ata.ensure_brain(backup=False)
        import ata_server
        items = ata_server.commitments()
        self.assertEqual([c["who"] for c in items], ["Me", "Pedro"])
        ata_server.toggle_commitment(items[0]["id"])
        self.assertTrue(ata_server.commitments()[0]["done"])

    def test_runs_once(self):
        ata.ensure_brain(backup=False)
        before = self.read("commitments.md")
        ata.ensure_brain(backup=False)
        self.assertEqual(self.read("commitments.md"), before)

    def test_resumes_after_a_partial_run(self):
        ata.move_path(BRAIN / "reunioes", BRAIN / "meetings")  # cut short after the first move
        ata.ensure_brain(backup=False)
        self.assertEqual(ata.brain_schema(), 2)
        self.assertIn("## Transcript", self.read("meetings/2026-11-20-1000-planeamento.md"))
        self.assertTrue((BRAIN / "people/pedro.md").exists())


class NewerBrain(BrainTest):
    def test_refuses(self):
        ata.save_json(ata.BRAIN_INFO, {"schema": ata.SCHEMA + 1})
        with self.assertRaises(SystemExit):
            ata.ensure_brain(backup=False)
