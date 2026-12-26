"""Read many one-row section tables in a single round trip.

The database is remote, so one query per section made opening or saving a record
wait for ~36 consecutive network trips. Table names always come from code.
"""
from sqlalchemy import text

_MARK = "section_start"


def _split_sections(result, tables):
    """Yield, per row, ({leading columns}, {table: {column: value}}) by position.

    Sections share column names (id, medical_record_id...), so each one is
    preceded by a marker column instead of relying on unique names.
    """
    names = [column[0] for column in result.cursor.description]
    starts = [i for i, name in enumerate(names) if name == _MARK]
    if len(starts) != len(tables):
        raise RuntimeError("Unexpected section layout")
    ends = starts[1:] + [len(names)]
    for row in result.fetchall():
        sections = {
            table: dict(zip(names[start + 1:end], row[start + 1:end]))
            for table, start, end in zip(tables, starts, ends)
        }
        yield dict(zip(names[:starts[0]], row[:starts[0]])), sections


def read_patient_records(db, patient_id, tables):
    """Return the patient's records with the row each section's LIMIT 1 selects."""
    columns, joins = [], []
    for index, table in enumerate(tables):
        alias = f"s{index}"
        columns.append(f"1 AS {_MARK}, {alias}.*")
        joins.append(
            f"LEFT JOIN {table} {alias} ON {alias}.id = "
            f"(SELECT x.id FROM {table} x WHERE x.medical_record_id = r.id LIMIT 1)"
        )
    result = db.execute(text(
        f"SELECT r.id, r.patient_id, {', '.join(columns)} FROM medical_record r {' '.join(joins)} "
        "WHERE r.patient_id = :pid ORDER BY r.updated_at DESC, r.id DESC"
    ), {"pid": patient_id})
    records = []
    for record, sections in _split_sections(result, tables):
        for table, section in sections.items():
            if section["id"] is not None:
                section["id"] = str(section["id"])
                record[table] = section
        records.append(record)
    return records


def read_unique_sections(db, record_id, tables):
    """Return {table: row}, or None unless every table has exactly one row."""
    columns = ", ".join(f"1 AS {_MARK}, s{i}.*" for i in range(len(tables)))
    joins = " CROSS JOIN ".join(f"{table} s{i}" for i, table in enumerate(tables))
    where = " AND ".join(f"s{i}.medical_record_id = :rid" for i in range(len(tables)))
    result = db.execute(text(f"SELECT {columns} FROM {joins} WHERE {where} LIMIT 2"), {"rid": record_id})
    rows = list(_split_sections(result, tables))
    return rows[0][1] if len(rows) == 1 else None


def existing_section_ids(db, record_id, tables):
    """Return {table: id or None} for the record's current sections."""
    if not tables:
        return {}
    columns = ", ".join(
        f"(SELECT id FROM {table} WHERE medical_record_id = :rid LIMIT 1) AS s{i}"
        for i, table in enumerate(tables)
    )
    row = db.execute(text(f"SELECT {columns}"), {"rid": record_id}).one()
    return dict(zip(tables, row))
