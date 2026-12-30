"""Fold Data Bank listing text with the same Unicode rules as Python."""

import re
import sys
from functools import cache

from psycopg import sql
from psycopg.types.json import Jsonb


@cache
def _fold_patterns() -> tuple[str, str, Jsonb]:
    folds = {}
    for point in range(128, sys.maxunicode + 1):
        character = chr(point)
        folded = character.casefold()
        if folded != character:
            folds[character] = folded
    characters = re.escape("".join(folds))
    special = f"[{characters}]"
    return special, f"{special}|[^{characters}]+", Jsonb(folds)


def casefold_bindings() -> dict[str, str | Jsonb]:
    special, segments, folds = _fold_patterns()
    return {
        "listing_fold_special": special,
        "listing_fold_segments": segments,
        "listing_fold_map": folds,
    }


def casefold_sql(expression: sql.Composable) -> sql.Composable:
    # Most labels need only ASCII lowercasing. When Unicode folding is needed,
    # look up affected characters and lowercase the runs between them.
    return sql.SQL(
        """
        CASE WHEN ({value}) COLLATE pg_catalog."C" ~ %(listing_fold_special)s THEN (
            SELECT string_agg(
                COALESCE(%(listing_fold_map)s ->> segment[1],
                         lower(segment[1] COLLATE pg_catalog."C")),
                '' ORDER BY position
            )
            FROM regexp_matches(({value}) COLLATE pg_catalog."C", %(listing_fold_segments)s, 'g')
                WITH ORDINALITY AS parts(segment, position)
        ) ELSE lower(({value}) COLLATE pg_catalog."C") END
        """
    ).format(value=expression)
