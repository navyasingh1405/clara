"""Data-source endpoints: upload a CSV, list what a workspace has."""

from __future__ import annotations

import json
import re
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status

from clara.appdb import APP_SCHEMA, app_db
from clara.auth.routes import require_user
from clara.auth.service import User
from clara.config import settings
from clara.data.ingest import IngestError, create_table_sql, parse_csv

router = APIRouter(prefix="/api/data", tags=["data"])


@router.get("/sources")
async def list_sources(user: Annotated[User, Depends(require_user)]) -> dict[str, Any]:
    records = await app_db.fetch(
        f"""
        SELECT id, display_name, table_name, row_count, columns, status, created_at
        FROM {APP_SCHEMA}.data_sources
        WHERE workspace_id = $1
        ORDER BY created_at DESC
        """,
        user.workspace_id,
    )
    return {
        "sources": [
            {
                "id": r["id"],
                "display_name": r["display_name"],
                "table_name": r["table_name"],
                "row_count": r["row_count"],
                "columns": json.loads(r["columns"])
                if isinstance(r["columns"], str)
                else r["columns"],
                "status": r["status"],
                "created_at": r["created_at"].isoformat(),
            }
            for r in records
        ]
    }


@router.post("/upload", status_code=status.HTTP_201_CREATED)
async def upload(
    user: Annotated[User, Depends(require_user)],
    file: Annotated[UploadFile, File()],
) -> dict[str, Any]:
    if not (file.filename or "").lower().endswith((".csv", ".tsv", ".txt")):
        raise HTTPException(400, detail={"message": "Upload a .csv file."})

    content = await file.read()
    limit = settings.clara_max_upload_mb * 1024 * 1024
    if len(content) > limit:
        raise HTTPException(
            413,
            detail={
                "message": f"That file is larger than the {settings.clara_max_upload_mb}MB limit."
            },
        )

    try:
        dataset = parse_csv(content, file.filename or "dataset.csv")
    except IngestError as exc:
        raise HTTPException(400, detail={"message": str(exc)}) from None

    schema = settings.clara_upload_schema

    # Namespaced per workspace, so two customers uploading "sales.csv" do not
    # collide and cannot see each other's table.
    table_name = f"ws{user.workspace_id}_{dataset.table_name}"[:58]
    dataset.table_name = table_name

    existing = await app_db.fetchval(
        f"SELECT 1 FROM {APP_SCHEMA}.data_sources WHERE workspace_id = $1 AND table_name = $2",
        user.workspace_id,
        table_name,
    )
    if existing:
        raise HTTPException(
            409,
            detail={
                "message": f"A dataset named “{dataset.display_name}” already exists. "
                "Rename the file or delete the existing one first."
            },
        )

    pool = await app_db.pool()
    async with pool.acquire() as connection, connection.transaction():
        await connection.execute(create_table_sql(schema, dataset))
        await connection.copy_records_to_table(
            table_name,
            records=dataset.rows,
            columns=[c.name for c in dataset.columns],
            schema_name=schema,
        )
        # The analytics role gets SELECT and nothing else — same guarantee the
        # seeded tables carry.
        await connection.execute(f'GRANT SELECT ON "{schema}"."{table_name}" TO clara_readonly')

    source_id = await app_db.fetchval(
        f"""
        INSERT INTO {APP_SCHEMA}.data_sources
            (workspace_id, display_name, table_name, row_count, columns, uploaded_by)
        VALUES ($1, $2, $3, $4, $5::jsonb, $6)
        RETURNING id
        """,
        user.workspace_id,
        dataset.display_name,
        table_name,
        dataset.row_count,
        json.dumps([c.to_json() for c in dataset.columns]),
        user.id,
    )

    return {
        "id": source_id,
        "display_name": dataset.display_name,
        "table_name": table_name,
        "row_count": dataset.row_count,
        "skipped_rows": dataset.skipped_rows,
        "columns": [c.to_json() for c in dataset.columns],
        # Honest about what is and is not true yet: the table exists and is
        # queryable, but nobody has defined what its numbers MEAN. Until a
        # metric is written, Clara will abstain on questions about it — which is
        # the correct behaviour, not a gap to paper over.
        "next_step": (
            "The table is loaded. To ask questions about it, add a metric "
            "definition in the semantic layer — until then Clara will say it "
            "cannot answer, rather than guess at what these columns mean."
        ),
    }


@router.delete("/sources/{source_id}")
async def delete_source(
    source_id: int, user: Annotated[User, Depends(require_user)]
) -> dict[str, bool]:
    record = await app_db.fetchrow(
        f"""
        SELECT table_name FROM {APP_SCHEMA}.data_sources
        WHERE id = $1 AND workspace_id = $2
        """,
        source_id,
        user.workspace_id,
    )
    if record is None:
        raise HTTPException(404, detail={"message": "No such dataset."})

    schema = settings.clara_upload_schema
    table = str(record["table_name"])

    # The name was sanitized when the table was created, but it has been
    # round-tripped through the database since. Re-check before it becomes DDL
    # rather than trusting that history.
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", table):
        raise HTTPException(400, detail={"message": "Refusing to drop an unsafe table name."})

    pool = await app_db.pool()
    async with pool.acquire() as connection, connection.transaction():
        await connection.execute(f'DROP TABLE IF EXISTS "{schema}"."{table}"')
        await connection.execute(f"DELETE FROM {APP_SCHEMA}.data_sources WHERE id = $1", source_id)
    return {"ok": True}
