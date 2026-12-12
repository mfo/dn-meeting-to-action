from meeting_bot.assistant import drafts


def test_an_issue_draft_splits_into_title_and_description_and_back():
    draft = "# Rendre l'export PDF asynchrone\n\n## Contexte\n\nTrop lent.\n"
    fields = drafts.issue_fields(draft)
    assert fields == {"title": "Rendre l'export PDF asynchrone", "description": "## Contexte\n\nTrop lent."}
    assert drafts.issue_draft(**fields) == draft


def test_a_mail_draft_splits_into_its_five_fields_and_back():
    draft = "À : support@exemple.fr\nCc : \nCci : \nObjet : Export PDF : comment prévenir ?\n\nBonjour,\n\nFaut-il un courriel ?\n"
    fields = drafts.mail_fields(draft)
    assert fields == {"to": "support@exemple.fr", "cc": "", "bcc": "", "subject": "Export PDF : comment prévenir ?", "body": "Bonjour,\n\nFaut-il un courriel ?"}
    assert drafts.mail_draft(fields) == draft


def test_a_mail_written_with_english_headers_or_none_is_still_read():
    assert drafts.mail_fields("To: a@b.fr\nSubject: Hello\n\nCorps")["to"] == "a@b.fr"
    assert drafts.mail_fields("Juste un corps.") == {"to": "", "cc": "", "bcc": "", "subject": "", "body": "Juste un corps."}
