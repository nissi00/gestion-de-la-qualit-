"""Conversion des anciens statuts documentaires."""
import json

OLD_STATUSES = ("A réviser", "À réviser", "En validation")


def normalize_status(value):
    return "En vérification" if value in OLD_STATUSES else value


def normalize_statuses(values):
    return list(dict.fromkeys(normalize_status(value) for value in values))


def migrate_statuses(connection, now):
    connection.execute(
        "UPDATE quality_documents SET status=?, version=version+1, updated_at=? "
        "WHERE status IN (?, ?, ?)",
        ("En vérification", now, *OLD_STATUSES),
    )
    rows = connection.execute(
        "SELECT rowid AS settings_rowid, data FROM quality_settings"
    ).fetchall()
    for row in rows:
        settings = json.loads(row["data"])
        previous = settings["catalogs"]["statuses"]
        statuses = normalize_statuses(previous)
        if statuses == previous:
            continue
        settings["catalogs"]["statuses"] = statuses
        connection.execute(
            "UPDATE quality_settings SET data=?, updated_at=? WHERE rowid=?",
            (json.dumps(settings, ensure_ascii=False), now, row["settings_rowid"]),
        )
