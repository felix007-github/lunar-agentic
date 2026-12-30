"""Read a consistent Data Bank page and its counts across registered document schemas."""

from collections.abc import Sequence
from contextlib import closing

from psycopg import sql

from lunar_api.repositories.library.listing_text import casefold_bindings, casefold_sql
from lunar_api.storage.database import PostgresDatabase

_WHITESPACE = (
    "\t\n\v\f\r\x1c\x1d\x1e\x1f \x85\xa0\u1680"
    "\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
    "\u2028\u2029\u202f\u205f\u3000"
)

_OWNER_ROWS = sql.SQL("""
    SELECT {owner} AS owner_id, 'file' AS kind, f.id,
        f.id AS source_id, l.display_name, NULL::text AS original_title,
        f.filename, f.file_type, f.size, f.created_at,
        -- A file's latest associated HTML revision contributes to its updatedAt.
        COALESCE(NULLIF((
            SELECT max(d.update_at) FROM {schema}.html_documents d
            WHERE d.html_file_id = f.id OR d.original_html_file_id = f.id
        ), ''), f.created_at) AS update_at,
        f.last_modified_at, f.last_modified_by,
        l.uploader_name, l.document_type, l.intake_source,
        NULL::text AS html_file_id, NULL::text AS html_version, NULL::jsonb AS metadata
    FROM {schema}.files f
    LEFT JOIN {schema}.library_files l ON l.file_id = f.id
    WHERE f.file_type <> 'text/html'
    UNION ALL
    SELECT {owner}, 'html', d.id,
        d.id, COALESCE(NULLIF(d.display_name, ''), l.display_name), NULL,
        f.filename, 'text/html', f.size, d.created_at,
        COALESCE(NULLIF(d.update_at, ''), d.created_at),
        d.last_modified_at, d.last_modified_by,
        d.uploader_name, d.document_type, d.intake_source,
        d.html_file_id, d.html_version, NULL
    FROM {schema}.html_documents d
    JOIN {schema}.files f ON f.id = d.html_file_id
    LEFT JOIN {schema}.library_files l ON l.file_id = f.id
    UNION ALL
    SELECT {owner}, 'reference', r.id,
        r.source_id, r.display_name, r.title,
        r.source_id || '.txt', 'text/plain', octet_length(r.content), r.created_at,
        r.updated_at, r.last_modified_at, r.last_modified_by,
        NULL, NULL, r.intake_source, NULL, NULL, r.metadata_json::jsonb
    FROM {schema}.library_references r
    WHERE r.metadata_json::jsonb -> 'synthetic' = 'false'::jsonb
""")

_SEARCH_FIELDS = sql.SQL("""
    concat_ws(' ', title, source_id, filename, html_file_id, original_title,
        CASE WHEN kind = 'reference' THEN source_id END,
        CASE WHEN kind = 'reference' THEN COALESCE(metadata ->> 'jurisdiction', 'None') END,
        CASE WHEN kind = 'reference' THEN COALESCE(metadata ->> 'year', 'None') END
    )
""")

# Equal local IDs and timestamps previously kept the ascending registry owner order.
_ORDER = sql.SQL("""
    sort_at COLLATE pg_catalog."C" DESC,
    local_id COLLATE pg_catalog."C" DESC,
    owner_id COLLATE pg_catalog."C" ASC
""")

# The page and both kinds of counts use one snapshot of the visible catalog.
_PAGE = sql.SQL("""
    WITH catalog AS (
        {rows}
    ), listing AS (
        SELECT catalog.*,
            kind || ':' || id AS local_id,
            CASE WHEN kind = 'reference' THEN 'reference' ELSE 'file' END AS source,
            COALESCE(NULLIF(last_modified_at, ''), update_at) AS sort_at,
            COALESCE(NULLIF(display_name, ''), original_title, filename) AS title,
            COALESCE(NULLIF(btrim(uploader_name, %(whitespace)s), ''), '原始文档') AS uploader
        FROM catalog
    ), checked AS MATERIALIZED (
        SELECT listing.*, {matches} AS matches FROM listing
    ), page AS (
        SELECT * FROM checked WHERE matches
        ORDER BY {order}
        LIMIT %(limit)s OFFSET %(offset)s
    )
    SELECT count(*) FILTER (WHERE matches) AS total,
        count(*) FILTER (WHERE source = 'file') AS file,
        count(*) FILTER (WHERE source = 'reference') AS reference,
        {uploaders} AS uploaders,
        (SELECT COALESCE(json_agg(page ORDER BY {order}), '[]'::json) FROM page) AS rows
    FROM checked
""")


def _selection(values, missing):
    if isinstance(values, str):
        values = [values]
    return {None if value == missing else value for value in values or ()}


class ListingQuery:
    def __init__(
        self,
        *,
        page=1,
        size=10,
        q="",
        source="all",
        title="",
        uploader="",
        uploader_name=None,
        document_type=None,
        intake_source=None,
        include_uploader_names=True,
    ):
        self.page = page
        self.size = size
        self.q = q.strip().casefold()
        self.source = source
        self.title = title.strip().casefold()
        self.uploader = uploader.strip().casefold()
        if isinstance(uploader_name, str):
            uploader_name = [uploader_name]
        self.uploaders = {name.strip() for name in uploader_name or ()} - {""}
        self.document_types = _selection(document_type, "uncategorized")
        self.intake_sources = _selection(intake_source, "unrecorded")
        self.include_uploader_names = include_uploader_names

    def response(self, rows, *, total, file=0, reference=0, uploaders=()):
        result = {
            "items": rows,
            "total": total,
            "page": self.page,
            "size": self.size,
            "counts": {"file": file, "reference": reference},
        }
        if self.include_uploader_names:
            result["uploaderNames"] = sorted(uploaders, key=lambda name: (name.casefold(), name))
        return result

    def conditions(self):
        conditions = []
        bindings = {
            "limit": self.size,
            # The API accepts page numbers beyond PostgreSQL's bigint OFFSET range.
            "offset": min((self.page - 1) * self.size, 2**63 - 1),
            "whitespace": _WHITESPACE,
        }
        if self.source != "all":
            conditions.append(sql.SQL("source = %(source)s"))
            bindings["source"] = self.source
        for name, value, expression in (
            ("q", self.q, _SEARCH_FIELDS),
            ("title", self.title, sql.SQL("COALESCE(NULLIF(title, ''), filename)")),
            ("uploader", self.uploader, sql.Identifier("uploader")),
        ):
            if not value:
                continue
            if "\x00" in value:
                conditions.append(sql.SQL("FALSE"))
                continue
            conditions.append(
                sql.SQL('strpos({} COLLATE pg_catalog."C", {}) > 0').format(
                    casefold_sql(expression), sql.Placeholder(name)
                )
            )
            bindings[name] = value
        if {"q", "title", "uploader"} & bindings.keys():
            bindings.update(casefold_bindings())
        if self.uploaders:
            conditions.append(
                sql.SQL('uploader COLLATE pg_catalog."C" = ANY(%(uploaders)s::text[])')
            )
            bindings["uploaders"] = [name for name in self.uploaders if "\x00" not in name]
        for column, values in (
            ("document_type", self.document_types),
            ("intake_source", self.intake_sources),
        ):
            if values:
                conditions.append(
                    sql.SQL(
                        'array_position({}::text[], {} COLLATE pg_catalog."C") IS NOT NULL'
                    ).format(sql.Placeholder(column), sql.Identifier(column))
                )
                bindings[column] = list(values)
        return sql.SQL(" AND ").join(conditions) if conditions else sql.SQL("TRUE"), bindings


def read_listing(
    database: PostgresDatabase,
    owners: Sequence[tuple[str | None, str]],
    query: ListingQuery,
) -> dict:
    if not owners:
        return query.response([], total=0)
    matches, bindings = query.conditions()
    statement = _PAGE.format(
        rows=sql.SQL(" UNION ALL ").join(
            _OWNER_ROWS.format(schema=sql.Identifier(schema), owner=sql.Literal(owner_id))
            for owner_id, schema in owners
        ),
        matches=matches,
        order=_ORDER,
        uploaders=(
            sql.SQL('array_agg(DISTINCT uploader COLLATE pg_catalog."C")')
            if query.include_uploader_names
            else sql.SQL("NULL")
        ),
    )
    with closing(database.connect("documents")) as db:
        total, file, reference, uploaders, rows = db.raw.execute(statement, bindings).fetchone()
    return query.response(
        rows, total=total, file=file, reference=reference, uploaders=uploaders or ()
    )
